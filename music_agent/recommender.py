from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from .catalog import Catalog
from .intent import merge_values, normalize_filter_values, parse_intent
from .models import Song
from .taxonomy import (
    FACET_ATTRIBUTES,
    FACET_LABELS,
    RANGE_FIELDS,
    RANGE_LABELS,
    facet_matches,
    facet_values,
)


FACETS = tuple(FACET_ATTRIBUTES)
WEIGHTS = {
    "titles": 8.0,
    "artists": 6.0,
    "types": 3.6,
    "languages": 4.0,
    "genres": 3.0,
    "moods": 3.2,
    "scenes": 2.6,
    "tempos": 1.8,
    "vocal_genders": 3.8,
    "vocal_styles": 2.4,
    "eras": 1.4,
    "creators": 4.0,
    "regions": 1.0,
    "topics": 1.8,
    "generation_engines": 0.6,
    "creation_types": 0.6,
    "asset_statuses": 0.4,
    "usage_scopes": 0.4,
}

LYRIC_KEYWORD_WEIGHT = 2.8


def _list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return value
    raise ValueError("筛选和偏好字段必须是字符串或字符串数组")


def _lyric_keywords(value: Any, name: str) -> List[str]:
    keywords = _list(value)
    result: List[str] = []
    seen: Set[str] = set()
    for keyword in keywords:
        normalized = keyword.strip()
        key = normalized.casefold()
        if not normalized:
            raise ValueError("%s 不能包含空字符串" % name)
        if key not in seen:
            seen.add(key)
            result.append(normalized)
    return result


def _lyrics_match_any(song: Song, keywords: List[str]) -> bool:
    lyrics = song.lyrics.casefold()
    return any(keyword.casefold() in lyrics for keyword in keywords)


def _song_values(song: Song, facet: str) -> Set[str]:
    return set(facet_values(song, facet))


def _matches_any(song: Song, facet: str, values: List[str]) -> bool:
    return any(facet_matches(song, facet, value) for value in values)


def _normalize_ranges(value: Any, name: str) -> Dict[str, Dict[str, float]]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("%s 必须是对象" % name)
    result: Dict[str, Dict[str, float]] = {}
    for field, spec in value.items():
        if field not in RANGE_FIELDS:
            raise ValueError("%s 包含不支持的数值字段: %s" % (name, field))
        if not isinstance(spec, dict):
            raise ValueError("%s.%s 必须是包含 min/max 的对象" % (name, field))
        normalized: Dict[str, float] = {}
        for bound in ("min", "max"):
            if bound not in spec:
                continue
            raw = spec[bound]
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise ValueError("%s.%s.%s 必须是数字" % (name, field, bound))
            normalized[bound] = float(raw)
            minimum, maximum = {
                "duration_seconds": (30, 1800),
                "energy": (0, 100),
                "valence": (0, 100),
                "popularity": (0, 100),
                "release_year": (1900, datetime.now(timezone.utc).year + 1),
            }[field]
            if normalized[bound] < minimum or normalized[bound] > maximum:
                raise ValueError(
                    "%s.%s.%s 必须介于 %s 和 %s 之间"
                    % (name, field, bound, minimum, maximum)
                )
        if not normalized:
            raise ValueError("%s.%s 至少需要 min 或 max" % (name, field))
        if "min" in normalized and "max" in normalized and normalized["min"] > normalized["max"]:
            raise ValueError("%s.%s 的 min 不能大于 max" % (name, field))
        result[field] = normalized
    return result


def _merge_ranges(*ranges: Dict[str, Dict[str, float]]) -> Dict[str, Dict[str, float]]:
    result: Dict[str, Dict[str, float]] = {}
    for source in ranges:
        for field, spec in source.items():
            target = result.setdefault(field, {})
            for bound, value in spec.items():
                # 多个硬条件取更严格的交集；偏好会单独传入，不走这里。
                if bound == "min":
                    target[bound] = max(target.get(bound, value), value)
                else:
                    target[bound] = min(target.get(bound, value), value)
    return result


def _song_matches_ranges(song: Song, ranges: Dict[str, Dict[str, float]]) -> bool:
    for field, spec in ranges.items():
        value = float(getattr(song, field))
        if "min" in spec and value < spec["min"]:
            return False
        if "max" in spec and value > spec["max"]:
            return False
    return True


def _range_matches(song: Song, field: str, spec: Dict[str, float]) -> bool:
    return _song_matches_ranges(song, {field: spec})


