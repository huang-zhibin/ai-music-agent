from __future__ import annotations

import json
import sys
from typing import Any, Dict, List, Optional, Union

from . import __version__
from .catalog import Catalog
from .function_contract import function_call_input_schema, semantic_intent_from_execution
from .intent_resolver import IntentModelError, IntentResolver
from .playback import PlaybackCoordinator
from .recommender import RecommendationEngine
from .taxonomy import facet_schema


LATEST_PROTOCOL_VERSION = "2025-11-25"
SUPPORTED_PROTOCOL_VERSIONS = {"2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"}

FACET_SCHEMA = facet_schema()

CUSTOM_SONG_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$"},
        "title": {"type": "string"},
        "artist": {"type": "string", "description": "AI 虚拟歌手或演唱主体；不要填写未入库明星名"},
        "type": {"type": "string", "description": "歌曲主类型，例如民谣、欢乐、摇滚、儿歌"},
        "creator": {"type": "string", "description": "AI 创作项目名，不是明星名"},
        "generation_engine": {"type": "string", "description": "可选溯源信息，例如 Suno v5"},
        "language": {"type": "string", "enum": ["普通话", "粤语", "闽南语", "客家语", "中文方言", "英语"]},
        "region": {"type": "string"},
        "release_year": {"type": "integer"},
        "genres": {"type": "array", "items": {"type": "string"}},
        "moods": {"type": "array", "items": {"type": "string"}},
        "scenes": {"type": "array", "items": {"type": "string"}},
        "tempo": {"type": "string"},
        "energy": {"type": "integer", "minimum": 0, "maximum": 100},
        "valence": {"type": "integer", "minimum": 0, "maximum": 100},
        "popularity": {"type": "integer", "minimum": 0, "maximum": 100},
        "vocal_gender": {
            "type": "string",
            "enum": ["男声", "女声", "中性声", "男女对唱", "多人合唱", "童声", "纯音乐"],
        },
        "vocal_style": {"type": "string"},
        "duration_seconds": {"type": "integer", "minimum": 30, "maximum": 1800},
        "topics": {"type": "array", "items": {"type": "string"}},
        "description": {"type": "string"},
        "prompt_summary": {"type": "string", "description": "生成提示词摘要"},
        "source_provider": {"type": "string", "description": "可选溯源信息，例如 Suno"},
        "audio_url": {"type": "string", "format": "uri"},
        "cover_url": {"type": "string", "format": "uri"},
        "lyrics": {"type": "string"},
        "generated_at": {"type": "string", "format": "date-time"},
        "usage_scope": {"type": "string", "enum": ["commercial", "noncommercial"]},
        "rights_confirmed": {"type": "boolean", "description": "非商业用途时必须为 true"},
        "commercial_use_confirmed": {"type": "boolean", "description": "商业用途时必须为 true"},
        "rights_document_url": {"type": "string", "format": "uri"},
    },
    "required": [
        "id",
        "title",
        "type",
        "language",
        "vocal_gender",
        "duration_seconds",
        "audio_url",
        "usage_scope",
    ],
    "additionalProperties": False,
}

