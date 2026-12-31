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
import re
import sqlite3
import stat
import uuid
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


def prepare_file(path: Path, *, create: bool = True) -> None:
    """Validate a private regular file, optionally creating it explicitly."""
    if create:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    parent = path.parent.stat()
    if parent.st_uid != os.getuid() or parent.st_mode & 0o022:
        raise PermissionError("Use an owner-controlled journal directory")
    flags = os.O_RDONLY | os.O_NOFOLLOW
    if create:
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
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

    def _uri(self, mode: str) -> str:
        return self.path.absolute().as_uri() + f"?mode={mode}"

    def _identity(self, db: sqlite3.Connection) -> str:
        rows = db.execute("SELECT role, journal_id FROM first_light_meta").fetchall()
        if len(rows) != 1 or rows[0][0] != self.role:
            raise ValueError("Journal role does not match")
        value = rows[0][1]
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
            raise ValueError("Invalid journal identity")
        return value

    @staticmethod
    def _check_schema(db: sqlite3.Connection) -> None:
        db.execute(
            "SELECT role, request_id, fingerprint, context, stage, action, result, "
            "created_at, updated_at FROM first_light_requests LIMIT 0"
        )
        db.execute(
            "SELECT sequence, role, request_id, stage, recorded_at "
            "FROM first_light_events LIMIT 0"
        )

    def initialize(self) -> str:
        """Explicit local provisioning; preserve v2 records and never reset IDs."""
        prepare_file(self.path)
        with closing(sqlite3.connect(self._uri("rw"), uri=True, timeout=5)) as db, db:
            db.execute("PRAGMA synchronous = FULL")
            db.execute("BEGIN IMMEDIATE")
            tables = {
                row[0]
                for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            v2_tables = {"first_light_requests", "first_light_events"}
            v3_tables = v2_tables | {"first_light_meta"}
            if tables not in (set(), v2_tables, v3_tables):
                raise ValueError("Not a complete, dedicated First Light journal")
            if tables == v3_tables:
                self._check_schema(db)
                return self._identity(db)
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
            if (
                db.execute(
                    "SELECT 1 FROM first_light_requests WHERE role != ? LIMIT 1",
                    (self.role,),
                ).fetchone()
                or db.execute(
                    "SELECT 1 FROM first_light_events WHERE role != ? LIMIT 1",
                    (self.role,),
                ).fetchone()
            ):
                raise ValueError("Journal contains records for a different role")
            db.execute("""CREATE TABLE IF NOT EXISTS first_light_meta (
                    role TEXT PRIMARY KEY, journal_id TEXT NOT NULL
                )""")
            if "first_light_meta" not in tables:
                db.execute(
                    "INSERT INTO first_light_meta VALUES (?, ?)",
                    (self.role, uuid.uuid4().hex),
                )
            return self._identity(db)

    def identity(self, *, check_integrity: bool = False) -> str:
        """Read the identity; never silently create or reinitialise a lost DB."""
        prepare_file(self.path, create=False)
        with closing(sqlite3.connect(self._uri("ro"), uri=True, timeout=5)) as db:
            db.execute("BEGIN")
            journal_id = self._identity(db)
            if check_integrity and db.execute("PRAGMA quick_check").fetchall() != [
                ("ok",)
            ]:
                raise ValueError("Journal integrity check failed")
            # Verify the two expected tables exist, even for an empty journal.
            self._check_schema(db)
            return journal_id

    @contextmanager
    def _write(self, expected_id: str | None = None) -> Iterator[sqlite3.Connection]:
        prepare_file(self.path, create=False)
        with closing(sqlite3.connect(self._uri("rw"), uri=True, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous = FULL")
            db.execute("BEGIN IMMEDIATE")
            actual_id = self._identity(db)
            self._check_schema(db)
            if expected_id is not None and actual_id != expected_id:
                raise ValueError("Journal identity changed")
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
        expected_id: str | None = None,
    ) -> tuple[bool, Record]:
        """Atomically record a new claim or retrieve the existing one."""
        now = timestamp()
        metadata = json.dumps(context or {}, sort_keys=True)
        with self._write(expected_id) as db:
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
        expected_id: str | None = None,
    ) -> Record:
        """Commit a state transition; allow an identical concurrent completion."""
        raw = json.dumps(result, sort_keys=True) if result is not None else None
        with self._write(expected_id) as db:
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
        prepare_file(self.path, create=False)
        # Open read-only; inspecting status never claims or changes a request.
        with closing(sqlite3.connect(self._uri("ro"), uri=True, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            journal_id = self._identity(db)
            row = self._row(db, request_id)
            record = _record(row)
            events = db.execute(
                """SELECT stage, recorded_at FROM first_light_events
                   WHERE role=? AND request_id=? ORDER BY sequence""",
                (self.role, request_id),
            ).fetchall()
            return {
                "role": self.role,
                "journal_id": journal_id,
                "request_id": request_id,
                "stage": record.stage,
                "context": json.loads(row["context"]),
                "action": record.action,
                "result": record.result,
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "history": [dict(event) for event in events],
            }
