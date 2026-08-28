from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlparse


SONG_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$")
CHINESE_LANGUAGES = {"普通话", "粤语", "闽南语", "客家语", "中文方言"}
SUPPORTED_LANGUAGES = CHINESE_LANGUAGES | {"英语"}
SUPPORTED_VOCAL_GENDERS = {"男声", "女声", "中性声", "男女对唱", "多人合唱", "童声", "纯音乐"}


@dataclass(frozen=True)
class Song:
    id: str
    title: str
    type: str
    creator: str
    creation_type: str
    generation_engine: str
    language: str
    region: str
    release_year: int
    genres: List[str]
    moods: List[str]
    scenes: List[str]
    tempo: str
    energy: int
    valence: int
    popularity: int
    vocal_gender: str
    vocal_style: str
    duration_seconds: int
    topics: List[str]
    description: str
    prompt_summary: str
    asset_status: str = "metadata_only"
    license_scope: str = "demo_only"
    source_provider: str = "unknown"
    audio_url: Optional[str] = None
    cover_url: Optional[str] = None
    lyrics: str = ""
    generated_at: Optional[str] = None
    commercial_use_confirmed: bool = False
    custom_added: bool = False
    rights_document_url: Optional[str] = None
    usage_scope: str = "demo"
    rights_confirmed: bool = False
    local_audio_file: Optional[str] = None
    # 演唱者/虚拟歌手与 creator（AI 创作项目）是两个概念。
    # 旧曲库没有该字段时统一归为 AI 虚拟歌手，保持向后兼容。
    artist: str = "AI虚拟歌手"

    @classmethod
    def from_dict(cls, value: Dict[str, Any]) -> "Song":
        normalized = dict(value)
        # 兼容 0.2 版本曲库：旧记录没有主分类时，用第一曲风补齐。
        # 新增歌曲仍必须由开发者显式提供 type。
        if not normalized.get("type"):
            genres = normalized.get("genres") or []
            normalized["type"] = genres[0] if genres else "其他"
        if not normalized.get("vocal_gender"):
            vocal_style = str(normalized.get("vocal_style", ""))
            if "男女" in vocal_style or "对唱" in vocal_style:
                normalized["vocal_gender"] = "男女对唱"
            elif "合唱" in vocal_style:
                normalized["vocal_gender"] = "多人合唱"
            elif "童" in vocal_style or "儿童" in vocal_style:
                normalized["vocal_gender"] = "童声"
            elif any(word in vocal_style for word in ("纯音乐", "无人声", "器乐")):
                normalized["vocal_gender"] = "纯音乐"
            elif "女" in vocal_style:
                normalized["vocal_gender"] = "女声"
            elif "男" in vocal_style:
                normalized["vocal_gender"] = "男声"
            else:
                normalized["vocal_gender"] = "中性声"
        song = cls(**normalized)
        song.validate()
        return song

    @classmethod
    def from_custom_payload(cls, value: Dict[str, Any]) -> "Song":
        return cls._from_asset_payload(value, local_audio=False)

    @classmethod
    def from_local_payload(cls, value: Dict[str, Any]) -> "Song":
        return cls._from_asset_payload(value, local_audio=True)

    @classmethod
    def _from_asset_payload(cls, value: Dict[str, Any], local_audio: bool) -> "Song":
        if not isinstance(value, dict):
            raise ValueError("歌曲数据必须是 JSON 对象")

        allowed = {
            "id",
            "title",
            "type",
            "creator",
            "creation_type",
            "generation_engine",
            "language",
            "region",
            "release_year",
            "genres",
            "moods",
            "scenes",
            "tempo",
            "energy",
            "valence",
            "popularity",
            "vocal_gender",
            "vocal_style",
            "duration_seconds",
            "topics",
            "description",
            "prompt_summary",
            "source_provider",
            "audio_url",
            "cover_url",
            "lyrics",
            "generated_at",
            "commercial_use_confirmed",
            "rights_document_url",
            "usage_scope",
            "rights_confirmed",
            "local_audio_file",
            "artist",
        }
        unknown = sorted(set(value) - allowed)
        if unknown:
            raise ValueError("包含不支持的字段: %s" % ", ".join(unknown))

        required = {
            "id",
            "title",
            "type",
            "language",
            "vocal_gender",
            "duration_seconds",
        }
        required.add("local_audio_file" if local_audio else "audio_url")
        missing = sorted(key for key in required if key not in value)
        if missing:
            raise ValueError("缺少必填字段: %s" % ", ".join(missing))
        if value.get("creation_type", "ai_generated") != "ai_generated":
            raise ValueError("只允许添加 AI 原创歌曲")

        commercial_confirmed = value.get("commercial_use_confirmed") is True
        usage_scope = value.get("usage_scope") or ("commercial" if commercial_confirmed else None)
        if usage_scope == "commercial":
            if not commercial_confirmed:
                raise ValueError("商业入库必须确认 commercial_use_confirmed=true")
            rights_confirmed = True
            license_scope = "custom_confirmed"
        elif usage_scope == "noncommercial":
            if value.get("rights_confirmed") is not True:
                raise ValueError("非商业入库必须确认 rights_confirmed=true")
            rights_confirmed = True
            license_scope = "noncommercial_user_confirmed"
        else:
            raise ValueError("usage_scope 必须是 commercial 或 noncommercial")

        now = datetime.now(timezone.utc)
        normalized: Dict[str, Any] = {
            "id": value.get("id"),
            "title": value.get("title"),
            "type": value.get("type"),
            "creator": value.get("creator") or "用户上传项目",
            "creation_type": "ai_generated",
            "generation_engine": value.get("generation_engine") or "未记录",
            "language": value.get("language"),
            "region": value.get("region") or "未标注",
            "release_year": value.get("release_year", now.year),
            "genres": value.get("genres") or [],
            "moods": value.get("moods") or [],
            "scenes": value.get("scenes") or [],
            "tempo": value.get("tempo") or "未标注",
            "energy": value.get("energy", 50),
            "valence": value.get("valence", 50),
            "popularity": value.get("popularity", 0),
            "vocal_gender": value.get("vocal_gender"),
            "vocal_style": value.get("vocal_style") or "未标注",
            "duration_seconds": value.get("duration_seconds"),
            "topics": value.get("topics", []),
            "description": value.get("description", ""),
            "prompt_summary": value.get("prompt_summary", ""),
            "asset_status": "ready",
            "license_scope": license_scope,
            "source_provider": value.get("source_provider") or "用户上传",
            "audio_url": None if local_audio else value.get("audio_url"),
            "cover_url": value.get("cover_url"),
            "lyrics": value.get("lyrics", ""),
            "generated_at": value.get("generated_at", now.isoformat()),
            "commercial_use_confirmed": commercial_confirmed,
            "custom_added": True,
            "rights_document_url": value.get("rights_document_url"),
            "usage_scope": usage_scope,
            "rights_confirmed": rights_confirmed,
            "local_audio_file": value.get("local_audio_file") if local_audio else None,
            "artist": value.get("artist") or "AI虚拟歌手",
        }
        song = cls(**normalized)
        song.validate()
        return song

    def validate(self) -> None:
        if not all(
            isinstance(value, str) and value.strip()
            for value in (self.id, self.title, self.type, self.creator, self.artist)
        ):
            raise ValueError("歌曲 id、title、type、creator 和 artist 不能为空")
        if not SONG_ID_PATTERN.fullmatch(self.id):
            raise ValueError("id 只能包含字母、数字、点、下划线和连字符，长度为 3-128")
        if self.creation_type != "ai_generated":
            raise ValueError("%s 不是 AI 原创歌曲" % self.id)
        if self.language not in SUPPORTED_LANGUAGES:
            raise ValueError("%s 不是本曲库支持的歌曲语种" % self.language)
        if self.vocal_gender not in SUPPORTED_VOCAL_GENDERS:
            raise ValueError(
                "vocal_gender 必须是男声、女声、中性声、男女对唱、多人合唱、童声或纯音乐"
            )
        for name in (
            "generation_engine",
            "region",
            "tempo",
            "vocal_style",
            "asset_status",
            "license_scope",
            "source_provider",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError("%s 不能为空" % name)
        for name in ("description", "prompt_summary", "lyrics"):
            if not isinstance(getattr(self, name), str):
                raise ValueError("%s 必须是字符串" % name)
        for name in ("genres", "moods", "scenes", "topics"):
            values = getattr(self, name)
            if not isinstance(values, list) or not all(isinstance(item, str) and item.strip() for item in values):
                raise ValueError("%s 必须是非空字符串数组" % name)
        for name, number in {
            "energy": self.energy,
            "valence": self.valence,
            "popularity": self.popularity,
        }.items():
            if isinstance(number, bool) or not isinstance(number, int):
                raise ValueError("%s 必须是整数" % name)
            if not 0 <= number <= 100:
                raise ValueError("%s 必须介于 0 和 100 之间" % name)
        if isinstance(self.duration_seconds, bool) or not isinstance(self.duration_seconds, int):
            raise ValueError("duration_seconds 必须是整数")
        if not 30 <= self.duration_seconds <= 1800:
            raise ValueError("duration_seconds 必须介于 30 和 1800 之间")
        if isinstance(self.release_year, bool) or not isinstance(self.release_year, int):
            raise ValueError("release_year 必须是整数")
        if not 1900 <= self.release_year <= datetime.now(timezone.utc).year + 1:
            raise ValueError("release_year 不在允许范围内")
        if self.audio_url is not None:
            _validate_http_url(self.audio_url, "audio_url")
        if self.cover_url is not None:
            _validate_http_url(self.cover_url, "cover_url")
        if self.rights_document_url is not None:
            _validate_http_url(self.rights_document_url, "rights_document_url")
        if self.usage_scope not in {"demo", "commercial", "noncommercial"}:
            raise ValueError("usage_scope 必须是 demo、commercial 或 noncommercial")
        if not isinstance(self.rights_confirmed, bool):
            raise ValueError("rights_confirmed 必须是布尔值")
        if self.local_audio_file is not None:
            _validate_local_audio_file(self.local_audio_file)
        if self.asset_status == "ready":
            if not self.audio_url and not self.local_audio_file:
                raise ValueError("asset_status=ready 时必须提供 audio_url 或 local_audio_file")
            if not self.rights_confirmed and not self.commercial_use_confirmed:
                raise ValueError("音频入库前必须确认相应使用范围")
            if self.usage_scope == "commercial" and not self.commercial_use_confirmed:
                raise ValueError("商业入库必须确认商用权利")

    @property
    def era(self) -> str:
        return "%d年代" % ((self.release_year // 10) * 10)

    @property
    def language_group(self) -> str:
        return "中文" if self.language in CHINESE_LANGUAGES else self.language

    def to_dict(self) -> Dict[str, Any]:
        value = self.to_storage_dict()
        if self.local_audio_file and not self.audio_url:
            value["audio_url"] = "/v1/audio/%s" % quote(self.id, safe="")
        value["era"] = self.era
        value["language_group"] = self.language_group
        return value

    def to_storage_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _validate_http_url(value: Any, name: str) -> None:
    if not isinstance(value, str):
        raise ValueError("%s 必须是 URL 字符串" % name)
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("%s 必须是有效的 http/https URL" % name)
    if parsed.username or parsed.password:
        raise ValueError("%s 不能包含用户名或密码" % name)


def _validate_local_audio_file(value: Any) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("local_audio_file 不能为空")
    if value in {".", ".."} or "/" in value or "\\" in value:
        raise ValueError("local_audio_file 只能是音频文件名，不能包含路径")
    if not value.lower().endswith((".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")):
        raise ValueError("local_audio_file 格式不支持")
