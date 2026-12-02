import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


class Storage:
    """SQLite persistence for storylines, simulated trades, posts, and engagement caps."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS story_arcs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    title TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    step_count INTEGER NOT NULL DEFAULT 1,
                    max_steps INTEGER NOT NULL DEFAULT 4,
                    entry_price REAL,
                    exit_price REAL,
                    pnl_pct REAL,
                    context_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    arc_id INTEGER,
                    post_type TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    ticker TEXT,
                    caption TEXT NOT NULL,
                    media_path TEXT,
                    remote_id TEXT,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (arc_id) REFERENCES story_arcs(id)
                );

                CREATE TABLE IF NOT EXISTS engagement_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action_type TEXT NOT NULL,
                    target_user TEXT,
                    target_media_id TEXT,
                    note TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS persona_memory (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    # --- Story Arcs (3-5 connected posts) ---
    def get_active_arc(self) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM story_arcs WHERE status = 'active' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            data = dict(row)
            data["context"] = json.loads(data.pop("context_json"))
            return data

    def create_arc(
        self,
        ticker: str,
        title: str,
        stage: str,
        max_steps: int = 4,
        entry_price: Optional[float] = None,
        initial_note: str = "",
    ) -> int:
        now = self._now()
        context = [{"stage": stage, "note": initial_note, "at": now}] if initial_note else []
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO story_arcs
                (ticker, title, stage, step_count, max_steps, entry_price, context_json, status, created_at, updated_at)
                VALUES (?, ?, ?, 1, ?, ?, ?, 'active', ?, ?)
                """,
                (ticker, title, stage, max_steps, entry_price, json.dumps(context, ensure_ascii=False), now, now),
            )
            return int(cur.lastrowid)

    def advance_arc(
        self,
        arc_id: int,
        next_stage: str,
        note: str,
        entry_price: Optional[float] = None,
        exit_price: Optional[float] = None,
        pnl_pct: Optional[float] = None,
        complete: bool = False,
    ) -> None:
        now = self._now()
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM story_arcs WHERE id = ?", (arc_id,)).fetchone()
            if not row:
                return
            context = json.loads(row["context_json"])
            context.append({"stage": next_stage, "note": note, "at": now})
            new_step = int(row["step_count"]) + 1
            status = "completed" if complete or new_step >= int(row["max_steps"]) else "active"
            conn.execute(
                """
                UPDATE story_arcs
                SET stage = ?, step_count = ?, entry_price = COALESCE(?, entry_price),
                    exit_price = COALESCE(?, exit_price), pnl_pct = COALESCE(?, pnl_pct),
                    context_json = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    next_stage,
                    new_step,
                    entry_price,
                    exit_price,
                    pnl_pct,
                    json.dumps(context, ensure_ascii=False),
                    status,
                    now,
                    arc_id,
                ),
            )

    def get_recent_arcs(self, limit: int = 5) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM story_arcs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["context"] = json.loads(d.pop("context_json"))
                result.append(d)
            return result

    # --- Posts ---
    def log_post(
        self,
        post_type: str,
        platform: str,
        caption: str,
        status: str,
        arc_id: Optional[int] = None,
        ticker: Optional[str] = None,
        media_path: Optional[str] = None,
        remote_id: Optional[str] = None,
    ) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO posts
                (arc_id, post_type, platform, ticker, caption, media_path, remote_id, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (arc_id, post_type, platform, ticker, caption, media_path, remote_id, status, self._now()),
            )
            return int(cur.lastrowid)

    def get_recent_posts(self, limit: int = 10) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM posts ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Engagement Caps ---
    def count_today_actions(self, action_type: str) -> int:
        today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self._conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM engagement_log WHERE action_type = ? AND created_at LIKE ?",
                (action_type, f"{today_prefix}%"),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def log_engagement(
        self,
        action_type: str,
        target_user: str = "",
        target_media_id: str = "",
        note: str = "",
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO engagement_log (action_type, target_user, target_media_id, note, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (action_type, target_user, target_media_id, note, self._now()),
            )

    def has_engaged(self, action_type: str, target_media_id: str) -> bool:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT 1 FROM engagement_log WHERE action_type = ? AND target_media_id = ? LIMIT 1",
                (action_type, target_media_id),
            ).fetchone()
            return row is not None

    def set_memory(self, key: str, value: str) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO persona_memory (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, self._now()),
            )

    def get_memory(self, key: str, default: str = "") -> str:
        with self._conn() as conn:
            row = conn.execute("SELECT value FROM persona_memory WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default
