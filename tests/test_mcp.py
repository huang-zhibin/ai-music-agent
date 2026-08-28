import json
import os
import tempfile
import unittest

from music_agent.catalog import Catalog
from music_agent.function_contract import VOLCENGINE_FUNCTION_TOOL
from music_agent.mcp_server import MCPServer


class MCPTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        custom_path = os.path.join(self.temp_dir.name, "custom_songs.json")
        self.server = MCPServer(Catalog.load(custom_path=custom_path))

    def test_initialize_and_list_tools(self):
        initialized = self.server.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
            }
        )
        self.assertEqual(initialized["result"]["protocolVersion"], "2025-11-25")
        tools = self.server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = {tool["name"] for tool in tools["result"]["tools"]}
        self.assertIn("recommend_music", names)
        self.assertIn("search_music", names)
        self.assertIn("recommend_chinese_songs", names)
        self.assertIn("search_chinese_songs", names)
        self.assertIn("add_custom_song", names)
        recommend_schema = next(
            tool["inputSchema"]
            for tool in tools["result"]["tools"]
            if tool["name"] == "recommend_music"
        )
        self.assertIn("reset_session", recommend_schema["properties"])
        self.assertEqual(
            recommend_schema["properties"]["operation"]["enum"],
            ["recommend", "replace", "previous", "next"],
        )
        self.assertEqual(recommend_schema["required"], ["operation"])
        self.assertNotIn("query", recommend_schema["properties"])
        self.assertIn("title", recommend_schema["properties"])
        self.assertNotIn("filters", recommend_schema["properties"])
        self.assertNotIn("exclude_filters", recommend_schema["properties"])
        self.assertNotIn("discovery", recommend_schema["properties"])
        self.assertIn("requirements", recommend_schema["properties"])
        self.assertIn("exclusions", recommend_schema["properties"])
        self.assertIn("preferences", recommend_schema["properties"])
        requirement_properties = recommend_schema["properties"]["requirements"]["properties"]
        self.assertIn("languages", requirement_properties)
        self.assertIn("artists", requirement_properties)
        add_schema = next(tool["inputSchema"] for tool in tools["result"]["tools"] if tool["name"] == "add_custom_song")
        self.assertIn("artist", add_schema["properties"])
        self.assertIn("usage_scope", add_schema["properties"])
        self.assertIn("type", add_schema["required"])
        self.assertIn("vocal_gender", add_schema["required"])

    def test_volcengine_tool_file_uses_the_same_function_schema(self):
        path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "docs",
            "volcengine_function_tool.json",
        )
        with open(path, "r", encoding="utf-8") as file:
            self.assertEqual(json.load(file), VOLCENGINE_FUNCTION_TOOL)

    def test_recommend_tool_returns_structured_content(self):
        response = self.server.handle(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "recommend_music",
                    "arguments": {
                        "operation": "recommend",
                        "session_id": "mcp-structured-recommend",
                        "requirements": {
                            "languages": ["中文"],
                            "moods": ["欢乐"],
                            "vocal_genders": ["女声"],
                        },
                    },
                },
            }
        )
        content = response["result"]["structuredContent"]
        self.assertEqual(content["status"], "ok")
        self.assertEqual(len(content["recommendations"]), 1)
        song = content["recommendations"][0]["song"]
        self.assertEqual(song["title"], "今天有风也有糖")
        self.assertEqual(song["vocal_gender"], "女声")
        self.assertEqual(song["creation_type"], "ai_generated")
        self.assertEqual(content["intent_source"], "tool_structured")
        self.assertEqual(content["resolved_intent"]["operation"], "recommend")

    def test_named_artist_missing_returns_entity_no_match(self):
        response = self.server.handle(
            {
                "jsonrpc": "2.0",
                "id": 31,
                "method": "tools/call",
                "params": {
                    "name": "recommend_music",
                    "arguments": {
                        "operation": "recommend",
                        "session_id": "mcp-artist-missing",
                        "requirements": {"artists": ["周杰伦"]},
                    },
                },
            }
        )
        content = response["result"]["structuredContent"]
        self.assertEqual(content["status"], "no_match")
        self.assertEqual(content["message"], "曲库没有该歌曲")
        self.assertEqual(content["reason_code"], "entity_not_found")

    def test_structured_title_missing_returns_entity_no_match(self):
        response = self.server.handle(
            {
                "jsonrpc": "2.0",
                "id": 32,
                "method": "tools/call",
                "params": {
                    "name": "recommend_music",
                    "arguments": {
                        "operation": "recommend",
                        "session_id": "mcp-title-missing",
                        "title": "七里香",
                    },
                },
            }
        )
        content = response["result"]["structuredContent"]
        self.assertEqual(content["status"], "no_match")
        self.assertEqual(content["message"], "曲库没有该歌曲")
        self.assertEqual(content["reason_code"], "entity_not_found")

    def test_batch_requests_are_supported(self):
        response = self.server.handle(
            [
                {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                {"jsonrpc": "2.0", "id": 2, "method": "resources/list"},
            ]
        )
        self.assertEqual(len(response), 2)

    def test_add_custom_song_tool(self):
        response = self.server.handle(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "add_custom_song",
                    "arguments": {
                        "id": "custom-mcp-001",
                        "title": "风从旧车站来",
                        "type": "民谣",
                        "creator": "开发者测试项目",
                        "generation_engine": "Suno",
                        "language": "普通话",
                        "genres": ["民谣"],
                        "moods": ["温暖", "怀旧"],
                        "scenes": ["旅行", "归途"],
                        "tempo": "中慢速",
                        "vocal_gender": "男声",
                        "vocal_style": "温暖男声",
                        "duration_seconds": 215,
                        "source_provider": "Suno",
                        "audio_url": "https://cdn.example.com/audio/custom-mcp-001.wav",
                        "commercial_use_confirmed": True,
                    },
                },
            }
        )
        content = response["result"]["structuredContent"]
        self.assertEqual(content["song"]["id"], "custom-mcp-001")
        self.assertEqual(self.server.catalog.categories()["custom_song_count"], 1)

    def test_get_real_song_contains_local_audio_url(self):
        response = self.server.handle(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "get_song", "arguments": {"song_id": "real-ai-002-fengyetang"}},
            }
        )
        song = response["result"]["structuredContent"]
        self.assertEqual(song["usage_scope"], "noncommercial")
        self.assertEqual(song["audio_url"], "/v1/audio/real-ai-002-fengyetang")

    def test_navigation_cycles_and_returns_previous_and_next(self):
        def call(arguments):
            response = self.server.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 20,
                    "method": "tools/call",
                    "params": {"name": "recommend_music", "arguments": arguments},
                }
            )
            return response["result"]["structuredContent"]

        session_id = "mcp-navigation"
        first = call(
            {
                "operation": "recommend",
                "session_id": session_id,
                "requirements": {"languages": ["中文"]},
            }
        )
        first_id = first["recommendations"][0]["song"]["id"]
        second = call(
            {
                "operation": "replace",
                "session_id": session_id,
                "requirements": {"languages": ["中文"]},
            }
        )
        second_id = second["recommendations"][0]["song"]["id"]
        self.assertNotEqual(first_id, second_id)
        third = call(
            {
                "operation": "replace",
                "session_id": session_id,
                "requirements": {"languages": ["中文"]},
            }
        )
        self.assertEqual(third["recommendations"][0]["song"]["id"], first_id)
        self.assertTrue(third["playback"]["cycle_restarted"])
        previous = call({"operation": "previous", "session_id": session_id})
        ready_ids = [song.id for song in self.server.catalog.available_songs(False)]
        current_index = ready_ids.index(first_id)
        self.assertEqual(
            previous["recommendations"][0]["song"]["id"],
            ready_ids[(current_index - 1) % len(ready_ids)],
        )
        following = call({"operation": "next", "session_id": session_id})
        self.assertEqual(following["recommendations"][0]["song"]["id"], first_id)

    def test_mcp_session_history_without_sticky_filter_is_shared_with_rest(self):
        def call(arguments):
            response = self.server.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 22,
                    "method": "tools/call",
                    "params": {"name": "recommend_music", "arguments": arguments},
                }
            )
            return response["result"]["structuredContent"]

        session_id = "mcp-reset-context"
        first = call(
            {
                "operation": "recommend",
                "session_id": session_id,
                "requirements": {
                    "languages": ["中文"],
                    "moods": ["欢乐"],
                    "vocal_genders": ["女声"],
                },
                "reset_session": True,
            }
        )
        changed = call({"operation": "replace", "session_id": session_id})
        self.assertEqual(first["recommendations"][0]["song"]["language_group"], "中文")
        self.assertEqual(first["recommendations"][0]["song"]["vocal_gender"], "女声")
        self.assertEqual(changed["status"], "ok")
        self.assertNotEqual(
            changed["recommendations"][0]["song"]["id"],
            first["recommendations"][0]["song"]["id"],
        )
        self.assertFalse(changed["playback"]["selection_inherited"])

    def test_change_without_playback_context_returns_explainable_no_match(self):
        response = self.server.handle(
            {
                "jsonrpc": "2.0",
                "id": 21,
                "method": "tools/call",
                "params": {
                    "name": "recommend_music",
                    "arguments": {
                        "operation": "replace",
                        "session_id": "mcp-no-context",
                        "requirements": {"languages": ["中文"]},
                    },
                },
            }
        )
        content = response["result"]["structuredContent"]
        self.assertEqual(content["status"], "no_match")
        self.assertEqual(content["reason_code"], "context_required")

    def test_mcp_generates_session_when_first_call_omits_it(self):
        response = self.server.handle(
            {
                "jsonrpc": "2.0",
                "id": 33,
                "method": "tools/call",
                "params": {
                    "name": "recommend_music",
                    "arguments": {
                        "operation": "recommend",
                        "requirements": {"languages": ["中文"]},
                    },
                },
            }
        )
        content = response["result"]["structuredContent"]
        self.assertRegex(content["session_id"], r"^music-[0-9a-f]{32}$")
        self.assertEqual(content["session_id"], content["playback"]["session_id"])


if __name__ == "__main__":
    unittest.main()
