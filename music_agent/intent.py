from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Set

from .catalog import Catalog
from .taxonomy import FACET_ATTRIBUTES, RANGE_FIELDS


ALIASES = {
    "types": {
        # 儿歌目前没有正式可播放资产，但必须先识别为硬条件；这样用户
        # 请求儿歌时会返回 no_match，而不会退化成推荐其他类型歌曲。
        "儿歌": ["儿歌", "儿童歌曲", "儿童歌", "儿童音乐", "童谣", "小朋友歌曲"],
    },
    "languages": {
        "中文": ["中文", "华语", "国语", "汉语", "chinese"],
        "普通话": ["普通话"],
        "粤语": ["粤语", "广东话"],
        "闽南语": ["闽南语", "台语"],
        "客家语": ["客家语", "客家话"],
        "英语": ["英语", "英文", "english"],
    },
    "genres": {
        "流行": ["流行音乐", "流行乐", "流行", "pop"],
        "民谣": ["民谣歌曲", "民谣", "folk song", "folk"],
        "摇滚": ["摇滚音乐", "摇滚乐", "摇滚", "rock"],
        "古典音乐": ["古典音乐", "古典乐", "古典", "classical music", "classical"],
        "爵士": ["爵士乐", "爵士", "jazz"],
        "嘻哈": ["嘻哈", "说唱", "hip-hop", "hip hop"],
        "乡村": ["乡村音乐", "乡村", "country music", "country"],
        "布鲁斯": ["布鲁斯音乐", "布鲁斯", "蓝调", "blues"],
        "金属": ["金属音乐", "金属乐", "metal"],
        "朋克": ["朋克音乐", "朋克", "punk"],
        "雷鬼": ["雷鬼音乐", "雷鬼", "reggae"],
        "灵魂乐": ["灵魂乐", "灵魂音乐", "soul"],
        "放克": ["放克音乐", "放克", "funk"],
        "新世纪": ["新世纪音乐", "新世纪", "new age"],
        "氛围": ["氛围音乐", "氛围", "ambient"],
        "R&B": ["r&b", "rnb", "节奏布鲁斯"],
        "电子": ["电子音乐", "电子", "edm", "electronic"],
        "中国风": ["中国风", "古风"],
        "舞曲": ["舞曲", "跳舞音乐", "跳舞", "dance"],
        "原声": ["原声音乐", "原声", "acoustic"],
        "影视原声": ["影视", "ost", "电影原声", "电视剧"],
    },
    "moods": {
        "治愈": ["治愈", "暖心"],
        "温暖": ["温暖", "暖暖的"],
        "轻松": ["轻松", "放松", "松弛"],
        "快乐": ["快乐", "开心", "高兴", "欢快", "欢乐", "愉快", "happy"],
        "励志": ["励志", "打气", "热血", "鼓励", "振奋"],
        "怀旧": ["怀旧", "回忆", "青春", "经典"],
        "伤感": ["伤感", "难过", "失恋", "悲伤", "想哭"],
        "浪漫": ["浪漫", "甜蜜", "恋爱", "表白"],
        "宁静": ["宁静", "安静", "平静"],
        "孤独": ["孤独", "寂寞", "一个人"],
        "自由": ["自由", "洒脱"],
        "清新": ["清新", "fresh"],
        "明亮": ["明亮", "阳光", "bright"],
        "搞怪": ["搞怪", "幽默", "funny"],
    },
    "scenes": {
        "通勤": ["通勤", "上班路上", "坐地铁"],
        "开车": ["开车", "驾驶", "公路", "自驾"],
        "运动": ["运动", "跑步", "健身"],
        "学习": ["学习", "写作业", "复习"],
        "工作": ["工作", "加班", "办公"],
        "聚会": ["聚会", "趴体", "团建"],
        "KTV": ["ktv", "k歌", "卡拉ok"],
        "睡前": ["睡前", "晚安", "入睡"],
        "深夜": ["深夜", "半夜", "夜晚"],
        "旅行": ["旅行", "旅游", "在路上"],
        "下雨天": ["下雨", "雨天"],
    },
    "tempos": {
        "舒缓": ["舒缓", "慢歌", "慢一点", "慢节奏", "slow"],
        "中速": ["中速", "不快不慢"],
        "明快": ["明快", "轻快", "快节奏", "有节奏", "嗨一点", "快歌", "upbeat"],
    },
    "vocal_genders": {
        "男声": [
            "男歌手歌曲",
            "男歌手",
            "男生",
            "男性",
            "男性歌手歌曲",
            "男性演唱",
            "男生歌曲",
            "男生唱的歌",
            "男生唱",
            "男声",
            "男嗓",
            "男性人声",
            "男生的歌曲",
            "男生的歌",
            "男高音",
            "男低音",
        ],
        "女声": [
            "女歌手歌曲",
            "女歌手",
            "女生",
            "女性",
            "女性歌手歌曲",
            "女性演唱",
            "女生歌曲",
            "女生唱的歌",
            "女生唱",
            "女声",
            "女嗓",
            "女性人声",
            "女生的歌曲",
            "女生的歌",
            "女高音",
            "女低音",
        ],
        "中性声": ["中性声", "中性嗓音"],
        "男女对唱": ["男女对唱", "男女合唱", "男女 duet"],
        "多人合唱": ["多人合唱", "大合唱", "合唱"],
        "童声": ["童声", "儿童演唱", "小朋友唱"],
        "纯音乐": ["纯音乐", "器乐曲", "无人声", "不要人声", "没有人声"],
    },
    # 人声风格是自由文本；匹配器会对 Song.vocal_style 做包含匹配。
    "vocal_styles": {
        "气声": ["气声", "气息感"],
        "清亮": ["清亮", "清澈"],
        "柔和": ["柔和", "温柔"],
        "自然": ["自然声线", "自然演唱"],
        "俏皮": ["俏皮", "调皮"],
        "力量": ["力量感", "力量型", "有力量"],
        "空灵": ["空灵", "空灵感"],
        "合成": ["合成声", "合成人声"],
    },
}

