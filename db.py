import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

_DEFAULT_DB_PATH = Path(__file__).resolve().parent / "aegisswarm.db"
DB_PATH = _DEFAULT_DB_PATH
FIREBASE_KEY_PATH = Path(__file__).resolve().parent / "firebase-key.json"

_FIRESTORE_CLIENT: Any = None
_FIRESTORE_CHECKED: bool = False


def _get_firestore_client() -> Any:
    """
    Initialize and return a Google Cloud Firestore client using:
      1) st.secrets["firestore"] if present
      2) firebase-key.json if it exists locally
      3) Default firestore.Client() (Cloud Run attached GCP service account)
    Returns None to fall back to SQLite if unavailable or when DB_PATH is overridden for tests.
    """
    global _FIRESTORE_CLIENT, _FIRESTORE_CHECKED

    # If a test monkeypatches DB_PATH, use the isolated SQLite test database.
    if DB_PATH != _DEFAULT_DB_PATH:
        return None

    if _FIRESTORE_CHECKED:
        return _FIRESTORE_CLIENT

    _FIRESTORE_CHECKED = True
    try:
        from google.cloud import firestore  # type: ignore
    except ImportError:
        _FIRESTORE_CLIENT = None
        return None

    # 1) st.secrets["firestore"]
    try:
        import streamlit as st

        if hasattr(st, "secrets") and "firestore" in st.secrets:
            _FIRESTORE_CLIENT = firestore.Client.from_service_account_info(
                dict(st.secrets["firestore"])
            )
            return _FIRESTORE_CLIENT
    except Exception:
        pass

    # 2) Local firebase-key.json
    if FIREBASE_KEY_PATH.exists():
        try:
            _FIRESTORE_CLIENT = firestore.Client.from_service_account_json(
                str(FIREBASE_KEY_PATH)
            )
            return _FIRESTORE_CLIENT
        except Exception:
            pass

    # 3) Default GCP service account (Cloud Run / ADC)
    try:
        _FIRESTORE_CLIENT = firestore.Client()
        return _FIRESTORE_CLIENT
    except Exception:
        _FIRESTORE_CLIENT = None
        return None


def _next_int_id() -> int:
    """Generate a monotonically increasing integer ID for Firestore documents."""
    return int(time.time() * 1000)


def get_connection() -> sqlite3.Connection:
    """Return a SQLite connection configured for multi-threaded Streamlit use."""
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Initialize Firestore if available, otherwise create SQLite tables."""
    if _get_firestore_client() is not None:
        return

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
    """Insert a lost or found item into Firestore or SQLite and return its ID."""
    fs = _get_firestore_client()
    if fs is not None:
        item_id = _next_int_id()
        fs.collection("items").document(str(item_id)).set(
            {
                "id": item_id,
                "item_type": item_type,
                "title": title,
                "description": description,
                "location": location,
                "timestamp": timestamp,
                "image_path": image_path,
                "structured_tags": structured_tags or {},
                "embedding": embedding or [],
                "status": status,
                "handoff_plan": handoff_plan,
                "lat": lat,
                "lng": lng,
            }
        )
        return item_id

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
    """Retrieve items from Firestore or SQLite, optionally filtered by item_type."""
    fs = _get_firestore_client()
    if fs is not None:
        query = fs.collection("items")
        if item_type:
            query = query.where("item_type", "==", item_type)
        items = [doc.to_dict() for doc in query.stream() if doc.exists]
        items.sort(key=lambda x: int(x.get("id", 0)), reverse=True)
        return items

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
    fs = _get_firestore_client()
    if fs is not None:
        updates: dict[str, Any] = {"status": status}
        if handoff_plan is not None:
            updates["handoff_plan"] = handoff_plan
        fs.collection("items").document(str(item_id)).update(updates)
        return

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
    created_at = datetime.now().replace(microsecond=0).isoformat()
    fs = _get_firestore_client()
    if fs is not None:
        note_id = _next_int_id()
        fs.collection("notifications").document(str(note_id)).set(
            {
                "id": note_id,
                "message": message,
                "match_score": float(match_score),
                "created_at": created_at,
                "is_read": 0,
            }
        )
        return note_id

    init_db()
    conn = get_connection()
    try:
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
    fs = _get_firestore_client()
    if fs is not None:
        query = fs.collection("notifications")
        if unread_only:
            query = query.where("is_read", "==", 0)
        notes = [doc.to_dict() for doc in query.stream() if doc.exists]
        notes.sort(key=lambda x: int(x.get("id", 0)), reverse=True)
        return notes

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
    fs = _get_firestore_client()
    if fs is not None:
        for doc in fs.collection("notifications").where("is_read", "==", 0).stream():
            doc.reference.update({"is_read": 1})
        return

    init_db()
    conn = get_connection()
    try:
        conn.execute("UPDATE notifications SET is_read = 1 WHERE is_read = 0")
        conn.commit()
    finally:
        conn.close()


def clear_db() -> None:
    """Remove all records from items and notifications."""
    fs = _get_firestore_client()
    if fs is not None:
        for collection_name in ("items", "notifications"):
            for doc in fs.collection(collection_name).stream():
                doc.reference.delete()
        return

    init_db()
    conn = get_connection()
    try:
        conn.execute("DELETE FROM items")
        conn.execute("DELETE FROM notifications")
        conn.commit()
    finally:
        conn.close()
