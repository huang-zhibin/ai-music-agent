"""AI 音乐曲库的统一分类契约。

这里集中定义 Agent 可以理解和 REST/MCP 可以筛选的维度。分类字段不是把
所有概念都塞进 ``type``：``type`` 是运营展示用的主类型，语种、曲风、情绪、
场景、演唱、年代等都是独立维度。其它模块应从这里读取字段列表，避免新增
字段时只改了某一个接口。
"""

from __future__ import annotations

from typing import Dict, Tuple


# 分类字段的公共 API 名称 -> Song 属性。languages 特殊处理 language_group，
# vocal_styles 使用包含匹配（例如“气声”匹配“气声男声”）。
FACET_ATTRIBUTES: Dict[str, str] = {
    "titles": "title",
    "artists": "artist",
    "types": "type",
    "languages": "language",
    "genres": "genres",
    "moods": "moods",
    "scenes": "scenes",
    "tempos": "tempo",
    "vocal_genders": "vocal_gender",
    "vocal_styles": "vocal_style",
    "eras": "era",
    "creators": "creator",
    "regions": "region",
    "topics": "topics",
    "generation_engines": "generation_engine",
    "creation_types": "creation_type",
    "asset_statuses": "asset_status",
    "usage_scopes": "usage_scope",
}

FACET_LABELS: Dict[str, str] = {
    "titles": "歌曲名称",
    "artists": "演唱者",
    "types": "主类型",
    "languages": "语种",
    "genres": "曲风",
    "moods": "情绪",
    "scenes": "场景",
    "tempos": "速度",
    "vocal_genders": "演唱类型",
    "vocal_styles": "人声风格",
    "eras": "年代",
    "creators": "AI 创作项目",
    "regions": "地区",
    "topics": "主题",
    "generation_engines": "生成引擎",
    "creation_types": "创作类型",
    "asset_statuses": "音频状态",
    "usage_scopes": "使用范围",
}

# 数值字段使用 filters.ranges/preferences.ranges，不混入字符串标签。
RANGE_FIELDS: Tuple[str, ...] = (
    "duration_seconds",
    "energy",
    "valence",
    "popularity",
    "release_year",
)

RANGE_LABELS: Dict[str, str] = {
    "duration_seconds": "时长（秒）",
    "energy": "能量",
    "valence": "情感效价",
    "popularity": "热度",
    "release_year": "发行年份",
}


def facet_values(song: object, facet: str):
    """返回歌曲在某个分类维度的标准值集合。"""

    if facet not in FACET_ATTRIBUTES:
        raise KeyError("未知曲库分类维度: %s" % facet)
    if facet == "languages":
        return {getattr(song, "language"), getattr(song, "language_group")}
    value = getattr(song, FACET_ATTRIBUTES[facet])
    if isinstance(value, list):
        return set(value)
    if facet == "vocal_styles":
        # 人声风格是自由文本，匹配器会对它做包含判断；这里同时保留完整值。
        return {value}
    return {value}


def facet_matches(song: object, facet: str, wanted: str) -> bool:
    """统一的分类匹配规则，供推荐、搜索和测试复用。"""

    wanted = str(wanted).strip().lower()
    if not wanted:
        return False
    values = facet_values(song, facet)
    if facet == "vocal_styles":
        return any(wanted in str(value).lower() for value in values)
    return wanted in {str(value).strip().lower() for value in values}


def facet_schema() -> Dict[str, object]:
    """生成推荐/MCP 共用的分类 Schema，避免新增维度时漏改工具定义。"""

    properties = {
        facet: {"type": "array", "items": {"type": "string"}}
        for facet in FACET_ATTRIBUTES
    }
    properties.update(
        {
            "ranges": {
                "type": "object",
                "properties": {
                    field: {
                        "type": "object",
                        "properties": {
                            "min": {"type": "number"},
                            "max": {"type": "number"},
                        },
                        "additionalProperties": False,
                    }
                    for field in RANGE_FIELDS
                },
                "additionalProperties": False,
            },
            "exclude_creators": {"type": "array", "items": {"type": "string"}},
            "exclude_tags": {"type": "array", "items": {"type": "string"}},
        }
    )
    return {"type": "object", "properties": properties, "additionalProperties": False}
