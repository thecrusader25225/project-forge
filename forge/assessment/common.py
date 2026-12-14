
import hashlib
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data" / "forge_v2.db"


def connect():
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Database not found: {DB_PATH}")

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def stable_hash(value):
    content = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        default=str
    )
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def get_ideas(connection):
    return connection.execute(
        "SELECT * FROM ideas ORDER BY id"
    ).fetchall()


def save_result(connection, table, idea_id, input_hash, result, version="1"):
    connection.execute(
        f"""
        INSERT INTO {table}
        (idea_id, input_hash, version, result_json, updated_at)
        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)

        ON CONFLICT(idea_id) DO UPDATE SET
            input_hash = excluded.input_hash,
            version = excluded.version,
            result_json = excluded.result_json,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            idea_id,
            input_hash,
            version,
            json.dumps(result, ensure_ascii=False, sort_keys=True)
        )
    )