class RecommendationEngine:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog

    def recommend(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("请求体必须是 JSON 对象")
        query = str(payload.get("query", "")).strip()
        parsed = parse_intent(query, self.catalog)
        filters = payload.get("filters") or {}
        exclude_filters = payload.get("exclude_filters") or {}
        preferences = payload.get("preferences") or {}
        if (
            not isinstance(filters, dict)
            or not isinstance(exclude_filters, dict)
            or not isinstance(preferences, dict)
        ):
            raise ValueError("filters、exclude_filters 和 preferences 必须是对象")

        hard_lyric_keywords = _lyric_keywords(
            filters.get("lyric_keywords"), "filters.lyric_keywords"
        )
        excluded_lyric_keywords = _lyric_keywords(
            exclude_filters.get("lyric_keywords"), "exclude_filters.lyric_keywords"
        )
        preferred_lyric_keywords = _lyric_keywords(
            preferences.get("lyric_keywords"), "preferences.lyric_keywords"
        )

        explicit_hard = {
            facet: normalize_filter_values(facet, _list(filters.get(facet)), self.catalog)
            for facet in FACETS
        }
        explicit_excluded = {
            facet: normalize_filter_values(
                facet, _list(exclude_filters.get(facet)), self.catalog
            )
            for facet in FACETS
        }
        strict = payload.get("strict", True)
        if not isinstance(strict, bool):
            raise ValueError("strict 必须是布尔值")
        inferred_hard = {
            facet: list(parsed.get(facet, [])) if strict else []
            for facet in FACETS
        }
        inferred_or_facets = set(parsed.get("or_facets", []))
        hard = {
            facet: merge_values(inferred_hard[facet], explicit_hard[facet])
            for facet in FACETS
        }
        inferred_ranges = _normalize_ranges(parsed.get("ranges"), "query.ranges") if strict else {}
        explicit_ranges = _normalize_ranges(filters.get("ranges"), "filters.ranges")
        hard_ranges = _merge_ranges(inferred_ranges, explicit_ranges)
        preferred_ranges = _merge_ranges(
            _normalize_ranges(parsed.get("ranges"), "query.ranges"),
            _normalize_ranges(preferences.get("ranges"), "preferences.ranges"),
        )
        wanted = {
            facet: merge_values(
                parsed.get(facet, []),
                normalize_filter_values(facet, _list(preferences.get(facet)), self.catalog),
            )
            for facet in FACETS
        }
        excluded_creators = set(
            merge_values(parsed.get("exclude_creators", []), _list(filters.get("exclude_creators")))
        )
        excluded_tags = set(
            merge_values(parsed.get("exclude_tags", []), _list(filters.get("exclude_tags")))
        )
        discovery = str(payload.get("discovery") or parsed.get("discovery") or "balanced")
        if discovery not in {"balanced", "popular", "niche"}:
            raise ValueError("discovery 只能是 balanced、popular 或 niche")
        limit = int(payload.get("limit") or parsed.get("limit") or 1)
        limit = max(1, min(limit, 50))
        diversity = float(payload.get("diversity", 0.65))
        diversity = max(0.0, min(diversity, 1.0))
        include_demo = bool(payload.get("include_demo", False))
        exclude_song_ids = set(_list(payload.get("exclude_song_ids")))
        current_song_id = payload.get("current_song_id")
        if current_song_id is not None:
            if not isinstance(current_song_id, str) or not current_song_id.strip():
                raise ValueError("current_song_id 必须是非空字符串")
            # 只有“换一首/下一首”才把当前播放曲目视为需要跳过的歌曲；
            # 普通推荐可以继续返回当前歌曲。
            if parsed.get("replace_current"):
                exclude_song_ids.add(current_song_id.strip())

        candidates: List[Tuple[Song, float, List[str]]] = []
        for song in self.catalog.available_songs(include_demo):
            if song.creation_type != "ai_generated" or song.creator in excluded_creators:
                continue
            if song.id in exclude_song_ids:
                continue
            if hard_lyric_keywords and not _lyrics_match_any(song, hard_lyric_keywords):
                continue
            if excluded_lyric_keywords and _lyrics_match_any(song, excluded_lyric_keywords):
                continue
            all_tags = set()
            for facet in FACETS:
                all_tags.update(_song_values(song, facet))
            if excluded_tags.intersection(all_tags):
                continue
            if any(
                values and _matches_any(song, facet, values)
                for facet, values in explicit_excluded.items()
            ):
                continue
            if not _song_matches_ranges(song, hard_ranges):
                continue
            # 显式 filters 同维度内按“或”处理；自然语言识别出的多个明确要求
            # 在 strict 模式下必须全部满足，避免用相近但不符合的歌曲顶替。
            if any(
                values and not _matches_any(song, facet, values)
                for facet, values in explicit_hard.items()
            ):
                continue
            if any(
                values
                and (
                    not _matches_any(song, facet, values)
                    if facet in inferred_or_facets
                    else not all(facet_matches(song, facet, value) for value in values)
                )
                for facet, values in inferred_hard.items()
            ):
                continue

            score = 1.0
            reasons: List[str] = []
            for facet, values in wanted.items():
                matches = [value for value in values if facet_matches(song, facet, value)]
                if matches:
                    score += WEIGHTS[facet] * len(matches)
                    reasons.append("匹配%s：%s" % (_facet_label(facet), "、".join(sorted(matches))))

            for field, spec in preferred_ranges.items():
                if _range_matches(song, field, spec):
                    score += 1.2
                    reasons.append("匹配%s" % _range_label(field))

            matched_lyric_keywords = [
                keyword
                for keyword in preferred_lyric_keywords
                if keyword.casefold() in song.lyrics.casefold()
            ]
            if matched_lyric_keywords:
                score += LYRIC_KEYWORD_WEIGHT * len(matched_lyric_keywords)
                reasons.append("匹配歌词关键词：%s" % "、".join(matched_lyric_keywords))

            if query:
                searchable = "%s %s %s %s" % (song.title, song.creator, song.description, song.prompt_summary)
                if query.lower() in searchable.lower():
                    score += 3.0
                    reasons.append("直接匹配查询文本")

            if discovery == "popular":
                score += song.popularity / 100.0 * 1.8
            elif discovery == "niche":
                score += (100 - song.popularity) / 100.0 * 1.8
            else:
                score += song.popularity / 100.0 * 0.8
            if not reasons:
                reasons.append("AI 曲库内的综合候选")
            candidates.append((song, score, reasons))

        selected: List[Tuple[Song, float, List[str]]] = []
        remaining = list(candidates)
        while remaining and len(selected) < limit:
            best_index = 0
            best_adjusted = float("-inf")
            for index, (song, score, reasons) in enumerate(remaining):
                penalty = 0.0
                for chosen, _, _ in selected:
                    if chosen.creator == song.creator:
                        penalty += 2.8
                    penalty += 0.55 * len(set(chosen.genres).intersection(song.genres))
                adjusted = score - diversity * penalty
                if adjusted > best_adjusted or (
                    adjusted == best_adjusted and song.id < remaining[best_index][0].id
                ):
                    best_index = index
                    best_adjusted = adjusted
            song, raw_score, reasons = remaining.pop(best_index)
            selected.append((song, best_adjusted, reasons))

        understood = {
            "query": query,
            "strict": strict,
            "hard_filters": hard,
            "hard_lyric_keywords": hard_lyric_keywords,
            "inferred_requirements": inferred_hard,
            "inferred_or_facets": sorted(inferred_or_facets),
            "preferences": wanted,
            "hard_ranges": hard_ranges,
            "preferred_ranges": preferred_ranges,
            "navigation": parsed.get("navigation", "recommend"),
            "replace_current": bool(parsed.get("replace_current")),
            "excluded_song_ids": sorted(exclude_song_ids),
            "excluded_filters": explicit_excluded,
            "excluded_lyric_keywords": excluded_lyric_keywords,
            "preferred_lyric_keywords": preferred_lyric_keywords,
            "excluded_creators": sorted(excluded_creators),
            "excluded_tags": sorted(excluded_tags),
            "discovery": discovery,
            "diversity": diversity,
            "include_demo": include_demo,
        }
        status = "ok" if candidates else "no_match"
        entity_not_found = not candidates and bool(hard.get("titles") or hard.get("artists"))
        message = (
            "已找到同时满足用户要求的歌曲"
            if candidates
            else (
                "曲库没有该歌曲"
                if entity_not_found
                else _no_match_message(
                    hard,
                    excluded_tags,
                    hard_ranges,
                    hard_lyric_keywords,
                    excluded_lyric_keywords,
                )
            )
        )
        response = {
            "status": status,
            "message": message,
            "understood": understood,
            "total_candidates": len(candidates),
            "recommendations": [
                {
                    "song": song.to_dict(),
                    "score": round(score, 3),
                    "reason": "；".join(reasons[:3]),
                }
                for song, score, reasons in selected
            ],
        }
        if entity_not_found:
            response["reason_code"] = "entity_not_found"
        return response


def _facet_label(facet: str) -> str:
    return FACET_LABELS[facet]


def _range_label(field: str) -> str:
    return RANGE_LABELS[field]


def _no_match_message(
    hard: Dict[str, List[str]],
    excluded_tags: Set[str],
    hard_ranges: Optional[Dict[str, Dict[str, float]]] = None,
    hard_lyric_keywords: Optional[List[str]] = None,
    excluded_lyric_keywords: Optional[List[str]] = None,
) -> str:
    requirements = [
        "%s=%s" % (_facet_label(facet), "、".join(values))
        for facet, values in hard.items()
        if values
    ]
    if excluded_tags:
        requirements.append("排除=%s" % "、".join(sorted(excluded_tags)))
    if hard_lyric_keywords:
        requirements.append("歌词包含=%s" % "、".join(hard_lyric_keywords))
    if excluded_lyric_keywords:
        requirements.append("歌词排除=%s" % "、".join(excluded_lyric_keywords))
    for field, spec in (hard_ranges or {}).items():
        bounds = []
        if "min" in spec:
            bounds.append("≥%s" % _format_number(spec["min"]))
        if "max" in spec:
            bounds.append("≤%s" % _format_number(spec["max"]))
        requirements.append("%s%s" % (_range_label(field), "、".join(bounds)))
    detail = "；".join(requirements) or "当前要求"
    return "当前曲库没有同时满足“%s”的可播放歌曲，未返回其他类型歌曲" % detail


def _format_number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)
