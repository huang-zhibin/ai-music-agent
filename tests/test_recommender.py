import os
import tempfile
import unittest

from music_agent.catalog import Catalog
from music_agent.intent import parse_intent
from music_agent.recommender import RecommendationEngine
from music_agent.taxonomy import FACET_ATTRIBUTES


class RecommendationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog.load()
        cls.engine = RecommendationEngine(cls.catalog)

    def test_catalog_has_required_multi_dimension_classification(self):
        self.assertGreaterEqual(len(self.catalog.songs), 30)
        self.assertTrue(
            all(
                song.language in {"普通话", "粤语", "闽南语", "客家语", "中文方言", "英语"}
                for song in self.catalog.songs
            )
        )
        self.assertTrue(all(song.creation_type == "ai_generated" for song in self.catalog.songs))
        self.assertTrue(all(song.type for song in self.catalog.songs))
        self.assertTrue(all(song.vocal_gender for song in self.catalog.songs))
        self.assertTrue(
            all(song.license_scope in {"demo_only", "noncommercial_user_confirmed"} for song in self.catalog.songs)
        )
        real_songs = [song for song in self.catalog.songs if song.asset_status == "ready"]
        self.assertEqual(
            {song.title for song in real_songs},
            {"风从旧车站来", "今天有风也有糖", "A Pocket Full of Morning"},
        )
        self.assertTrue(all(song.usage_scope == "noncommercial" for song in real_songs))

    def test_natural_language_intent_and_exclusion(self):
        result = self.engine.recommend({"query": "推荐5首中文歌，不要伤感"})
        self.assertEqual(len(result["recommendations"]), 2)
        self.assertIn("中文", result["understood"]["hard_filters"]["languages"])
        self.assertIn("伤感", result["understood"]["excluded_tags"])
        for item in result["recommendations"]:
            self.assertNotIn("伤感", item["song"]["moods"])
            self.assertEqual(item["song"]["asset_status"], "ready")

    def test_query_only_strictly_matches_language_mood_and_vocal_gender(self):
        result = self.engine.recommend({"query": "推荐一首欢乐的中文女歌手歌曲"})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["recommendations"]), 1)
        song = result["recommendations"][0]["song"]
        self.assertEqual(song["title"], "今天有风也有糖")
        self.assertEqual(song["type"], "欢乐")
        self.assertEqual(song["language_group"], "中文")
        self.assertEqual(song["vocal_gender"], "女声")

    def test_common_gender_song_synonym_is_strictly_matched(self):
        result = self.engine.recommend({"query": "推荐一首女生歌曲"})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["recommendations"][0]["song"]["vocal_gender"], "女声")
        self.assertIn("女声", result["understood"]["hard_filters"]["vocal_genders"])

        result = self.engine.recommend({"query": "推荐一首男生歌曲"})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["recommendations"][0]["song"]["vocal_gender"], "男声")
        self.assertIn("男声", result["understood"]["hard_filters"]["vocal_genders"])

    def test_every_gender_alias_maps_to_its_canonical_value(self):
        # 别名表是用户自然语言入口的契约；新增或修改别名时必须同步保证
        # 每个表达都能落到唯一的标准 vocal_gender。
        from music_agent.intent import ALIASES

        for canonical, aliases in ALIASES["vocal_genders"].items():
            for alias in aliases:
                parsed = parse_intent("推荐一首%s" % alias, self.catalog)
                self.assertEqual(
                    parsed["vocal_genders"],
                    [canonical],
                    "性别别名未正确归一化: %s -> %s" % (alias, parsed["vocal_genders"]),
                )

    def test_every_registered_alias_maps_to_its_dimension(self):
        from music_agent.intent import ALIASES

        for facet, values in ALIASES.items():
            for canonical, aliases in values.items():
                for alias in aliases:
                    parsed = parse_intent("推荐一首%s" % alias, self.catalog)
                    self.assertIn(
                        canonical,
                        parsed[facet],
                        "别名未归一化到 %s.%s: %s -> %s"
                        % (facet, canonical, alias, parsed[facet]),
                    )

    def test_common_language_mood_and_child_song_phrases(self):
        result = self.engine.recommend({"query": "推荐一首欢快的英文歌曲"})
        self.assertEqual(result["status"], "ok")
        self.assertIn("快乐", result["understood"]["hard_filters"]["moods"])
        self.assertIn("英语", result["understood"]["hard_filters"]["languages"])

        result = self.engine.recommend({"query": "推荐一首儿童歌曲"})
        self.assertEqual(result["status"], "no_match")
        self.assertEqual(result["recommendations"], [])
        self.assertIn("儿歌", result["understood"]["hard_filters"]["types"])

        result = self.engine.recommend({"query": "推荐一首古典音乐"})
        self.assertEqual(result["status"], "no_match")
        self.assertEqual(result["recommendations"], [])
        self.assertIn("古典音乐", result["understood"]["hard_filters"]["genres"])

    def test_named_artist_is_a_hard_entity_constraint(self):
        result = self.engine.recommend({"query": "唱一首周杰伦的歌"})
        self.assertEqual(result["status"], "no_match")
        self.assertEqual(result["recommendations"], [])
        self.assertEqual(result["message"], "曲库没有该歌曲")
        self.assertEqual(result["reason_code"], "entity_not_found")
        self.assertEqual(result["understood"]["hard_filters"]["artists"], ["周杰伦"])

        # 描述性表达不能被误判成歌手名。
        for query in (
            "推荐一首我喜欢的欢乐歌曲",
            "推荐一首适合通勤的歌",
            "推荐一首孩子听的歌",
            "推荐一首好听的歌",
        ):
            generic = self.engine.recommend({"query": query})
            self.assertEqual(generic["status"], "ok", query)
            self.assertEqual(generic["understood"]["hard_filters"]["artists"], [], query)

        english_artist = self.engine.recommend({"query": "唱一首周杰伦的英文歌"})
        self.assertEqual(english_artist["status"], "no_match")
        self.assertEqual(english_artist["understood"]["hard_filters"]["artists"], ["周杰伦"])
        self.assertEqual(english_artist["understood"]["hard_filters"]["languages"], ["英语"])

    def test_explicit_song_title_is_a_hard_entity_constraint(self):
        matched = self.engine.recommend({"query": "播放《风从旧车站来》"})
        self.assertEqual(matched["status"], "ok")
        self.assertEqual(matched["recommendations"][0]["song"]["title"], "风从旧车站来")

        missing = self.engine.recommend({"query": "播放《稻香》"})
        self.assertEqual(missing["status"], "no_match")
        self.assertEqual(missing["message"], "曲库没有该歌曲")
        self.assertEqual(missing["understood"]["hard_filters"]["titles"], ["稻香"])

        # 旧 query 协议继续兼容明确点歌句式，但正式硬件接入应直接传 title。
        bare_missing = self.engine.recommend({"query": "唱一首七里香"})
        self.assertEqual(bare_missing["status"], "no_match")
        self.assertEqual(bare_missing["message"], "曲库没有该歌曲")
        self.assertEqual(
            bare_missing["understood"]["hard_filters"]["titles"], ["七里香"]
        )

        bare_matched = self.engine.recommend({"query": "唱一首风从旧车站来"})
        self.assertEqual(bare_matched["status"], "ok")
        self.assertEqual(
            bare_matched["recommendations"][0]["song"]["title"], "风从旧车站来"
        )

        for query in (
            "唱一首欢乐的中文歌",
            "唱一首三分钟以内的中文歌曲",
            "唱一首周杰伦的歌",
            "下一首歌曲",
        ):
            parsed = parse_intent(query, self.catalog)
            self.assertEqual(parsed["titles"], [], query)

    def test_structured_exclude_filters_are_dimension_specific(self):
        result = self.engine.recommend(
            {
                "query": "",
                "filters": {"languages": ["中文"]},
                "exclude_filters": {"vocal_genders": ["男声"]},
            }
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["recommendations"][0]["song"]["vocal_gender"], "女声")
        self.assertEqual(
            result["understood"]["excluded_filters"]["vocal_genders"], ["男声"]
        )

    def test_structured_lyric_keywords_are_hard_excluded_or_preferred(self):
        matched = self.engine.recommend(
            {
                "query": "",
                "filters": {"languages": ["中文"], "lyric_keywords": ["售票口"]},
            }
        )
        self.assertEqual(matched["status"], "ok")
        self.assertEqual(matched["recommendations"][0]["song"]["title"], "风从旧车站来")
        self.assertEqual(matched["understood"]["hard_lyric_keywords"], ["售票口"])

        excluded = self.engine.recommend(
            {
                "query": "",
                "filters": {"languages": ["中文"]},
                "exclude_filters": {"lyric_keywords": ["售票口"]},
            }
        )
        self.assertEqual(excluded["status"], "ok")
        self.assertEqual(excluded["recommendations"][0]["song"]["title"], "今天有风也有糖")

        preferred = self.engine.recommend(
            {
                "query": "",
                "filters": {"languages": ["中文"]},
                "preferences": {"lyric_keywords": ["面包"]},
            }
        )
        self.assertEqual(preferred["recommendations"][0]["song"]["title"], "今天有风也有糖")

        missing = self.engine.recommend(
            {"query": "", "filters": {"lyric_keywords": ["曲库不存在的歌词"]}}
        )
        self.assertEqual(missing["status"], "no_match")
        self.assertIn("歌词包含=曲库不存在的歌词", missing["message"])

    def test_query_only_does_not_substitute_another_type(self):
        result = self.engine.recommend({"query": "推荐一首欢乐的中文男声歌曲"})
        self.assertEqual(result["status"], "no_match")
        self.assertEqual(result["recommendations"], [])
        self.assertIn("未返回其他类型歌曲", result["message"])

    def test_same_dimension_or_language_is_understood(self):
        result = self.engine.recommend({"query": "推荐2首中文男声或女声歌曲"})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["recommendations"]), 2)
        self.assertEqual(
            {item["song"]["vocal_gender"] for item in result["recommendations"]},
            {"男声", "女声"},
        )
        self.assertIn("vocal_genders", result["understood"]["inferred_or_facets"])

    def test_new_catalog_labels_are_recognized_without_new_parameters(self):
        result = self.engine.recommend({"query": "推荐一首早晨听的原声中文女声歌曲"})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["recommendations"][0]["song"]["title"], "今天有风也有糖")
        self.assertIn("原声", result["understood"]["hard_filters"]["genres"])
        self.assertIn("早晨", result["understood"]["hard_filters"]["scenes"])

    def test_english_query_matches_real_english_song(self):
        result = self.engine.recommend({"query": "我想听一首快乐的英语女声歌曲"})
        self.assertEqual(result["status"], "ok")
        self.assertNotIn("快乐", result["understood"]["hard_filters"]["topics"])
        self.assertEqual(
            result["recommendations"][0]["song"]["title"],
            "A Pocket Full of Morning",
        )
        self.assertEqual(result["recommendations"][0]["song"]["language"], "英语")

    def test_english_query_does_not_ignore_vocal_gender(self):
        result = self.engine.recommend({"query": "我想听一首欢乐的英语男声歌曲"})
        self.assertEqual(result["status"], "no_match")
        self.assertEqual(result["recommendations"], [])

    def test_developer_can_add_english_song_and_query_it_naturally(self):
        with tempfile.TemporaryDirectory() as directory:
            catalog = Catalog.load(custom_path=os.path.join(directory, "custom.json"))
            catalog.add_custom_song(
                {
                    "id": "english-happy-female-001",
                    "title": "A Pocket of Sunshine",
                    "type": "欢乐",
                    "creator": "Developer AI Project",
                    "artist": "晨光AI歌手",
                    "generation_engine": "Suno",
                    "language": "英语",
                    "genres": ["流行", "原声"],
                    "moods": ["快乐", "明亮"],
                    "scenes": ["通勤", "聚会"],
                    "tempo": "明快",
                    "vocal_gender": "女声",
                    "vocal_style": "明亮自然女声",
                    "duration_seconds": 180,
                    "source_provider": "Suno",
                    "audio_url": "https://cdn.example.com/a-pocket-of-sunshine.mp3",
                    "commercial_use_confirmed": True,
                }
            )
            result = RecommendationEngine(catalog).recommend(
                {"query": "我想听一首欢乐的英语女歌手歌曲"}
            )
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["recommendations"][0]["song"]["id"], "english-happy-female-001")

            artist_result = RecommendationEngine(catalog).recommend(
                {"query": "唱一首晨光AI歌手的歌"}
            )
            self.assertEqual(artist_result["status"], "ok")
            self.assertEqual(artist_result["recommendations"][0]["song"]["id"], "english-happy-female-001")

    def test_hard_filter_is_enforced(self):
        result = self.engine.recommend(
            {"filters": {"genres": ["民谣"], "eras": ["2020年代"]}, "limit": 20}
        )
        self.assertGreater(len(result["recommendations"]), 0)
        for item in result["recommendations"]:
            self.assertIn("民谣", item["song"]["genres"])
            self.assertEqual(item["song"]["era"], "2020年代")

    def test_virtual_creator_can_be_excluded_in_query(self):
        result = self.engine.recommend(
            {"query": "推荐热门 AI 流行歌，不要云声AI实验室", "limit": 30, "include_demo": True}
        )
        creators = {item["song"]["creator"] for item in result["recommendations"]}
        self.assertNotIn("云声AI实验室", creators)

    def test_era_is_understood(self):
        parsed = parse_intent("想听90年代的粤语老歌", self.catalog)
        self.assertIn("1990年代", parsed["eras"])

    def test_taxonomy_exposes_every_filter_dimension(self):
        categories = self.catalog.categories(include_demo=True)
        for facet in FACET_ATTRIBUTES:
            self.assertIn(facet, categories)
            self.assertIsInstance(categories[facet], list)

    def test_vocal_style_and_numeric_language_are_strict(self):
        parsed = parse_intent("推荐一首明亮女声歌曲", self.catalog)
        self.assertIn("明亮", parsed["moods"])
        self.assertIn("女声", parsed["vocal_genders"])
        self.assertIn("明亮女声", parsed["vocal_styles"])

        parsed = parse_intent("推荐一首三分钟以内的中文歌曲", self.catalog)
        self.assertEqual(parsed["ranges"]["duration_seconds"]["max"], 180)
        result = self.engine.recommend({"query": "推荐一首三分钟以内的中文歌曲"})
        self.assertEqual(result["status"], "ok")
        self.assertLessEqual(result["recommendations"][0]["song"]["duration_seconds"], 180)

    def test_negation_applies_to_compound_tag_without_leaking_across_clause(self):
        parsed = parse_intent("推荐一首不要电子舞曲", self.catalog)
        self.assertEqual(set(parsed["exclude_tags"]), {"电子", "舞曲"})
        parsed = parse_intent("推荐一首不要中文，但要英语", self.catalog)
        self.assertEqual(parsed["languages"], ["英语"])
        self.assertEqual(parsed["exclude_tags"], ["中文"])

    def test_structured_ranges_and_operational_dimensions_are_hard_filters(self):
        result = self.engine.recommend(
            {
                "query": "",
                "include_demo": True,
                "filters": {
                    "asset_statuses": ["metadata_only"],
                    "creation_types": ["ai_generated"],
                    "ranges": {"energy": {"min": 80}},
                },
                "limit": 20,
            }
        )
        self.assertEqual(result["status"], "ok")
        self.assertGreater(len(result["recommendations"]), 0)
        for item in result["recommendations"]:
            song = item["song"]
            self.assertEqual(song["asset_status"], "metadata_only")
            self.assertGreaterEqual(song["energy"], 80)

    def test_aliases_are_normalized_in_structured_filters(self):
        result = self.engine.recommend(
            {
                "query": "",
                "filters": {"languages": ["英文"], "vocal_genders": ["女生"]},
                "limit": 20,
            }
        )
        self.assertEqual(result["status"], "ok")
        song = result["recommendations"][0]["song"]
        self.assertEqual(song["id"], "real-ai-003-pocket-morning")
        self.assertEqual(song["vocal_gender"], "女声")
        self.assertEqual(result["understood"]["hard_filters"]["languages"], ["英语"])
        self.assertEqual(result["understood"]["hard_filters"]["vocal_genders"], ["女声"])

    def test_numeric_range_validation_rejects_impossible_values(self):
        with self.assertRaisesRegex(ValueError, "energy.*介于"):
            self.engine.recommend({"query": "", "filters": {"ranges": {"energy": {"min": 101}}}})

    def test_change_intent_excludes_current_song(self):
        parsed = parse_intent("换一首中文歌曲", self.catalog)
        self.assertEqual(parsed["navigation"], "replace")
        self.assertTrue(parsed["replace_current"])
        self.assertEqual(parse_intent("下一首歌曲", self.catalog)["navigation"], "next")
        self.assertEqual(parse_intent("上一首歌曲", self.catalog)["navigation"], "previous")
        first = self.engine.recommend({"query": "推荐一首中文歌曲"})["recommendations"][0]["song"]["id"]
        changed = self.engine.recommend(
            {"query": "换一首中文歌曲", "current_song_id": first}
        )
        self.assertEqual(changed["status"], "ok")
        self.assertNotEqual(changed["recommendations"][0]["song"]["id"], first)


if __name__ == "__main__":
    unittest.main()
