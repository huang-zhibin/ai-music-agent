import json
import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from music_agent.api import make_server, validate_runtime_config
from music_agent.catalog import Catalog


class FakeIntentModelResponse:
    def __init__(self, arguments):
        self.body = json.dumps(
            {
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "recommend_music",
                                        "arguments": json.dumps(arguments, ensure_ascii=False),
                                    }
                                }
                            ]
                        }
                    }
                ]
            },
            ensure_ascii=False,
        ).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self):
        return self.body


def custom_song_payload():
    return {
        "id": "custom-api-001",
        "title": "今天有风也有糖",
        "type": "欢乐",
        "creator": "开发者测试项目",
        "generation_engine": "Suno",
        "language": "普通话",
        "genres": ["流行", "原声"],
        "moods": ["欢乐", "轻快"],
        "scenes": ["早晨", "通勤"],
        "tempo": "中快速",
        "energy": 76,
        "valence": 91,
        "vocal_gender": "女声",
        "vocal_style": "明亮女声",
        "duration_seconds": 205,
        "source_provider": "Suno",
        "audio_url": "https://cdn.example.com/audio/custom-api-001.wav",
        "commercial_use_confirmed": True,
    }


class APITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.pop("MUSIC_AGENT_API_KEY", None)
        cls.original_signing_key = os.environ.get("MUSIC_AGENT_AUDIO_SIGNING_KEY")
        cls.original_public_base_url = os.environ.get("MUSIC_AGENT_PUBLIC_BASE_URL")
        os.environ["MUSIC_AGENT_AUDIO_SIGNING_KEY"] = "test-audio-signing-key"
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.custom_path = os.path.join(cls.temp_dir.name, "custom_songs.json")
        cls.server = make_server("127.0.0.1", 0, custom_catalog_path=cls.custom_path)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = "http://127.0.0.1:%d" % cls.server.server_address[1]
        os.environ["MUSIC_AGENT_PUBLIC_BASE_URL"] = cls.base_url

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        cls.temp_dir.cleanup()
        if cls.original_signing_key is None:
            os.environ.pop("MUSIC_AGENT_AUDIO_SIGNING_KEY", None)
        else:
            os.environ["MUSIC_AGENT_AUDIO_SIGNING_KEY"] = cls.original_signing_key
        if cls.original_public_base_url is None:
            os.environ.pop("MUSIC_AGENT_PUBLIC_BASE_URL", None)
        else:
            os.environ["MUSIC_AGENT_PUBLIC_BASE_URL"] = cls.original_public_base_url

    def get_json(self, path):
        with urlopen(self.base_url + path, timeout=2) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def test_health_and_categories(self):
        status, health = self.get_json("/health")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(health["songs"], 30)
        status, categories = self.get_json("/v1/categories")
        self.assertEqual(status, 200)
        self.assertIn("民谣", categories["genres"])
        self.assertIn("欢乐", categories["types"])
        self.assertIn("女声", categories["vocal_genders"])
        self.assertEqual(categories["real_song_count"], 3)
        self.assertGreaterEqual(categories["ready_song_count"], 3)

    def test_web_demo_and_assets_are_served_without_embedding_secrets(self):
        for path, expected_type, expected_text in (
            ("/demo", "text/html", "Agent / 工具模式测试台"),
            ("/demo/styles.css", "text/css", ".chat-card"),
            ("/demo/app.js", "text/javascript", "/v1/demo/chat"),
            ("/demo/music-agent.svg", "image/svg+xml", "#d4ff48"),
            ("/demo/function-tool.json", "application/json", "recommend_music"),
            ("/demo/admission-schema.json", "application/json", "human_confirmation_fields"),
        ):
            with urlopen(self.base_url + path, timeout=2) as response:
                body = response.read().decode("utf-8")
                self.assertEqual(response.status, 200)
                self.assertIn(expected_type, response.headers["Content-Type"])
                self.assertIn(expected_text, body)
                self.assertNotIn("secret-test-key", body)
        with urlopen(self.base_url + "/demo", timeout=2) as response:
            self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])

    def test_batch_upload_api_requires_review_before_formal_admission(self):
        def analyze(path):
            return {
                "audio": {"duration_seconds": 181.0, "bpm": 108, "beat_confidence": 0.9},
                "candidate_metadata": {
                    "has_vocal": True,
                    "voice_probability": 0.95,
                    "vocal_timbre": "女声",
                    "vocal_timbre_confidence": 0.92,
                    "genres": [{"label": "Pop", "score": 0.7}],
                    "moods_themes": [{"label": "happy", "score": 0.6}],
                    "instruments": [],
                },
            }

        self.server.admission._analyzer = analyze
        metadata = {
            "id": "api-batch-upload-001",
            "title": "批量接口测试歌曲",
            "artist": "AI测试女声",
            "type": "欢乐",
            "creator": "API 测试项目",
            "generation_engine": "Suno",
            "language": "普通话",
            "region": "AI原创",
            "genres": ["流行"],
            "moods": ["欢乐"],
            "scenes": ["通勤"],
            "tempo": "中速",
            "energy": 70,
            "valence": 80,
            "vocal_gender": "女声",
            "vocal_style": "清亮",
            "duration_seconds": 181,
            "topics": ["测试"],
            "source_provider": "Suno",
            "lyrics": "这是批量接口测试歌词",
        }
        boundary = "----MusicAgentBoundaryForTest"
        parts = []
        parts.append(
            ("--%s\r\nContent-Disposition: form-data; name=\"files\"; filename=\"batch-test.mp3\"\r\n"
             "Content-Type: audio/mpeg\r\n\r\n" % boundary).encode("utf-8")
            + b"ID3-fake-test-audio"
            + b"\r\n"
        )
        options = json.dumps(
            {"initial_metadata": [metadata], "use_ai": False, "use_server_default": True},
            ensure_ascii=False,
        ).encode("utf-8")
        parts.append(
            ("--%s\r\nContent-Disposition: form-data; name=\"options\"\r\n\r\n" % boundary).encode("utf-8")
            + options
            + b"\r\n"
        )
        parts.append(("--%s--\r\n" % boundary).encode("utf-8"))
        request = Request(
            self.base_url + "/v1/admissions/batches",
            data=b"".join(parts),
            headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            self.assertEqual(response.status, 202)
            batch = json.loads(response.read().decode("utf-8"))
        self.assertIsNone(self.server.catalog.get(metadata["id"]))
        for _ in range(50):
            _, batch = self.get_json("/v1/admissions/batches/" + batch["batch_id"])
            if batch["status"] not in {"queued", "analyzing"}:
                break
            time.sleep(0.02)
        self.assertEqual(batch["status"], "review_required")

        def post_json(path, body):
            req = Request(
                self.base_url + path,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req, timeout=2) as response:
                return json.loads(response.read().decode("utf-8"))

        validated = post_json("/v1/admissions/batches/%s/validate" % batch["batch_id"], {})
        self.assertTrue(validated["tracks"][0]["validation"]["valid"])
        self.assertIsNone(self.server.catalog.get(metadata["id"]))
        admitted = post_json(
            "/v1/admissions/batches/%s/confirm" % batch["batch_id"],
            {
                "confirmation": {
                    "ai_original": True,
                    "metadata_reviewed": True,
                    "rights_confirmed": True,
                    "usage_scope": "noncommercial",
                }
            },
        )
        self.assertEqual(admitted["status"], "admitted")
        self.assertIsNotNone(self.server.catalog.get(metadata["id"]))

    def test_direct_upload_api_accepts_binary_audio_and_metadata_without_model(self):
        original_probe = self.server.admission._duration_probe
        self.server.admission._duration_probe = lambda path: 167.6
        try:
            metadata = {
                "title": "Direct Upload Song",
                "type": "sad",
                "language": "English",
                "vocal_gender": "male",
                "genres": ["acoustic"],
                "moods": ["sad"],
                "ai_original": True,
                "rights_confirmed": True,
            }
            boundary = "----MusicDirectUploadBoundary"
            body = (
                ("--%s\r\nContent-Disposition: form-data; name=\"audio\"; filename=\"direct.mp3\"\r\n"
                 "Content-Type: audio/mpeg\r\n\r\n" % boundary).encode("utf-8")
                + b"ID3-direct-api-audio"
                + ("\r\n--%s\r\nContent-Disposition: form-data; name=\"metadata\"\r\n"
                   "Content-Type: application/json\r\n\r\n" % boundary).encode("utf-8")
                + json.dumps(metadata, ensure_ascii=False).encode("utf-8")
                + ("\r\n--%s--\r\n" % boundary).encode("utf-8")
            )
            request = Request(
                self.base_url + "/v1/songs/upload",
                data=body,
                headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary},
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))
                self.assertEqual(response.status, 201)
            self.assertEqual(payload["message"], "歌曲已上传并正式入库")
            self.assertEqual(payload["song"]["language"], "英语")
            self.assertEqual(payload["song"]["vocal_gender"], "男声")
            self.assertEqual(payload["song"]["duration_seconds"], 168)
            self.assertEqual(payload["song"]["generation_engine"], "未记录")
        finally:
            self.server.admission._duration_probe = original_probe

    def test_direct_upload_rejects_base64_json(self):
        request = Request(
            self.base_url + "/v1/songs/upload",
            data=json.dumps({"audio_base64": "SUQz", "metadata": {}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as raised:
            urlopen(request, timeout=2)
        self.assertEqual(raised.exception.code, 400)
        error = json.loads(raised.exception.read().decode("utf-8"))
        self.assertIn("不支持 Base64", error["error"]["message"])

    def test_web_demo_agent_and_tool_routes(self):
        def call(body):
            request = Request(
                self.base_url + "/v1/demo/chat",
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                return json.loads(response.read().decode("utf-8"))

        model_config = {
            "base_url": "https://model.example.com/v1",
            "model": "demo-model",
            "api_key": "test-demo-model-key",
            "timeout_seconds": 10,
        }
        intent = {
            "operation": "recommend",
            "requirements": {
                "languages": ["中文"],
                "moods": ["欢乐"],
                "vocal_genders": ["女声"],
            },
        }
        with patch(
            "music_agent.intent_resolver.urlopen",
            return_value=FakeIntentModelResponse(intent),
        ) as model_call:
            agent = call({
                "mode": "agent",
                "query": "推荐一首欢乐的中文女声歌曲",
                "session_id": "demo-agent",
                "use_server_default": False,
                "model_config": model_config,
            })
        self.assertEqual(model_call.call_count, 1)
        self.assertEqual(agent["status"], "ok")
        self.assertEqual(agent["song"]["title"], "今天有风也有糖")
        self.assertEqual(agent["intent_source"], "agent_llm_function_call")
        self.assertEqual(agent["demo"]["processor"], "agent_llm")
        self.assertTrue(agent["demo"]["model_called"])
        self.assertFalse(agent["demo"]["using_server_default"])
        self.assertNotIn("test-demo-model-key", json.dumps(agent, ensure_ascii=False))

        with patch("music_agent.intent_resolver.urlopen") as model_call:
            tool = call({
                "mode": "tool",
                "intent": intent,
                "session_id": "demo-tool",
            })
        model_call.assert_not_called()
        self.assertEqual(tool["status"], "ok")
        self.assertEqual(tool["song"]["title"], "今天有风也有糖")
        self.assertEqual(tool["intent_source"], "tool_structured")
        self.assertEqual(tool["demo"]["processor"], "structured_executor")
        self.assertFalse(tool["demo"]["model_called"])
        self.assertFalse(tool["demo"]["function_call"]["automatic"])
        self.assertEqual(tool["demo"]["function_call"]["injected_by"], "external_agent")
        self.assertEqual(tool["demo"]["function_call"]["name"], "recommend_music")
        self.assertEqual(tool["demo"]["function_call"]["schema_url"], "/demo/function-tool.json")
        self.assertEqual(agent["resolved_intent"], tool["resolved_intent"])

    def test_web_demo_rejects_insecure_or_incomplete_model_configuration(self):
        bodies = (
            {
                "mode": "agent",
                "query": "推荐一首歌",
                "use_server_default": False,
                "model_config": {"base_url": "http://127.0.0.1:9999/v1", "model": "local"},
            },
            {
                "mode": "agent",
                "query": "推荐一首歌",
                "use_server_default": False,
            },
        )
        for body in bodies:
            request = Request(
                self.base_url + "/v1/demo/chat",
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as context:
                urlopen(request, timeout=2)
            self.assertEqual(context.exception.code, 400)

    def test_real_song_audio_supports_range_requests(self):
        status, song = self.get_json("/v1/songs/real-ai-001-jiuchezhan")
        self.assertEqual(status, 200)
        self.assertEqual(song["title"], "风从旧车站来")
        self.assertEqual(song["type"], "民谣")
        self.assertEqual(song["vocal_gender"], "男声")
        self.assertEqual(song["audio_url"], "/v1/audio/real-ai-001-jiuchezhan")
        request = Request(
            self.base_url + song["audio_url"],
            headers={"Range": "bytes=0-99"},
            method="GET",
        )
        with urlopen(request, timeout=2) as response:
            body = response.read()
            self.assertEqual(response.status, 206)
            self.assertEqual(len(body), 100)
            self.assertEqual(response.headers["Content-Type"], "audio/mpeg")
            self.assertTrue(response.headers["Content-Range"].startswith("bytes 0-99/"))

    def test_recommend_endpoint(self):
        request = Request(
            self.base_url + "/v1/recommend",
            data=json.dumps({"query": "推荐一首中文男声民谣"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["recommendations"]), 1)
        self.assertEqual(payload["recommendations"][0]["song"]["title"], "风从旧车站来")

    def test_hardware_function_returns_compact_song_and_signed_audio(self):
        request = Request(
            self.base_url + "/v1/function/recommend_music",
            data=json.dumps(
                {
                    "operation": "recommend",
                    "session_id": "external-english-female",
                    "requirements": {
                        "languages": ["英语"],
                        "moods": ["快乐"],
                        "vocal_genders": ["女声"],
                    },
                },
                ensure_ascii=False,
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["action"], "play_music")
        self.assertEqual(payload["message"], "开始播放音乐")
        self.assertEqual(payload["song"]["title"], "A Pocket Full of Morning")
        self.assertEqual(payload["song"]["language"], "英语")
        self.assertEqual(payload["song"]["vocal_gender"], "女声")
        self.assertEqual(payload["intent_source"], "tool_structured")
        self.assertIn("/v1/public/audio/real-ai-003-pocket-morning?", payload["song"]["audio_url"])
        self.assertNotIn("lyrics", payload["song"])

        audio_request = Request(payload["song"]["audio_url"], headers={"Range": "bytes=0-63"})
        with urlopen(audio_request, timeout=2) as audio_response:
            self.assertEqual(audio_response.status, 206)
            self.assertEqual(len(audio_response.read()), 64)

        with self.assertRaises(HTTPError) as context:
            urlopen(payload["song"]["audio_url"] + "0", timeout=2)
        self.assertEqual(context.exception.code, 403)

    def test_structured_function_call_is_the_authoritative_hardware_contract(self):
        def call(body):
            request = Request(
                self.base_url + "/v1/function/recommend_music",
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                return json.loads(response.read().decode("utf-8"))

        recommended = call(
            {
                "operation": "recommend",
                "session_id": "structured-recommend",
                "requirements": {
                    "languages": ["中文"],
                    "moods": ["欢乐"],
                    "vocal_genders": ["女声"],
                },
                "exclusions": {"genres": ["电子"]},
            }
        )
        self.assertEqual(recommended["status"], "ok")
        self.assertEqual(recommended["song"]["title"], "今天有风也有糖")
        self.assertEqual(recommended["playback"]["operation"], "recommend")
        self.assertEqual(recommended["intent_source"], "tool_structured")
        self.assertEqual(recommended["resolved_intent"]["operation"], "recommend")
        self.assertEqual(
            recommended["resolved_intent"]["requirements"]["languages"], ["中文"]
        )
        self.assertEqual(
            recommended["resolved_intent"]["exclusions"]["genres"], ["电子"]
        )
        self.assertNotIn("session_id", recommended["resolved_intent"])

        missing = call(
            {
                "operation": "recommend",
                "session_id": "structured-title-missing",
                "title": "七里香",
            }
        )
        self.assertEqual(missing["status"], "no_match")
        self.assertEqual(missing["action"], "none")
        self.assertEqual(missing["message"], "曲库没有该歌曲")
        self.assertEqual(missing["reason_code"], "entity_not_found")
        self.assertIsNone(missing["song"])

        matched = call(
            {
                "operation": "recommend",
                "session_id": "structured-title-matched",
                "title": "风从旧车站来",
            }
        )
        self.assertEqual(matched["status"], "ok")
        self.assertEqual(matched["song"]["title"], "风从旧车站来")
        self.assertEqual(matched["playback"]["operation"], "recommend")

    def test_agent_generates_session_then_client_reuses_it_for_navigation(self):
        def call(body, headers=None):
            request_headers = {"Content-Type": "application/json"}
            request_headers.update(headers or {})
            request = Request(
                self.base_url + "/v1/function/recommend_music",
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers=request_headers,
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                return json.loads(response.read().decode("utf-8"))

        first = call(
            {"operation": "recommend", "requirements": {"languages": ["中文"]}}
        )
        session_id = first["session_id"]
        self.assertRegex(session_id, r"^music-[0-9a-f]{32}$")
        self.assertEqual(session_id, first["playback"]["session_id"])

        following = call(
            {
                "operation": "next",
                "session_id": session_id,
                "requirements": {"languages": ["中文"]},
            }
        )
        self.assertEqual(following["session_id"], session_id)
        self.assertNotEqual(following["song"]["id"], first["song"]["id"])

        header_session = call(
            {"operation": "recommend", "requirements": {"languages": ["中文"]}},
            {"X-Session-ID": "device-header-session"},
        )
        self.assertEqual(header_session["session_id"], "device-header-session")
        self.assertEqual(
            header_session["playback"]["session_id"], "device-header-session"
        )

    def test_internal_model_function_call_and_query_use_the_same_executor(self):
        body = {
            "query": "来一首歌词里有售票口的中文男声民谣",
            "session_id": "api-internal-model",
            "reset_session": True,
        }
        request = Request(
            self.base_url + "/v1/agent/recommend_music",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        environment = {
            "MUSIC_AGENT_LLM_BASE_URL": "http://model.example.com/v1",
            "MUSIC_AGENT_LLM_MODEL": "intent-model",
        }
        model_arguments = {
            "operation": "recommend",
            "requirements": {
                "languages": ["中文"],
                "genres": ["民谣"],
                "vocal_genders": ["男声"],
                "lyric_keywords": ["售票口"],
            },
        }
        with patch.dict(os.environ, environment, clear=False), patch(
            "music_agent.intent_resolver.urlopen",
            return_value=FakeIntentModelResponse(model_arguments),
        ):
            with urlopen(request, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["song"]["title"], "风从旧车站来")
        self.assertEqual(payload["intent_source"], "agent_llm_function_call")
        self.assertEqual(payload["playback"]["session_id"], "api-internal-model")
        self.assertEqual(
            payload["resolved_intent"]["requirements"]["lyric_keywords"], ["售票口"]
        )

    def test_internal_query_and_external_intent_produce_the_same_result(self):
        model_arguments = {
            "operation": "recommend",
            "requirements": {
                "languages": ["英语"],
                "moods": ["快乐"],
                "vocal_genders": ["女声"],
            },
        }

        def call(path, body):
            request = Request(
                self.base_url + path,
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                return json.loads(response.read().decode("utf-8"))

        environment = {
            "MUSIC_AGENT_LLM_BASE_URL": "http://model.example.com/v1",
            "MUSIC_AGENT_LLM_MODEL": "intent-model",
        }
        with patch.dict(os.environ, environment, clear=False), patch(
            "music_agent.intent_resolver.urlopen",
            return_value=FakeIntentModelResponse(model_arguments),
        ):
            internal = call(
                "/v1/agent/recommend_music",
                {
                    "query": "推荐一首快乐的英语女声歌曲",
                    "session_id": "equivalent-internal",
                },
            )
        external = call(
            "/v1/function/recommend_music",
            {
                **model_arguments,
                "session_id": "equivalent-external",
            },
        )
        self.assertEqual(internal["song"]["id"], external["song"]["id"])
        self.assertEqual(internal["resolved_intent"], external["resolved_intent"])
        self.assertEqual(internal["intent_source"], "agent_llm_function_call")
        self.assertEqual(external["intent_source"], "tool_structured")

    def test_internal_and_external_endpoints_reject_the_wrong_input_shape(self):
        cases = (
            (
                "/v1/function/recommend_music",
                {"query": "推荐一首中文歌", "session_id": "wrong-external"},
                "/v1/agent/recommend_music",
            ),
            (
                "/v1/agent/recommend_music",
                {"operation": "next", "session_id": "wrong-internal"},
                "/v1/function/recommend_music",
            ),
        )
        for path, body, expected in cases:
            request = Request(
                self.base_url + path,
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as context:
                urlopen(request, timeout=2)
            self.assertEqual(context.exception.code, 400)
            error = json.loads(context.exception.read().decode("utf-8"))
            self.assertIn(expected, error["error"]["message"])

    def test_internal_endpoint_without_model_returns_502(self):
        request = Request(
            self.base_url + "/v1/agent/recommend_music",
            data=json.dumps(
                {"query": "推荐一首中文歌", "session_id": "no-model"},
                ensure_ascii=False,
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        blank_model = {
            "MUSIC_AGENT_LLM_BASE_URL": "",
            "MUSIC_AGENT_LLM_MODEL": "",
            "MUSIC_AGENT_LLM_API_KEY": "",
        }
        with patch.dict(os.environ, blank_model, clear=False):
            with self.assertRaises(HTTPError) as context:
                urlopen(request, timeout=2)
        self.assertEqual(context.exception.code, 502)
        error = json.loads(context.exception.read().decode("utf-8"))
        self.assertEqual(error["error"]["code"], "intent_model_error")

    def test_structured_function_call_rejects_invalid_model_output(self):
        invalid_bodies = (
            {"operation": "recommend", "session_id": "unknown-field", "mood": "快乐"},
            {"operation": "recommend", "requirements": {"languages": "中文"}},
            {
                "operation": "recommend",
                "session_id": "duplicate-fields",
                "languages": ["中文"],
                "requirements": {"languages": ["中文"]},
            },
            {
                "operation": "next",
                "session_id": "title-on-navigation",
                "title": "风从旧车站来",
            },
        )
        for body in invalid_bodies:
            request = Request(
                self.base_url + "/v1/function/recommend_music",
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as context:
                urlopen(request, timeout=2)
            self.assertEqual(context.exception.code, 400, body)

    def test_hardware_function_preserves_strict_no_match(self):
        request = Request(
            self.base_url + "/v1/function/recommend_music",
            data=json.dumps(
                {
                    "operation": "recommend",
                    "session_id": "external-no-match",
                    "requirements": {
                        "languages": ["英语"],
                        "moods": ["快乐"],
                        "vocal_genders": ["男声"],
                    },
                },
                ensure_ascii=False,
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(payload["status"], "no_match")
        self.assertEqual(payload["action"], "none")
        self.assertEqual(payload["message"], "没有对应歌曲，请重新换一首歌")
        self.assertIsNone(payload["song"])

    def test_hardware_function_does_not_fallback_for_named_artist(self):
        request = Request(
            self.base_url + "/v1/function/recommend_music",
            data=json.dumps(
                {
                    "operation": "recommend",
                    "session_id": "artist-test",
                    "requirements": {"artists": ["周杰伦"]},
                },
                ensure_ascii=False,
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(payload["status"], "no_match")
        self.assertEqual(payload["action"], "none")
        self.assertEqual(payload["message"], "曲库没有该歌曲")
        self.assertEqual(payload["reason_code"], "entity_not_found")
        self.assertIsNone(payload["song"])

    def test_hardware_function_navigation_cycles_by_catalog_order(self):
        session_id = "navigation-test-session"

        def call(body):
            request = Request(
                self.base_url + "/v1/function/recommend_music",
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                return json.loads(response.read().decode("utf-8"))

        first = call(
            {
                "operation": "recommend",
                "session_id": session_id,
                "requirements": {"languages": ["中文"]},
            }
        )
        self.assertEqual(first["status"], "ok")
        first_id = first["song"]["id"]
        sequence = [first_id]
        chinese_ready_count = sum(
            song.asset_status == "ready" and song.language_group == "中文"
            for song in self.server.catalog.songs
        )
        for _ in range(chinese_ready_count - 1):
            changed = call(
                {
                    "operation": "replace",
                    "session_id": session_id,
                    "current_song_id": sequence[-1],
                    "requirements": {"languages": ["中文"]},
                }
            )
            self.assertEqual(changed["status"], "ok")
            self.assertNotIn(changed["song"]["id"], sequence)
            self.assertEqual(changed["playback"]["operation"], "replace")
            sequence.append(changed["song"]["id"])

        # 所有中文候选播放完后开始下一轮，但绝不重复当前曲。
        cycled = call(
            {
                "operation": "replace",
                "session_id": session_id,
                "current_song_id": sequence[-1],
                "requirements": {"languages": ["中文"]},
            }
        )
        self.assertEqual(cycled["status"], "ok")
        self.assertNotEqual(cycled["song"]["id"], sequence[-1])
        self.assertEqual(cycled["song"]["id"], first_id)
        self.assertEqual(cycled["playback"]["navigation_mode"], "catalog_circular")

        previous = call({"operation": "previous", "session_id": session_id})
        self.assertEqual(previous["status"], "ok")
        ready_ids = [song.id for song in self.server.catalog.available_songs(False)]
        current_index = ready_ids.index(cycled["song"]["id"])
        self.assertEqual(previous["song"]["id"], ready_ids[(current_index - 1) % len(ready_ids)])
        self.assertTrue(previous["playback"]["has_next"])

        following = call({"operation": "next", "session_id": session_id})
        self.assertEqual(following["status"], "ok")
        self.assertEqual(following["song"]["id"], cycled["song"]["id"])
        self.assertEqual(following["playback"]["operation"], "next")

        no_previous = call({"operation": "previous", "session_id": "new-navigation-session"})
        self.assertEqual(no_previous["status"], "no_match")
        self.assertIsNone(no_previous["song"])
        self.assertEqual(no_previous["reason_code"], "context_required")

    def test_hardware_function_requires_context_for_change_and_rejects_song_as_session(self):
        request = Request(
            self.base_url + "/v1/function/recommend_music",
            data=json.dumps(
                {
                    "operation": "replace",
                    "session_id": "external-no-context",
                    "requirements": {"languages": ["中文"]},
                },
                ensure_ascii=False,
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(payload["status"], "no_match")
        self.assertEqual(payload["reason_code"], "context_required")

        invalid_session = Request(
            self.base_url + "/v1/function/recommend_music",
            data=json.dumps(
                {
                    "operation": "replace",
                    "session_id": "real-ai-001-jiuchezhan",
                    "requirements": {"languages": ["中文"]},
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as context:
            urlopen(invalid_session, timeout=2)
        self.assertEqual(context.exception.code, 400)
        error = json.loads(context.exception.read().decode("utf-8"))
        self.assertIn("不能使用歌曲 id", error["error"]["message"])

    def test_invalid_json_reports_line_and_column_for_missing_comma(self):
        # 对应 Postman 中 session_id 行末漏写逗号的真实错误请求。
        invalid_body = b'''{
  "query": "change song",
  "session_id": "test001"
  "current_song_id": "real-ai-001-jiuchezhan"
}'''
        request = Request(
            self.base_url + "/v1/function/recommend_music",
            data=invalid_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as context:
            urlopen(request, timeout=2)
        self.assertEqual(context.exception.code, 400)
        payload = json.loads(context.exception.read().decode("utf-8"))
        message = payload["error"]["message"]
        self.assertIn("第4行", message)
        self.assertIn("逗号", message)

    def test_next_then_previous_requires_latest_current_song_and_returns_original(self):
        session_id = "screenshot-next-previous-regression"

        def call(body):
            request = Request(
                self.base_url + "/v1/function/recommend_music",
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                return json.loads(response.read().decode("utf-8"))

        first = call({"operation": "recommend", "session_id": session_id})
        first_id = first["song"]["id"]
        following = call(
            {
                "operation": "next",
                "session_id": session_id,
                "current_song_id": first_id,
            }
        )
        following_id = following["song"]["id"]
        self.assertNotEqual(following_id, first_id)

        # 完全复现截图：下一首已经变化，但上一首仍传旧 current_song_id。
        stale_previous = call(
            {
                "operation": "previous",
                "session_id": session_id,
                "current_song_id": first_id,
            }
        )
        self.assertEqual(stale_previous["status"], "no_match")
        self.assertEqual(stale_previous["reason_code"], "stale_current_song")
        self.assertEqual(stale_previous["expected_current_song_id"], following_id)

        previous = call(
            {
                "operation": "previous",
                "session_id": session_id,
                "current_song_id": following_id,
            }
        )
        self.assertEqual(previous["status"], "ok")
        self.assertEqual(previous["song"]["id"], first_id)

    def test_session_id_only_remembers_current_history_for_next_and_previous(self):
        session_id = "session-only-navigation"

        def call(operation):
            request = Request(
                self.base_url + "/v1/function/recommend_music",
                data=json.dumps(
                    {"operation": operation, "session_id": session_id},
                    ensure_ascii=False,
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                return json.loads(response.read().decode("utf-8"))

        first = call("recommend")
        following = call("next")
        previous = call("previous")
        self.assertNotEqual(following["song"]["id"], first["song"]["id"])
        self.assertEqual(previous["song"]["id"], first["song"]["id"])

    def test_function_session_history_without_sticky_filter_context(self):
        session_id = "api-reset-and-context"

        def call(body):
            request = Request(
                self.base_url + "/v1/function/recommend_music",
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=2) as response:
                return json.loads(response.read().decode("utf-8"))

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
        self.assertEqual(first["song"]["language"], "普通话")
        self.assertEqual(first["song"]["vocal_gender"], "女声")
        self.assertEqual(changed["status"], "ok")
        self.assertNotEqual(changed["song"]["id"], first["song"]["id"])
        self.assertFalse(changed["playback"]["selection_inherited"])
        previous = call({"operation": "previous", "session_id": session_id})
        self.assertEqual(previous["song"]["id"], first["song"]["id"])

    def test_hardware_function_requires_configured_api_key(self):
        body = json.dumps(
            {
                "operation": "recommend",
                "session_id": "auth-test",
                "requirements": {
                    "languages": ["中文"],
                    "vocal_genders": ["男声"],
                    "genres": ["民谣"],
                },
            },
            ensure_ascii=False,
        ).encode("utf-8")
        with patch.dict(os.environ, {"MUSIC_AGENT_API_KEY": "hardware-test-key"}, clear=False):
            unauthorized = Request(
                self.base_url + "/v1/function/recommend_music",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as context:
                urlopen(unauthorized, timeout=2)
            self.assertEqual(context.exception.code, 401)

            authorized = Request(
                self.base_url + "/v1/function/recommend_music",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer hardware-test-key",
                },
                method="POST",
            )
            with urlopen(authorized, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(payload["status"], "ok")
            self.assertEqual(payload["song"]["title"], "风从旧车站来")

    def test_signed_audio_rejects_expired_url(self):
        path = "/v1/public/audio/real-ai-001-jiuchezhan?expires=1&signature=invalid"
        with self.assertRaises(HTTPError) as context:
            urlopen(self.base_url + path, timeout=2)
        self.assertEqual(context.exception.code, 403)

    def test_add_custom_song_and_persist(self):
        request = Request(
            self.base_url + "/v1/songs",
            data=json.dumps(custom_song_payload()).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(response.status, 201)
        self.assertEqual(payload["song"]["asset_status"], "ready")
        self.assertTrue(payload["song"]["custom_added"])

        reloaded = Catalog.load(custom_path=self.custom_path)
        stored = reloaded.get("custom-api-001")
        self.assertIsNotNone(stored)
        self.assertEqual(stored.audio_url, "https://cdn.example.com/audio/custom-api-001.wav")

    def test_add_custom_song_rejects_unconfirmed_rights(self):
        payload = custom_song_payload()
        payload["id"] = "custom-api-unconfirmed"
        payload["commercial_use_confirmed"] = False
        request = Request(
            self.base_url + "/v1/songs",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as context:
            urlopen(request, timeout=2)
        self.assertEqual(context.exception.code, 400)


class ProductionConfigTests(unittest.TestCase):
    def test_production_requires_security_configuration(self):
        with patch.dict(os.environ, {"MUSIC_AGENT_PRODUCTION": "true"}, clear=True):
            with self.assertRaises(RuntimeError):
                validate_runtime_config()

    def test_production_accepts_https_and_explicit_cors(self):
        environment = {
            "MUSIC_AGENT_PRODUCTION": "true",
            "MUSIC_AGENT_API_KEY": "api-key",
            "MUSIC_AGENT_AUDIO_SIGNING_KEY": "signing-key",
            "MUSIC_AGENT_PUBLIC_BASE_URL": "https://music.example.com",
            "MUSIC_AGENT_CORS_ORIGIN": "https://console.example.com",
        }
        with patch.dict(os.environ, environment, clear=True):
            validate_runtime_config()


if __name__ == "__main__":
    unittest.main()
