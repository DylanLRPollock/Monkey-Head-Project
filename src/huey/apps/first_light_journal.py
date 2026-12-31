"""Local durable claim and receipt journal for First Light.

A Body claim is committed *before* the output is touched. An interrupted
claim must never be replayed automatically. SQLite serializes claims across
processes on the same local filesystem; this is not distributed exactly-once.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


def default_journal(role: str) -> Path:
    return Path.home() / ".local/state/huey/first-light" / f"{role}.sqlite3"


def fingerprint(message: dict[str, object]) -> str:
    """Bind a request ID to its original input and local configuration."""
    canonical = json.dumps(message, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def timestamp() -> str:
    return datetime.now(UTC).isoformat()


def prepare_file(path: Path) -> None:
    """Create a private regular file in an operator-owned directory."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    parent = path.parent.stat()
    if parent.st_uid != os.getuid() or parent.st_mode & 0o022:
        raise PermissionError("Use an owner-controlled journal directory")
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            raise PermissionError("Journal must be an owner-only regular file")
    finally:
        os.close(descriptor)


@dataclass(frozen=True)
class Record:
    request_id: str
    stage: str
    action: str | None
    result: dict[str, object] | None


def _record(row: sqlite3.Row) -> Record:
    raw = row["result"]
    result = json.loads(raw) if raw is not None else None
    if result is not None and not isinstance(result, dict):
        raise ValueError("Invalid stored First Light receipt")
    return Record(row["request_id"], row["stage"], row["action"], result)


class FirstLightJournal:
    """Role-local, persistent state with transactional transition history."""

    def __init__(self, path: Path, role: str) -> None:
        if role not in ("core", "body"):
            raise ValueError("Invalid journal role")
        self.path = path
        self.role = role

    @contextmanager
    def exclusive_body(self) -> Iterator[None]:
        """Serialize all requests at one Body, even when their IDs differ."""
        if self.role != "body":
            raise ValueError("Only Body has a physical-output lock")
        lock = self.path.with_name(self.path.name + ".lock")
        prepare_file(lock)
        with lock.open("rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        prepare_file(self.path)
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous = FULL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS first_light_requests (
                    role TEXT NOT NULL, request_id TEXT NOT NULL,
                    fingerprint TEXT NOT NULL, context TEXT NOT NULL, stage TEXT NOT NULL,
                    action TEXT, result TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    PRIMARY KEY (role, request_id)
                )""")
            db.execute("""CREATE TABLE IF NOT EXISTS first_light_events (
                    sequence INTEGER PRIMARY KEY,
                    role TEXT NOT NULL, request_id TEXT NOT NULL,
                    stage TEXT NOT NULL, recorded_at TEXT NOT NULL
                )""")
            yield db

    def _row(self, db: sqlite3.Connection, request_id: str) -> sqlite3.Row:
        row = db.execute(
            "SELECT * FROM first_light_requests WHERE role=? AND request_id=?",
            (self.role, request_id),
        ).fetchone()
        if row is None:
            raise KeyError("First Light request not found")
        return row  # type: ignore[no-any-return]  # sqlite row factory set above

    def _event(self, db: sqlite3.Connection, request_id: str, stage: str) -> None:
        db.execute(
            """INSERT INTO first_light_events
               (role, request_id, stage, recorded_at) VALUES (?, ?, ?, ?)""",
            (self.role, request_id, stage, timestamp()),
        )

    def claim(
        self,
        request_id: str,
        binding: str,
        stage: str,
        *,
        context: dict[str, object] | None = None,
    ) -> tuple[bool, Record]:
        """Atomically record a new claim or retrieve the existing one."""
        now = timestamp()
        metadata = json.dumps(context or {}, sort_keys=True)
        with self._write() as db:
            cursor = db.execute(
                """INSERT OR IGNORE INTO first_light_requests
                   (role, request_id, fingerprint, context, stage, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (self.role, request_id, binding, metadata, stage, now, now),
            )
            created = cursor.rowcount == 1
            row = self._row(db, request_id)
            if row["fingerprint"] != binding:
                raise ValueError("Request ID is already bound to different input")
            if created:
                self._event(db, request_id, stage)
            return created, _record(row)

    def transition(
        self,
        request_id: str,
        expected: str,
        stage: str,
        *,
        action: str | None = None,
        result: dict[str, object] | None = None,
    ) -> Record:
        """Commit a state transition; allow an identical concurrent completion."""
        raw = json.dumps(result, sort_keys=True) if result is not None else None
        with self._write() as db:
            previous = self._row(db, request_id)
            if previous["stage"] != expected:
                if (
                    previous["stage"] == stage
                    and previous["action"] == action
                    and previous["result"] == raw
                ):
                    return _record(previous)
                raise RuntimeError("First Light state changed unexpectedly")
            db.execute(
                """UPDATE first_light_requests
                   SET stage=?, action=?, result=?, updated_at=?
                   WHERE role=? AND request_id=?""",
                (stage, action, raw, timestamp(), self.role, request_id),
            )
            self._event(db, request_id, stage)
            return _record(self._row(db, request_id))

    def inspect(self, request_id: str) -> dict[str, object]:
        """Read existing state and transition history without creating a journal."""
        if not self.path.is_file() or self.path.is_symlink():
            raise FileNotFoundError("First Light journal not found")
        # Open read-only; inspecting status never claims or changes a request.
        uri = self.path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            row = self._row(db, request_id)
            record = _record(row)
            events = db.execute(
                """SELECT stage, recorded_at FROM first_light_events
                   WHERE role=? AND request_id=? ORDER BY sequence""",
                (self.role, request_id),
            ).fetchall()
            return {
                "role": self.role,
                "request_id": request_id,
                "stage": record.stage,
                "context": json.loads(row["context"]),
                "action": record.action,
                "result": record.result,
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "history": [dict(event) for event in events],
            }