TOOLS = [
    {
        "name": "recommend_music",
        "title": "AI 音乐结构化推荐与播放控制",
        "description": "由上层大模型把用户原话解析成 operation 和结构化条件；服务端只严格查询正式 AI 原创曲库，不再二次猜测自然语言。",
        "inputSchema": function_call_input_schema(),
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "search_music",
        "title": "搜索 AI 歌曲",
        "description": "按标题、AI 创作项目、语种、演唱类型、标签或类别搜索 AI 原创歌曲元数据。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "q": {"type": "string"},
                "titles": {"type": "array", "items": {"type": "string"}},
                "artists": {"type": "array", "items": {"type": "string"}},
                "types": {"type": "array", "items": {"type": "string"}},
                "languages": {"type": "array", "items": {"type": "string"}},
                "genres": {"type": "array", "items": {"type": "string"}},
                "moods": {"type": "array", "items": {"type": "string"}},
                "scenes": {"type": "array", "items": {"type": "string"}},
                "creators": {"type": "array", "items": {"type": "string"}},
                "vocal_genders": {"type": "array", "items": {"type": "string"}},
                "vocal_styles": {"type": "array", "items": {"type": "string"}},
                "tempos": {"type": "array", "items": {"type": "string"}},
                "eras": {"type": "array", "items": {"type": "string"}},
                "regions": {"type": "array", "items": {"type": "string"}},
                "topics": {"type": "array", "items": {"type": "string"}},
                "generation_engines": {"type": "array", "items": {"type": "string"}},
                "creation_types": {"type": "array", "items": {"type": "string"}},
                "asset_statuses": {"type": "array", "items": {"type": "string"}},
                "usage_scopes": {"type": "array", "items": {"type": "string"}},
                "ranges": FACET_SCHEMA["properties"]["ranges"],
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                "include_demo": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "list_music_categories",
        "title": "列出音乐分类",
        "description": "列出曲库现有的歌曲名称、演唱者、主类型、语种、演唱类型、曲风、情绪、场景、年代、主题和 AI 创作项目。",
        "inputSchema": {
            "type": "object",
            "properties": {"include_demo": {"type": "boolean", "default": False}},
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "get_song",
        "title": "获取歌曲详情",
        "description": "根据曲库 id 获取一首 AI 原创歌曲的完整元数据。",
        "inputSchema": {
            "type": "object",
            "properties": {"song_id": {"type": "string"}},
            "required": ["song_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "add_custom_song",
        "title": "添加自定义 AI 歌曲",
        "description": "将开发者的 AI 原创歌曲 URL 持久化加入曲库，支持多语种以及 commercial 和 noncommercial 使用范围。",
        "inputSchema": CUSTOM_SONG_SCHEMA,
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
]

# 保留 0.2 版本工具名，避免已有 MCP 客户端升级后立即失效。
TOOLS.extend(
    [
        {
            **TOOLS[0],
            "name": "recommend_chinese_songs",
            "title": "推荐中文歌曲（兼容名称）",
            "description": "兼容旧客户端；推荐使用 recommend_music。参数和严格匹配行为相同。",
        },
        {
            **TOOLS[1],
            "name": "search_chinese_songs",
            "title": "搜索中文歌曲（兼容名称）",
            "description": "兼容旧客户端；推荐使用 search_music。",
        },
    ]
)


class MCPServer:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        self.engine = RecommendationEngine(catalog)
        self.playback = PlaybackCoordinator(catalog, self.engine)
        self.intent_resolver = IntentResolver()

    def handle(self, message: Any) -> Optional[Union[Dict[str, Any], List[Dict[str, Any]]]]:
        if isinstance(message, list):
            if not message:
                return _error(None, -32600, "Invalid Request")
            responses = [response for item in message if (response := self._handle_one(item)) is not None]
            return responses or None
        return self._handle_one(message)

    def _handle_one(self, message: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or "method" not in message:
            request_id = message.get("id") if isinstance(message, dict) else None
            return _error(request_id, -32600, "Invalid Request")
        request_id = message.get("id")
        is_notification = "id" not in message
        method = message.get("method")
        params = message.get("params") or {}

        if method == "notifications/initialized" or method == "notifications/cancelled":
            return None
        if is_notification:
            return None
        try:
            if method == "initialize":
                requested = params.get("protocolVersion", LATEST_PROTOCOL_VERSION)
                version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else LATEST_PROTOCOL_VERSION
                return _result(
                    request_id,
                    {
                        "protocolVersion": version,
                        "capabilities": {"tools": {}, "resources": {}},
                        "serverInfo": {"name": "ai-music-library-agent", "version": __version__},
                        "instructions": "上层大模型必须把用户原话结构化为 recommend_music：必须满足的条件放 requirements，明确不要的条件放 exclusions，最好或优先满足的条件放 preferences。语种、人声、曲风、情绪分别使用各分组内的 languages、vocal_genders、genres、moods。服务端只返回满足条件的 AI 原创歌曲；指定歌名使用 operation=recommend 并填写 title，曲库不存在时返回“曲库没有该歌曲”。",
                    },
                )
            if method == "ping":
                return _result(request_id, {})
            if method == "tools/list":
                return _result(request_id, {"tools": TOOLS})
            if method == "tools/call":
                return self._call_tool(request_id, params)
            if method == "resources/list":
                return _result(
                    request_id,
                    {
                        "resources": [
                            {
                                "uri": "music://categories",
                                "name": "AI 音乐曲库分类",
                                "description": "可用的主类型、语种、演唱类型、曲风、情绪、场景、年代等枚举值",
                                "mimeType": "application/json",
                            }
                        ]
                    },
                )
            if method == "resources/read":
                if params.get("uri") != "music://categories":
                    return _error(request_id, -32002, "Resource not found")
                text = json.dumps(self.catalog.categories(), ensure_ascii=False)
                return _result(
                    request_id,
                    {"contents": [{"uri": "music://categories", "mimeType": "application/json", "text": text}]},
                )
            return _error(request_id, -32601, "Method not found")
        except (TypeError, ValueError) as error:
            return _error(request_id, -32602, "Invalid params", {"detail": str(error)})
        except IntentModelError as error:
            return _error(request_id, -32001, "Intent model error", {"detail": str(error)})
        except Exception:
            return _error(request_id, -32603, "Internal error")

    def _call_tool(self, request_id: Any, params: Dict[str, Any]) -> Dict[str, Any]:
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return _error(request_id, -32602, "Invalid params")
        if name in {"recommend_music", "recommend_chinese_songs"}:
            data = self._recommend_with_navigation(arguments)
        elif name in {"search_music", "search_chinese_songs"}:
            songs = self.catalog.search(
                query=str(arguments.get("q", "")),
                titles=_string_list(arguments.get("titles")),
                artists=_string_list(arguments.get("artists")),
                types=_string_list(arguments.get("types")),
                languages=_string_list(arguments.get("languages")),
                genres=_string_list(arguments.get("genres")),
                moods=_string_list(arguments.get("moods")),
                scenes=_string_list(arguments.get("scenes")),
                creators=_string_list(arguments.get("creators")),
                vocal_genders=_string_list(arguments.get("vocal_genders")),
                vocal_styles=_string_list(arguments.get("vocal_styles")),
                tempos=_string_list(arguments.get("tempos")),
                eras=_string_list(arguments.get("eras")),
                regions=_string_list(arguments.get("regions")),
                topics=_string_list(arguments.get("topics")),
                generation_engines=_string_list(arguments.get("generation_engines")),
                creation_types=_string_list(arguments.get("creation_types")),
                asset_statuses=_string_list(arguments.get("asset_statuses")),
                usage_scopes=_string_list(arguments.get("usage_scopes")),
                ranges=arguments.get("ranges"),
                limit=int(arguments.get("limit", 20)),
                include_demo=bool(arguments.get("include_demo", False)),
            )
            data = {"items": [song.to_dict() for song in songs], "count": len(songs)}
        elif name == "list_music_categories":
            data = self.catalog.categories(include_demo=bool(arguments.get("include_demo", False)))
        elif name == "get_song":
            song_id = arguments.get("song_id")
            if not isinstance(song_id, str) or not song_id:
                raise ValueError("song_id 不能为空")
            song = self.catalog.get(song_id)
            if song is None:
                data = {"error": "song_not_found", "song_id": song_id}
                return _tool_result(request_id, data, is_error=True)
            data = song.to_dict()
        elif name == "add_custom_song":
            song = self.catalog.add_custom_song(arguments)
            data = {
                "message": "歌曲已添加到自定义曲库",
                "song": song.to_dict(),
                "custom_catalog_path": str(self.catalog.custom_path),
            }
        else:
            return _error(request_id, -32602, "Unknown tool")
        return _tool_result(request_id, data)

    def _recommend_with_navigation(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        resolved, intent_source = self.intent_resolver.resolve_tool(arguments)
        result = self.playback.recommend(resolved)
        result["intent_source"] = intent_source
        result["resolved_intent"] = semantic_intent_from_execution(resolved)
        result["session_id"] = (result.get("playback") or {}).get("session_id")
        return result


def run_stdio(
    catalog_path: Optional[str] = None,
    custom_catalog_path: Optional[str] = None,
    real_catalog_path: Optional[str] = None,
    audio_root: Optional[str] = None,
) -> None:
    server = MCPServer(Catalog.load(catalog_path, custom_catalog_path, real_catalog_path, audio_root))
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
            response = server.handle(message)
        except json.JSONDecodeError:
            response = _error(None, -32700, "Parse error")
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
            sys.stdout.flush()


def _string_list(value: Any) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError("必须是字符串数组")
    return value


def _tool_result(request_id: Any, data: Dict[str, Any], is_error: bool = False) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
        "structuredContent": data,
    }
    if is_error:
        payload["isError"] = True
    return _result(request_id, payload)


def _result(request_id: Any, data: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": data}


def _error(request_id: Any, code: int, message: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    error: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}
