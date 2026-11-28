"""Local SQLite audit log and structured record export."""

from __future__ import annotations

import json
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "out" / "audit.sqlite"


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA secure_delete=ON")
    return connection


def init_db() -> None:
    with connect() as connection:
        connection.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            user TEXT NOT NULL,
            job_id TEXT,
            field_id TEXT,
            action TEXT NOT NULL,
            detail TEXT
        );
        CREATE TABLE IF NOT EXISTS records (
            job_id TEXT NOT NULL,
            source_file TEXT,
            template TEXT,
            field_id TEXT NOT NULL,
            label_ar TEXT,
            label_fr TEXT,
            value TEXT,
            confidence REAL,
            source TEXT,
            reviewed INTEGER,
            updated_at TEXT,
            PRIMARY KEY (job_id, field_id)
        );
        """)


def log_event(user: str, action: str, job_id: str = "", field_id: str = "",
              detail: str = "") -> None:
    init_db()
    with connect() as connection:
        connection.execute(
            "INSERT INTO events (ts,user,job_id,field_id,action,detail) "
            "VALUES (?,?,?,?,?,?)",
            (datetime.now(timezone.utc).isoformat(), user, job_id, field_id,
             action, detail[:400]))


def sync_records(out_dir: Path | None = None) -> int:
    """Rebuild the records table from the reviewed job JSON files."""
    out_dir = out_dir or (ROOT / "out")
    init_db()
    count = 0
    with connect() as connection:
        connection.execute("DELETE FROM records")
        for directory in sorted(out_dir.iterdir()):
            result = directory / "result.json"
            if not result.exists():
                continue
            try:
                job = json.loads(result.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            for page in job.get("pages", []):
                for field in page["fields"]:
                    value = field.get("value", "")
                    if isinstance(value, list):
                        value = "، ".join(value)
                    connection.execute("""
                        INSERT OR REPLACE INTO records
                        (job_id,source_file,template,field_id,label_ar,label_fr,
                         value,confidence,source,reviewed,updated_at)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    """, (job["job_id"], page.get("source"), page.get("form_title"),
                          field["id"], field.get("label"), field.get("french"),
                          str(value), field.get("confidence", 0.0),
                          field.get("source"), int(bool(field.get("reviewed"))),
                          datetime.now(timezone.utc).isoformat()))
                    count += 1
    return count


def database_bytes() -> bytes:
    """A consistent copy, including changes still in the write-ahead log."""
    sync_records()
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "records.sqlite"
        source, target = connect(), sqlite3.connect(copy)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        return copy.read_bytes()