NEGATIONS = ("不要", "不想", "别", "排除", "避开", "不听", "不要听")
OR_WORDS = ("或者", "或是", "还是", "都可以", "均可", "任选", "或")
REPLACE_REQUEST_WORDS = (
    "换一首",
    "换首",
    "换一个",
    "换个",
    "再来一首",
    "不满意",
    "不喜欢这首",
)
NEXT_REQUEST_WORDS = ("下一首", "下首", "下一首歌", "播放下一首")
PREVIOUS_REQUEST_WORDS = ("上一首", "上首", "上一首歌", "返回上一首")

CATEGORY_TO_FACET = {
    "titles": "titles",
    "artists": "artists",
    "languages": "languages",
    "genres": "genres",
    "moods": "moods",
    "scenes": "scenes",
    "tempos": "tempos",
    "regions": "regions",
    "topics": "topics",
    "vocal_genders": "vocal_genders",
    "vocal_styles": "vocal_styles",
    "generation_engines": "generation_engines",
    "creation_types": "creation_types",
    "asset_statuses": "asset_statuses",
    "usage_scopes": "usage_scopes",
}


def _is_negated(text: str, start: int) -> bool:
    # 按当前语义分句判断，而不是只看别名前 6 个字符。
    # 这样“不要电子舞曲”中的“电子”和“舞曲”都会被排除；
    # “不要中文，但要英语”中的“英语”又不会继承前一段否定。
    prefix = text[:start]
    parts = re.split(r"[,，。；;！？!?]|但是|而是|但|却|改为|换成", prefix)
    clause = parts[-1]
    return any(word in clause for word in NEGATIONS)


def _add(result: Dict[str, Set[str]], key: str, value: str, negated: bool) -> None:
    target = "exclude_tags" if negated else key
    result.setdefault(target, set()).add(value)


