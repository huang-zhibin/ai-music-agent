import copy
import itertools
import os
import sqlite3
import tempfile
import unittest

from music_agent.catalog import Catalog
from music_agent.playback import PlaybackCoordinator


class PlaybackCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog.load()
        self.playback = PlaybackCoordinator(self.catalog)

    @staticmethod
    def song_id(result):
        return result["recommendations"][0]["song"]["id"]

    def test_replace_uses_every_candidate_before_starting_a_new_cycle(self):
        session_id = "three-song-cycle"
        first = self.playback.recommend({"query": "推荐一首歌曲", "session_id": session_id})
        second = self.playback.recommend({"query": "换一首歌曲", "session_id": session_id})
        third = self.playback.recommend({"query": "换一首歌曲", "session_id": session_id})
        fourth = self.playback.recommend({"query": "换一首歌曲", "session_id": session_id})

        first_cycle = {self.song_id(first), self.song_id(second), self.song_id(third)}
        self.assertEqual(len(first_cycle), 3)
        self.assertNotEqual(self.song_id(fourth), self.song_id(third))
        self.assertTrue(fourth["playback"]["cycle_restarted"])

    def test_structured_operations_use_session_and_catalog_navigation(self):
        session_id = "structured-navigation"
        first = self.playback.recommend(
            {
                "operation": "recommend",
                "session_id": session_id,
                "filters": {"languages": ["中文"]},
                "reset_session": True,
            }
        )
        second = self.playback.recommend(
            {
                "operation": "next",
                "session_id": session_id,
                "filters": {"languages": ["中文"]},
            }
        )
        previous = self.playback.recommend(
            {
                "operation": "previous",
                "session_id": session_id,
                "filters": {"languages": ["中文"]},
            }
        )
        self.assertNotEqual(self.song_id(second), self.song_id(first))
        self.assertEqual(self.song_id(previous), self.song_id(first))
        self.assertEqual(second["playback"]["operation"], "next")

    def test_structured_filter_values_are_not_reparsed_as_natural_language(self):
        result = self.playback.recommend(
            {
                "operation": "recommend",
                "session_id": "structured-authoritative",
                "filters": {
                    "languages": ["英文"],
                    "vocal_genders": ["女生"],
                },
            }
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(self.song_id(result), "real-ai-003-pocket-morning")
        self.assertEqual(result["understood"]["query"], "")

    def test_explicit_exclusion_is_not_cleared_when_cycle_restarts(self):
        session_id = "explicit-exclusion"
        first = self.playback.recommend({"query": "推荐一首中文歌曲", "session_id": session_id})
        first_id = self.song_id(first)
        second = self.playback.recommend({"query": "换一首中文歌曲", "session_id": session_id})
        second_id = self.song_id(second)
        blocked = self.playback.recommend(
            {
                "query": "换一首中文歌曲",
                "session_id": session_id,
                "current_song_id": second_id,
                "exclude_song_ids": [first_id],
            }
        )
        self.assertEqual(blocked["status"], "no_match")
        self.assertEqual(blocked["reason_code"], "no_alternative")

    def test_current_song_id_supports_stateless_replace(self):
        result = self.playback.recommend(
            {
                "query": "换一首中文歌曲",
                "current_song_id": "real-ai-001-jiuchezhan",
            }
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(self.song_id(result), "real-ai-002-fengyetang")
        self.assertIsNone(result["playback"]["session_id"])

    def test_previous_requires_current_song_context(self):
        result = self.playback.recommend({"query": "上一首歌曲"})
        self.assertEqual(result["status"], "no_match")
        self.assertEqual(result["reason_code"], "context_required")

    def test_stale_current_song_cannot_move_session_cursor(self):
        session_id = "stale-current"
        first = self.playback.recommend({"query": "推荐一首歌曲", "session_id": session_id})
        first_id = self.song_id(first)
        following = self.playback.recommend(
            {
                "query": "下一首歌曲",
                "session_id": session_id,
                "current_song_id": first_id,
            }
        )
        following_id = self.song_id(following)
        stale = self.playback.recommend(
            {
                "query": "上一首歌曲",
                "session_id": session_id,
                "current_song_id": first_id,
            }
        )
        self.assertEqual(stale["reason_code"], "stale_current_song")
        self.assertEqual(stale["expected_current_song_id"], following_id)

    def test_session_history_survives_coordinator_restart_with_sqlite(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = os.path.join(directory, "playback.sqlite3")
            first_process = PlaybackCoordinator(self.catalog, db_path=database_path)
            session_id = "persistent-session"
            first = first_process.recommend({"query": "推荐一首歌曲", "session_id": session_id})
            first_id = self.song_id(first)
            following = first_process.recommend({"query": "下一首歌曲", "session_id": session_id})
            self.assertNotEqual(self.song_id(following), first_id)
            first_process.database.close()

            restarted_process = PlaybackCoordinator(self.catalog, db_path=database_path)
            previous = restarted_process.recommend({"query": "上一首歌曲", "session_id": session_id})
            self.assertEqual(self.song_id(previous), first_id)
            restarted_process.database.close()

    def test_bare_replace_does_not_inherit_old_single_candidate_constraint(self):
        """复现用户 test0001：旧条件只有当前一首，裸换歌仍必须成功。"""

        session_id = "test0001-regression"
        first = self.playback.recommend(
            {
                "query": "推荐一首中文欢乐女声歌曲",
                "session_id": session_id,
                "reset_session": True,
            }
        )
        changed = self.playback.recommend(
            {"query": "换一首", "session_id": session_id}
        )
        self.assertEqual(first["status"], "ok")
        self.assertEqual(changed["status"], "ok")
        self.assertNotEqual(self.song_id(changed), self.song_id(first))
        self.assertFalse(changed["playback"]["selection_inherited"])

    def test_bare_replace_after_english_single_candidate_uses_full_catalog(self):
        session_id = "non-sticky-english"
        first = self.playback.recommend(
            {
                "query": "推荐一首英文歌曲",
                "session_id": session_id,
                "reset_session": True,
            }
        )
        changed = self.playback.recommend(
            {"query": "换一首", "session_id": session_id}
        )
        self.assertEqual(first["status"], "ok")
        self.assertEqual(changed["status"], "ok")
        self.assertNotEqual(self.song_id(changed), self.song_id(first))
        self.assertFalse(changed["playback"]["selection_inherited"])

    def test_each_query_uses_only_its_own_explicit_constraint(self):
        session_id = "per-request-filter"
        english = self.playback.recommend(
            {
                "query": "推荐一首英文歌曲",
                "session_id": session_id,
                "reset_session": True,
            }
        )
        chinese = self.playback.recommend(
            {"query": "换一首中文歌曲", "session_id": session_id}
        )
        following = self.playback.recommend(
            {"query": "换一首", "session_id": session_id}
        )
        self.assertEqual(english["recommendations"][0]["song"]["language"], "英语")
        self.assertEqual(chinese["recommendations"][0]["song"]["language_group"], "中文")
        self.assertNotEqual(self.song_id(following), self.song_id(chinese))
        self.assertFalse(chinese["playback"]["selection_inherited"])
        self.assertFalse(following["playback"]["selection_inherited"])

    def test_explicit_replace_enforces_language_mood_genre_and_gender_constraints(self):
        cases = (
            ("推荐一首中文歌曲", "换一首中文歌曲", lambda song: song["language_group"] == "中文"),
            ("推荐一首英文歌曲", "换一首英文歌曲", lambda song: song["language"] == "英语"),
            ("推荐一首男声歌曲", "换一首男声歌曲", lambda song: song["vocal_gender"] == "男声"),
            ("推荐一首女声歌曲", "换一首女声歌曲", lambda song: song["vocal_gender"] == "女声"),
            # “欢乐/欢快”统一归一为情绪“快乐”；英文歌也可以满足该情绪，
            # 除非用户同时明确要求中文。
            ("推荐一首欢乐歌曲", "换一首欢乐歌曲", lambda song: "快乐" in song["moods"]),
            ("推荐一首民谣歌曲", "换一首民谣歌曲", lambda song: "民谣" in song["genres"]),
            (
                "推荐一首中文欢乐歌曲",
                "换一首中文欢乐歌曲",
                lambda song: song["language_group"] == "中文" and "快乐" in song["moods"],
            ),
            (
                "推荐一首中文女声歌曲",
                "换一首中文女声歌曲",
                lambda song: song["language_group"] == "中文" and song["vocal_gender"] == "女声",
            ),
            (
                "推荐一首英文女声歌曲",
                "换一首英文女声歌曲",
                lambda song: song["language"] == "英语" and song["vocal_gender"] == "女声",
            ),
        )
        for index, (query, replace_query, matches) in enumerate(cases):
            with self.subTest(query=query):
                session_id = "constraint-matrix-%d" % index
                first = self.playback.recommend(
                    {
                        "query": query,
                        "session_id": session_id,
                        "reset_session": True,
                    }
                )
                self.assertEqual(first["status"], "ok")
                self.assertTrue(matches(first["recommendations"][0]["song"]))
                changed = self.playback.recommend(
                    {"query": replace_query, "session_id": session_id}
                )
                self.assertFalse(changed["playback"]["selection_inherited"])
                if changed["status"] == "ok":
                    self.assertTrue(matches(changed["recommendations"][0]["song"]))
                    self.assertNotEqual(self.song_id(changed), self.song_id(first))
                else:
                    self.assertEqual(changed["reason_code"], "no_alternative")
                    self.assertEqual(
                        changed["playback"]["current_song_id"], self.song_id(first)
                    )

    def test_reset_session_clears_old_timeline_and_rotation(self):
        session_id = "reused-postman-session"
        first = self.playback.recommend(
            {"query": "推荐一首歌曲", "session_id": session_id}
        )
        self.playback.recommend({"query": "下一首", "session_id": session_id})
        reset = self.playback.recommend(
            {
                "query": "推荐一首歌曲",
                "session_id": session_id,
                "reset_session": True,
            }
        )
        self.assertEqual(self.song_id(reset), self.song_id(first))
        self.assertEqual(reset["playback"]["history_position"], 1)
        self.assertEqual(reset["playback"]["history_size"], 1)
        self.assertTrue(reset["playback"]["has_previous"])
        self.assertTrue(reset["playback"]["has_next"])
        self.assertEqual(reset["playback"]["navigation_mode"], "catalog_circular")
        self.assertTrue(reset["playback"]["session_reset"])

    def test_reset_session_requires_real_session_and_boolean(self):
        with self.assertRaisesRegex(ValueError, "必须传 session_id"):
            self.playback.recommend(
                {"query": "推荐一首歌曲", "reset_session": True}
            )
        with self.assertRaisesRegex(ValueError, "必须是布尔值"):
            self.playback.recommend(
                {
                    "query": "推荐一首歌曲",
                    "session_id": "bad-reset",
                    "reset_session": "true",
                }
            )

    def test_previous_and_next_are_inverse_on_existing_timeline(self):
        session_id = "navigation-inverse"
        first = self.playback.recommend(
            {
                "query": "推荐一首歌曲",
                "session_id": session_id,
                "reset_session": True,
            }
        )
        second = self.playback.recommend({"query": "下一首", "session_id": session_id})
        third = self.playback.recommend({"query": "下一首", "session_id": session_id})
        previous = self.playback.recommend({"query": "上一首", "session_id": session_id})
        next_again = self.playback.recommend({"query": "下一首", "session_id": session_id})
        previous_again = self.playback.recommend({"query": "上一首", "session_id": session_id})
        self.assertEqual(
            [self.song_id(first), self.song_id(second), self.song_id(third)],
            [
                "real-ai-001-jiuchezhan",
                "real-ai-002-fengyetang",
                "real-ai-003-pocket-morning",
            ],
        )
        self.assertEqual(self.song_id(previous), self.song_id(second))
        self.assertEqual(self.song_id(next_again), self.song_id(third))
        self.assertEqual(self.song_id(previous_again), self.song_id(second))

    def test_generic_previous_and_new_next_around_cycle_are_not_same(self):
        session_id = "previous-next-distinct"
        sequence = []
        for query in ("推荐一首歌曲", "换一首", "换一首", "换一首"):
            body = {"query": query, "session_id": session_id}
            if not sequence:
                body["reset_session"] = True
            result = self.playback.recommend(body)
            sequence.append(self.song_id(result))
        self.assertEqual(sequence[:3], [
            "real-ai-001-jiuchezhan",
            "real-ai-002-fengyetang",
            "real-ai-003-pocket-morning",
        ])
        self.assertEqual(sequence[3], sequence[0])

        previous = self.playback.recommend({"query": "上一首", "session_id": session_id})
        back_to_current = self.playback.recommend({"query": "下一首", "session_id": session_id})
        following = self.playback.recommend({"query": "下一首", "session_id": session_id})
        self.assertEqual(self.song_id(back_to_current), sequence[3])
        self.assertNotEqual(self.song_id(previous), self.song_id(following))
        self.assertEqual(self.song_id(previous), "real-ai-003-pocket-morning")
        self.assertEqual(self.song_id(following), "real-ai-002-fengyetang")

    def test_replace_is_catalog_next_and_history_is_only_an_audit_log(self):
        session_id = "branch-replacement"
        self.playback.recommend(
            {
                "query": "推荐一首歌曲",
                "session_id": session_id,
                "reset_session": True,
            }
        )
        second = self.playback.recommend({"query": "下一首", "session_id": session_id})
        self.playback.recommend({"query": "下一首", "session_id": session_id})
        self.playback.recommend({"query": "上一首", "session_id": session_id})
        replacement = self.playback.recommend({"query": "换一首", "session_id": session_id})
        previous = self.playback.recommend({"query": "上一首", "session_id": session_id})
        next_again = self.playback.recommend({"query": "下一首", "session_id": session_id})
        self.assertNotEqual(self.song_id(replacement), self.song_id(second))
        self.assertEqual(replacement["playback"]["history_size"], 5)
        self.assertTrue(replacement["playback"]["has_next"])
        self.assertEqual(self.song_id(previous), self.song_id(second))
        self.assertEqual(self.song_id(next_again), self.song_id(replacement))

    def test_sessions_are_isolated(self):
        first_a = self.playback.recommend(
            {"query": "推荐一首歌曲", "session_id": "isolated-a"}
        )
        next_a = self.playback.recommend(
            {"query": "下一首", "session_id": "isolated-a"}
        )
        first_b = self.playback.recommend(
            {"query": "推荐一首歌曲", "session_id": "isolated-b"}
        )
        previous_b = self.playback.recommend(
            {"query": "上一首", "session_id": "isolated-b"}
        )
        self.assertNotEqual(self.song_id(next_a), self.song_id(first_a))
        self.assertEqual(self.song_id(first_b), self.song_id(first_a))
        self.assertEqual(self.song_id(previous_b), "real-ai-003-pocket-morning")

    def test_old_sqlite_schema_is_migrated_without_deleting_history(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = os.path.join(directory, "old-playback.sqlite3")
            database = sqlite3.connect(database_path)
            database.execute(
                """
                CREATE TABLE playback_sessions (
                    session_id TEXT PRIMARY KEY,
                    history_json TEXT NOT NULL,
                    cursor INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                )
                """
            )
            database.execute(
                "INSERT INTO playback_sessions VALUES (?, ?, ?, ?)",
                (
                    "legacy-session",
                    '["real-ai-001-jiuchezhan","real-ai-002-fengyetang"]',
                    1,
                    1,
                ),
            )
            database.commit()
            database.close()

            migrated = PlaybackCoordinator(self.catalog, db_path=database_path)
            previous = migrated.recommend(
                {"query": "上一首歌曲", "session_id": "legacy-session"}
            )
            columns = {
                row[1]
                for row in migrated.database.execute(
                    "PRAGMA table_info(playback_sessions)"
                ).fetchall()
            }
            self.assertEqual(self.song_id(previous), "real-ai-001-jiuchezhan")
            self.assertIn("active_selection_json", columns)
            self.assertIn("cycles_json", columns)
            migrated.database.close()

    def test_restart_preserves_history_without_sticking_old_filter(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = os.path.join(directory, "context.sqlite3")
            session_id = "restart-context"
            first_process = PlaybackCoordinator(self.catalog, db_path=database_path)
            first = first_process.recommend(
                {
                    "query": "推荐一首中文欢乐女声歌曲",
                    "session_id": session_id,
                    "reset_session": True,
                }
            )
            first_process.database.close()

            second_process = PlaybackCoordinator(self.catalog, db_path=database_path)
            changed = second_process.recommend(
                {"query": "换一首", "session_id": session_id}
            )
            previous = second_process.recommend(
                {"query": "上一首", "session_id": session_id}
            )
            self.assertEqual(changed["status"], "ok")
            self.assertNotEqual(self.song_id(changed), self.song_id(first))
            self.assertFalse(changed["playback"]["selection_inherited"])
            self.assertEqual(self.song_id(previous), self.song_id(first))
            second_process.database.close()

    def test_history_trim_keeps_cursor_on_current_song(self):
        session_id = "long-running-session"
        result = self.playback.recommend(
            {
                "query": "推荐一首歌曲",
                "session_id": session_id,
                "reset_session": True,
            }
        )
        for _ in range(65):
            result = self.playback.recommend(
                {"query": "换一首", "session_id": session_id}
            )
        state = self.playback.sessions[session_id]
        self.assertEqual(len(state["history"]), 50)
        self.assertEqual(state["cursor"], 49)
        self.assertEqual(state["history"][49], self.song_id(result))
        previous = self.playback.recommend({"query": "上一首", "session_id": session_id})
        current_again = self.playback.recommend({"query": "下一首", "session_id": session_id})
        self.assertNotEqual(self.song_id(previous), self.song_id(result))
        self.assertEqual(self.song_id(current_again), self.song_id(result))

    def test_all_navigation_sequences_preserve_state_machine_invariants(self):
        """穷举 3^5=243 条序列，验证切歌只按曲库索引循环。"""

        operations = ("换一首", "上一首", "下一首")
        catalog_ids = [song.id for song in self.catalog.available_songs(False)]
        for case_number, sequence in enumerate(itertools.product(operations, repeat=5)):
            playback = PlaybackCoordinator(self.catalog)
            session_id = "exhaustive-%d" % case_number
            first = playback.recommend(
                {
                    "query": "推荐一首歌曲",
                    "session_id": session_id,
                    "reset_session": True,
                }
            )
            self.assertEqual(first["status"], "ok")
            for query in sequence:
                before = copy.deepcopy(playback.sessions[session_id])
                before_current = playback._current_song_id(before)
                result = playback.recommend({"query": query, "session_id": session_id})
                after = playback.sessions[session_id]
                playback_data = result["playback"]

                self.assertEqual(playback_data["history_size"], len(after["history"]))
                self.assertEqual(playback_data["history_position"], after["cursor"] + 1)
                self.assertEqual(
                    playback_data["current_song_id"], playback._current_song_id(after)
                )
                self.assertTrue(playback_data["has_previous"])
                self.assertTrue(playback_data["has_next"])
                self.assertEqual(playback_data["navigation_mode"], "catalog_circular")
                self.assertEqual(playback_data["catalog_size"], len(catalog_ids))

                result_id = self.song_id(result)
                self.assertEqual(result_id, playback._current_song_id(after))
                direction = -1 if query == "上一首" else 1
                expected_index = (catalog_ids.index(before_current) + direction) % len(catalog_ids)
                self.assertEqual(result_id, catalog_ids[expected_index])
                self.assertNotEqual(result_id, before_current)
                self.assertEqual(after["cursor"], len(after["history"]) - 1)


if __name__ == "__main__":
    unittest.main()
