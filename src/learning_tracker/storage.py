"""Storage layer: plain Python + SQLite. No MCP code lives here.

Keeping this layer MCP-free means:
  - you can test it with ordinary unit tests
  - the MCP server (next step) becomes a thin adapter on top
  - you could reuse it behind a CLI or web API without changes
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable
from functools import wraps
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

KINDS = ("article", "video", "course", "book", "paper", "repo")
STATUSES = ("todo", "in_progress", "done")

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL,
    url        TEXT,
    kind       TEXT NOT NULL,
    tags       TEXT NOT NULL DEFAULT '[]',   -- JSON list, e.g. ["mcp", "llm"]
    status     TEXT NOT NULL DEFAULT 'todo',
    notes      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class ItemNotFound(Exception):
    """Raised when an id doesn't exist.

    Later, the MCP layer turns this into an `isError` result, so the model
    can read the message and correct itself (e.g. search for the right id).
    """


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _normalize_tags(tags: list[str] | None) -> list[str]:
    # Lowercase, strip, de-duplicate, keep order: "LLM " and "llm" are the same tag.
    seen: list[str] = []
    for t in tags or []:
        t = t.strip().lower()
        if t and t not in seen:
            seen.append(t)
    return seen


def _validate(field: str, value: str, allowed: tuple[str, ...]) -> None:
    if value not in allowed:
        raise ValueError(f"Invalid {field} '{value}'. Must be one of: {', '.join(allowed)}")


F = TypeVar("F", bound=Callable[..., Any])


def _locked(fn: F) -> F:
    """Run one storage operation at a time.

    The MCP SDK runs sync tools in worker threads, so two calls could otherwise
    interleave on the shared connection.
    """

    @wraps(fn)
    def wrapper(self: "Storage", *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return fn(self, *args, **kwargs)

    return wrapper  # type: ignore[return-value]


class Storage:
    def __init__(self, db_path: str | Path = "tracker.db"):
        # check_same_thread=False: the connection is used from the SDK's worker threads.
        # Safe because every method holds self._lock.
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._lock = threading.RLock()  # re-entrant: update_status calls get_item while locked
        self.conn.row_factory = sqlite3.Row  # rows behave like dicts
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    # ---------- helpers ----------

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["tags"] = json.loads(d["tags"])
        return d

    # ---------- CRUD ----------

    @_locked
    def add_item(
        self,
        title: str,
        url: str | None = None,
        kind: str = "article",
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        title = title.strip()
        if not title:
            raise ValueError("Title must not be empty")
        _validate("kind", kind, KINDS)
        now = _now()
        cur = self.conn.execute(
            "INSERT INTO items (title, url, kind, tags, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (title, url, kind, json.dumps(_normalize_tags(tags)), now, now),
        )
        self.conn.commit()
        return self.get_item(cur.lastrowid)

    @_locked
    def get_item(self, item_id: int) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise ItemNotFound(f"No item with id {item_id}")
        return self._row_to_dict(row)

    @_locked
    def list_items(self, status: str | None = None, tag: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM items WHERE 1=1"
        params: list[Any] = []
        if status is not None:
            _validate("status", status, STATUSES)
            sql += " AND status = ?"
            params.append(status)
        if tag is not None:
            # json_each() expands the JSON tag list so we can match one tag exactly.
            sql += " AND EXISTS (SELECT 1 FROM json_each(items.tags) WHERE value = ?)"
            params.append(tag.strip().lower())
        sql += " ORDER BY updated_at DESC, id DESC"
        return [self._row_to_dict(r) for r in self.conn.execute(sql, params)]

    @_locked
    def update_status(self, item_id: int, status: str, notes: str | None = None) -> dict[str, Any]:
        _validate("status", status, STATUSES)
        self.get_item(item_id)  # raises ItemNotFound if missing
        if notes is None:
            self.conn.execute(
                "UPDATE items SET status = ?, updated_at = ? WHERE id = ?",
                (status, _now(), item_id),
            )
        else:
            self.conn.execute(
                "UPDATE items SET status = ?, notes = ?, updated_at = ? WHERE id = ?",
                (status, notes, _now(), item_id),
            )
        self.conn.commit()
        return self.get_item(item_id)

    @_locked
    def search_items(self, query: str) -> list[dict[str, Any]]:
        """Case-insensitive substring match on title, notes, url and tags."""
        like = f"%{query.strip().lower()}%"
        rows = self.conn.execute(
            "SELECT * FROM items WHERE lower(title) LIKE ? OR lower(notes) LIKE ? "
            "OR lower(coalesce(url, '')) LIKE ? OR lower(tags) LIKE ? "
            "ORDER BY updated_at DESC, id DESC",
            (like, like, like, like),
        )
        return [self._row_to_dict(r) for r in rows]

    @_locked
    def delete_item(self, item_id: int) -> dict[str, Any]:
        item = self.get_item(item_id)  # raises ItemNotFound if missing
        self.conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        self.conn.commit()
        return item  # return what was deleted, so the caller can confirm it

    # ---------- stats (feeds the tracker://stats resource later) ----------

    @_locked
    def stats(self, top_n_tags: int = 5) -> dict[str, Any]:
        total = self.conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        by_status = {s: 0 for s in STATUSES}
        for row in self.conn.execute("SELECT status, COUNT(*) AS n FROM items GROUP BY status"):
            by_status[row["status"]] = row["n"]
        top_tags = [
            {"tag": r["value"], "count": r["n"]}
            for r in self.conn.execute(
                "SELECT j.value, COUNT(*) AS n FROM items, json_each(items.tags) j "
                "GROUP BY j.value ORDER BY n DESC, j.value LIMIT ?",
                (top_n_tags,),
            )
        ]
        return {
            "total": total,
            "by_status": by_status,
            "completion_pct": round(100 * by_status["done"] / total, 1) if total else 0.0,
            "top_tags": top_tags,
        }