def parse_intent(query: str, catalog: Catalog) -> Dict[str, Any]:
    """将常见的中文点歌语句转成可解释标签。

    它故意保持确定性；复杂语义可在上层用 LLM 生成同样的结构化条件。
    """
    raw_text = (query or "").strip()
    text = raw_text.lower()
    found: Dict[str, Set[str]] = {facet: set() for facet in FACET_ATTRIBUTES}
    found.update({"exclude_creators": set(), "exclude_tags": set()})
    # 先按表达长度从长到短匹配，避免“男女合唱”被其中的短词“合唱”
    # 额外识别成“多人合唱”。重叠表达只保留最长的一个标准标签。
    alias_matches = []
    for kind, values in ALIASES.items():
        for canonical, aliases in values.items():
            for alias in aliases:
                start = text.find(alias.lower())
                if start >= 0:
                    alias_matches.append((len(alias), start, alias, kind, canonical))
    claimed_alias_spans = []
    for length, start, alias, kind, canonical in sorted(
        alias_matches, key=lambda item: (-item[0], item[1], item[2])
    ):
        end = start + length
        if any(start < claimed_end and end > claimed_start for claimed_start, claimed_end in claimed_alias_spans):
            continue
        _add(found, kind, canonical, _is_negated(text, start))
        claimed_alias_spans.append((start, end))

    # 曲库新增“原声、早晨、友情”或新生成引擎后，不必同步修改代码；只要用户
    # 原话出现曲库中的标准标签，Agent 就能自动把它识别为约束。
    categories = catalog.categories(include_demo=True)
    alias_terms = {
        alias.lower()
        for values in ALIASES.values()
        for aliases in values.values()
        for alias in aliases
    }
    claimed_dynamic_terms = set()
    claimed_dynamic_spans = []
    for category_name, facet in CATEGORY_TO_FACET.items():
        for value in categories.get(category_name, []):
            normalized = value.lower()
            # 同一个词可能同时被写进情绪和主题等多个维度。明确别名优先；
            # 动态标签也只归入第一个语义维度，避免“快乐”同时成为情绪和主题
            # 后被错误地按两个硬条件求交集。
            if normalized in alias_terms or normalized in claimed_dynamic_terms:
                continue
            start = text.find(normalized)
            if start >= 0:
                end = start + len(normalized)
                # 例如“影视原声”已由长别名识别为一个曲风，不再把其中的
                # “原声”动态追加成第二个硬条件。
                overlaps_alias = any(
                    start < claimed_end and end > claimed_start
                    for claimed_start, claimed_end in claimed_alias_spans
                )
                overlaps_dynamic = any(
                    start < claimed_end and end > claimed_start
                    for claimed_start, claimed_end in claimed_dynamic_spans
                )
                # 人声风格是“明亮女声、气声男声”这类组合文本。保留已识别的
                # 女/男声，同时允许更长的动态 vocal_style 标签也进入条件。
                if (overlaps_alias and facet != "vocal_styles") or overlaps_dynamic:
                    continue
                _add(found, facet, value, _is_negated(text, start))
                claimed_dynamic_terms.add(normalized)
                claimed_dynamic_spans.append((start, end))

    # 结构化 Function Call 会直接传 title；这里仅为旧 query 协议保留保守的
    # 裸歌名兼容，避免“唱一首七里香”退化成任意推荐。
    for title in _extract_requested_titles(raw_text, categories):
        found["titles"].add(title)

    # “某某的歌/歌曲”表示明确演唱者约束。不能因为该名字不在曲库中就
    # 丢弃约束并退化成任意歌曲；未知演唱者会进入硬过滤并得到 no_match。
    for artist in _extract_requested_artists(raw_text, categories):
        found["artists"].add(artist)

    # type 是主分类，不等同于情绪或曲风；只有用户明确说“主类型/XX类型”
    # 时才按 type 过滤，避免把“欢乐歌曲”错误限制为主类型必须叫“欢乐”。
    for value in categories.get("types", []):
        patterns = (
            "主类型%s" % value.lower(),
            "%s类型" % value.lower(),
            "类型是%s" % value.lower(),
            "类型为%s" % value.lower(),
            "类别是%s" % value.lower(),
        )
        for pattern in patterns:
            start = text.find(pattern)
            if start >= 0:
                _add(found, "types", value, _is_negated(text, start))
                break

    era_matches = re.findall(r"(?<!\d)(70|80|90|00|10|20)年代", text)
    for value in era_matches:
        century = "19" if value in {"70", "80", "90"} else "20"
        found["eras"].add("%s%s年代" % (century, value))

    for creator in categories["creators"]:
        start = text.find(creator.lower())
        if start >= 0:
            key = "exclude_creators" if _is_negated(text, start) else "creators"
            found[key].add(creator)

    discovery = "balanced"
    if any(word in text for word in ("冷门", "小众", "不太热门")):
        discovery = "niche"
    elif any(word in text for word in ("热门", "熟悉", "大家都会", "经典")):
        discovery = "popular"

    limit_match = re.search(r"(?:推荐|来|要)?\s*(\d{1,2}|[一二两三四五六七八九十])\s*首", text)
    result: Dict[str, Any] = {key: sorted(value) for key, value in found.items()}
    result["ranges"] = _parse_ranges(text)
    previous = any(word in text for word in PREVIOUS_REQUEST_WORDS)
    next_song = any(word in text for word in NEXT_REQUEST_WORDS)
    replace = any(word in text for word in REPLACE_REQUEST_WORDS)
    replace_current = next_song or replace
    result["replace_current"] = replace_current
    result["navigation"] = (
        "previous"
        if previous
        else ("next" if next_song else ("replace" if replace else "recommend"))
    )
    result["discovery"] = discovery
    result["or_facets"] = (
        sorted(key for key, values in found.items() if len(values) > 1 and not key.startswith("exclude"))
        if any(word in text for word in OR_WORDS)
        else []
    )
    if limit_match:
        result["limit"] = max(1, min(_parse_count(limit_match.group(1)), 50))
    return result


