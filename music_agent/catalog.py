from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .models import Song
from .taxonomy import RANGE_FIELDS, facet_matches


DEFAULT_CATALOG_PATH = Path(__file__).resolve().parent / "data" / "songs.json"
DEFAULT_REAL_CATALOG_PATH = Path(__file__).resolve().parent / "data" / "real_songs.json"
DEFAULT_CUSTOM_CATALOG_PATH = Path(__file__).resolve().parent.parent / "runtime" / "custom_songs.json"
DEFAULT_AUDIO_ROOT = Path(__file__).resolve().parent / "assets" / "audio"
DEFAULT_RUNTIME_AUDIO_ROOT = Path(__file__).resolve().parent.parent / "runtime" / "audio"


class CatalogConflictError(ValueError):
    pass


class Catalog:
    def __init__(
        self,
        songs: Iterable[Song],
        real_songs: Optional[Iterable[Song]] = None,
        custom_songs: Optional[Iterable[Song]] = None,
        custom_path: Optional[Path] = None,
        audio_root: Optional[Path] = None,
        runtime_audio_root: Optional[Path] = None,
    ):
        self._base_songs = list(songs)
        self._real_songs = list(real_songs or [])
        self._custom_songs = list(custom_songs or [])
        self.songs = self._base_songs + self._real_songs + self._custom_songs
        self._by_id = {song.id: song for song in self.songs}
        self.custom_path = custom_path or DEFAULT_CUSTOM_CATALOG_PATH
        self.audio_root = audio_root or DEFAULT_AUDIO_ROOT
        self.runtime_audio_root = runtime_audio_root or self.custom_path.parent / "audio"
        self._lock = threading.RLock()
        if len(self._by_id) != len(self.songs):
            raise ValueError("曲库中存在重复的歌曲 id")

    @classmethod
    def load(
        cls,
        path: Optional[str] = None,
        custom_path: Optional[str] = None,
        real_path: Optional[str] = None,
        audio_root: Optional[str] = None,
        runtime_audio_root: Optional[str] = None,
    ) -> "Catalog":
        catalog_path = Path(path) if path else DEFAULT_CATALOG_PATH
        real_catalog_path = Path(
            real_path or os.environ.get("MUSIC_REAL_CATALOG_PATH") or DEFAULT_REAL_CATALOG_PATH
        )
        custom_catalog_path = Path(
            custom_path or os.environ.get("MUSIC_CUSTOM_CATALOG_PATH") or DEFAULT_CUSTOM_CATALOG_PATH
        )
        asset_root = Path(audio_root or os.environ.get("MUSIC_AUDIO_ROOT") or DEFAULT_AUDIO_ROOT)
        runtime_asset_root = Path(
            runtime_audio_root
            or os.environ.get("MUSIC_RUNTIME_AUDIO_ROOT")
            or custom_catalog_path.parent / "audio"
        )
        raw = _read_song_array(catalog_path)
        real_raw = _read_song_array(real_catalog_path) if real_catalog_path.exists() else []
        custom_raw = _read_song_array(custom_catalog_path) if custom_catalog_path.exists() else []
        custom_songs = []
        for item in custom_raw:
            normalized = dict(item)
            normalized["custom_added"] = True
            custom_songs.append(Song.from_dict(normalized))
        return cls(
            (Song.from_dict(item) for item in raw),
            real_songs=(Song.from_dict(item) for item in real_raw),
            custom_songs=custom_songs,
            custom_path=custom_catalog_path,
            audio_root=asset_root,
            runtime_audio_root=runtime_asset_root,
        )

    def add_custom_song(self, payload: Dict[str, Any]) -> Song:
        song = Song.from_custom_payload(payload)
        with self._lock:
            if song.id in self._by_id:
                raise CatalogConflictError("歌曲 id 已存在: %s" % song.id)
            updated = self._custom_songs + [song]
            self._persist_custom_songs(updated)
            self._custom_songs = updated
            self.songs.append(song)
            self._by_id[song.id] = song
        return song

    def add_custom_local_songs(
        self,
        items: Sequence[Tuple[Dict[str, Any], Path]],
    ) -> List[Song]:
        """Atomically add reviewed local uploads to the runtime catalog.

        Audio is copied to a persistent runtime directory. The custom catalog is
        written only after every candidate has passed validation and every copy
        has succeeded; copied files are rolled back if persistence fails.
        """

        if not items:
            raise ValueError("至少选择一首歌曲入库")
        prepared: List[Tuple[Song, Path, Path]] = []
        seen_ids = set()
        seen_files = set()
        for payload, source in items:
            if not isinstance(source, Path):
                source = Path(source)
            if not source.is_file():
                raise ValueError("待入库音频不存在")
            suffix = source.suffix.lower()
            if suffix not in {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}:
                raise ValueError("音频格式不支持: %s" % suffix)
            normalized = dict(payload)
            normalized["local_audio_file"] = "%s%s" % (normalized.get("id", ""), suffix)
            song = Song.from_local_payload(normalized)
            if song.id in seen_ids or song.local_audio_file in seen_files:
                raise CatalogConflictError("批次中存在重复歌曲 id 或音频文件名")
            seen_ids.add(song.id)
            seen_files.add(song.local_audio_file)
            prepared.append((song, source, self.runtime_audio_root / song.local_audio_file))

        copied: List[Path] = []
        with self._lock:
            for song, _, destination in prepared:
                if song.id in self._by_id:
                    raise CatalogConflictError("歌曲 id 已存在: %s" % song.id)
                if destination.exists():
                    raise CatalogConflictError("音频文件已存在: %s" % destination.name)
            self.runtime_audio_root.mkdir(parents=True, exist_ok=True)
            updated = self._custom_songs + [item[0] for item in prepared]
            try:
                for _, source, destination in prepared:
                    handle = tempfile.NamedTemporaryFile(
                        dir=str(self.runtime_audio_root),
                        prefix=destination.name + ".",
                        suffix=".tmp",
                        delete=False,
                    )
                    temp_path = Path(handle.name)
                    try:
                        with handle, source.open("rb") as source_file:
                            shutil.copyfileobj(source_file, handle, length=1024 * 1024)
                            handle.flush()
                            os.fsync(handle.fileno())
                        os.replace(str(temp_path), str(destination))
                        copied.append(destination)
                    except Exception:
                        try:
                            temp_path.unlink()
                        except FileNotFoundError:
                            pass
                        raise
                self._persist_custom_songs(updated)
            except Exception:
                for path in copied:
                    try:
                        path.unlink()
                    except FileNotFoundError:
                        pass
                raise
            songs = [item[0] for item in prepared]
            self._custom_songs = updated
            self.songs.extend(songs)
            self._by_id.update((song.id, song) for song in songs)
            return songs

    def _persist_custom_songs(self, songs: List[Song]) -> None:
        self.custom_path.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(self.custom_path.parent),
            prefix=self.custom_path.name + ".",
            suffix=".tmp",
            delete=False,
        )
        temp_path = Path(handle.name)
        try:
            with handle:
                json.dump([song.to_storage_dict() for song in songs], handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(str(temp_path), str(self.custom_path))
        except Exception:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass
            raise

    def get(self, song_id: str) -> Optional[Song]:
        return self._by_id.get(song_id)

    def audio_path_for(self, song: Song) -> Optional[Path]:
        if not song.local_audio_file:
            return None
        for configured_root in (self.audio_root, self.runtime_audio_root):
            root = configured_root.resolve()
            candidate = (root / song.local_audio_file).resolve()
            if candidate.parent == root and candidate.is_file():
                return candidate
        return None

    def available_songs(self, include_demo: bool = False) -> List[Song]:
        ready = [song for song in self.songs if song.asset_status == "ready"]
        return self.songs if include_demo or not ready else ready

    def categories(self, include_demo: bool = False) -> Dict[str, Any]:
        def unique(values: Iterable[str]) -> List[str]:
            return sorted(set(values))

        songs = self.available_songs(include_demo)
        return {
            "titles": unique(song.title for song in songs),
            "artists": unique(song.artist for song in songs),
            "types": unique(song.type for song in songs),
            "languages": unique(song.language for song in songs),
            "language_groups": unique(song.language_group for song in songs),
            "regions": unique(song.region for song in songs),
            "genres": unique(value for song in songs for value in song.genres),
            "moods": unique(value for song in songs for value in song.moods),
            "scenes": unique(value for song in songs for value in song.scenes),
            "tempos": unique(song.tempo for song in songs),
            "eras": unique(song.era for song in songs),
            "topics": unique(value for song in songs for value in song.topics),
            "creators": unique(song.creator for song in songs),
            "vocal_styles": unique(song.vocal_style for song in songs),
            "vocal_genders": unique(song.vocal_gender for song in songs),
            "generation_engines": unique(song.generation_engine for song in songs),
            "creation_types": unique(song.creation_type for song in songs),
            "asset_statuses": unique(song.asset_status for song in songs),
            "usage_scopes": unique(song.usage_scope for song in songs),
            "song_count": len(songs),
            "total_song_count": len(self.songs),
            "include_demo": include_demo,
            "real_song_count": len(self._real_songs),
            "custom_song_count": len(self._custom_songs),
            "ready_song_count": sum(song.asset_status == "ready" for song in self.songs),
        }

    def search(
        self,
        query: str = "",
        titles: Optional[List[str]] = None,
        artists: Optional[List[str]] = None,
        types: Optional[List[str]] = None,
        languages: Optional[List[str]] = None,
        genres: Optional[List[str]] = None,
        moods: Optional[List[str]] = None,
        scenes: Optional[List[str]] = None,
        creators: Optional[List[str]] = None,
        vocal_genders: Optional[List[str]] = None,
        vocal_styles: Optional[List[str]] = None,
        tempos: Optional[List[str]] = None,
        eras: Optional[List[str]] = None,
        regions: Optional[List[str]] = None,
        topics: Optional[List[str]] = None,
        generation_engines: Optional[List[str]] = None,
        creation_types: Optional[List[str]] = None,
        asset_statuses: Optional[List[str]] = None,
        usage_scopes: Optional[List[str]] = None,
        ranges: Optional[Dict[str, Dict[str, float]]] = None,
        limit: int = 20,
        include_demo: bool = False,
    ) -> List[Song]:
        query = query.strip().lower()
        titles = titles or []
        artists = artists or []
        types = types or []
        languages = languages or []
        genres = genres or []
        moods = moods or []
        scenes = scenes or []
        creators = creators or []
        vocal_genders = vocal_genders or []
        vocal_styles = vocal_styles or []
        tempos = tempos or []
        eras = eras or []
        regions = regions or []
        topics = topics or []
        generation_engines = generation_engines or []
        creation_types = creation_types or []
        asset_statuses = asset_statuses or []
        usage_scopes = usage_scopes or []
        ranges = ranges or {}
        result = []
        for song in self.available_songs(include_demo):
            haystack = " ".join(
                [
                    song.title,
                    song.artist,
                    song.type,
                    song.creator,
                    song.language,
                    song.language_group,
                    song.vocal_gender,
                    song.vocal_style,
                    song.generation_engine,
                    song.creation_type,
                    song.asset_status,
                    song.usage_scope,
                    song.description,
                    song.prompt_summary,
                ]
                + song.genres
                + song.moods
                + song.scenes
                + song.topics
            ).lower()
            if query and query not in haystack:
                continue
            filters = {
                "titles": titles,
                "artists": artists,
                "types": types,
                "languages": languages,
                "genres": genres,
                "moods": moods,
                "scenes": scenes,
                "creators": creators,
                "vocal_genders": vocal_genders,
                "vocal_styles": vocal_styles,
                "tempos": tempos,
                "eras": eras,
                "regions": regions,
                "topics": topics,
                "generation_engines": generation_engines,
                "creation_types": creation_types,
                "asset_statuses": asset_statuses,
                "usage_scopes": usage_scopes,
            }
            if any(values and not any(facet_matches(song, facet, value) for value in values) for facet, values in filters.items()):
                continue
            if not _matches_ranges(song, ranges):
                continue
            result.append(song)
        result.sort(key=lambda item: (-item.popularity, item.id))
        return result[: max(1, min(limit, 100))]


def _matches_ranges(song: Song, ranges: Dict[str, Dict[str, float]]) -> bool:
    for field, spec in ranges.items():
        if field not in RANGE_FIELDS or not isinstance(spec, dict):
            continue
        value = float(getattr(song, field))
        if "min" in spec and value < float(spec["min"]):
            return False
        if "max" in spec and value > float(spec["max"]):
            return False
    return True


def _read_song_array(path: Path) -> List[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as file:
        raw = json.load(file)
    if not isinstance(raw, list) or not all(isinstance(item, dict) for item in raw):
        raise ValueError("曲库 JSON 顶层必须是对象数组")
    return raw
