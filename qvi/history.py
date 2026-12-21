"""SQLite-backed history of every dispatched QVI message."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ref           TEXT NOT NULL UNIQUE,
    internal_ref  TEXT,
    channel_id    INTEGER NOT NULL,
    channel_name  TEXT,
    message_id    INTEGER,
    author_id     INTEGER NOT NULL,
    author_name   TEXT NOT NULL,
    issued_by     TEXT,
    msg_type      TEXT NOT NULL,
    priority      TEXT NOT NULL,
    title         TEXT NOT NULL,
    content       TEXT NOT NULL,
    recipients    TEXT,
    extra_fields  TEXT,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_created ON messages (created_at DESC);
"""


class MessageHistory:
    """Async SQLite store for QVI message records."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._db: aiosqlite.Connection | None = None

    async def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(str(self.path))
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(SCHEMA)
        await self._migrate()
        await self._db.commit()

    async def _migrate(self) -> None:
        """Add columns introduced after the initial release."""
        cursor = await self._db.execute("PRAGMA table_info(messages)")
        columns = {row[1] for row in await cursor.fetchall()}
        if "issued_by" not in columns:
            await self._db.execute("ALTER TABLE messages ADD COLUMN issued_by TEXT")

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("MessageHistory is not initialised (call init()).")
        return self._db

    @staticmethod
    def _row_to_dict(row: aiosqlite.Row) -> dict[str, Any]:
        data = dict(row)
        if data.get("extra_fields"):
            try:
                data["extra_fields"] = json.loads(data["extra_fields"])
            except json.JSONDecodeError:
                data["extra_fields"] = []
        return data

    async def add(
        self,
        *,
        ref: str,
        internal_ref: str | None,
        channel_id: int,
        channel_name: str,
        message_id: int | None,
        author_id: int,
        author_name: str,
        issued_by: str | None,
        msg_type: str,
        priority: str,
        title: str,
        content: str,
        recipients: str | None,
        extra_fields: list[tuple[str, str]],
        created_at: str,
    ) -> int:
        cursor = await self.db.execute(
            """
            INSERT INTO messages
                (ref, internal_ref, channel_id, channel_name, message_id,
                 author_id, author_name, issued_by, msg_type, priority, title,
                 content, recipients, extra_fields, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ref,
                internal_ref,
                channel_id,
                channel_name,
                message_id,
                author_id,
                author_name,
                issued_by,
                msg_type,
                priority,
                title,
                content,
                recipients,
                json.dumps(extra_fields),
                created_at,
            ),
        )
        await self.db.commit()
        return cursor.lastrowid

    async def get_by_ref(self, ref: str) -> dict[str, Any] | None:
        async with self.db.execute(
            "SELECT * FROM messages WHERE ref = ?", (ref,)
        ) as cursor:
            row = await cursor.fetchone()
        return self._row_to_dict(row) if row else None

    async def get_by_message_id(self, message_id: int) -> dict[str, Any] | None:
        async with self.db.execute(
            "SELECT * FROM messages WHERE message_id = ?", (message_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return self._row_to_dict(row) if row else None

    async def list_recent(self, limit: int = 10) -> list[dict[str, Any]]:
        limit = max(1, min(limit, 25))
        async with self.db.execute(
            "SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,)
        ) as cursor:
            rows = await cursor.fetchall()
        return [self._row_to_dict(r) for r in rows]

    async def update(self, ref: str, **fields: Any) -> bool:
        if not fields:
            return False
        columns = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [ref]
        cursor = await self.db.execute(
            f"UPDATE messages SET {columns} WHERE ref = ?", values
        )
        await self.db.commit()
        return cursor.rowcount > 0

    async def delete(self, ref: str) -> bool:
        cursor = await self.db.execute("DELETE FROM messages WHERE ref = ?", (ref,))
        await self.db.commit()
        return cursor.rowcount > 0

    async def count(self) -> int:
        async with self.db.execute("SELECT COUNT(*) AS n FROM messages") as cursor:
            row = await cursor.fetchone()
        return int(row["n"]) if row else 0