def _extract_requested_titles(text: str, categories: Dict[str, Any]) -> Set[str]:
    """提取书名号/引号或明确点歌句式中的裸歌名。

    该方法只服务旧版 query 兼容。正式硬件调用由上层 LLM 直接填写 title，
    不依赖这里猜测实体。
    """

    result: Set[str] = set()
    for match in re.finditer(r"《([^》]{1,80})》|[\"“]([^\"”]{1,80})[\"”]", text):
        title = next((group for group in match.groups() if group), "").strip()
        if title:
            result.add(title)

    normalized_text = text.lower().strip()
    navigation_words = REPLACE_REQUEST_WORDS + NEXT_REQUEST_WORDS + PREVIOUS_REQUEST_WORDS
    if any(word in normalized_text for word in navigation_words):
        return result

    patterns = (
        r"^(?:请|麻烦|帮我|给我)?\s*(?:唱|播放|放|点|来)"
        r"(?:给我|一下|一首|首|一曲)?\s*([^，。！？!?]{1,80})\s*[。！!？?]?$",
        r"^(?:我想听|我要听|想听|想要听)"
        r"(?:一下|一首|首|一曲)?\s*([^，。！？!?]{1,80})\s*[。！!？?]?$",
    )
    descriptor_terms = {
        "一首",
        "一曲",
        "歌曲",
        "音乐",
        "这首歌",
        "好听",
        "热门",
        "冷门",
        "经典",
        "适合",
        "孩子",
        "儿童",
        "小朋友",
        "分钟",
        "秒",
        "以内",
        "以下",
        "以上",
        "听的",
        "唱的",
    }
    for values in ALIASES.values():
        for canonical, aliases in values.items():
            descriptor_terms.add(canonical.lower())
            descriptor_terms.update(alias.lower() for alias in aliases)
    for category, values in categories.items():
        if category in {"titles", "artists", "creators"} or not isinstance(values, list):
            continue
        descriptor_terms.update(str(value).lower() for value in values)

    for pattern in patterns:
        match = re.match(pattern, normalized_text, flags=re.IGNORECASE)
        if not match:
            continue
        candidate = match.group(1).strip(" \t，,。！？!?《》\"“”")
        # “周杰伦的歌”“孩子听的歌”由演唱者/描述逻辑处理，不作为歌名。
        if re.search(r"的[^，。！？!?]{0,16}(?:歌|歌曲|音乐)$", candidate):
            continue
        candidate = re.sub(r"(?:这首)?(?:歌曲|音乐)$", "", candidate).strip()
        residue = candidate.lower()
        for term in sorted(descriptor_terms, key=len, reverse=True):
            if term:
                residue = residue.replace(term, "")
        residue = re.sub(r"[\s的、和与及]+", "", residue)
        if (
            2 <= len(residue) <= 80
            and re.fullmatch(r"[a-z0-9\u4e00-\u9fff·._'’\- ]+", candidate, re.IGNORECASE)
        ):
            result.add(candidate)
    return result


