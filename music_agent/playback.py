from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .catalog import Catalog
from .function_contract import FUNCTION_OPERATIONS, normalize_function_request
from .intent import parse_intent
from .recommender import RecommendationEngine


MAX_SESSION_ID_LENGTH = 128
MAX_PLAYBACK_HISTORY = 50
MAX_PLAYBACK_SESSIONS = 10000
MAX_ROTATION_POOLS = 20

ENGINE_PAYLOAD_FIELDS = {
    "query",
    "filters",
    "exclude_filters",
    "preferences",
    "strict",
    "discovery",
    "diversity",
    "include_demo",
}


class PlaybackCoordinator:
    """REST Function Call 和 MCP 共用的播放状态机。

    session 记录当前歌曲和播放审计历史；上一首、下一首、换一首都直接按曲库
    固定顺序循环，不再用 history/cursor 推导方向。筛选条件永远只来自本次
    query，不粘在 session 上，避免“换一首歌曲”被旧条件锁死。
    """

    def __init__(
        self,
        catalog: Catalog,
        engine: Optional[RecommendationEngine] = None,
        db_path: Optional[str] = None,
    ):
        self.catalog = catalog
        self.engine = engine or RecommendationEngine(catalog)
        self.lock = threading.RLock()
        self.sessions: Dict[str, Dict[str, Any]] = {}
        configured = db_path if db_path is not None else os.environ.get("MUSIC_PLAYBACK_DB_PATH", "")
        self.database: Optional[sqlite3.Connection] = None
        if configured:
            path = Path(configured).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            self.database = sqlite3.connect(str(path), check_same_thread=False)
            self.database.execute(
                """
                CREATE TABLE IF NOT EXISTS playback_sessions (
                    session_id TEXT PRIMARY KEY,
                    history_json TEXT NOT NULL,
                    cursor INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    active_selection_json TEXT NOT NULL DEFAULT '{}',
                    cycles_json TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            columns = {
                str(row[1])
                for row in self.database.execute("PRAGMA table_info(playback_sessions)").fetchall()
            }
            if "active_selection_json" not in columns:
                self.database.execute(
                    "ALTER TABLE playback_sessions ADD COLUMN active_selection_json TEXT NOT NULL DEFAULT '{}'"
                )
            if "cycles_json" not in columns:
                self.database.execute(
                    "ALTER TABLE playback_sessions ADD COLUMN cycles_json TEXT NOT NULL DEFAULT '{}'"
                )
            self.database.commit()

    def recommend(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        structured = isinstance(payload, dict) and "operation" in payload
        payload = normalize_function_request(payload)
        query = payload.get("query")
        if not isinstance(query, str) or (not structured and not query.strip()):
            raise ValueError("query 必须是非空字符串")
        query = query.strip()
        if len(query) > 500:
            raise ValueError("query 最长为 500 个字符")

        session_id = self._session_id(payload.get("session_id"))
        current_song_id = self._song_id(payload.get("current_song_id"), "current_song_id")
        explicit_excluded = set(_string_ids(payload.get("exclude_song_ids"), "exclude_song_ids"))
        reset_session = payload.get("reset_session", False)
        if not isinstance(reset_session, bool):
            raise ValueError("reset_session 必须是布尔值")
        if reset_session and session_id is None:
            raise ValueError("reset_session=true 时必须传 session_id")

        parsed = parse_intent(query, self.catalog) if not structured else {}
        operation = (
            str(payload.get("operation"))
            if structured
            else str(parsed.get("navigation") or "recommend")
        )
        if operation not in FUNCTION_OPERATIONS:
            raise ValueError("不支持的 operation: %s" % operation)
        requested_selection = self._selection_payload(payload, query)

        with self.lock:
            if reset_session:
                self._delete_state(session_id)
            existing = self._get_state(session_id)
            session_current = self._current_song_id(existing)
            preview = self.engine.recommend(requested_selection)
            if current_song_id and session_current and current_song_id != session_current:
                result = self._no_match(
                    preview,
                    operation,
                    "stale_current_song",
                    "current_song_id 与会话当前歌曲不一致，请使用最新歌曲 id 重试",
                    session_id,
                    existing,
                    session_reset=reset_session,
                )
                result["expected_current_song_id"] = session_current
                return result

            state = self._sync_current(session_id, current_song_id)
            # session 只保存播放状态，不保存筛选状态。裸“换一首歌曲”就是从
            # 全曲库换歌；只有本次 query 明确说中文/欢乐/女声时才按这些条件筛选。
            selection = requested_selection
            inherited = False
            preview = self.engine.recommend(selection)
            current = current_song_id or self._current_song_id(state)

            if operation in {"previous", "replace", "next"} and current is None:
                return self._no_match(
                    preview,
                    operation,
                    "context_required",
                    "切歌需要 session_id 对应的当前歌曲，或由端侧传 current_song_id",
                    session_id,
                    state,
                    selection_inherited=inherited,
                    session_reset=reset_session,
                )

            if operation in {"previous", "replace", "next"}:
                return self._navigate_catalog(
                    operation,
                    str(current),
                    session_id,
                    state,
                    preview,
                    selection,
                    explicit_excluded,
                    inherited,
                    reset_session,
                )

            request = dict(selection)
            request["exclude_song_ids"] = sorted(explicit_excluded)
            result = self.engine.recommend(request)

            if result.get("status") != "ok" or not result.get("recommendations"):
                return self._no_match(
                    result,
                    operation,
                    str(result.get("reason_code") or "no_matching_song"),
                    str(result.get("message") or "没有符合要求的可播放歌曲"),
                    session_id,
                    state,
                    selection_inherited=inherited,
                    session_reset=reset_session,
                )

            song_id = str(result["recommendations"][0]["song"]["id"])
            state = self._record_played(session_id, state, song_id)
            if state is not None:
                self._persist_state(session_id, state)
            result["playback"] = self._playback_data(
                operation,
                session_id,
                state,
                song_id,
                False,
                inherited,
                reset_session,
            )
            return result

    def _navigate_catalog(
        self,
        operation: str,
        current_song_id: str,
        session_id: Optional[str],
        state: Optional[Dict[str, Any]],
        preview: Dict[str, Any],
        selection: Dict[str, Any],
        explicit_excluded: Set[str],
        inherited: bool,
        reset_session: bool,
    ) -> Dict[str, Any]:
        """按曲库固定顺序循环切歌，播放历史只做审计，不参与选歌。"""

        include_demo = bool(selection.get("include_demo", False))
        ordered_songs = self.catalog.available_songs(include_demo)
        ordered_ids = [song.id for song in ordered_songs]

        # 推荐器负责判定本次 query 的语言、曲风、情绪、性别等硬条件；这里
        # 只取它的合格 ID 集合，再恢复成曲库中的固定顺序。分批读取避免曲库
        # 超过单次 50 首时截断候选。
        eligible_ids: Set[str] = set()
        page_excluded = set(explicit_excluded)
        while True:
            request = dict(selection)
            request["limit"] = 50
            request["exclude_song_ids"] = sorted(page_excluded)
            page = self.engine.recommend(request)
            page_ids = [
                str(item["song"]["id"])
                for item in page.get("recommendations", [])
            ]
            new_ids = [song_id for song_id in page_ids if song_id not in eligible_ids]
            eligible_ids.update(new_ids)
            if len(page_ids) < 50 or not new_ids:
                break
            page_excluded.update(page_ids)

        # 切歌必须切到另一首；只有当前歌一首满足条件时明确返回无匹配。
        alternatives = eligible_ids - {current_song_id}
        if not alternatives:
            return self._no_match(
                preview,
                operation,
                "no_alternative",
                "没有另一首同时满足要求的可播放歌曲",
                session_id,
                state,
                inherited,
                reset_session,
            )

        direction = -1 if operation == "previous" else 1
        if current_song_id in ordered_ids:
            start = ordered_ids.index(current_song_id)
            indexes = (
                (start + direction * offset) % len(ordered_ids)
                for offset in range(1, len(ordered_ids) + 1)
            )
        else:
            indexes = iter(range(len(ordered_ids))) if direction > 0 else iter(
                range(len(ordered_ids) - 1, -1, -1)
            )

        target_index = next(
            (index for index in indexes if ordered_songs[index].id in alternatives),
            None,
        )
        if target_index is None:
            return self._no_match(
                preview,
                operation,
                "no_alternative",
                "没有另一首同时满足要求的可播放歌曲",
                session_id,
                state,
                inherited,
                reset_session,
            )

        target = ordered_songs[target_index]
        wrapped = False
        if current_song_id in ordered_ids:
            current_index = ordered_ids.index(current_song_id)
            wrapped = (
                target_index <= current_index
                if direction > 0
                else target_index >= current_index
            )
        state = self._record_played(session_id, state, target.id)
        self._persist_state(session_id, state)
        direction_text = "上一首" if operation == "previous" else "下一首"
        return self._history_result(
            target,
            preview,
            operation,
            "按曲库固定顺序循环返回%s歌曲" % direction_text,
            session_id,
            state,
            inherited,
            reset_session,
            wrapped,
        )

    def _selection_payload(self, payload: Dict[str, Any], query: str) -> Dict[str, Any]:
        result = {key: payload[key] for key in ENGINE_PAYLOAD_FIELDS if key in payload}
        result["query"] = query
        result["limit"] = 1
        result.setdefault("strict", True)
        return result

    def _session_id(self, value: Any) -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError("session_id 必须是非空字符串")
        session_id = value.strip()
        if len(session_id) > MAX_SESSION_ID_LENGTH:
            raise ValueError("session_id 过长")
        if self.catalog.get(session_id) is not None:
            raise ValueError("session_id 不能使用歌曲 id；请将歌曲 id 放入 current_song_id")
        return session_id

    def _song_id(self, value: Any, name: str) -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError("%s 必须是非空字符串" % name)
        song_id = value.strip()
        if self.catalog.get(song_id) is None:
            raise ValueError("%s 对应的歌曲不存在: %s" % (name, song_id))
        return song_id

    @staticmethod
    def _empty_state() -> Dict[str, Any]:
        return {
            "history": [],
            "cursor": -1,
            "cycles": {},
        }

    def _sync_current(
        self,
        session_id: Optional[str],
        current_song_id: Optional[str],
    ) -> Optional[Dict[str, Any]]:
        if not session_id:
            return None
        state = self._get_state(session_id)
        if state is None:
            state = self._empty_state()
            self.sessions[session_id] = state
        if not current_song_id:
            return state
        history = state["history"]
        cursor = int(state.get("cursor", len(history) - 1))
        if 0 <= cursor < len(history) and history[cursor] == current_song_id:
            return state
        indexes = [index for index, song_id in enumerate(history) if song_id == current_song_id]
        if indexes:
            state["cursor"] = indexes[-1]
            self._persist_state(session_id, state)
            return state
        if cursor < len(history) - 1:
            del history[cursor + 1 :]
        history.append(current_song_id)
        state["cursor"] = len(history) - 1
        self._trim_history(state)
        self._persist_state(session_id, state)
        return state

    def _record_played(
        self,
        session_id: Optional[str],
        state: Optional[Dict[str, Any]],
        song_id: str,
    ) -> Optional[Dict[str, Any]]:
        if not session_id:
            return None
        if state is None:
            state = self.sessions.setdefault(session_id, self._empty_state())
        history = state["history"]
        cursor = int(state.get("cursor", len(history) - 1))
        if 0 <= cursor < len(history) and history[cursor] == song_id:
            return state
        if cursor < len(history) - 1:
            del history[cursor + 1 :]
        history.append(song_id)
        state["cursor"] = len(history) - 1
        self._trim_history(state)
        while len(self.sessions) > MAX_PLAYBACK_SESSIONS:
            self.sessions.pop(next(iter(self.sessions)))
        return state

    def _delete_state(self, session_id: Optional[str]) -> None:
        if not session_id:
            return
        self.sessions.pop(session_id, None)
        if self.database is not None:
            self.database.execute(
                "DELETE FROM playback_sessions WHERE session_id = ?", (session_id,)
            )
            self.database.commit()

    def _get_state(self, session_id: Optional[str]) -> Optional[Dict[str, Any]]:
        if not session_id:
            return None
        state = self.sessions.get(session_id)
        if state is not None or self.database is None:
            return state
        row = self.database.execute(
            """
            SELECT history_json, cursor, active_selection_json, cycles_json
            FROM playback_sessions WHERE session_id = ?
            """,
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        try:
            history = json.loads(row[0])
            cycles = json.loads(row[3] or "{}")
        except (TypeError, json.JSONDecodeError):
            return None
        if not isinstance(history, list) or not all(isinstance(item, str) for item in history):
            return None
        if not isinstance(cycles, dict):
            cycles = {}
        cycles = {
            str(key): [str(item) for item in value if isinstance(item, str)][-MAX_PLAYBACK_HISTORY:]
            for key, value in list(cycles.items())[-MAX_ROTATION_POOLS:]
            if isinstance(value, list)
        }
        cursor = int(row[1])
        removed = max(0, len(history) - MAX_PLAYBACK_HISTORY)
        if removed:
            history = history[removed:]
            cursor -= removed
        state = {
            "history": history,
            "cursor": max(-1, min(cursor, len(history) - 1)),
            "cycles": cycles,
        }
        self.sessions[session_id] = state
        return state

    def _persist_state(
        self,
        session_id: Optional[str],
        state: Optional[Dict[str, Any]],
    ) -> None:
        if not session_id or state is None or self.database is None:
            return
        self.database.execute(
            """
            INSERT INTO playback_sessions(
                session_id, history_json, cursor, updated_at,
                active_selection_json, cycles_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                history_json = excluded.history_json,
                cursor = excluded.cursor,
                updated_at = excluded.updated_at,
                active_selection_json = excluded.active_selection_json,
                cycles_json = excluded.cycles_json
            """,
            (
                session_id,
                json.dumps(state.get("history", []), ensure_ascii=False),
                int(state.get("cursor", -1)),
                int(time.time()),
                "{}",
                json.dumps(state.get("cycles") or {}, ensure_ascii=False),
            ),
        )
        count = int(self.database.execute("SELECT COUNT(*) FROM playback_sessions").fetchone()[0])
        if count > MAX_PLAYBACK_SESSIONS:
            self.database.execute(
                """
                DELETE FROM playback_sessions WHERE session_id IN (
                    SELECT session_id FROM playback_sessions
                    ORDER BY updated_at ASC LIMIT ?
                )
                """,
                (count - MAX_PLAYBACK_SESSIONS,),
            )
        self.database.commit()

    @staticmethod
    def _trim_history(state: Dict[str, Any]) -> None:
        history = state["history"]
        cursor = int(state.get("cursor", len(history) - 1))
        removed = max(0, len(history) - MAX_PLAYBACK_HISTORY)
        if removed:
            del history[:removed]
            cursor -= removed
        state["cursor"] = max(-1, min(cursor, len(history) - 1))

    @staticmethod
    def _current_song_id(state: Optional[Dict[str, Any]]) -> Optional[str]:
        if state is None:
            return None
        history = state.get("history", [])
        cursor = int(state.get("cursor", -1))
        return history[cursor] if 0 <= cursor < len(history) else None

    def _history_result(
        self,
        song: Any,
        preview: Dict[str, Any],
        operation: str,
        reason: str,
        session_id: Optional[str],
        state: Optional[Dict[str, Any]],
        inherited: bool,
        reset_session: bool,
        cycle_restarted: bool = False,
    ) -> Dict[str, Any]:
        return {
            "status": "ok",
            "message": "已找到同时满足用户要求的歌曲",
            "understood": preview.get("understood", {}),
            "total_candidates": 1,
            "recommendations": [{"song": song.to_dict(), "score": 0, "reason": reason}],
            "playback": self._playback_data(
                operation,
                session_id,
                state,
                song.id,
                cycle_restarted,
                inherited,
                reset_session,
            ),
        }

    def _no_match(
        self,
        source: Dict[str, Any],
        operation: str,
        reason_code: str,
        message: str,
        session_id: Optional[str],
        state: Optional[Dict[str, Any]],
        selection_inherited: bool = False,
        session_reset: bool = False,
    ) -> Dict[str, Any]:
        return {
            "status": "no_match",
            "message": message,
            "reason_code": reason_code,
            "understood": source.get("understood", {}),
            "total_candidates": 0,
            "recommendations": [],
            "playback": self._playback_data(
                operation,
                session_id,
                state,
                self._current_song_id(state),
                False,
                selection_inherited,
                session_reset,
            ),
        }

    def _playback_data(
        self,
        operation: str,
        session_id: Optional[str],
        state: Optional[Dict[str, Any]],
        current_song_id: Optional[str],
        cycle_restarted: bool = False,
        selection_inherited: bool = False,
        session_reset: bool = False,
    ) -> Dict[str, Any]:
        history = state.get("history", []) if state is not None else []
        cursor = int(state.get("cursor", -1)) if state is not None else -1
        catalog_ids = [song.id for song in self.catalog.available_songs(False)]
        has_alternative = any(song_id != current_song_id for song_id in catalog_ids)
        catalog_position = (
            catalog_ids.index(current_song_id) + 1
            if current_song_id in catalog_ids
            else 0
        )
        return {
            "operation": operation,
            "session_id": session_id,
            "current_song_id": current_song_id,
            "navigation_mode": "catalog_circular",
            "catalog_position": catalog_position,
            "catalog_size": len(catalog_ids),
            "history_position": cursor + 1 if cursor >= 0 else 0,
            "history_size": len(history),
            "has_previous": has_alternative,
            "has_next": has_alternative,
            "cycle_restarted": cycle_restarted,
            "selection_inherited": selection_inherited,
            "session_reset": session_reset,
        }

def _string_ids(value: Any, name: str) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, list) and all(isinstance(item, str) for item in value):
        values = value
    else:
        raise ValueError("%s 必须是歌曲 id 字符串数组" % name)
    normalized: List[str] = []
    for item in values:
        item = item.strip()
        if not item:
            raise ValueError("%s 不能包含空歌曲 id" % name)
        if item not in normalized:
            normalized.append(item)
    if len(normalized) > MAX_PLAYBACK_HISTORY:
        raise ValueError("%s 最多支持 %d 首歌曲" % (name, MAX_PLAYBACK_HISTORY))
    return normalized
