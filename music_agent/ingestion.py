from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Optional

from .catalog import (
    DEFAULT_AUDIO_ROOT,
    DEFAULT_CATALOG_PATH,
    DEFAULT_CUSTOM_CATALOG_PATH,
    DEFAULT_REAL_CATALOG_PATH,
    Catalog,
    CatalogConflictError,
)
from .models import Song


DEFAULT_INCOMING_AUDIO_ROOT = Path(__file__).resolve().parent.parent / "incoming" / "audio"


def ingest_local_song(
    metadata_path: str,
    incoming_audio_root: Optional[str] = None,
    audio_root: Optional[str] = None,
    real_catalog_path: Optional[str] = None,
    base_catalog_path: Optional[str] = None,
    custom_catalog_path: Optional[str] = None,
) -> Song:
    metadata_file = Path(metadata_path)
    with metadata_file.open("r", encoding="utf-8") as file:
        metadata = json.load(file)
    if not isinstance(metadata, dict):
        raise ValueError("入库元数据必须是 JSON 对象")

    payload = metadata.get("catalog", metadata)
    if not isinstance(payload, dict):
        raise ValueError("catalog 必须是 JSON 对象")
    payload = dict(payload)
    audio_file = payload.pop("audio_file", metadata.get("audio_file", None))
    if not isinstance(audio_file, str) or not audio_file.strip():
        raise ValueError("缺少 audio_file")
    if Path(audio_file).name != audio_file:
        raise ValueError("audio_file 只能是文件名，不能包含路径")

    incoming_root = Path(incoming_audio_root or DEFAULT_INCOMING_AUDIO_ROOT).resolve()
    source = (incoming_root / audio_file).resolve()
    if source.parent != incoming_root or not source.is_file():
        raise ValueError("找不到待入库音频: %s" % audio_file)
    suffix = source.suffix.lower()
    if suffix not in {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}:
        raise ValueError("不支持的音频格式: %s" % suffix)

    destination_name = "%s%s" % (payload.get("id", "song"), suffix)
    payload["local_audio_file"] = destination_name
    song = replace(Song.from_local_payload(payload), custom_added=False)

    real_path = Path(real_catalog_path or DEFAULT_REAL_CATALOG_PATH)
    asset_root = Path(audio_root or DEFAULT_AUDIO_ROOT)
    catalog = Catalog.load(
        path=base_catalog_path or str(DEFAULT_CATALOG_PATH),
        custom_path=custom_catalog_path or str(DEFAULT_CUSTOM_CATALOG_PATH),
        real_path=str(real_path),
        audio_root=str(asset_root),
    )
    if catalog.get(song.id) is not None:
        raise CatalogConflictError("歌曲 id 已存在: %s" % song.id)

    existing = _read_array(real_path) if real_path.exists() else []
    destination = asset_root / destination_name
    asset_root.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise CatalogConflictError("音频资产已存在: %s" % destination_name)
    _copy_atomic(source, destination)
    try:
        _write_array_atomic(real_path, existing + [song.to_storage_dict()])
    except Exception:
        try:
            destination.unlink()
        except FileNotFoundError:
            pass
        raise
    return song


def _read_array(path: Path) -> list:
    with path.open("r", encoding="utf-8") as file:
        value = json.load(file)
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ValueError("真实曲库 JSON 顶层必须是对象数组")
    return value


def _write_array_atomic(path: Path, value: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=str(path.parent),
        prefix=path.name + ".",
        suffix=".tmp",
        delete=False,
    )
    temp_path = Path(handle.name)
    try:
        with handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temp_path), str(path))
    except Exception:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass
        raise


def _copy_atomic(source: Path, destination: Path) -> None:
    handle = tempfile.NamedTemporaryFile(
        dir=str(destination.parent),
        prefix=destination.name + ".",
        suffix=".tmp",
        delete=False,
    )
    temp_path = Path(handle.name)
    handle.close()
    try:
        shutil.copy2(str(source), str(temp_path))
        os.replace(str(temp_path), str(destination))
    except Exception:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass
        raise
