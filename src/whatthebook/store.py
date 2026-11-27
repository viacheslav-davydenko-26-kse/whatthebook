"""SQLite-backed stage cache: one row per (item_id, stage, version)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

M = TypeVar("M", bound=BaseModel)

SCHEMA = """
CREATE TABLE IF NOT EXISTS results (
    item_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    data TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (item_id, stage)
);
"""


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def get(self, item_id: str, stage: str, version: int, model: type[M]) -> M | None:
        row = self.db.execute(
            "SELECT data FROM results WHERE item_id=? AND stage=? AND version=? AND status='ok'",
            (item_id, stage, version),
        ).fetchone()
        return model.model_validate_json(row[0]) if row else None

    def get_any(self, item_id: str, stage: str, version: int, model: type[M]) -> M | None:
        """Like get(), whatever the status (e.g. a cached `blocked` attempt that must be retried)."""
        row = self.db.execute("SELECT data FROM results WHERE item_id=? AND stage=? AND version=?",
                              (item_id, stage, version)).fetchone()
        return model.model_validate_json(row[0]) if row else None

    def put(self, item_id: str, stage: str, version: int, obj: BaseModel, status: str = "ok") -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO results VALUES (?,?,?,?,?,?)",
            (item_id, stage, version, status, obj.model_dump_json(),
             datetime.now(timezone.utc).isoformat()),
        )
        self.db.commit()

    def get_json(self, item_id: str, stage: str, version: int):
        row = self.db.execute(
            "SELECT data FROM results WHERE item_id=? AND stage=? AND version=? AND status='ok'",
            (item_id, stage, version),
        ).fetchone()
        return json.loads(row[0]) if row else None

    def put_json(self, item_id: str, stage: str, version: int, data, status: str = "ok") -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO results VALUES (?,?,?,?,?,?)",
            (item_id, stage, version, status, json.dumps(data, ensure_ascii=False),
             datetime.now(timezone.utc).isoformat()),
        )
        self.db.commit()

    def invalidate(self, stage: str) -> int:
        cur = self.db.execute("DELETE FROM results WHERE stage=?", (stage,))
        self.db.commit()
        return cur.rowcount

    def iter_stage_prefix(self, prefix: str, version: int, model: type[M]):
        """(item_id, stage, obj) for every row whose stage starts with `prefix`, whatever its status."""
        rows = self.db.execute("SELECT item_id, stage, data FROM results WHERE stage LIKE ? AND version=?",
                               (prefix + "%", version)).fetchall()
        for item_id, stage, data in rows:
            yield item_id, stage, model.model_validate_json(data)
