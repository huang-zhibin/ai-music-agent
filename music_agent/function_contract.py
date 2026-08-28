"""智能硬件和 MCP 共用的结构化音乐 Function Call 契约。"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict

from .taxonomy import RANGE_FIELDS


FUNCTION_OPERATIONS = (
    "recommend",
    "replace",
    "previous",
    "next",
)

# 只用于兼容旧客户端；新 Function Schema 不再暴露这些动作或字段。
LEGACY_FUNCTION_OPERATIONS = ("play_by_title",)
LEGACY_SEMANTIC_FIELDS = {"filters", "exclude_filters", "discovery"}

# 只向硬件大模型暴露用户能表达的内容属性。资产状态、创作类型和使用范围由
# 服务端固定校验，不能让模型通过参数绕过正式曲库准入规则。
FUNCTION_FILTER_FACETS = (
    "artists",
    "types",
    "languages",
    "genres",
    "moods",
    "scenes",
    "tempos",
    "vocal_genders",
    "vocal_styles",
    "eras",
    "regions",
    "topics",
    "lyric_keywords",
)

# 0.6.0 曾短暂暴露顶层 languages/genres 等字段；继续接受，避免已接入客户端中断。
LEGACY_SEMANTIC_FIELDS.update(FUNCTION_FILTER_FACETS)
LEGACY_SEMANTIC_FIELDS.update("exclude_" + facet for facet in FUNCTION_FILTER_FACETS)


FACET_DESCRIPTIONS = {
    "artists": "演唱者或 AI 虚拟歌手名称；用户明确点名时填写",
    "types": "歌曲主类型，例如儿歌；不要把情绪词全部塞入 type",
    "languages": "语种，可用中文、普通话、粤语、闽南语、客家语、英语",
    "genres": "曲风，例如民谣、流行、摇滚、古典音乐、爵士、原声",
    "moods": "情绪，例如快乐、治愈、温暖、伤感、宁静、励志",
    "scenes": "使用场景，例如通勤、开车、运动、学习、睡前、聚会",
    "tempos": "速度，例如舒缓、中速、明快",
    "vocal_genders": "演唱类型：男声、女声、中性声、男女对唱、多人合唱、童声或纯音乐",
    "vocal_styles": "人声风格，例如气声、清亮、柔和、自然、俏皮、力量、空灵",
    "eras": "年代，例如1990年代、2020年代",
    "regions": "地区或文化区域",
    "topics": "内容主题，例如成长、友情、旅行",
    "lyric_keywords": "用户明确提到的歌词片段或关键词，例如售票口、daylight；用于匹配歌曲歌词内容",
}

def _array_property(facet: str) -> Dict[str, Any]:
    return {
        "type": "array",
        "items": {"type": "string"},
        "description": FACET_DESCRIPTIONS[facet]
        + "。同一字段有多个值时表示任一值均可；不同字段之间必须同时满足。",
    }


def _range_schema() -> Dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            field: {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "min": {"type": "number"},
                    "max": {"type": "number"},
                },
                "description": "至少填写 min 或 max",
            }
            for field in RANGE_FIELDS
        },
        "description": "数值范围：duration_seconds、energy、valence、popularity、release_year",
    }


def function_filter_schema(include_ranges: bool = True) -> Dict[str, Any]:
    properties = {facet: _array_property(facet) for facet in FUNCTION_FILTER_FACETS}
    if include_ranges:
        properties["ranges"] = _range_schema()
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
    }


def semantic_function_call_input_schema() -> Dict[str, Any]:
    """返回 Agent 模式和工具模式共用的一层分组音乐意图 Schema。"""

    properties: Dict[str, Any] = {
        "operation": {
            "type": "string",
            "enum": list(FUNCTION_OPERATIONS),
            "description": (
                "recommend=推荐歌曲；有 title 时严格按歌名点播；"
                "replace=换一首；previous=上一首；next=下一首"
            ),
        },
        "title": {
            "type": "string",
            "description": (
                "用户明确指定的完整歌名。填写后 operation 必须是 recommend；"
                "曲库没有该歌时返回无匹配，不推荐替代歌曲"
            ),
        },
    }
    properties["requirements"] = {
        **function_filter_schema(include_ranges=False),
        "description": "用户明确要求、歌曲必须满足的条件",
    }
    properties["exclusions"] = {
        **function_filter_schema(include_ranges=False),
        "description": "用户明确不要的条件，命中即排除",
    }
    properties["preferences"] = {
        **function_filter_schema(include_ranges=False),
        "description": "用户使用最好、优先、尽量等表达的软偏好，只影响排序",
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": ["operation"],
    }


def function_call_input_schema() -> Dict[str, Any]:
    """返回 REST/MCP 最终执行请求 Schema。"""

    schema = semantic_function_call_input_schema()
    schema["properties"].update(
        {
            "session_id": {
                "type": "string",
                "description": (
                    "可选的设备播放会话 ID。调用方不传时 Agent 自动生成并在响应中返回；"
                    "后续换歌、上一首、下一首必须复用该值。模型不生成也不修改此字段"
                ),
            },
            "current_song_id": {
                "type": "string",
                "description": "仅用于无状态恢复；正常连续调用只传 session_id",
            },
            "exclude_song_ids": {
                "type": "array",
                "maxItems": 50,
                "items": {"type": "string"},
                "description": "端侧明确拉黑的歌曲 ID，不要填写普通播放历史",
            },
            "reset_session": {
                "type": "boolean",
                "default": False,
                "description": "仅新播放会话首条请求或联调清理状态时设为 true",
            },
        }
    )
    schema["required"] = ["operation"]
    return schema


VOLCENGINE_FUNCTION_TOOL = {
    "type": "function",
    "function": {
        "name": "recommend_music",
        "description": (
            "用户想听歌、点播指定歌名、换一首、上一首或下一首时调用。"
            "把必须满足的条件放 requirements，明确不要的条件放 exclusions，"
            "最好或优先满足的条件放 preferences；语种使用各分组内的 languages，"
            "人声使用 vocal_genders，曲风使用 genres，情绪使用 moods。"
            "不要编造曲库歌曲，也不要补充用户没有表达的属性。明确指定歌名时使用"
            " operation=recommend 和 title。这里只生成语义参数，不生成 session_id 或歌曲 ID。"
        ),
        "parameters": semantic_function_call_input_schema(),
    },
}


# Agent 模式把这份定义交给内部模型；工具模式则由外部智能体在自己的
# 平台配置同一份定义。音乐服务在工具模式下只执行参数，不调用模型。
AGENT_INTENT_FUNCTION_TOOL = deepcopy(VOLCENGINE_FUNCTION_TOOL)

# 兼容 0.8.x 代码引用；新代码统一使用 AGENT_INTENT_FUNCTION_TOOL。
INTERNAL_INTENT_FUNCTION_TOOL = AGENT_INTENT_FUNCTION_TOOL


def normalize_semantic_intent(payload: Dict[str, Any]) -> Dict[str, Any]:
    """校验并统一为一层分组 MusicIntent；旧扁平字段只做兼容输入。"""

    if not isinstance(payload, dict):
        raise ValueError("模型 Function Call 参数必须是 JSON 对象")
    allowed = set(semantic_function_call_input_schema()["properties"])
    allowed.update(LEGACY_SEMANTIC_FIELDS)
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ValueError("模型 Function Call 包含未知字段: %s" % "、".join(unknown))

    operation = payload.get("operation")
    if operation not in FUNCTION_OPERATIONS + LEGACY_FUNCTION_OPERATIONS:
        raise ValueError("operation 只能是 %s" % "、".join(FUNCTION_OPERATIONS))
    if operation == "play_by_title":
        operation = "recommend"
    title = payload.get("title")
    if payload.get("operation") == "play_by_title" and (
        not isinstance(title, str) or not title.strip()
    ):
        raise ValueError("旧版 operation=play_by_title 时必须提供非空 title")
    if title is not None and operation != "recommend":
        raise ValueError("title 只能与 operation=recommend 一起使用")
    if title is not None and (not isinstance(title, str) or not title.strip()):
        raise ValueError("title 必须是非空字符串")

    if "requirements" in payload and "filters" in payload:
        raise ValueError("requirements 和旧字段 filters 不能同时提供")
    if "exclusions" in payload and "exclude_filters" in payload:
        raise ValueError("exclusions 和旧字段 exclude_filters 不能同时提供")

    requirements = _validate_filter_object(
        payload.get("requirements", payload.get("filters")), "requirements", True
    )
    exclusions = _validate_filter_object(
        payload.get("exclusions", payload.get("exclude_filters")), "exclusions", False
    )
    preferences = _validate_filter_object(payload.get("preferences"), "preferences", True)

    result: Dict[str, Any] = {"operation": operation}
    if isinstance(title, str):
        result["title"] = title.strip()
    for facet in FUNCTION_FILTER_FACETS:
        direct = payload.get(facet)
        legacy = requirements.get(facet)
        if direct is not None and legacy is not None:
            raise ValueError("%s 和旧字段 requirements.%s 不能同时提供" % (facet, facet))
        if direct is not None:
            _validate_string_array(direct, facet)
            requirements[facet] = [item.strip() for item in direct]

        exclude_name = "exclude_" + facet
        direct_exclude = payload.get(exclude_name)
        legacy_exclude = exclusions.get(facet)
        if direct_exclude is not None and legacy_exclude is not None:
            raise ValueError(
                "%s 和旧字段 exclusions.%s 不能同时提供" % (exclude_name, facet)
            )
        if direct_exclude is not None:
            _validate_string_array(direct_exclude, exclude_name)
            exclusions[facet] = [item.strip() for item in direct_exclude]
    result["requirements"] = requirements
    result["exclusions"] = exclusions
    result["preferences"] = preferences
    discovery = payload.get("discovery")
    if discovery is not None and discovery not in {"balanced", "popular", "niche"}:
        raise ValueError("discovery 只能是 balanced、popular 或 niche")
    return result


def semantic_intent_from_execution(payload: Dict[str, Any]) -> Any:
    """从最终执行请求中提取可返回给调用方审计的纯语义字段。"""

    if not isinstance(payload, dict) or "operation" not in payload:
        return None
    semantic_keys = set(semantic_function_call_input_schema()["properties"])
    semantic_keys.update(LEGACY_SEMANTIC_FIELDS)
    return normalize_semantic_intent(
        {key: value for key, value in payload.items() if key in semantic_keys}
    )


def normalize_function_request(payload: Dict[str, Any]) -> Dict[str, Any]:
    """校验并转换结构化 Function Call；没有 operation 时保留旧 query 协议。"""

    if not isinstance(payload, dict):
        raise ValueError("请求体必须是 JSON 对象")
    if "operation" not in payload:
        query = payload.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("operation 必须填写；旧版调用则必须提供非空 query")
        if len(query.strip()) > 500:
            raise ValueError("query 最长为 500 个字符")
        result = dict(payload)
        result["query"] = query.strip()
        return result

    allowed = set(function_call_input_schema()["properties"])
    allowed.update(LEGACY_SEMANTIC_FIELDS)
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ValueError("结构化 Function Call 包含未知字段: %s" % "、".join(unknown))

    session_id = payload.get("session_id")
    if session_id is not None and (
        not isinstance(session_id, str) or not session_id.strip()
    ):
        raise ValueError("session_id 必须是非空字符串")

    semantic_keys = set(semantic_function_call_input_schema()["properties"])
    semantic_keys.update(LEGACY_SEMANTIC_FIELDS)
    semantic = normalize_semantic_intent(
        {key: value for key, value in payload.items() if key in semantic_keys}
    )
    operation = semantic["operation"]
    title = semantic.get("title")
    filters = deepcopy(semantic["requirements"])
    exclude_filters = deepcopy(semantic["exclusions"])
    preferences = deepcopy(semantic["preferences"])
    if title is not None:
        filters["titles"] = [str(title)]

    result: Dict[str, Any] = {"operation": operation}
    if isinstance(session_id, str):
        result["session_id"] = session_id.strip()
    for field in ("current_song_id", "exclude_song_ids", "reset_session"):
        if field in payload:
            result[field] = deepcopy(payload[field])
    result["query"] = ""  # 结构化字段是唯一执行依据，不再二次猜测自然语言。
    result["filters"] = filters
    result["exclude_filters"] = exclude_filters
    result["preferences"] = preferences
    if "discovery" in payload:
        result["discovery"] = payload["discovery"]
    result.setdefault("strict", True)
    return result


def _validate_filter_object(
    value: Any,
    name: str,
    allow_ranges: bool,
) -> Dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("%s 必须是对象" % name)
    allowed = set(FUNCTION_FILTER_FACETS)
    if allow_ranges:
        allowed.add("ranges")
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise ValueError("%s 包含未知字段: %s" % (name, "、".join(unknown)))
    result = deepcopy(value)
    for facet in FUNCTION_FILTER_FACETS:
        if facet not in result:
            continue
        _validate_string_array(result[facet], "%s.%s" % (name, facet))
    if "ranges" in result:
        ranges = result["ranges"]
        if not isinstance(ranges, dict):
            raise ValueError("%s.ranges 必须是对象" % name)
        unknown_ranges = sorted(set(ranges) - set(RANGE_FIELDS))
        if unknown_ranges:
            raise ValueError(
                "%s.ranges 包含未知字段: %s" % (name, "、".join(unknown_ranges))
            )
        normalized_ranges: Dict[str, Any] = {}
        for field, bounds in ranges.items():
            path = "%s.ranges.%s" % (name, field)
            if not isinstance(bounds, dict):
                raise ValueError("%s 必须是对象" % path)
            unknown_bounds = sorted(set(bounds) - {"min", "max"})
            if unknown_bounds:
                raise ValueError(
                    "%s 包含未知字段: %s"
                    % (path, "、".join(unknown_bounds))
                )
            if not bounds or not ({"min", "max"} & set(bounds)):
                raise ValueError("%s 至少填写 min 或 max" % path)
            normalized: Dict[str, float] = {}
            for bound_name in ("min", "max"):
                if bound_name not in bounds:
                    continue
                bound = bounds[bound_name]
                if isinstance(bound, bool) or not isinstance(bound, (int, float)):
                    raise ValueError("%s.%s 必须是数字" % (path, bound_name))
                normalized[bound_name] = bound
            if (
                "min" in normalized
                and "max" in normalized
                and normalized["min"] > normalized["max"]
            ):
                raise ValueError("%s.min 不能大于 max" % path)
            normalized_ranges[field] = normalized
        result["ranges"] = normalized_ranges
    return result


def _validate_string_array(value: Any, name: str) -> None:
    if not isinstance(value, list) or not value:
        raise ValueError("%s 必须是非空字符串数组" % name)
    if not all(isinstance(item, str) and item.strip() for item in value):
        raise ValueError("%s 必须是非空字符串数组" % name)
