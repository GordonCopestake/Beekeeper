from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hives(
 id TEXT PRIMARY KEY, name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 100),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, archived_at TEXT
);
CREATE TABLE IF NOT EXISTS inspections(
 id TEXT PRIMARY KEY, hive_id TEXT NOT NULL REFERENCES hives(id) ON DELETE CASCADE,
 inspection_date TEXT NOT NULL, eggs_seen INTEGER NOT NULL DEFAULT 0,
 brood_seen INTEGER NOT NULL DEFAULT 0, queen_seen INTEGER NOT NULL DEFAULT 0,
 queen_cells INTEGER NOT NULL DEFAULT 0, swarmed INTEGER NOT NULL DEFAULT 0,
 queenless INTEGER NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT '' CHECK(length(notes)<=10000),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS inspections_hive_date ON inspections(hive_id, inspection_date DESC, created_at DESC);
CREATE TABLE IF NOT EXISTS inspection_actions(
 inspection_id TEXT NOT NULL REFERENCES inspections(id) ON DELETE CASCADE,
 action_code TEXT NOT NULL CHECK(action_code IN ('added_super','removed_super','added_queen_excluder','removed_queen_excluder','swapped_frames','added_frames')),
 PRIMARY KEY(inspection_id, action_code)
);
CREATE TABLE IF NOT EXISTS photos(
 id TEXT PRIMARY KEY, inspection_id TEXT NOT NULL REFERENCES inspections(id) ON DELETE CASCADE,
 original_name TEXT NOT NULL, display_name TEXT NOT NULL, thumbnail_name TEXT NOT NULL,
 mime_type TEXT NOT NULL, byte_size INTEGER NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
 original_filename TEXT, created_at TEXT NOT NULL, display_order INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS idempotency_keys(
 key TEXT PRIMARY KEY, scope TEXT NOT NULL, response_status INTEGER NOT NULL,
 response_json TEXT NOT NULL, created_at TEXT NOT NULL
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=10000")
    return db


@contextmanager
def transaction(db: sqlite3.Connection):
    try:
        db.execute("BEGIN IMMEDIATE")
        yield
        db.commit()
    except Exception:
        db.rollback()
        raise


def initialize(data_dir: Path) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    for folder in ("originals", "display", "thumbnails"):
        (data_dir / "photos" / folder).mkdir(parents=True, exist_ok=True)
    path = data_dir / "beehive.db"
    with connect(path) as db:
        db.executescript(SCHEMA)
        db.execute("INSERT OR IGNORE INTO schema_migrations VALUES (?,?)", (SCHEMA_VERSION, utcnow()))
    return path


def backup_database(db_path: Path, destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = destination / f"beehive-{stamp}.db"
    source = connect(db_path)
    target = sqlite3.connect(out)
    try:
        source.backup(target)
    finally:
        source.close(); target.close()
    photos = db_path.parent / "photos"
    if photos.exists():
        shutil.copytree(photos, destination / f"photos-{stamp}")
    return out


def row_dict(row: sqlite3.Row | None):
    return dict(row) if row else None


def dump_json(value) -> str:
    return json.dumps(value, separators=(",", ":"))

