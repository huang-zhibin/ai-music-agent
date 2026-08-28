"""把 Agent 模式或工具模式请求转换为统一的结构化音乐意图。"""

from __future__ import annotations

import json
import ipaddress
import os
import uuid
from typing import Any, Dict, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .function_contract import (
    AGENT_INTENT_FUNCTION_TOOL,
    LEGACY_SEMANTIC_FIELDS,
    normalize_function_request,
    normalize_semantic_intent,
    semantic_function_call_input_schema,
)


EXECUTION_CONTEXT_FIELDS = (
    "session_id",
    "current_song_id",
    "exclude_song_ids",
    "reset_session",
)


class IntentModelError(RuntimeError):
    """内部意图模型调用失败或返回了不可执行的 Function Call。"""


class IntentResolver:
    def server_model_config(self) -> Optional[Dict[str, Any]]:
        """Return the validated server-side model configuration without secrets exposure."""

        return self._model_config()

    def resolve_tool(self, payload: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
        """工具模式：外部智能体已完成 FC，这里只执行结构化 MusicIntent。"""

        if not isinstance(payload, dict):
            raise ValueError("请求体必须是 JSON 对象")
        if "operation" not in payload:
            raise ValueError(
                "工具模式只接受结构化 MusicIntent；自然语言 query 请调用 /v1/agent/recommend_music"
            )
        execution = dict(payload)
        execution["session_id"] = self._session_id(payload.get("session_id"))
        normalize_function_request(execution)
        semantic_keys = set(semantic_function_call_input_schema()["properties"])
        semantic_keys.update(LEGACY_SEMANTIC_FIELDS)
        semantic = normalize_semantic_intent(
            {key: value for key, value in execution.items() if key in semantic_keys}
        )
        resolved = dict(semantic)
        for field in EXECUTION_CONTEXT_FIELDS:
            if field in execution:
                resolved[field] = execution[field]
        if "discovery" in execution:
            resolved["discovery"] = execution["discovery"]
        return resolved, "tool_structured"

    def resolve_agent(
        self,
        payload: Dict[str, Any],
        model_config: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[str, Any], str]:
        """Agent 模式：接收自然语言，并调用已配置模型生成 FC。"""

        if not isinstance(payload, dict):
            raise ValueError("请求体必须是 JSON 对象")
        if "operation" in payload:
            raise ValueError(
                "Agent 模式只接受自然语言 query；结构化 MusicIntent 请调用 /v1/function/recommend_music"
            )

        query = payload.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("必须提供结构化 operation，或提供非空 query")
        if len(query.strip()) > 500:
            raise ValueError("query 最长为 500 个字符")

        effective_model_config = (
            self._model_config()
            if model_config is None
            else self.model_config_from_request(model_config)
        )
        if effective_model_config is None:
            raise IntentModelError("Agent 模式的意图模型尚未配置，请配置模型或改用工具模式")

        allowed_raw_fields = {"query", *EXECUTION_CONTEXT_FIELDS}
        unknown = sorted(set(payload) - allowed_raw_fields)
        if unknown:
            raise ValueError(
                "Agent 模式 query 请求包含未知字段: %s；结构化参数请改用工具模式"
                % "、".join(unknown)
            )

        session_id = self._session_id(payload.get("session_id"))

        semantic = self._call_model(query.strip(), effective_model_config)
        execution = dict(semantic)
        execution["session_id"] = session_id
        for field in EXECUTION_CONTEXT_FIELDS:
            if field in payload and field != "session_id":
                execution[field] = payload[field]
        normalize_function_request(execution)
        return execution, "agent_llm_function_call"

    def structure_query(
        self,
        query: str,
        model_config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """用指定模型生成统一 MusicIntent；仅供 Agent 模式内部使用。"""

        if not isinstance(query, str) or not query.strip():
            raise ValueError("query 必须是非空字符串")
        if len(query.strip()) > 500:
            raise ValueError("query 最长为 500 个字符")
        effective_model_config = (
            self._model_config()
            if model_config is None
            else self.model_config_from_request(model_config)
        )
        if effective_model_config is None:
            raise IntentModelError("模型尚未配置")
        return self._call_model(query.strip(), effective_model_config)

    def resolve(self, payload: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
        """兼容代码入口；正式 REST 接口使用上面两个显式方法。"""

        if isinstance(payload, dict) and "operation" in payload:
            return self.resolve_tool(payload)
        return self.resolve_agent(payload)

    def _model_config(self) -> Optional[Dict[str, Any]]:
        base_url = os.environ.get("MUSIC_AGENT_LLM_BASE_URL", "").strip()
        model = os.environ.get("MUSIC_AGENT_LLM_MODEL", "").strip()
        api_key = os.environ.get("MUSIC_AGENT_LLM_API_KEY", "").strip()
        if not base_url and not model and not api_key:
            return None
        if not base_url or not model:
            raise IntentModelError(
                "Agent 模式模型配置不完整，必须同时配置 MUSIC_AGENT_LLM_BASE_URL 和 MUSIC_AGENT_LLM_MODEL"
            )
        try:
            timeout = float(os.environ.get("MUSIC_AGENT_LLM_TIMEOUT_SECONDS", "15"))
        except ValueError as error:
            raise IntentModelError("MUSIC_AGENT_LLM_TIMEOUT_SECONDS 必须是数字") from error
        if not 1 <= timeout <= 60:
            raise IntentModelError("MUSIC_AGENT_LLM_TIMEOUT_SECONDS 必须介于 1 和 60 之间")
        endpoint = base_url.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint += "/chat/completions"
        return {
            "endpoint": endpoint,
            "model": model,
            "api_key": api_key,
            "timeout": timeout,
        }

    @staticmethod
    def model_config_from_request(payload: Dict[str, Any]) -> Dict[str, Any]:
        """校验 Web Demo 单次请求携带的 OpenAI 兼容模型配置。"""

        if not isinstance(payload, dict):
            raise ValueError("model_config 必须是 JSON 对象")
        allowed = {"base_url", "model", "api_key", "timeout_seconds"}
        unknown = sorted(set(payload) - allowed)
        if unknown:
            raise ValueError("model_config 包含未知字段: %s" % "、".join(unknown))
        base_url = payload.get("base_url")
        model = payload.get("model")
        api_key = payload.get("api_key", "")
        if not isinstance(base_url, str) or not base_url.strip():
            raise ValueError("model_config.base_url 必须是非空字符串")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("model_config.model 必须是非空字符串")
        if not isinstance(api_key, str):
            raise ValueError("model_config.api_key 必须是字符串")
        if len(base_url.strip()) > 512 or len(model.strip()) > 200 or len(api_key) > 4096:
            raise ValueError("模型配置字段过长")
        timeout = payload.get("timeout_seconds", 20)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise ValueError("model_config.timeout_seconds 必须是数字")
        timeout = float(timeout)
        if not 1 <= timeout <= 60:
            raise ValueError("model_config.timeout_seconds 必须介于 1 和 60 之间")

        parsed = urlparse(base_url.strip())
        allow_insecure = os.environ.get(
            "MUSIC_AGENT_DEMO_ALLOW_INSECURE_MODEL_URL", "false"
        ).lower() in {"1", "true", "yes"}
        if parsed.scheme != "https" and not (allow_insecure and parsed.scheme == "http"):
            raise ValueError("Web Demo 模型地址必须使用 HTTPS")
        if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("model_config.base_url 不是有效的模型服务地址")
        try:
            address = ipaddress.ip_address(parsed.hostname)
        except ValueError:
            address = None
        if address is not None and (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
        ):
            if not allow_insecure:
                raise ValueError("Web Demo 不允许访问内网或本机模型地址")

        endpoint = base_url.strip().rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint += "/chat/completions"
        return {
            "endpoint": endpoint,
            "model": model.strip(),
            "api_key": api_key,
            "timeout": timeout,
        }

    @staticmethod
    def _session_id(value: Any) -> str:
        """保留调用方会话 ID；首次未传时由 Agent 生成，绝不经过模型。"""

        if value is None:
            return "music-" + uuid.uuid4().hex
        if not isinstance(value, str) or not value.strip():
            raise ValueError("session_id 必须是非空字符串")
        return value.strip()

    def _call_model(self, query: str, config: Dict[str, Any]) -> Dict[str, Any]:
        body = {
            "model": config["model"],
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是音乐意图结构化器，只能调用 recommend_music。"
                        "推荐和明确点歌都使用 recommend；明确歌名同时填写 title；"
                        "换一首使用 replace；上一首使用 previous；下一首使用 next。"
                        "必须满足的条件放 requirements，明确不要的条件放 exclusions，"
                        "最好或优先满足的条件放 preferences。语种填各分组内的 languages，"
                        "人声填 vocal_genders，曲风填 genres，情绪填 moods。"
                        "歌词片段放 lyric_keywords。只提取用户明确表达的"
                        "信息，不猜歌名、不补属性、不生成 session_id 或歌曲 ID。"
                    ),
                },
                {"role": "user", "content": query},
            ],
            "tools": [AGENT_INTENT_FUNCTION_TOOL],
            "tool_choice": {
                "type": "function",
                "function": {"name": "recommend_music"},
            },
            "temperature": 0,
        }
        headers = {"Content-Type": "application/json"}
        if config["api_key"]:
            headers["Authorization"] = "Bearer " + config["api_key"]
        encoded_body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        # 部分兼容服务偶发忽略强制 tool_choice。仅对“响应不是合法 FC”重试一次；
        # HTTP 鉴权、限流、连接和超时错误仍立即返回，避免掩盖真实故障。
        for attempt in range(2):
            request = Request(
                config["endpoint"],
                data=encoded_body,
                headers=headers,
                method="POST",
            )
            try:
                with urlopen(request, timeout=config["timeout"]) as response:
                    raw = response.read().decode("utf-8")
            except HTTPError as error:
                raise IntentModelError("Agent 模式意图模型调用失败，HTTP %d" % error.code) from error
            except (URLError, TimeoutError, OSError) as error:
                raise IntentModelError("Agent 模式意图模型连接失败或超时") from error
            try:
                payload = json.loads(raw)
                tool_calls = payload["choices"][0]["message"]["tool_calls"]
                call = next(
                    item
                    for item in tool_calls
                    if item.get("function", {}).get("name") == "recommend_music"
                )
                arguments = call["function"]["arguments"]
                semantic = json.loads(arguments) if isinstance(arguments, str) else arguments
            except (json.JSONDecodeError, KeyError, IndexError, StopIteration, TypeError) as error:
                if attempt == 0:
                    continue
                raise IntentModelError(
                    "Agent 模式意图模型没有返回有效的 recommend_music Function Call"
                ) from error
            try:
                return normalize_semantic_intent(semantic)
            except ValueError as error:
                if attempt == 0:
                    continue
                raise IntentModelError("Agent 模式意图模型返回的参数不符合协议：%s" % error) from error
        raise IntentModelError("Agent 模式意图模型没有返回有效的 recommend_music Function Call")
