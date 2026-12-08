import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

DB_PATH = Path(__file__).resolve().parent / "aegisswarm.db"


def get_connection() -> sqlite3.Connection:
    """Return a SQLite connection configured for multi-threaded Streamlit use."""
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Initialize the SQLite database and create the items table if missing."""
    conn = get_connection()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_type TEXT NOT NULL CHECK(item_type IN ('lost', 'found')),
                title TEXT NOT NULL,
                description TEXT,
                location TEXT,
                timestamp TEXT NOT NULL,
                image_path TEXT,
                structured_tags TEXT,
                embedding TEXT,
                status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'recovered')),
                handoff_plan TEXT,
                lat REAL,
                lng REAL
            )
            """
        )
        existing_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(items)").fetchall()
        }
        if "lat" not in existing_cols:
            conn.execute("ALTER TABLE items ADD COLUMN lat REAL")
        if "lng" not in existing_cols:
            conn.execute("ALTER TABLE items ADD COLUMN lng REAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message TEXT NOT NULL,
                match_score REAL DEFAULT 0.0,
                created_at TEXT NOT NULL,
                is_read INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def insert_item(
    item_type: str,
    title: str,
    description: str,
    location: str,
    timestamp: str,
    image_path: Optional[str] = None,
    structured_tags: Optional[dict[str, Any]] = None,
    embedding: Optional[list[float]] = None,
    status: str = "open",
    handoff_plan: Optional[str] = None,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
) -> int:
    """Insert a lost or found item into the database and return its row ID."""
    init_db()
    conn = get_connection()
    try:
        tags_json = json.dumps(structured_tags or {})
        embedding_json = json.dumps(embedding or [])
        cursor = conn.execute(
            """
            INSERT INTO items (
                item_type, title, description, location, timestamp,
                image_path, structured_tags, embedding, status, handoff_plan,
                lat, lng
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item_type,
                title,
                description,
                location,
                timestamp,
                image_path,
                tags_json,
                embedding_json,
                status,
                handoff_plan,
                lat,
                lng,
            ),
        )
        conn.commit()
        return int(cursor.lastrowid)
    finally:
        conn.close()


def get_items(item_type: Optional[str] = None) -> list[dict[str, Any]]:
    """Retrieve items from the database, optionally filtered by item_type."""
    init_db()
    conn = get_connection()
    try:
        if item_type:
            rows = conn.execute(
                "SELECT * FROM items WHERE item_type = ? ORDER BY id DESC",
                (item_type,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM items ORDER BY id DESC").fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["structured_tags"] = (
                json.loads(item["structured_tags"]) if item.get("structured_tags") else {}
            )
            item["embedding"] = (
                json.loads(item["embedding"]) if item.get("embedding") else []
            )
            results.append(item)
        return results
    finally:
        conn.close()


def update_item_status(
    item_id: int, status: str, handoff_plan: Optional[str] = None
) -> None:
    """Update an item's status and optionally record a handoff plan."""
    init_db()
    conn = get_connection()
    try:
        if handoff_plan is not None:
            conn.execute(
                "UPDATE items SET status = ?, handoff_plan = ? WHERE id = ?",
                (status, handoff_plan, item_id),
            )
        else:
            conn.execute(
                "UPDATE items SET status = ? WHERE id = ?",
                (status, item_id),
            )
        conn.commit()
    finally:
        conn.close()


def add_notification(message: str, match_score: float = 0.0) -> int:
    """Insert a new real-time notification and return its row ID."""
    init_db()
    conn = get_connection()
    try:
        created_at = datetime.now().replace(microsecond=0).isoformat()
        cursor = conn.execute(
            """
            INSERT INTO notifications (message, match_score, created_at, is_read)
            VALUES (?, ?, ?, 0)
            """,
            (message, float(match_score), created_at),
        )
        conn.commit()
        return int(cursor.lastrowid)
    finally:
        conn.close()


def get_notifications(unread_only: bool = False) -> list[dict[str, Any]]:
    """Retrieve notifications ordered newest-first, optionally filtered to unread."""
    init_db()
    conn = get_connection()
    try:
        if unread_only:
            rows = conn.execute(
                "SELECT * FROM notifications WHERE is_read = 0 ORDER BY id DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM notifications ORDER BY id DESC"
            ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def mark_all_read() -> None:
    """Mark all unread notifications as read."""
    init_db()
    conn = get_connection()
    try:
        conn.execute("UPDATE notifications SET is_read = 1 WHERE is_read = 0")
        conn.commit()
    finally:
        conn.close()


def clear_db() -> None:
    """Remove all records from items and notifications tables."""
    init_db()
    conn = get_connection()
    try:
        conn.execute("DELETE FROM items")
        conn.execute("DELETE FROM notifications")
        conn.commit()
    finally:
        conn.close()
