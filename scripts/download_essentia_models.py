#!/usr/bin/env python3
"""下载 AI 音乐入库试验所需的 Essentia 预训练模型。

模型权重不直接放入项目仓库。默认从 Essentia 官方模型库下载；官方站
不可达时，可显式选择经过 SHA-256 固定的 GitHub 公共副本。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
import urllib.request
from pathlib import Path
from typing import Dict


OFFICIAL_BASE_URL = "https://essentia.upf.edu/models"
MIRROR_BASE_URL = (
    "https://raw.githubusercontent.com/AMAAI-Lab/mirflex/main/essentia_models"
)
LICENSE_URL = "https://essentia.upf.edu/licensing_information.html"

MODEL_PATHS: Dict[str, str] = {
    "discogs-effnet-bs64-1.pb": (
        "music-style-classification/discogs-effnet/discogs-effnet-bs64-1.pb"
    ),
    "discogs-effnet-bs64-1.json": (
        "music-style-classification/discogs-effnet/discogs-effnet-bs64-1.json"
    ),
    "mtg_jamendo_genre-discogs-effnet-1.pb": (
        "classification-heads/mtg_jamendo_genre/"
        "mtg_jamendo_genre-discogs-effnet-1.pb"
    ),
    "mtg_jamendo_genre-discogs-effnet-1.json": (
        "classification-heads/mtg_jamendo_genre/"
        "mtg_jamendo_genre-discogs-effnet-1.json"
    ),
    "mtg_jamendo_moodtheme-discogs-effnet-1.pb": (
        "classification-heads/mtg_jamendo_moodtheme/"
        "mtg_jamendo_moodtheme-discogs-effnet-1.pb"
    ),
    "mtg_jamendo_moodtheme-discogs-effnet-1.json": (
        "classification-heads/mtg_jamendo_moodtheme/"
        "mtg_jamendo_moodtheme-discogs-effnet-1.json"
    ),
    "mtg_jamendo_instrument-discogs-effnet-1.pb": (
        "classification-heads/mtg_jamendo_instrument/"
        "mtg_jamendo_instrument-discogs-effnet-1.pb"
    ),
    "mtg_jamendo_instrument-discogs-effnet-1.json": (
        "classification-heads/mtg_jamendo_instrument/"
        "mtg_jamendo_instrument-discogs-effnet-1.json"
    ),
    "voice_instrumental-discogs-effnet-1.pb": (
        "classification-heads/voice_instrumental/"
        "voice_instrumental-discogs-effnet-1.pb"
    ),
    "voice_instrumental-discogs-effnet-1.json": (
        "classification-heads/voice_instrumental/"
        "voice_instrumental-discogs-effnet-1.json"
    ),
    "gender-discogs-effnet-1.pb": (
        "classification-heads/gender/gender-discogs-effnet-1.pb"
    ),
    "gender-discogs-effnet-1.json": (
        "classification-heads/gender/gender-discogs-effnet-1.json"
    ),
}

# 固定本次评估使用的权重和元数据，防止镜像内容被静默替换。
EXPECTED_SHA256 = {
    "discogs-effnet-bs64-1.pb": "3ed9af50d5367c0b9c795b294b00e7599e4943244f4cbd376869f3bfc87721b1",
    "discogs-effnet-bs64-1.json": "a35003202384735c33154e20264267f9941705218a7b93202b655a1d408d4ff6",
    "mtg_jamendo_genre-discogs-effnet-1.pb": "a46f94fd85b03b403d6498a820e3ee652e05a24fc2a344d84545ac36224e698e",
    "mtg_jamendo_genre-discogs-effnet-1.json": "b0ae89110ddbdba5ed3ad375910b1cffc738436fbb4138ac4c2801b48fc5ec59",
    "mtg_jamendo_moodtheme-discogs-effnet-1.pb": "03f2b047020aee4ab39f8880da7bdae2a36d06a1508d656c6d424ad4d6de07a9",
    "mtg_jamendo_moodtheme-discogs-effnet-1.json": "d62cd90263e4d613fa7fcce7a831e339450394794af63685f96e065c1a896ab0",
    "mtg_jamendo_instrument-discogs-effnet-1.pb": "2e8c3003c722e098da371b6a1f7ad0ce62fac0dcfc09c7c7997d430941196c2a",
    "mtg_jamendo_instrument-discogs-effnet-1.json": "7d02204c6451b5615e2968ec6364bbae3b915c886e608f05f00d3a38dc5177c4",
    "voice_instrumental-discogs-effnet-1.pb": "c8033548e17c292874265db62e82a051247768d10375a35a769e7bf695f16acf",
    "voice_instrumental-discogs-effnet-1.json": "0cbd11ed4000a6a56bc7dc30ea03957fc54608a8176eb58a6a20426ef7f1f5bd",
    "gender-discogs-effnet-1.pb": "23f42f1f75b02907f7605509fe96b8419bf81663629e59000d003e55d851f154",
    "gender-discogs-effnet-1.json": "a627cb4d877bfabe2ddc733bd2f54ee1e02a5268569f9dbbfe6674f245d6c298",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _download(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        dir=str(destination.parent),
        prefix=destination.name + ".",
        suffix=".tmp",
        delete=False,
    )
    temporary = Path(handle.name)
    handle.close()
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "ai-music-agent/1.0"})
        with urllib.request.urlopen(request, timeout=120) as response, temporary.open("wb") as file:
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                file.write(block)
            file.flush()
            os.fsync(file.fileno())
        os.replace(str(temporary), str(destination))
    except Exception:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description="下载 Essentia 入库分析模型")
    parser.add_argument("--output-dir", required=True, help="模型保存目录")
    parser.add_argument(
        "--source",
        choices=("official", "github-mirror"),
        default="official",
        help="模型来源；官方站不可达时显式使用固定哈希的 GitHub 副本",
    )
    parser.add_argument("--force", action="store_true", help="重新下载已存在文件")
    args = parser.parse_args()

    output_dir = Path(args.output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": args.source,
        "upstream": OFFICIAL_BASE_URL,
        "mirror": MIRROR_BASE_URL if args.source == "github-mirror" else None,
        "license_url": LICENSE_URL,
        "files": {},
    }
    for name, official_path in MODEL_PATHS.items():
        if args.source == "official":
            url = "%s/%s" % (OFFICIAL_BASE_URL, official_path)
        else:
            url = "%s/%s" % (MIRROR_BASE_URL, name)
        destination = output_dir / name
        if args.force or not destination.is_file():
            print("下载 %s" % name, flush=True)
            _download(url, destination)
        actual_hash = _sha256(destination)
        expected_hash = EXPECTED_SHA256[name]
        if actual_hash != expected_hash:
            raise ValueError(
                "模型校验失败: %s，期望 %s，实际 %s"
                % (name, expected_hash, actual_hash)
            )
        manifest["files"][name] = {
            "url": url,
            "bytes": destination.stat().st_size,
            "sha256": actual_hash,
        }
    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("模型已就绪: %s" % output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
