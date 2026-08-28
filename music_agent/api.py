from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import os
import re
import time
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote, unquote, urlparse

from .catalog import Catalog, CatalogConflictError
from .admission import (
    MAX_UPLOAD_FILE_BYTES,
    MAX_UPLOAD_BATCH_BYTES,
    AdmissionConflictError,
    AdmissionNotFoundError,
    AdmissionService,
    admission_schema,
)
from .function_contract import AGENT_INTENT_FUNCTION_TOOL, semantic_intent_from_execution
from .intent_resolver import IntentModelError, IntentResolver
from .playback import PlaybackCoordinator
from .recommender import RecommendationEngine


MAX_BODY_BYTES = 1024 * 1024
DEMO_ASSET_ROOT = Path(__file__).resolve().parent / "web"
DEMO_ASSETS = {
    "/demo": ("index.html", "text/html; charset=utf-8"),
    "/demo/": ("index.html", "text/html; charset=utf-8"),
    "/demo/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/demo/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/demo/music-agent.svg": ("music-agent.svg", "image/svg+xml"),
}


class MusicAPIHandler(BaseHTTPRequestHandler):
    server_version = "AIMusicAgent/0.11.0"

    @property
    def catalog(self) -> Catalog:
        return self.server.catalog  # type: ignore[attr-defined]

    @property
    def engine(self) -> RecommendationEngine:
        return self.server.engine  # type: ignore[attr-defined]

    @property
    def playback(self) -> PlaybackCoordinator:
        return self.server.playback  # type: ignore[attr-defined]

    @property
    def intent_resolver(self) -> IntentResolver:
        return self.server.intent_resolver  # type: ignore[attr-defined]

    @property
    def admission(self) -> AdmissionService:
        return self.server.admission  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:
        # 使用 stderr，不把日志混入返回数据。
        super().log_message(fmt, *args)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        try:
            parsed = urlparse(self.path)
            if parsed.path == "/health":
                self._json(200, {"status": "ok", "songs": len(self.catalog.songs)})
                return
            if parsed.path in DEMO_ASSETS:
                self._serve_demo_asset(parsed.path)
                return
            if parsed.path == "/demo/function-tool.json":
                # Agent 模式内部使用；工具模式由外部智能体平台配置同一份定义。
                self._json(200, AGENT_INTENT_FUNCTION_TOOL)
                return
            if parsed.path == "/demo/admission-schema.json":
                self._json(200, admission_schema())
                return
            if parsed.path.startswith("/v1/public/audio/"):
                song_id = unquote(parsed.path[len("/v1/public/audio/") :])
                self._serve_signed_audio(song_id, parse_qs(parsed.query))
                return
            if not self._authorized():
                self._json(401, {"error": {"code": "unauthorized", "message": "需要有效 API Key"}})
                return
            if parsed.path == "/v1/categories":
                params = parse_qs(parsed.query)
                self._json(200, self.catalog.categories(include_demo=_boolean(_one(params, "include_demo"))))
                return
            if parsed.path == "/v1/admissions/schema":
                self._json(200, admission_schema())
                return
            match = re.fullmatch(r"/v1/admissions/batches/(batch-[a-f0-9]{32})", parsed.path)
            if match:
                self._json(200, self.admission.get_batch(match.group(1)))
                return
            if parsed.path.startswith("/v1/audio/"):
                song_id = unquote(parsed.path[len("/v1/audio/") :])
                self._serve_audio(song_id)
                return
            if parsed.path == "/v1/songs":
                params = parse_qs(parsed.query)
                songs = self.catalog.search(
                    query=_one(params, "q"),
                    titles=_params_values(params, "title", "titles"),
                    artists=_params_values(params, "artist", "artists"),
                    types=params.get("type"),
                    languages=params.get("language"),
                    genres=params.get("genre"),
                    moods=params.get("mood"),
                    scenes=params.get("scene"),
                    creators=params.get("creator"),
                    vocal_genders=params.get("vocal_gender"),
                    vocal_styles=_params_values(params, "vocal_style", "vocal_styles"),
                    tempos=_params_values(params, "tempo", "tempos"),
                    eras=_params_values(params, "era", "eras"),
                    regions=_params_values(params, "region", "regions"),
                    topics=_params_values(params, "topic", "topics"),
                    generation_engines=_params_values(params, "generation_engine", "generation_engines"),
                    creation_types=_params_values(params, "creation_type", "creation_types"),
                    asset_statuses=_params_values(params, "asset_status", "asset_statuses"),
                    usage_scopes=_params_values(params, "usage_scope", "usage_scopes"),
                    ranges=_query_ranges(params),
                    limit=_integer(_one(params, "limit") or "20", "limit", 1, 100),
                    include_demo=_boolean(_one(params, "include_demo")),
                )
                self._json(200, {"items": [song.to_dict() for song in songs], "count": len(songs)})
                return
            if parsed.path.startswith("/v1/songs/"):
                song_id = unquote(parsed.path[len("/v1/songs/") :])
                song = self.catalog.get(song_id)
                if song is None:
                    self._json(404, {"error": {"code": "not_found", "message": "歌曲不存在"}})
                else:
                    self._json(200, song.to_dict())
                return
            self._json(404, {"error": {"code": "not_found", "message": "接口不存在"}})
        except AdmissionNotFoundError as error:
            self._json(404, {"error": {"code": "admission_not_found", "message": str(error)}})
        except ValueError as error:
            self._json(400, {"error": {"code": "invalid_request", "message": str(error)}})
        except Exception:
            self._json(500, {"error": {"code": "internal_error", "message": "服务内部错误"}})

    def do_HEAD(self) -> None:
        try:
            parsed = urlparse(self.path)
            if parsed.path.startswith("/v1/public/audio/"):
                song_id = unquote(parsed.path[len("/v1/public/audio/") :])
                self._serve_signed_audio(song_id, parse_qs(parsed.query), head_only=True)
                return
            if not self._authorized():
                self._json(401, {"error": {"code": "unauthorized", "message": "需要有效 API Key"}}, head_only=True)
                return
            if parsed.path.startswith("/v1/audio/"):
                song_id = unquote(parsed.path[len("/v1/audio/") :])
                self._serve_audio(song_id, head_only=True)
                return
            self._json(404, {"error": {"code": "not_found", "message": "接口不存在"}}, head_only=True)
        except Exception:
            self._json(500, {"error": {"code": "internal_error", "message": "服务内部错误"}}, head_only=True)

    def do_POST(self) -> None:
        try:
            parsed = urlparse(self.path)
            if not self._authorized():
                self._json(401, {"error": {"code": "unauthorized", "message": "需要有效 API Key"}})
                return
            if parsed.path == "/v1/songs":
                song = self.catalog.add_custom_song(self._read_json())
                self._json(
                    201,
                    {
                        "message": "歌曲已添加到自定义曲库",
                        "song": song.to_dict(),
                    },
                )
                return
            if parsed.path == "/v1/songs/upload":
                filename, audio, metadata, _form_guard = self._read_direct_song_upload()
                song = self.admission.admit_upload(filename, audio, metadata)
                self._json(
                    201,
                    {
                        "message": "歌曲已上传并正式入库",
                        "song": song.to_dict(),
                    },
                )
                return
            if parsed.path == "/v1/admissions/batches":
                uploads, options, _form_guard = self._read_multipart_upload()
                use_ai = options.get("use_ai", True)
                if not isinstance(use_ai, bool):
                    raise ValueError("options.use_ai 必须是布尔值")
                use_server_default = options.get("use_server_default", True)
                if not isinstance(use_server_default, bool):
                    raise ValueError("options.use_server_default 必须是布尔值")
                model_config = None
                if not use_server_default:
                    if not use_ai:
                        raise ValueError("关闭 AI 补充时不应提供自定义模型配置")
                    model_config = self.intent_resolver.model_config_from_request(
                        options.get("model_config")
                    )
                elif "model_config" in options:
                    raise ValueError("使用服务器默认模型时不要同时提供 model_config")
                batch = self.admission.create_batch(
                    uploads,
                    initial_metadata=options.get("initial_metadata"),
                    use_ai=use_ai,
                    model_config=model_config,
                )
                self._json(202, batch)
                return
            match = re.fullmatch(
                r"/v1/admissions/batches/(batch-[a-f0-9]{32})/(validate|confirm)",
                parsed.path,
            )
            if match:
                payload = self._read_json()
                batch_id, action = match.groups()
                track_ids = payload.get("track_ids")
                if action == "validate":
                    unknown = sorted(set(payload) - {"track_ids"})
                    if unknown:
                        raise ValueError("校验请求包含未知字段: %s" % "、".join(unknown))
                    self._json(200, self.admission.validate_batch(batch_id, track_ids))
                else:
                    unknown = sorted(set(payload) - {"track_ids", "confirmation"})
                    if unknown:
                        raise ValueError("确认请求包含未知字段: %s" % "、".join(unknown))
                    self._json(
                        200,
                        self.admission.confirm_batch(
                            batch_id, track_ids, payload.get("confirmation")
                        ),
                    )
                return
            if parsed.path == "/v1/recommend":
                payload = self._read_json()
                self._json(200, self.engine.recommend(payload))
                return
            if parsed.path == "/v1/function/recommend_music":
                payload = self._read_json()
                self._json(200, self._handle_function_recommendation(payload, agent_mode=False))
                return
            if parsed.path == "/v1/agent/recommend_music":
                payload = self._read_json()
                self._json(200, self._handle_function_recommendation(payload, agent_mode=True))
                return
            if parsed.path == "/v1/demo/chat":
                payload = self._read_json()
                self._json(200, self._handle_demo_chat(payload))
                return
            self._json(404, {"error": {"code": "not_found", "message": "接口不存在"}})
        except IntentModelError as error:
            self._json(502, {"error": {"code": "intent_model_error", "message": str(error)}})
        except (CatalogConflictError, AdmissionConflictError) as error:
            self._json(409, {"error": {"code": "song_id_conflict", "message": str(error)}})
        except AdmissionNotFoundError as error:
            self._json(404, {"error": {"code": "admission_not_found", "message": str(error)}})
        except ValueError as error:
            self._json(400, {"error": {"code": "invalid_request", "message": str(error)}})
        except Exception:
            self._json(500, {"error": {"code": "internal_error", "message": "服务内部错误"}})

    def do_PATCH(self) -> None:
        try:
            parsed = urlparse(self.path)
            if not self._authorized():
                self._json(401, {"error": {"code": "unauthorized", "message": "需要有效 API Key"}})
                return
            match = re.fullmatch(
                r"/v1/admissions/batches/(batch-[a-f0-9]{32})/tracks/(track-[a-f0-9]{32})",
                parsed.path,
            )
            if not match:
                self._json(404, {"error": {"code": "not_found", "message": "接口不存在"}})
                return
            payload = self._read_json()
            unknown = sorted(set(payload) - {"metadata"})
            if unknown:
                raise ValueError("更新请求包含未知字段: %s" % "、".join(unknown))
            track = self.admission.update_track(match.group(1), match.group(2), payload.get("metadata"))
            self._json(200, track)
        except AdmissionConflictError as error:
            self._json(409, {"error": {"code": "admission_conflict", "message": str(error)}})
        except AdmissionNotFoundError as error:
            self._json(404, {"error": {"code": "admission_not_found", "message": str(error)}})
        except ValueError as error:
            self._json(400, {"error": {"code": "invalid_request", "message": str(error)}})
        except Exception:
            self._json(500, {"error": {"code": "internal_error", "message": "服务内部错误"}})

    def _handle_function_recommendation(
        self,
        payload: Dict[str, Any],
        agent_mode: bool,
    ) -> Dict[str, Any]:
        header_session_id = self.headers.get("X-Session-ID", "").strip()
        if "session_id" not in payload and header_session_id:
            payload = dict(payload)
            payload["session_id"] = header_session_id
        resolved, intent_source = (
            self.intent_resolver.resolve_agent(payload)
            if agent_mode
            else self.intent_resolver.resolve_tool(payload)
        )
        return self._execute_resolved_intent(resolved, intent_source)

    def _execute_resolved_intent(
        self,
        resolved: Dict[str, Any],
        intent_source: str,
    ) -> Dict[str, Any]:
        result = self.playback.recommend(resolved)
        response = self._function_recommendation(result)
        response["intent_source"] = intent_source
        response["resolved_intent"] = semantic_intent_from_execution(resolved)
        response["playback"] = result.get("playback", {})
        response["session_id"] = response["playback"].get("session_id")
        if result.get("reason_code"):
            response["reason_code"] = result["reason_code"]
        if result.get("expected_current_song_id"):
            response["expected_current_song_id"] = result["expected_current_song_id"]
        if result.get("reason_code") == "stale_current_song":
            response["message"] = "播放状态不同步，请使用最新歌曲 ID 重试"
        return response

    def _handle_demo_chat(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Web Demo：Agent 模式接自然语言，工具模式只接结构化意图。"""

        if not isinstance(payload, dict):
            raise ValueError("Demo 请求必须是 JSON 对象")
        mode = payload.get("mode")
        if mode not in {"agent", "tool"}:
            raise ValueError("mode 只能是 agent 或 tool")

        execution_context: Dict[str, Any] = {}
        for field in ("session_id", "reset_session"):
            if field in payload:
                execution_context[field] = payload[field]

        if mode == "agent":
            allowed = {
                "mode", "query", "session_id", "reset_session",
                "use_server_default", "model_config",
            }
            unknown = sorted(set(payload) - allowed)
            if unknown:
                raise ValueError("Agent 模式请求包含未知字段: %s" % "、".join(unknown))
            query = payload.get("query")
            if not isinstance(query, str) or not query.strip():
                raise ValueError("Agent 模式必须提供非空 query")
            use_server_default = payload.get("use_server_default", True)
            if not isinstance(use_server_default, bool):
                raise ValueError("use_server_default 必须是布尔值")
            model_config = None
            if not use_server_default:
                model_config = payload.get("model_config")
                if model_config is None:
                    raise ValueError("未使用服务器模型时必须提供 model_config")
                self.intent_resolver.model_config_from_request(model_config)
            elif "model_config" in payload:
                raise ValueError("使用服务器默认模型时不要同时提供 model_config")
            agent_payload = {"query": query.strip(), **execution_context}
            resolved, intent_source = self.intent_resolver.resolve_agent(
                agent_payload,
                model_config=model_config,
            )
            processor = "agent_llm"
            model_called = True
            automatic_function_call = True
            injected_by = "music_agent"
        else:
            allowed = {"mode", "intent", "session_id", "reset_session"}
            unknown = sorted(set(payload) - allowed)
            if unknown:
                raise ValueError("工具模式请求包含未知字段: %s" % "、".join(unknown))
            intent = payload.get("intent")
            if not isinstance(intent, dict):
                raise ValueError("工具模式必须提供结构化 intent 对象")
            tool_payload = {**intent, **execution_context}
            resolved, intent_source = self.intent_resolver.resolve_tool(tool_payload)
            use_server_default = False
            processor = "structured_executor"
            model_called = False
            automatic_function_call = False
            injected_by = "external_agent"

        response = self._execute_resolved_intent(resolved, intent_source)
        response["demo"] = {
            "mode": mode,
            "processor": processor,
            "model_called": model_called,
            "using_server_default": use_server_default,
            "function_call": {
                "name": AGENT_INTENT_FUNCTION_TOOL["function"]["name"],
                "automatic": automatic_function_call,
                "injected_by": injected_by,
                "schema_url": "/demo/function-tool.json",
            },
        }
        return response

    def _authorized(self) -> bool:
        expected = os.environ.get("MUSIC_AGENT_API_KEY", "")
        if not expected:
            return True
        authorization = self.headers.get("Authorization", "")
        provided = authorization[7:] if authorization.startswith("Bearer ") else self.headers.get("X-API-Key", "")
        return bool(provided) and hmac.compare_digest(expected, provided)

    def _read_json(self) -> Dict[str, Any]:
        raw_length = self.headers.get("Content-Length", "0")
        length = _integer(raw_length, "Content-Length", 1, MAX_BODY_BYTES)
        content_type = self.headers.get("Content-Type", "")
        if "application/json" not in content_type:
            raise ValueError("Content-Type 必须是 application/json")
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except UnicodeDecodeError as error:
            raise ValueError("请求体必须使用 UTF-8 编码") from error
        except json.JSONDecodeError as error:
            raise ValueError(
                "请求体不是有效 JSON：第%d行第%d列，请检查字段之间的逗号、双引号和括号"
                % (error.lineno, error.colno)
            ) from error
        if not isinstance(payload, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return payload

    def _read_multipart_upload(self) -> Tuple[List[Tuple[str, Any]], Dict[str, Any], Any]:
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            raise ValueError("批量上传必须使用 multipart/form-data")
        length = _integer(
            self.headers.get("Content-Length", "0"),
            "Content-Length",
            1,
            MAX_UPLOAD_BATCH_BYTES + 2 * 1024 * 1024,
        )
        # FieldStorage streams file parts to temporary files instead of loading a
        # 256 MB batch into the Agent process. It remains available on our
        # supported Python 3.9-3.12 runtimes; the import is kept local because it
        # is deprecated upstream and will be replaced before Python 3.13 support.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            import cgi

        form = cgi.FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": content_type,
                "CONTENT_LENGTH": str(length),
            },
            keep_blank_values=True,
        )
        raw_options = form.getfirst("options", "{}")
        try:
            options = json.loads(raw_options)
        except json.JSONDecodeError as error:
            raise ValueError("options 必须是有效 JSON") from error
        if not isinstance(options, dict):
            raise ValueError("options 必须是 JSON 对象")
        allowed_options = {"initial_metadata", "use_ai", "use_server_default", "model_config"}
        unknown = sorted(set(options) - allowed_options)
        if unknown:
            raise ValueError("options 包含未知字段: %s" % "、".join(unknown))
        field = form["files"] if "files" in form else None
        items = field if isinstance(field, list) else ([field] if field is not None else [])
        uploads: List[Tuple[str, Any]] = []
        for item in items:
            if not getattr(item, "filename", None) or not getattr(item, "file", None):
                raise ValueError("files 必须是音频文件")
            uploads.append((item.filename, item.file))
        # Return the FieldStorage object as a guard so its temporary files stay
        # open until AdmissionService has streamed them into the batch directory.
        return uploads, options, form

    def _read_direct_song_upload(self) -> Tuple[str, Any, Dict[str, Any], Any]:
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            raise ValueError("歌曲上传必须使用 multipart/form-data，不支持 Base64 JSON")
        length = _integer(
            self.headers.get("Content-Length", "0"),
            "Content-Length",
            1,
            MAX_UPLOAD_FILE_BYTES + 1024 * 1024,
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            import cgi

        form = cgi.FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": content_type,
                "CONTENT_LENGTH": str(length),
            },
            keep_blank_values=True,
        )
        if "metadata" not in form:
            raise ValueError("缺少 metadata JSON 字段")
        raw_metadata = form.getfirst("metadata", "")
        try:
            metadata = json.loads(raw_metadata)
        except json.JSONDecodeError as error:
            raise ValueError("metadata 必须是有效 JSON") from error
        if not isinstance(metadata, dict):
            raise ValueError("metadata 必须是 JSON 对象")
        field = form["audio"] if "audio" in form else None
        if isinstance(field, list):
            raise ValueError("每次只允许上传一首歌曲，请逐首调用")
        if field is None or not getattr(field, "filename", None) or not getattr(field, "file", None):
            raise ValueError("audio 必须是音频文件")
        return field.filename, field.file, metadata, form

    def _cors_headers(self) -> None:
        origin = os.environ.get("MUSIC_AGENT_CORS_ORIGIN", "*")
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, Authorization, X-API-Key, X-Session-ID",
        )
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, POST, PATCH, OPTIONS")

    def _serve_demo_asset(self, request_path: str) -> None:
        asset_name, content_type = DEMO_ASSETS[request_path]
        asset_path = DEMO_ASSET_ROOT / asset_name
        if not asset_path.is_file():
            self._json(404, {"error": {"code": "demo_asset_not_found", "message": "Demo 资源不存在"}})
            return
        body = asset_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; media-src 'self' http: https:; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        self._cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _serve_audio(self, song_id: str, head_only: bool = False) -> None:
        song = self.catalog.get(song_id)
        path = self.catalog.audio_path_for(song) if song is not None else None
        if song is None or path is None:
            self._json(404, {"error": {"code": "audio_not_found", "message": "音频不存在"}}, head_only=head_only)
            return

        size = path.stat().st_size
        start, end = 0, size - 1
        status = 200
        range_header = self.headers.get("Range", "")
        if range_header:
            try:
                start, end = _parse_byte_range(range_header, size)
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.send_header("Content-Length", "0")
                self._cors_headers()
                self.end_headers()
                return
            status = 206

        length = end - start + 1
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self._cors_headers()
        self.end_headers()
        if head_only:
            return
        with path.open("rb") as file:
            file.seek(start)
            remaining = length
            while remaining:
                chunk = file.read(min(64 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def _serve_signed_audio(
        self,
        song_id: str,
        params: Dict[str, Any],
        head_only: bool = False,
    ) -> None:
        signing_key = os.environ.get("MUSIC_AGENT_AUDIO_SIGNING_KEY", "")
        if not signing_key:
            self._json(
                503,
                {"error": {"code": "signing_not_configured", "message": "公网音频签名尚未配置"}},
                head_only=head_only,
            )
            return
        raw_expires = _one(params, "expires")
        signature = _one(params, "signature")
        try:
            expires = int(raw_expires)
        except (TypeError, ValueError):
            expires = 0
        if expires <= int(time.time()):
            self._json(
                403,
                {"error": {"code": "audio_url_expired", "message": "音频播放地址已过期"}},
                head_only=head_only,
            )
            return
        expected = _audio_signature(signing_key, song_id, expires)
        if not signature or not hmac.compare_digest(expected, signature):
            self._json(
                403,
                {"error": {"code": "invalid_audio_signature", "message": "音频播放地址签名无效"}},
                head_only=head_only,
            )
            return
        self._serve_audio(song_id, head_only=head_only)

    def _function_recommendation(self, result: Dict[str, Any]) -> Dict[str, Any]:
        recommendations = result.get("recommendations") or []
        if result.get("status") != "ok" or not recommendations:
            return self._function_no_match(
                result.get("message") or "当前曲库没有符合要求的可播放歌曲"
            )

        recommendation = recommendations[0]
        song = self.catalog.get(str(recommendation["song"]["id"]))
        if song is None:
            return self._function_no_match("歌曲已从曲库移除，请重新推荐")
        return self._function_song_response(song, recommendation.get("reason", ""))

    def _function_no_match(self, reason: str) -> Dict[str, Any]:
        message = "曲库没有该歌曲" if reason == "曲库没有该歌曲" else "没有对应歌曲，请重新换一首歌"
        return {
            "status": "no_match",
            "action": "none",
            "message": message,
            "song": None,
            "reason": reason,
        }

    def _function_song_response(self, song: Any, reason: str = "") -> Dict[str, Any]:
        song_data = song.to_dict()
        audio_url = str(song_data.get("audio_url") or "")
        if audio_url.startswith("/"):
            audio_url = self._signed_audio_url(str(song.id))
        return {
            "status": "ok",
            "action": "play_music",
            "message": "开始播放音乐",
            "song": {
                "id": song.id,
                "title": song.title,
                "artist": song.artist,
                "type": song.type,
                "language": song.language,
                "vocal_gender": song.vocal_gender,
                "duration_seconds": song.duration_seconds,
                "audio_url": audio_url,
            },
            "reason": reason,
        }

    def _signed_audio_url(self, song_id: str) -> str:
        signing_key = os.environ.get("MUSIC_AGENT_AUDIO_SIGNING_KEY", "")
        if not signing_key:
            raise RuntimeError("本地音频对外播放需要配置 MUSIC_AGENT_AUDIO_SIGNING_KEY")
        ttl = _integer(
            os.environ.get("MUSIC_AGENT_AUDIO_URL_TTL", "3600"),
            "MUSIC_AGENT_AUDIO_URL_TTL",
            60,
            86400,
        )
        expires = int(time.time()) + ttl
        signature = _audio_signature(signing_key, song_id, expires)
        path = "/v1/public/audio/%s?expires=%d&signature=%s" % (
            quote(song_id, safe=""),
            expires,
            signature,
        )
        base_url = os.environ.get("MUSIC_AGENT_PUBLIC_BASE_URL", "").rstrip("/")
        if not base_url:
            host = self.headers.get("Host", "127.0.0.1")
            forwarded_proto = self.headers.get("X-Forwarded-Proto", "")
            scheme = forwarded_proto.split(",", 1)[0].strip() or "http"
            base_url = "%s://%s" % (scheme, host)
        return base_url + path

    def _json(self, status: int, payload: Any, head_only: bool = False) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors_headers()
        self.end_headers()
        if not head_only:
            self.wfile.write(body)


class MusicHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple, catalog: Catalog, admission_root: Optional[str] = None):
        super().__init__(address, MusicAPIHandler)
        self.catalog = catalog
        self.engine = RecommendationEngine(catalog)
        self.playback = PlaybackCoordinator(catalog, self.engine)
        self.intent_resolver = IntentResolver()
        self.admission = AdmissionService(catalog, root=Path(admission_root) if admission_root else None)


def make_server(
    host: str = "127.0.0.1",
    port: int = 8080,
    catalog_path: Optional[str] = None,
    custom_catalog_path: Optional[str] = None,
    real_catalog_path: Optional[str] = None,
    audio_root: Optional[str] = None,
    runtime_audio_root: Optional[str] = None,
    admission_root: Optional[str] = None,
) -> MusicHTTPServer:
    catalog = Catalog.load(
        catalog_path,
        custom_catalog_path,
        real_catalog_path,
        audio_root,
        runtime_audio_root,
    )
    return MusicHTTPServer(
        (host, port),
        catalog,
        admission_root=admission_root,
    )


def run_api(
    host: str = "127.0.0.1",
    port: int = 8080,
    catalog_path: Optional[str] = None,
    custom_catalog_path: Optional[str] = None,
    real_catalog_path: Optional[str] = None,
    audio_root: Optional[str] = None,
    runtime_audio_root: Optional[str] = None,
    admission_root: Optional[str] = None,
) -> None:
    validate_runtime_config()
    server = make_server(
        host, port, catalog_path, custom_catalog_path, real_catalog_path,
        audio_root, runtime_audio_root, admission_root,
    )
    print("AI 音乐 Agent API: http://%s:%d" % (host, server.server_address[1]))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def _one(params: Dict[str, Any], key: str) -> str:
    values = params.get(key, [])
    return values[0] if values else ""


def _params_values(params: Dict[str, Any], *keys: str) -> list:
    values = []
    for key in keys:
        values.extend(params.get(key, []))
    return values


def _query_ranges(params: Dict[str, Any]) -> Dict[str, Dict[str, float]]:
    """把 GET 查询中的 min/max 参数转成与推荐接口一致的 ranges。"""

    mapping = {
        "duration_seconds": ("duration_min", "duration_max"),
        "energy": ("energy_min", "energy_max"),
        "valence": ("valence_min", "valence_max"),
        "popularity": ("popularity_min", "popularity_max"),
        "release_year": ("release_year_min", "release_year_max"),
    }
    ranges: Dict[str, Dict[str, float]] = {}
    for field, (min_key, max_key) in mapping.items():
        spec: Dict[str, float] = {}
        if min_key in params:
            spec["min"] = float(_one(params, min_key))
        if max_key in params:
            spec["max"] = float(_one(params, max_key))
        if spec:
            ranges[field] = spec
    return ranges


def _integer(value: str, name: str, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as error:
        raise ValueError("%s 必须是整数" % name) from error
    if not minimum <= number <= maximum:
        raise ValueError("%s 必须介于 %d 和 %d 之间" % (name, minimum, maximum))
    return number


def _boolean(value: str) -> bool:
    if not value:
        return False
    if value.lower() in {"1", "true", "yes"}:
        return True
    if value.lower() in {"0", "false", "no"}:
        return False
    raise ValueError("布尔参数必须是 true 或 false")


def _parse_byte_range(value: str, size: int) -> tuple:
    if not value.startswith("bytes=") or "," in value:
        raise ValueError("不支持的 Range")
    raw_start, separator, raw_end = value[6:].partition("-")
    if not separator:
        raise ValueError("无效 Range")
    if not raw_start:
        suffix_length = int(raw_end)
        if suffix_length <= 0:
            raise ValueError("无效 Range")
        start = max(0, size - suffix_length)
        end = size - 1
    else:
        start = int(raw_start)
        end = int(raw_end) if raw_end else size - 1
    if start < 0 or start >= size or end < start:
        raise ValueError("无效 Range")
    return start, min(end, size - 1)


def _audio_signature(signing_key: str, song_id: str, expires: int) -> str:
    message = "%s:%d" % (song_id, expires)
    return hmac.new(signing_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


def validate_runtime_config() -> None:
    if not _boolean(os.environ.get("MUSIC_AGENT_PRODUCTION", "false")):
        return
    missing = [
        name
        for name in ("MUSIC_AGENT_API_KEY", "MUSIC_AGENT_AUDIO_SIGNING_KEY", "MUSIC_AGENT_PUBLIC_BASE_URL")
        if not os.environ.get(name, "").strip()
    ]
    if missing:
        raise RuntimeError("生产模式缺少环境变量：%s" % "、".join(missing))
    public_url = urlparse(os.environ["MUSIC_AGENT_PUBLIC_BASE_URL"])
    if public_url.scheme != "https" or not public_url.netloc:
        raise RuntimeError("生产模式的 MUSIC_AGENT_PUBLIC_BASE_URL 必须是有效 HTTPS 地址")
    if os.environ.get("MUSIC_AGENT_CORS_ORIGIN", "*").strip() == "*":
        raise RuntimeError("生产模式必须将 MUSIC_AGENT_CORS_ORIGIN 设置为明确来源")
