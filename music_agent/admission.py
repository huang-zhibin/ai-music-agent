"""Direct and review-first admission for uploaded AI-generated music assets.

The public developer path accepts an audio file plus caller-supplied metadata
and never invokes a classification model.  The older review-first batch path
is retained for the Web management UI: Essentia and the optional text model
produce an editable draft, and explicit confirmation writes the final asset.
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .catalog import Catalog
from .intent_resolver import IntentModelError, IntentResolver
from .models import SONG_ID_PATTERN, SUPPORTED_LANGUAGES, SUPPORTED_VOCAL_GENDERS, Song


SUPPORTED_AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
MAX_BATCH_FILES = 20
MAX_UPLOAD_FILE_BYTES = 64 * 1024 * 1024
MAX_UPLOAD_BATCH_BYTES = 256 * 1024 * 1024
DIRECT_DECLARATION_FIELDS = {"ai_original", "rights_confirmed", "usage_scope"}

EDITABLE_FIELDS = {
    "id", "title", "type", "creator", "generation_engine", "language", "region",
    "release_year", "genres", "moods", "scenes", "tempo", "energy", "valence",
    "popularity", "vocal_gender", "vocal_style", "duration_seconds", "topics",
    "description", "prompt_summary", "source_provider", "lyrics", "generated_at",
    "rights_document_url", "usage_scope", "artist", "lyric_keywords",
}

ARRAY_FIELDS = {"genres", "moods", "scenes", "topics", "lyric_keywords"}
INTEGER_FIELDS = {"release_year", "energy", "valence", "popularity", "duration_seconds"}

CORE_REVIEW_FIELDS = ["title", "type", "language", "vocal_gender"]
SYSTEM_GENERATED_FIELDS = ["id", "duration_seconds", "release_year"]
OPTIONAL_TAG_FIELDS = [
    "artist", "genres", "moods", "scenes", "tempo", "vocal_style", "region",
    "topics", "lyric_keywords", "energy", "valence", "description",
    "prompt_summary", "lyrics", "creator", "generation_engine", "source_provider",
]

VALUE_ALIASES = {
    "language": {
        "chinese": "普通话", "mandarin": "普通话", "中文": "普通话", "普通话": "普通话",
        "english": "英语", "en": "英语", "英文": "英语", "英语": "英语",
        "cantonese": "粤语", "粤语": "粤语",
    },
    "vocal_gender": {
        "male": "男声", "male vocal": "男声", "男": "男声", "男声": "男声",
        "female": "女声", "female vocal": "女声", "女": "女声", "女声": "女声",
        "neutral": "中性声", "中性声": "中性声", "duet": "男女对唱", "男女对唱": "男女对唱",
        "choir": "多人合唱", "多人合唱": "多人合唱", "child": "童声", "童声": "童声",
        "instrumental": "纯音乐", "纯音乐": "纯音乐",
    },
    "type": {
        "folk": "民谣", "pop": "流行", "rock": "摇滚", "jazz": "爵士",
        "classical": "古典音乐", "acoustic": "原声", "electronic": "电子",
        "hip hop": "嘻哈", "r&b": "R&B", "country": "乡村",
        "happy": "欢乐", "fun": "欢乐", "sad": "伤感", "children": "儿歌",
    },
    "tempo": {
        "slow": "舒缓", "mid": "中速", "medium": "中速", "fast": "明快",
    },
    "genres": {
        "folk": "民谣", "pop": "流行", "rock": "摇滚", "jazz": "爵士",
        "classical": "古典音乐", "acoustic": "原声", "electronic": "电子",
        "hip hop": "嘻哈", "r&b": "R&B", "country": "乡村",
    },
    "moods": {
        "happy": "快乐", "fun": "欢乐", "calm": "宁静", "relax": "舒缓",
        "sad": "伤感", "warm": "温暖", "energetic": "活力", "uplifting": "励志",
        "romantic": "浪漫", "dream": "梦幻",
    },
    "scenes": {
        "party": "聚会", "workout": "运动", "sport": "运动", "sleep": "睡前",
        "travel": "旅行", "road": "开车", "study": "学习", "background": "背景音乐",
    },
}

ADMISSION_METADATA_FUNCTION_TOOL: Dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "classify_music_metadata",
        "description": (
            "根据文件名、可选歌词和音频分析结果生成歌曲入库候选元数据。"
            "只填写有证据的字段，不得猜测版权、AI 原创归属或使用范围。"
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "title": {"type": "string", "description": "歌曲名称"},
                "artist": {"type": "string", "description": "演唱者或 AI 虚拟歌手名称"},
                "type": {"type": "string", "description": "歌曲主类型，例如民谣、欢乐、儿歌"},
                "language": {"type": "string", "description": "语种，例如普通话、粤语、英语"},
                "region": {"type": "string", "description": "地区或文化区域"},
                "release_year": {"type": "integer", "description": "发行或生成年份"},
                "genres": {"type": "array", "items": {"type": "string"}, "description": "曲风"},
                "moods": {"type": "array", "items": {"type": "string"}, "description": "情绪"},
                "scenes": {"type": "array", "items": {"type": "string"}, "description": "适用场景"},
                "tempo": {"type": "string", "description": "速度：舒缓、中速或明快等"},
                "vocal_gender": {"type": "string", "description": "男声、女声、中性声、男女对唱、多人合唱、童声或纯音乐"},
                "vocal_style": {"type": "string", "description": "人声听感，例如清亮、柔和、自然"},
                "topics": {"type": "array", "items": {"type": "string"}, "description": "内容主题"},
                "lyric_keywords": {"type": "array", "items": {"type": "string"}, "description": "歌词关键词"},
                "energy": {"type": "integer", "minimum": 0, "maximum": 100},
                "valence": {"type": "integer", "minimum": 0, "maximum": 100},
                "description": {"type": "string", "description": "简短内容描述"},
                "prompt_summary": {"type": "string", "description": "可复用的生成风格摘要"},
            },
        },
    },
}


class AdmissionNotFoundError(ValueError):
    pass


class AdmissionConflictError(ValueError):
    pass


def admission_schema() -> Dict[str, Any]:
    return {
        "workflow": ["upload", "analyze", "review", "validate", "confirm"],
        "limits": {
            "max_files": MAX_BATCH_FILES,
            "max_file_bytes": MAX_UPLOAD_FILE_BYTES,
            "max_batch_bytes": MAX_UPLOAD_BATCH_BYTES,
            "analysis_concurrency": 1,
        },
        "ai_candidate_fields": [
            "title", "artist", "type", "language", "region", "release_year",
            "genres", "moods", "scenes", "tempo", "vocal_gender", "vocal_style",
            "topics", "lyric_keywords", "energy", "valence", "description",
            "prompt_summary", "duration_seconds",
        ],
        "core_review_fields": CORE_REVIEW_FIELDS,
        "system_generated_fields": SYSTEM_GENERATED_FIELDS,
        "optional_tag_fields": OPTIONAL_TAG_FIELDS,
        "human_confirmation_fields": [
            "title", "type", "language", "vocal_gender", "usage_scope",
            "ai_original", "metadata_reviewed", "rights_confirmed",
        ],
        "enums": {
            "languages": sorted(SUPPORTED_LANGUAGES),
            "vocal_genders": sorted(SUPPORTED_VOCAL_GENDERS),
            "usage_scopes": ["noncommercial", "commercial"],
        },
        "function_dimensions": [
            "artists", "types", "languages", "genres", "moods", "scenes",
            "tempos", "vocal_genders", "vocal_styles", "eras", "regions",
            "topics", "lyric_keywords",
        ],
        "notes": {
            "eras": "由 release_year 自动派生，不单独写入曲库",
            "lyric_keywords": "由歌词提取，用于审核；正式检索仍以 lyrics 原文为准",
            "required": "人工只需确认歌名、主类型、语种和演唱类型；ID、时长和年份由系统生成",
            "optional": "曲风、情绪、场景等用于更细检索；缺失时不阻止入库，但不会命中对应条件",
            "canonical_values": "接口接受常见英文候选并自动映射为曲库中文标准值",
            "rights": "模型不能证明 AI 原创或授权范围，必须由上传者确认",
        },
    }


class MusicMetadataClassifier:
    """Optional OpenAI-compatible FC classifier over text + Essentia evidence."""

    def classify(self, context: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
        body = {
            "model": config["model"],
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是 AI 音乐入库元数据标注器。输入只包含文件名、可选歌词和"
                        "Essentia 候选结果，不包含可直接试听的音频。使用工具输出候选元数据。"
                        "没有歌词时不要仅凭文件名猜语种或主题；人声性别和曲风必须参考分数，"
                        "低置信度字段可以不填。不要输出版权、使用范围、生成平台或 AI 原创结论。"
                        "曲风、情绪、场景、人声等使用简洁中文标签。"
                    ),
                },
                {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
            ],
            "tools": [ADMISSION_METADATA_FUNCTION_TOOL],
            "tool_choice": {
                "type": "function",
                "function": {"name": "classify_music_metadata"},
            },
            "temperature": 0,
        }
        headers = {"Content-Type": "application/json"}
        if config.get("api_key"):
            headers["Authorization"] = "Bearer " + config["api_key"]
        request = Request(
            config["endpoint"],
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(request, timeout=config["timeout"]) as response:
                payload = json.loads(response.read().decode("utf-8"))
            calls = payload["choices"][0]["message"]["tool_calls"]
            call = next(
                item for item in calls
                if item.get("function", {}).get("name") == "classify_music_metadata"
            )
            arguments = call["function"]["arguments"]
            result = json.loads(arguments) if isinstance(arguments, str) else arguments
        except HTTPError as error:
            raise IntentModelError("入库元数据模型调用失败，HTTP %d" % error.code) from error
        except (URLError, TimeoutError, OSError) as error:
            raise IntentModelError("入库元数据模型连接失败或超时") from error
        except (KeyError, IndexError, StopIteration, TypeError, json.JSONDecodeError) as error:
            raise IntentModelError("入库元数据模型没有返回有效 Function Call") from error
        return _sanitize_model_metadata(result)


class AdmissionService:
    def __init__(
        self,
        catalog: Catalog,
        root: Optional[Path] = None,
        analyzer: Optional[Callable[[Path], Dict[str, Any]]] = None,
        classifier: Optional[MusicMetadataClassifier] = None,
        duration_probe: Optional[Callable[[Path], float]] = None,
        start_worker: bool = True,
    ) -> None:
        self.catalog = catalog
        self.root = Path(
            root
            or os.environ.get("MUSIC_ADMISSION_ROOT")
            or catalog.custom_path.parent / "admissions"
        )
        self.upload_root = self.root / "uploads"
        self.record_root = self.root / "batches"
        self.upload_root.mkdir(parents=True, exist_ok=True)
        self.record_root.mkdir(parents=True, exist_ok=True)
        self._analyzer = analyzer or self._run_essentia
        self._classifier = classifier or MusicMetadataClassifier()
        self._duration_probe = duration_probe or self._probe_audio_duration
        self._lock = threading.RLock()
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._ephemeral_model_configs: Dict[str, Optional[Dict[str, Any]]] = {}
        self._recover_interrupted_batches()
        self._worker: Optional[threading.Thread] = None
        if start_worker:
            self._worker = threading.Thread(
                target=self._worker_loop,
                name="music-admission-worker",
                daemon=True,
            )
            self._worker.start()

    def admit_upload(
        self,
        filename: str,
        stream: BinaryIO,
        metadata: Dict[str, Any],
    ) -> Song:
        """Synchronously admit one uploaded asset without model inference.

        The caller is authoritative for semantic metadata.  The service only
        canonicalizes known aliases, probes the real audio duration, validates
        the catalog contract and atomically copies the asset into runtime data.
        """

        if not isinstance(metadata, dict):
            raise ValueError("metadata 必须是 JSON 对象")
        unknown = sorted(set(metadata) - EDITABLE_FIELDS - DIRECT_DECLARATION_FIELDS)
        if unknown:
            raise ValueError("metadata 包含未知字段: %s" % "、".join(unknown))
        if metadata.get("ai_original") is not True:
            raise ValueError("metadata.ai_original 必须为 true")
        if metadata.get("rights_confirmed") is not True:
            raise ValueError("metadata.rights_confirmed 必须为 true")
        usage_scope = metadata.get("usage_scope") or "noncommercial"
        if usage_scope not in {"noncommercial", "commercial"}:
            raise ValueError("metadata.usage_scope 必须是 noncommercial 或 commercial")

        semantic = {
            key: value for key, value in metadata.items()
            if key not in DIRECT_DECLARATION_FIELDS
        }
        normalized = _normalize_metadata_patch(semantic)
        missing = [
            field for field in CORE_REVIEW_FIELDS
            if not _has_value(normalized.get(field))
        ]
        if missing:
            raise ValueError("metadata 缺少核心字段: %s" % "、".join(missing))

        safe_name = _safe_upload_name(filename)
        suffix = Path(safe_name).suffix.lower()
        handle = tempfile.NamedTemporaryFile(
            dir=str(self.upload_root),
            prefix="direct-upload-",
            suffix=suffix,
            delete=False,
        )
        temporary = Path(handle.name)
        size = 0
        try:
            with handle:
                while True:
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_UPLOAD_FILE_BYTES:
                        raise ValueError("单个音频不能超过 64 MB")
                    handle.write(chunk)
                handle.flush()
                os.fsync(handle.fileno())
            if size == 0:
                raise ValueError("音频文件不能为空")

            duration = int(round(float(self._duration_probe(temporary))))
            if duration <= 0:
                raise ValueError("无法读取有效音频时长")
            normalized["duration_seconds"] = duration
            candidate = _initial_candidate(safe_name, normalized)
            candidate["usage_scope"] = usage_scope
            candidate["rights_confirmed"] = True
            candidate["commercial_use_confirmed"] = usage_scope == "commercial"
            payload = _song_payload(candidate, temporary.name, include_rights=True)
            return self.catalog.add_custom_local_songs([(payload, temporary)])[0]
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass

    def create_batch(
        self,
        uploads: Sequence[Tuple[str, BinaryIO]],
        initial_metadata: Optional[Sequence[Dict[str, Any]]] = None,
        use_ai: bool = True,
        model_config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not uploads:
            raise ValueError("至少上传一个音频文件")
        if len(uploads) > MAX_BATCH_FILES:
            raise ValueError("单批最多上传 %d 首歌曲" % MAX_BATCH_FILES)
        metadata_items = list(initial_metadata or [])
        if metadata_items and len(metadata_items) != len(uploads):
            raise ValueError("initial_metadata 数量必须与音频文件数量一致")
        if not metadata_items:
            metadata_items = [{} for _ in uploads]
        if not all(isinstance(item, dict) for item in metadata_items):
            raise ValueError("initial_metadata 的每一项必须是对象")

        batch_id = "batch-" + uuid.uuid4().hex
        batch_dir = self.upload_root / batch_id
        batch_dir.mkdir(parents=True, exist_ok=False)
        tracks: List[Dict[str, Any]] = []
        total_bytes = 0
        try:
            for index, ((filename, stream), initial) in enumerate(zip(uploads, metadata_items)):
                safe_name = _safe_upload_name(filename)
                suffix = Path(safe_name).suffix.lower()
                track_id = "track-" + uuid.uuid4().hex
                destination = batch_dir / (track_id + suffix)
                digest = hashlib.sha256()
                size = 0
                with destination.open("xb") as output:
                    while True:
                        chunk = stream.read(1024 * 1024)
                        if not chunk:
                            break
                        size += len(chunk)
                        total_bytes += len(chunk)
                        if size > MAX_UPLOAD_FILE_BYTES:
                            raise ValueError("单个音频不能超过 64 MB")
                        if total_bytes > MAX_UPLOAD_BATCH_BYTES:
                            raise ValueError("单批音频不能超过 256 MB")
                        digest.update(chunk)
                        output.write(chunk)
                if size == 0:
                    raise ValueError("音频文件不能为空: %s" % safe_name)
                tracks.append({
                    "track_id": track_id,
                    "filename": safe_name,
                    "stored_name": destination.name,
                    "size_bytes": size,
                    "sha256": digest.hexdigest(),
                    "status": "queued",
                    "candidate": _initial_candidate(safe_name, initial),
                    "field_evidence": _initial_evidence(initial),
                    "analysis": None,
                    "warnings": [],
                    "validation": {"valid": False, "errors": ["尚未校验"], "warnings": []},
                    "song": None,
                })
        except Exception:
            for child in batch_dir.glob("*"):
                child.unlink()
            batch_dir.rmdir()
            raise

        now = _now()
        batch = {
            "batch_id": batch_id,
            "status": "queued",
            "created_at": now,
            "updated_at": now,
            "use_ai": bool(use_ai),
            "tracks": tracks,
        }
        with self._lock:
            self._write_batch(batch)
            self._ephemeral_model_configs[batch_id] = model_config
        self._queue.put(batch_id)
        return self._public_batch(batch)

    def get_batch(self, batch_id: str) -> Dict[str, Any]:
        return self._public_batch(self._read_batch(batch_id))

    def update_track(self, batch_id: str, track_id: str, metadata: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(metadata, dict):
            raise ValueError("metadata 必须是 JSON 对象")
        unknown = sorted(set(metadata) - EDITABLE_FIELDS)
        if unknown:
            raise ValueError("包含不可编辑字段: %s" % "、".join(unknown))
        normalized = _normalize_metadata_patch(metadata)
        with self._lock:
            batch = self._read_batch(batch_id)
            track = _find_track(batch, track_id)
            if track["status"] == "admitted":
                raise AdmissionConflictError("已入库歌曲不能继续修改草稿")
            track["candidate"].update(normalized)
            for field in normalized:
                track["field_evidence"][field] = {
                    "source": "user_review",
                    "confidence": 1.0,
                    "needs_review": False,
                }
            track["validation"] = {"valid": False, "errors": ["元数据已修改，请重新校验"], "warnings": []}
            if track["status"] not in {"queued", "analyzing"}:
                track["status"] = "review_required"
            batch["status"] = _batch_status(batch)
            batch["updated_at"] = _now()
            self._write_batch(batch)
            return self._public_track(track)

    def validate_batch(self, batch_id: str, track_ids: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        with self._lock:
            batch = self._read_batch(batch_id)
            selected = _selected_tracks(batch, track_ids)
            if any(track["status"] in {"queued", "analyzing"} for track in selected):
                raise AdmissionConflictError("音频仍在分析，请稍后再校验")
            for track in selected:
                track["validation"] = _validate_candidate(track["candidate"], track["stored_name"])
                if track["status"] != "admitted":
                    track["status"] = "validated" if track["validation"]["valid"] else "review_required"
            batch["status"] = _batch_status(batch)
            batch["updated_at"] = _now()
            self._write_batch(batch)
            return self._public_batch(batch)

    def confirm_batch(
        self,
        batch_id: str,
        track_ids: Optional[Sequence[str]],
        confirmation: Dict[str, Any],
    ) -> Dict[str, Any]:
        if not isinstance(confirmation, dict):
            raise ValueError("confirmation 必须是 JSON 对象")
        for field in ("ai_original", "metadata_reviewed", "rights_confirmed"):
            if confirmation.get(field) is not True:
                raise ValueError("正式入库前必须确认 %s=true" % field)
        usage_scope = confirmation.get("usage_scope")
        if usage_scope not in {"noncommercial", "commercial"}:
            raise ValueError("confirmation.usage_scope 必须是 noncommercial 或 commercial")

        with self._lock:
            batch = self._read_batch(batch_id)
            selected = _selected_tracks(batch, track_ids)
            if any(track["status"] == "admitted" for track in selected):
                raise AdmissionConflictError("所选歌曲中包含已入库记录")
            items: List[Tuple[Dict[str, Any], Path]] = []
            for track in selected:
                if track.get("analysis") is None:
                    raise ValueError(
                        "%s 未通过音频可解码性与 Essentia 分析，不能正式入库" % track["filename"]
                    )
                candidate = dict(track["candidate"])
                candidate["usage_scope"] = usage_scope
                candidate["rights_confirmed"] = True
                candidate["commercial_use_confirmed"] = usage_scope == "commercial"
                validation = _validate_candidate(candidate, track["stored_name"], include_rights=True)
                track["validation"] = validation
                if not validation["valid"]:
                    raise ValueError(
                        "%s 元数据校验失败: %s" % (track["filename"], "；".join(validation["errors"]))
                    )
                payload = _song_payload(candidate, track["stored_name"], include_rights=True)
                source = self.upload_root / batch_id / track["stored_name"]
                items.append((payload, source))
            songs = self.catalog.add_custom_local_songs(items)
            for track, song in zip(selected, songs):
                track["status"] = "admitted"
                track["song"] = song.to_dict()
                track["confirmed_at"] = _now()
                source = self.upload_root / batch_id / track["stored_name"]
                try:
                    source.unlink()
                except FileNotFoundError:
                    pass
            batch["status"] = _batch_status(batch)
            batch["updated_at"] = _now()
            self._write_batch(batch)
            return self._public_batch(batch)

    def wait_until_reviewable(self, batch_id: str, timeout: float = 5.0) -> Dict[str, Any]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            batch = self.get_batch(batch_id)
            if batch["status"] not in {"queued", "analyzing"}:
                return batch
            time.sleep(0.02)
        return self.get_batch(batch_id)

    def _worker_loop(self) -> None:
        while True:
            batch_id = self._queue.get()
            try:
                self._analyze_batch(batch_id)
            finally:
                self._queue.task_done()

    def _analyze_batch(self, batch_id: str) -> None:
        with self._lock:
            batch = self._read_batch(batch_id)
            batch["status"] = "analyzing"
            batch["updated_at"] = _now()
            self._write_batch(batch)
            model_config = self._ephemeral_model_configs.get(batch_id)
        if batch.get("use_ai") and model_config is None:
            try:
                model_config = IntentResolver().server_model_config()
            except IntentModelError:
                model_config = None

        for index in range(len(batch["tracks"])):
            with self._lock:
                batch = self._read_batch(batch_id)
                track = batch["tracks"][index]
                track["status"] = "analyzing"
                batch["updated_at"] = _now()
                self._write_batch(batch)
            path = self.upload_root / batch_id / track["stored_name"]
            warnings: List[str] = []
            analysis: Optional[Dict[str, Any]] = None
            try:
                analysis = self._analyzer(path)
                automatic, evidence = _candidate_from_essentia(analysis)
            except Exception as error:
                automatic, evidence = {}, {}
                warnings.append("Essentia 分析失败：%s" % _safe_error(error))

            candidate = dict(track["candidate"])
            initial_fields = {
                field for field, info in track["field_evidence"].items()
                if info.get("source") == "user_upload"
            }
            for field, value in automatic.items():
                if field not in initial_fields and _has_value(value):
                    candidate[field] = value
            field_evidence = dict(track["field_evidence"])
            for field, info in evidence.items():
                if field not in initial_fields:
                    field_evidence[field] = info

            if batch.get("use_ai") and model_config is not None:
                try:
                    model_context = {
                        "filename": track["filename"],
                        "lyrics": candidate.get("lyrics", ""),
                        "essentia": analysis,
                        "current_candidate": candidate,
                    }
                    enriched = self._classifier.classify(model_context, model_config)
                    for field, value in enriched.items():
                        if field not in initial_fields and _has_value(value):
                            candidate[field] = value
                            field_evidence[field] = {
                                "source": "text_model",
                                "confidence": None,
                                "needs_review": True,
                            }
                except Exception as error:
                    warnings.append("模型补充失败：%s" % _safe_error(error))
            elif batch.get("use_ai"):
                warnings.append("未配置可用文本模型，仅展示 Essentia 候选；语种和歌词主题需人工填写")

            candidate["era"] = "%d年代" % ((int(candidate["release_year"]) // 10) * 10)
            with self._lock:
                batch = self._read_batch(batch_id)
                track = batch["tracks"][index]
                track["candidate"] = candidate
                track["field_evidence"] = field_evidence
                track["analysis"] = analysis
                track["warnings"] = warnings
                track["status"] = "review_required"
                batch["status"] = _batch_status(batch)
                batch["updated_at"] = _now()
                self._write_batch(batch)
        with self._lock:
            batch = self._read_batch(batch_id)
            batch["status"] = _batch_status(batch)
            batch["updated_at"] = _now()
            self._write_batch(batch)
            self._ephemeral_model_configs.pop(batch_id, None)

    def _run_essentia(self, path: Path) -> Dict[str, Any]:
        python = os.environ.get("MUSIC_ESSENTIA_PYTHON", "").strip()
        script = os.environ.get("MUSIC_ESSENTIA_SCRIPT", "").strip()
        model_dir = os.environ.get("MUSIC_ESSENTIA_MODEL_DIR", "").strip()
        if not python or not script or not model_dir:
            raise RuntimeError("Essentia 分析器尚未配置")
        command = [python, script, str(path), "--model-dir", model_dir, "--compact"]
        environment = dict(os.environ)
        environment.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=float(os.environ.get("MUSIC_ESSENTIA_TIMEOUT_SECONDS", "240")),
            env=environment,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError("分析进程退出码 %d" % result.returncode)
        try:
            return json.loads(result.stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RuntimeError("分析器返回了无效 JSON") from error

    def _probe_audio_duration(self, path: Path) -> float:
        ffprobe = os.environ.get("MUSIC_FFPROBE_BIN", "").strip() or shutil.which("ffprobe")
        if ffprobe:
            result = subprocess.run(
                [
                    ffprobe,
                    "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "json",
                    str(path),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=float(os.environ.get("MUSIC_AUDIO_PROBE_TIMEOUT_SECONDS", "60")),
                env=dict(os.environ),
                check=False,
            )
            if result.returncode != 0:
                raise ValueError("音频无法解码或格式损坏")
            try:
                payload = json.loads(result.stdout.decode("utf-8"))
                return float(payload["format"]["duration"])
            except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
                raise RuntimeError("ffprobe 返回无效结果") from error

        python = os.environ.get("MUSIC_ESSENTIA_PYTHON", "").strip()
        configured = os.environ.get("MUSIC_AUDIO_PROBE_SCRIPT", "").strip()
        if configured:
            script = Path(configured)
        else:
            analyzer = os.environ.get("MUSIC_ESSENTIA_SCRIPT", "").strip()
            script = Path(analyzer).with_name("audio_probe.py") if analyzer else Path()
        if not python or not script.is_file():
            raise RuntimeError("服务器未配置音频探测器，无法验证上传文件")
        result = subprocess.run(
            [python, str(script), str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=float(os.environ.get("MUSIC_AUDIO_PROBE_TIMEOUT_SECONDS", "60")),
            env=dict(os.environ),
            check=False,
        )
        if result.returncode != 0:
            raise ValueError("音频无法解码或格式损坏")
        try:
            payload = json.loads(result.stdout.decode("utf-8"))
            return float(payload["duration_seconds"])
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
            raise RuntimeError("音频探测器返回无效结果") from error

    def _batch_path(self, batch_id: str) -> Path:
        if not re.fullmatch(r"batch-[a-f0-9]{32}", batch_id):
            raise AdmissionNotFoundError("入库批次不存在")
        return self.record_root / (batch_id + ".json")

    def _read_batch(self, batch_id: str) -> Dict[str, Any]:
        path = self._batch_path(batch_id)
        if not path.is_file():
            raise AdmissionNotFoundError("入库批次不存在")
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_batch(self, batch: Dict[str, Any]) -> None:
        path = self._batch_path(batch["batch_id"])
        handle = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=str(self.record_root),
            prefix=path.name + ".", suffix=".tmp", delete=False,
        )
        temporary = Path(handle.name)
        try:
            with handle:
                json.dump(batch, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(str(temporary), str(path))
        except Exception:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
            raise

    def _recover_interrupted_batches(self) -> None:
        for path in self.record_root.glob("batch-*.json"):
            try:
                batch = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            changed = False
            for track in batch.get("tracks", []):
                if track.get("status") in {"queued", "analyzing"}:
                    track["status"] = "review_required"
                    track.setdefault("warnings", []).append("服务在分析期间重启，请重新上传以再次自动分析")
                    changed = True
            if changed:
                batch["status"] = _batch_status(batch)
                batch["updated_at"] = _now()
                self._write_batch(batch)

    @staticmethod
    def _public_track(track: Dict[str, Any]) -> Dict[str, Any]:
        return {key: value for key, value in track.items() if key != "stored_name"}

    def _public_batch(self, batch: Dict[str, Any]) -> Dict[str, Any]:
        result = {key: value for key, value in batch.items() if key != "tracks"}
        result["tracks"] = [self._public_track(track) for track in batch["tracks"]]
        return result


def _safe_upload_name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("上传文件必须包含文件名")
    name = Path(value.replace("\\", "/")).name.strip()
    if name in {"", ".", ".."} or len(name) > 240:
        raise ValueError("上传文件名无效")
    if Path(name).suffix.lower() not in SUPPORTED_AUDIO_EXTENSIONS:
        raise ValueError("音频格式不支持: %s" % name)
    return name


def _initial_candidate(filename: str, initial: Dict[str, Any]) -> Dict[str, Any]:
    unknown = sorted(set(initial) - EDITABLE_FIELDS)
    if unknown:
        raise ValueError("initial_metadata 包含不支持字段: %s" % "、".join(unknown))
    year = datetime.now(timezone.utc).year
    candidate: Dict[str, Any] = {
        "id": "ai-upload-" + uuid.uuid4().hex[:16],
        "title": Path(filename).stem.strip() or "待命名歌曲",
        "artist": "AI虚拟歌手",
        "type": "",
        "creator": "用户上传项目",
        "generation_engine": "",
        "language": "",
        "region": "AI原创",
        "release_year": year,
        "genres": [],
        "moods": [],
        "scenes": [],
        "tempo": "",
        "energy": 50,
        "valence": 50,
        "popularity": 0,
        "vocal_gender": "",
        "vocal_style": "",
        "duration_seconds": 0,
        "topics": [],
        "lyric_keywords": [],
        "description": "",
        "prompt_summary": "",
        "source_provider": "用户上传",
        "lyrics": "",
        "generated_at": _now(),
        "rights_document_url": None,
        "usage_scope": "noncommercial",
        "era": "%d年代" % ((year // 10) * 10),
    }
    candidate.update(_normalize_metadata_patch(initial))
    return candidate


def _initial_evidence(initial: Dict[str, Any]) -> Dict[str, Any]:
    evidence = {
        "id": {"source": "system", "confidence": 1.0, "needs_review": False},
        "title": {"source": "filename", "confidence": 0.7, "needs_review": True},
        "duration_seconds": {"source": "pending_analysis", "confidence": None, "needs_review": True},
    }
    for field in initial:
        evidence[field] = {"source": "user_upload", "confidence": 1.0, "needs_review": False}
    return evidence


def _candidate_from_essentia(analysis: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    audio = analysis.get("audio") or {}
    metadata = analysis.get("candidate_metadata") or {}
    result: Dict[str, Any] = {}
    evidence: Dict[str, Any] = {}
    duration = int(round(float(audio.get("duration_seconds") or 0)))
    if duration:
        result["duration_seconds"] = duration
        evidence["duration_seconds"] = {"source": "essentia", "confidence": 1.0, "needs_review": False}
    bpm = float(audio.get("bpm") or 0)
    if bpm:
        result["tempo"] = "舒缓" if bpm < 90 else ("中速" if bpm < 120 else "明快")
        evidence["tempo"] = {"source": "essentia_bpm", "confidence": audio.get("beat_confidence"), "needs_review": True}
    vocal = metadata.get("vocal_timbre")
    if vocal in SUPPORTED_VOCAL_GENDERS:
        result["vocal_gender"] = vocal
        evidence["vocal_gender"] = {
            "source": "essentia", "confidence": metadata.get("vocal_timbre_confidence"), "needs_review": True,
        }
    elif metadata.get("has_vocal") is False:
        result["vocal_gender"] = "纯音乐"
        evidence["vocal_gender"] = {
            "source": "essentia", "confidence": 1 - float(metadata.get("voice_probability") or 0), "needs_review": True,
        }
    genres = _map_scored_labels(metadata.get("genres") or [], {
        "folk": "民谣", "pop": "流行", "rock": "摇滚", "jazz": "爵士",
        "classical": "古典音乐", "acoustic": "原声", "electronic": "电子",
        "hip hop": "嘻哈", "r&b": "R&B", "country": "乡村",
    })
    moods = _map_scored_labels(metadata.get("moods_themes") or [], {
        "happy": "快乐", "fun": "欢乐", "calm": "宁静", "relax": "舒缓",
        "sad": "伤感", "warm": "温暖", "energetic": "活力", "uplifting": "励志",
        "romantic": "浪漫", "dream": "梦幻",
    })
    scenes = _map_scored_labels(metadata.get("moods_themes") or [], {
        "party": "聚会", "workout": "运动", "sport": "运动", "sleep": "睡前",
        "travel": "旅行", "road": "开车", "study": "学习", "background": "背景音乐",
    })
    for field, values in (("genres", genres), ("moods", moods), ("scenes", scenes)):
        if values:
            result[field] = values
            evidence[field] = {"source": "essentia_mapping", "confidence": None, "needs_review": True}
    if moods:
        result["type"] = "欢乐" if any(item in {"欢乐", "快乐"} for item in moods) else moods[0]
        evidence["type"] = {"source": "derived_from_mood", "confidence": None, "needs_review": True}
    elif genres:
        result["type"] = genres[0]
        evidence["type"] = {"source": "derived_from_genre", "confidence": None, "needs_review": True}
    return result, evidence


def _map_scored_labels(items: Iterable[Dict[str, Any]], mapping: Dict[str, str]) -> List[str]:
    values: List[str] = []
    for item in items:
        label = str(item.get("label", "")).lower()
        score = float(item.get("score") or 0)
        if score < 0.08:
            continue
        for token, normalized in mapping.items():
            if token in label and normalized not in values:
                values.append(normalized)
    return values[:3]


def _sanitize_model_metadata(value: Any) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise IntentModelError("入库元数据 Function Call 参数必须是对象")
    allowed = set(ADMISSION_METADATA_FUNCTION_TOOL["function"]["parameters"]["properties"])
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise IntentModelError("入库模型返回未知字段: %s" % "、".join(unknown))
    return _normalize_metadata_patch(value)


def _normalize_metadata_patch(value: Dict[str, Any]) -> Dict[str, Any]:
    normalized: Dict[str, Any] = {}
    for field, item in value.items():
        if field in ARRAY_FIELDS:
            if isinstance(item, str):
                item = [part.strip() for part in re.split(r"[,，]", item) if part.strip()]
            if not isinstance(item, list) or not all(isinstance(part, str) and part.strip() for part in item):
                raise ValueError("%s 必须是非空字符串数组" % field)
            normalized[field] = list(dict.fromkeys(_canonical_value(field, part.strip()) for part in item))
        elif field in INTEGER_FIELDS:
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise ValueError("%s 必须是数字" % field)
            normalized[field] = int(round(item))
        elif field == "rights_document_url":
            if item is not None and not isinstance(item, str):
                raise ValueError("rights_document_url 必须是字符串或 null")
            normalized[field] = item.strip() if isinstance(item, str) and item.strip() else None
        else:
            if not isinstance(item, str):
                raise ValueError("%s 必须是字符串" % field)
            normalized[field] = _canonical_value(field, item.strip())
    return normalized


def _canonical_value(field: str, value: str) -> str:
    aliases = VALUE_ALIASES.get(field)
    if not aliases or not value:
        return value
    return aliases.get(value.strip().lower(), value.strip())


def _validate_candidate(
    candidate: Dict[str, Any], stored_name: str, include_rights: bool = False,
) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    try:
        payload = _song_payload(candidate, stored_name, include_rights=include_rights)
        if not include_rights:
            payload["usage_scope"] = candidate.get("usage_scope") or "noncommercial"
            payload["rights_confirmed"] = True
            payload["commercial_use_confirmed"] = payload["usage_scope"] == "commercial"
        Song.from_local_payload(payload)
    except ValueError as error:
        errors.append(str(error))
    if candidate.get("title") == Path(stored_name).stem:
        warnings.append("歌名仍来自文件名，请确认是否为正式名称")
    if not candidate.get("lyrics"):
        warnings.append("未提供歌词，语种、主题和歌词关键词无法被可靠验证")
    if candidate.get("lyric_keywords") and not candidate.get("lyrics"):
        warnings.append("歌词关键词没有歌词原文佐证，不会作为独立正式字段写入")
    missing_optional = [
        label for field, label in (("genres", "曲风"), ("moods", "情绪"), ("scenes", "场景"))
        if not candidate.get(field)
    ]
    if missing_optional:
        warnings.append("可选标签未填写：%s；不影响入库，但不会命中这些条件" % "、".join(missing_optional))
    if not candidate.get("generation_engine"):
        warnings.append("未记录生成引擎；该字段为可选溯源信息，不影响入库")
    return {"valid": not errors, "errors": errors, "warnings": warnings}


def _song_payload(candidate: Dict[str, Any], stored_name: str, include_rights: bool) -> Dict[str, Any]:
    allowed = {
        "id", "title", "type", "creator", "generation_engine", "language", "region",
        "release_year", "genres", "moods", "scenes", "tempo", "energy", "valence",
        "popularity", "vocal_gender", "vocal_style", "duration_seconds", "topics",
        "description", "prompt_summary", "source_provider", "lyrics", "generated_at",
        "rights_document_url", "usage_scope", "artist",
    }
    payload = {key: value for key, value in candidate.items() if key in allowed}
    payload["creation_type"] = "ai_generated"
    payload["local_audio_file"] = stored_name
    payload["commercial_use_confirmed"] = bool(
        include_rights and payload.get("usage_scope") == "commercial"
    )
    payload["rights_confirmed"] = bool(include_rights)
    return payload


def _selected_tracks(batch: Dict[str, Any], track_ids: Optional[Sequence[str]]) -> List[Dict[str, Any]]:
    if track_ids is None:
        return list(batch["tracks"])
    if not isinstance(track_ids, (list, tuple)) or not track_ids:
        raise ValueError("track_ids 必须是非空字符串数组")
    wanted = set(track_ids)
    if not all(isinstance(item, str) and item for item in wanted):
        raise ValueError("track_ids 必须是非空字符串数组")
    selected = [track for track in batch["tracks"] if track["track_id"] in wanted]
    if len(selected) != len(wanted):
        raise AdmissionNotFoundError("所选歌曲草稿不存在")
    return selected


def _find_track(batch: Dict[str, Any], track_id: str) -> Dict[str, Any]:
    for track in batch["tracks"]:
        if track["track_id"] == track_id:
            return track
    raise AdmissionNotFoundError("歌曲草稿不存在")


def _batch_status(batch: Dict[str, Any]) -> str:
    statuses = {track["status"] for track in batch["tracks"]}
    if statuses == {"admitted"}:
        return "admitted"
    if "analyzing" in statuses:
        return "analyzing"
    if "queued" in statuses:
        return "queued"
    if "review_required" in statuses:
        return "review_required"
    if statuses <= {"validated", "admitted"}:
        return "validated"
    return "review_required"


def _has_value(value: Any) -> bool:
    return value is not None and value != "" and value != []


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_error(error: Exception) -> str:
    message = str(error).strip() or error.__class__.__name__
    return message[:240]