def _extract_requested_artists(text: str, categories: Dict[str, Any]) -> Set[str]:
    """提取“周杰伦的歌”这类明确演唱者表达，排除“欢乐的歌”等描述词。"""

    patterns = (
        r"(?:我想听|我要听|想听|请播放|播放|放|唱|听|推荐|来|点)"
        r"(?:给我|一下|一首|首|一曲|一个)?\s*([^，。！？!?]{1,50}?)\s*的[^，。！？!?]{0,16}?(?:歌|歌曲|音乐)",
        r"(?:给我|帮我|请)?\s*([^，。！？!?]{1,50}?)\s*的[^，。！？!?]{0,16}?(?:歌|歌曲|音乐)",
    )
    descriptor_terms = {
        "我",
        "你",
        "他",
        "她",
        "我们",
        "他们",
        "喜欢",
        "好听",
        "适合我",
        "这样的",
        "类似",
        "热门",
        "冷门",
        "经典",
        "适合",
        "用于",
        "用来",
        "孩子",
        "儿童",
        "小朋友",
        "睡觉",
        "时候",
        "听的",
        "唱的",
        "分钟",
        "秒",
        "以内",
        "以下",
        "以上",
        "高能量",
        "低能量",
    }
    for values in ALIASES.values():
        for canonical, aliases in values.items():
            descriptor_terms.add(canonical.lower())
            descriptor_terms.update(alias.lower() for alias in aliases)
    # 曲库标准分类值也属于描述词；演唱者本身单独保留。
    for category, values in categories.items():
        if category in {"artists", "creators", "titles"} or not isinstance(values, list):
            continue
        descriptor_terms.update(str(value).lower() for value in values)

    known_artists = {
        str(value).lower(): str(value)
        for value in categories.get("artists", [])
    }
    result: Set[str] = set()
    claimed_spans = []
    for pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            if any(match.start() < end and match.end() > start for start, end in claimed_spans):
                continue
            candidate = re.sub(
                r"^(?:给我|帮我|请|我想|我要|想要|播放|放|唱|听|推荐|来|点|一首|首|一曲)+",
                "",
                match.group(1).strip(),
                flags=re.IGNORECASE,
            ).strip(" 的")
            normalized = candidate.lower()
            if normalized in known_artists:
                result.add(known_artists[normalized])
                claimed_spans.append(match.span())
                continue

            residue = normalized
            for term in sorted(descriptor_terms, key=len, reverse=True):
                if term:
                    residue = residue.replace(term, "")
            residue = re.sub(r"[\s的、和与及]+", "", residue)
            if (
                2 <= len(residue) <= 40
                and not any(pronoun in residue for pronoun in ("我", "你", "他", "她", "它"))
                and not any(
                    word in residue
                    for word in (
                        "适合",
                        "喜欢",
                        "想听",
                        "想要",
                        "孩子",
                        "儿童",
                        "小朋友",
                        "时候",
                        "分钟",
                        "秒",
                        "以内",
                        "以下",
                        "以上",
                        "听",
                        "唱",
                    )
                )
                and re.fullmatch(r"[a-z0-9\u4e00-\u9fff·._-]+", residue)
            ):
                result.add(residue)
                claimed_spans.append(match.span())
    return result


