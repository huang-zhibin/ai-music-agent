import json
import os
import unittest
from unittest.mock import patch

from music_agent.function_contract import (
    AGENT_INTENT_FUNCTION_TOOL,
    VOLCENGINE_FUNCTION_TOOL,
    function_call_input_schema,
    semantic_function_call_input_schema,
)
from music_agent.intent_resolver import IntentModelError, IntentResolver


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self):
        return self.payload


def model_response(arguments):
    return {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {
                            "type": "function",
                            "function": {
                                "name": "recommend_music",
                                "arguments": json.dumps(arguments, ensure_ascii=False),
                            },
                        }
                    ]
                }
            }
        ]
    }


class IntentResolverTests(unittest.TestCase):
    def setUp(self):
        self.resolver = IntentResolver()

    def test_semantic_schema_and_execution_schema_have_clear_boundary(self):
        semantic = semantic_function_call_input_schema()
        execution = function_call_input_schema()
        self.assertEqual(semantic["required"], ["operation"])
        self.assertNotIn("session_id", semantic["properties"])
        self.assertNotIn("current_song_id", semantic["properties"])
        self.assertEqual(execution["required"], ["operation"])
        self.assertIn("session_id", execution["properties"])
        self.assertIn("requirements", semantic["properties"])
        self.assertIn("exclusions", semantic["properties"])
        self.assertIn("preferences", semantic["properties"])
        requirement_properties = semantic["properties"]["requirements"]["properties"]
        self.assertIn("languages", requirement_properties)
        self.assertIn("genres", requirement_properties)
        self.assertIn("vocal_genders", requirement_properties)
        self.assertIn("lyric_keywords", requirement_properties)
        self.assertEqual(
            requirement_properties["languages"]["items"], {"type": "string"}
        )
        self.assertNotIn("languages", semantic["properties"])
        self.assertNotIn("exclude_genres", semantic["properties"])
        self.assertNotIn("filters", semantic["properties"])
        self.assertNotIn("exclude_filters", semantic["properties"])
        self.assertNotIn("discovery", semantic["properties"])
        self.assertEqual(
            semantic["properties"]["operation"]["enum"],
            ["recommend", "replace", "previous", "next"],
        )

    def test_agent_and_tool_modes_use_the_exact_same_semantic_schema(self):
        agent = AGENT_INTENT_FUNCTION_TOOL["function"]["parameters"]
        tool = VOLCENGINE_FUNCTION_TOOL["function"]["parameters"]
        self.assertEqual(agent, tool)
        # JSON Schema 中不再使用元数据 title；唯一 title 是真实歌名参数。
        self.assertEqual(
            [key for key in tool["properties"] if key == "title"],
            ["title"],
        )
        self.assertFalse(
            any(
                "title" in schema
                for name, schema in tool["properties"].items()
                if name != "title"
            )
        )

    def test_external_structured_intent_is_not_rewritten(self):
        request = {
            "operation": "recommend",
            "session_id": "external-001",
            "requirements": {"languages": ["中文"], "genres": ["民谣"]},
        }
        with patch.dict(os.environ, {}, clear=True):
            resolved, source = self.resolver.resolve_tool(request)
        self.assertEqual(source, "tool_structured")
        self.assertEqual(resolved["operation"], "recommend")
        self.assertEqual(resolved["session_id"], "external-001")
        self.assertEqual(resolved["requirements"], request["requirements"])
        self.assertEqual(resolved["exclusions"], {})
        self.assertEqual(resolved["preferences"], {})

    def test_legacy_fields_are_only_accepted_at_the_compatibility_boundary(self):
        request = {
            "operation": "play_by_title",
            "session_id": "legacy-title",
            "title": "风从旧车站来",
            "filters": {"languages": ["中文"]},
            "exclude_filters": {"genres": ["电子"]},
            "discovery": "popular",
        }
        resolved, source = self.resolver.resolve_tool(request)
        self.assertEqual(source, "tool_structured")
        self.assertEqual(resolved["operation"], "recommend")
        self.assertEqual(resolved["title"], "风从旧车站来")
        self.assertEqual(resolved["requirements"], {"languages": ["中文"]})
        self.assertEqual(resolved["exclusions"], {"genres": ["电子"]})
        self.assertNotIn("filters", resolved)
        self.assertNotIn("exclude_filters", resolved)
        self.assertEqual(resolved["discovery"], "popular")

    def test_numeric_ranges_are_fully_validated(self):
        invalid = (
            {"duration_seconds": {}},
            {"energy": {"min": "high"}},
            {"valence": {"min": 80, "max": 20}},
            {"popularity": {"median": 50}},
        )
        for index, ranges in enumerate(invalid):
            with self.subTest(ranges=ranges), self.assertRaises(ValueError):
                self.resolver.resolve_tool(
                    {
                        "operation": "recommend",
                        "session_id": "invalid-range-%d" % index,
                        "requirements": {"ranges": ranges},
                    }
                )

    def test_internal_endpoint_requires_configured_model(self):
        request = {"query": "来一首中文民谣", "session_id": "internal-001"}
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(IntentModelError, "尚未配置"):
                self.resolver.resolve_agent(request)

    def test_external_endpoint_rejects_raw_query(self):
        with self.assertRaisesRegex(ValueError, "/v1/agent/recommend_music"):
            self.resolver.resolve_tool(
                {"query": "来一首歌", "session_id": "device-1"}
            )

    def test_internal_endpoint_rejects_structured_intent(self):
        with self.assertRaisesRegex(ValueError, "/v1/function/recommend_music"):
            self.resolver.resolve_agent(
                {"operation": "next", "session_id": "device-1"}
            )

    def test_internal_model_is_forced_to_return_function_call(self):
        captured = {}

        def fake_urlopen(request, timeout):
            captured["url"] = request.full_url
            captured["headers"] = dict(request.header_items())
            captured["body"] = json.loads(request.data.decode("utf-8"))
            captured["timeout"] = timeout
            return FakeResponse(
                model_response(
                    {
                        "operation": "recommend",
                        "requirements": {
                            "languages": ["中文"],
                            "genres": ["民谣"],
                            "lyric_keywords": ["售票口"],
                        },
                        "exclusions": {"moods": ["伤感"]},
                    }
                )
            )

        environment = {
            "MUSIC_AGENT_LLM_BASE_URL": "https://model.example.com/v1",
            "MUSIC_AGENT_LLM_API_KEY": "secret-test-key",
            "MUSIC_AGENT_LLM_MODEL": "intent-model",
            "MUSIC_AGENT_LLM_TIMEOUT_SECONDS": "9",
        }
        with patch.dict(os.environ, environment, clear=True), patch(
            "music_agent.intent_resolver.urlopen", side_effect=fake_urlopen
        ):
            resolved, source = self.resolver.resolve_agent(
                {
                    "query": "来一首歌词里有售票口的中文民谣，不要伤感",
                    "session_id": "internal-001",
                    "reset_session": True,
                }
            )

        self.assertEqual(source, "agent_llm_function_call")
        self.assertEqual(resolved["session_id"], "internal-001")
        self.assertTrue(resolved["reset_session"])
        self.assertEqual(resolved["requirements"]["lyric_keywords"], ["售票口"])
        self.assertEqual(resolved["exclusions"]["moods"], ["伤感"])
        self.assertEqual(captured["url"], "https://model.example.com/v1/chat/completions")
        self.assertEqual(captured["body"]["tool_choice"]["function"]["name"], "recommend_music")
        self.assertEqual(captured["body"]["tools"][0]["function"]["name"], "recommend_music")
        self.assertNotIn(
            "session_id",
            captured["body"]["tools"][0]["function"]["parameters"]["properties"],
        )
        self.assertEqual(captured["timeout"], 9.0)
        self.assertEqual(captured["headers"]["Authorization"], "Bearer secret-test-key")

    def test_session_is_generated_outside_model_and_returned_for_reuse(self):
        captured = {}

        def fake_urlopen(request, timeout):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return FakeResponse(
                model_response(
                    {"operation": "recommend", "requirements": {"languages": ["中文"]}}
                )
            )

        environment = {
            "MUSIC_AGENT_LLM_BASE_URL": "http://127.0.0.1:9999/v1",
            "MUSIC_AGENT_LLM_MODEL": "local-model",
        }
        with patch.dict(os.environ, environment, clear=True), patch(
            "music_agent.intent_resolver.urlopen", side_effect=fake_urlopen
        ):
            resolved, _ = self.resolver.resolve_agent({"query": "来一首中文歌"})

        self.assertRegex(resolved["session_id"], r"^music-[0-9a-f]{32}$")
        self.assertNotIn(
            resolved["session_id"], json.dumps(captured["body"], ensure_ascii=False)
        )

    def test_external_request_can_omit_session_and_agent_generates_one(self):
        resolved, _ = self.resolver.resolve_tool(
            {"operation": "recommend", "requirements": {"languages": ["中文"]}}
        )
        self.assertRegex(resolved["session_id"], r"^music-[0-9a-f]{32}$")

    def test_internal_model_cannot_generate_session_or_state(self):
        environment = {
            "MUSIC_AGENT_LLM_BASE_URL": "http://127.0.0.1:9999/v1",
            "MUSIC_AGENT_LLM_MODEL": "local-model",
        }
        response = FakeResponse(
            model_response(
                {
                    "operation": "next",
                    "session_id": "hallucinated",
                }
            )
        )
        with patch.dict(os.environ, environment, clear=True), patch(
            "music_agent.intent_resolver.urlopen", return_value=response
        ):
            with self.assertRaisesRegex(IntentModelError, "未知字段"):
                self.resolver.resolve_agent({"query": "下一首", "session_id": "real-session"})

    def test_internal_model_requires_actual_tool_call(self):
        environment = {
            "MUSIC_AGENT_LLM_BASE_URL": "http://127.0.0.1:9999/v1",
            "MUSIC_AGENT_LLM_MODEL": "local-model",
        }
        response = FakeResponse({"choices": [{"message": {"content": "下一首"}}]})
        with patch.dict(os.environ, environment, clear=True), patch(
            "music_agent.intent_resolver.urlopen", return_value=response
        ):
            with self.assertRaisesRegex(IntentModelError, "没有返回有效"):
                self.resolver.resolve_agent({"query": "下一首", "session_id": "real-session"})

    def test_internal_model_retries_one_invalid_function_call_response(self):
        environment = {
            "MUSIC_AGENT_LLM_BASE_URL": "http://127.0.0.1:9999/v1",
            "MUSIC_AGENT_LLM_MODEL": "local-model",
        }
        responses = [
            FakeResponse({"choices": [{"message": {"content": "我来推荐歌曲"}}]}),
            FakeResponse(model_response({"operation": "next"})),
        ]
        with patch.dict(os.environ, environment, clear=True), patch(
            "music_agent.intent_resolver.urlopen", side_effect=responses
        ) as mocked:
            resolved, _ = self.resolver.resolve_agent(
                {"query": "下一首", "session_id": "retry-session"}
            )

        self.assertEqual(resolved["operation"], "next")
        self.assertEqual(resolved["session_id"], "retry-session")
        self.assertEqual(mocked.call_count, 2)


if __name__ == "__main__":
    unittest.main()