def _parse_ranges(text: str) -> Dict[str, Dict[str, int]]:
    """把常见的时长/能量/热度口语转成数值硬条件。

    这部分只负责无歧义的表达；更复杂的数值条件仍可通过 REST/MCP 的
    ``filters.ranges`` 显式传入，避免凭感觉放宽筛选。
    """

    ranges: Dict[str, Dict[str, int]] = {}

    def set_range(field: str, key: str, value: int) -> None:
        if field not in RANGE_FIELDS:
            return
        ranges.setdefault(field, {})[key] = value

    # “三分钟以内/不超过 180 秒/短于 4 分钟”。
    number = r"(?:\d+(?:\.\d+)?|[一二两三四五六七八九十]+)"
    duration_patterns = [
        (r"(?:不超过|不高于|少于|短于|最多)\s*(%s)\s*分钟" % number, "max"),
        (r"(%s)\s*分钟\s*(?:以内|以内的|以下|内)" % number, "max"),
        (r"(?:超过|多于|长于|至少)\s*(%s)\s*分钟" % number, "min"),
        (r"(%s)\s*分钟\s*(?:以上|起)" % number, "min"),
    ]
    for pattern, key in duration_patterns:
        match = re.search(pattern, text)
        if match:
            set_range("duration_seconds", key, round(_parse_number(match.group(1)) * 60))
            break
    if "duration_seconds" not in ranges:
        seconds_patterns = [
            (r"(?:不超过|不高于|少于|短于|最多)\s*(\d+)\s*秒", "max"),
            (r"(\d+)\s*秒\s*(?:以内|以下|内)", "max"),
            (r"(?:超过|多于|长于|至少)\s*(\d+)\s*秒", "min"),
        ]
        for pattern, key in seconds_patterns:
            match = re.search(pattern, text)
            if match:
                set_range("duration_seconds", key, int(match.group(1)))
                break
    if re.search(r"\b短歌\b|短一点|短些", text):
        set_range("duration_seconds", "max", 180)
    if re.search(r"\b长歌\b|长一点|长些", text):
        set_range("duration_seconds", "min", 300)

    # 这些是可解释的运营级区间，不把“快乐”等情绪误当成数值。
    if re.search(r"高能量|高强度|能量高|很有力量", text):
        set_range("energy", "min", 70)
    if re.search(r"低能量|低强度|能量低|轻柔一点", text):
        set_range("energy", "max", 40)
    if re.search(r"高热度|热度高|热门歌曲|很热门", text):
        set_range("popularity", "min", 70)

    # “90年代”在主解析中保留为 era；这里同时转换为年份区间，供数值筛选
    # 与显式 release_year 范围使用同一条匹配路径。
    era_match = re.search(r"(?<!\d)(70|80|90|00|10|20)年代", text)
    if era_match:
        value = era_match.group(1)
        start = int(("19" if value in {"70", "80", "90"} else "20") + value)
        set_range("release_year", "min", start)
        set_range("release_year", "max", start + 9)
    return ranges


def _parse_count(value: str) -> int:
    if value.isdigit():
        return int(value)
    numbers = {
        "一": 1,
        "二": 2,
        "两": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
        "十": 10,
    }
    return numbers[value]


def _parse_number(value: str) -> float:
    """支持 3、3.5、三、两以及十以内的中文数量词。"""

    value = str(value)
    try:
        return float(value)
    except ValueError:
        numbers = {
            "一": 1,
            "二": 2,
            "两": 2,
            "三": 3,
            "四": 4,
            "五": 5,
            "六": 6,
            "七": 7,
            "八": 8,
            "九": 9,
            "十": 10,
        }
        if value in numbers:
            return float(numbers[value])
        if value.startswith("十"):
            return float(10 + numbers.get(value[1:], 0))
        if value.endswith("十"):
            return float(numbers.get(value[:-1], 1) * 10)
        if "十" in value:
            head, tail = value.split("十", 1)
            return float(numbers.get(head, 1) * 10 + numbers.get(tail, 0))
        raise ValueError("无法解析数量: %s" % value)


def merge_values(*values: Iterable[str]) -> List[str]:
    result: List[str] = []
    for collection in values:
        for value in collection:
            if value not in result:
                result.append(value)
    return result


def normalize_filter_values(facet: str, values: Iterable[str], catalog: Catalog) -> List[str]:
    """统一显式 filters/preferences 中的别名和大小写。

    自然语言走 ``parse_intent``，但 REST/MCP 的结构化调用也不应因为传了
    ``英文``、``folk`` 或 ``女生`` 而与自然语言调用产生不同结果。
    未登记的值原样保留，方便开发者使用自定义标签。
    """

    canonical_by_alias: Dict[str, str] = {}
    for canonical, aliases in ALIASES.get(facet, {}).items():
        canonical_by_alias[canonical.lower()] = canonical
        for alias in aliases:
            canonical_by_alias[alias.lower()] = canonical
    catalog_values = catalog.categories(include_demo=True).get(facet, [])
    catalog_by_lower = {str(value).lower(): value for value in catalog_values}
    result: List[str] = []
    for value in values:
        text = str(value).strip()
        if not text:
            continue
        normalized = canonical_by_alias.get(text.lower())
        if normalized is None:
            normalized = catalog_by_lower.get(text.lower(), text)
        if normalized not in result:
            result.append(normalized)
    return result
