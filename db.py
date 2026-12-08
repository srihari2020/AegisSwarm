import json
import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv

load_dotenv()

_DEFAULT_DB_PATH = Path(__file__).resolve().parent / "aegisswarm.db"
DB_PATH = _DEFAULT_DB_PATH

_FIRESTORE_CLIENT: Any = None
_FIRESTORE_CHECKED: bool = False


def _get_firestore_client() -> Any:
    """
    Initialize and return a Firebase Admin Firestore client using environment variables:
      FIREBASE_PROJECT_ID, FIREBASE_PRIVATE_KEY_ID, FIREBASE_PRIVATE_KEY,
      FIREBASE_CLIENT_EMAIL, FIREBASE_CLIENT_ID
    Falls back to SQLite if env vars or firebase-admin are unavailable,
    or when DB_PATH is overridden in unit tests.
    """
    global _FIRESTORE_CLIENT, _FIRESTORE_CHECKED

    if DB_PATH != _DEFAULT_DB_PATH:
        return None

    if _FIRESTORE_CHECKED:
        return _FIRESTORE_CLIENT

    _FIRESTORE_CHECKED = True

    project_id = os.getenv("FIREBASE_PROJECT_ID", "").strip()
    private_key_id = os.getenv("FIREBASE_PRIVATE_KEY_ID", "").strip()
    private_key = os.getenv("FIREBASE_PRIVATE_KEY", "").strip().replace("\\n", "\n")
    client_email = os.getenv("FIREBASE_CLIENT_EMAIL", "").strip()
    client_id = os.getenv("FIREBASE_CLIENT_ID", "").strip()

    if not (project_id and private_key and client_email):
        _FIRESTORE_CLIENT = None
        return None

    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
    except ImportError:
        _FIRESTORE_CLIENT = None
        return None

    try:
        if not firebase_admin._apps:
            cred_info = {
                "type": "service_account",
                "project_id": project_id,
                "private_key_id": private_key_id,
                "private_key": private_key,
                "client_email": client_email,
                "client_id": client_id,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
                "client_x509_cert_url": (
                    f"https://www.googleapis.com/robot/v1/metadata/x509/"
                    f"{client_email.replace('@', '%40')}"
                ),
            }
            cred = credentials.Certificate(cred_info)
            firebase_admin.initialize_app(cred)

        _FIRESTORE_CLIENT = firestore.client()
        return _FIRESTORE_CLIENT
    except Exception:
        _FIRESTORE_CLIENT = None
        return None


def _next_int_id() -> int:
    """Generate a monotonically increasing integer ID for Firestore documents."""
    return int(time.time() * 1000)


def get_connection() -> sqlite3.Connection:
    """Return a SQLite connection configured for multi-threaded use."""
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Initialize Firestore if configured, otherwise create SQLite tables."""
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
                lng REAL,
                user_email TEXT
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
        if "user_email" not in existing_cols:
            conn.execute("ALTER TABLE items ADD COLUMN user_email TEXT")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message TEXT NOT NULL,
                match_score REAL DEFAULT 0.0,
                created_at TEXT NOT NULL,
                is_read INTEGER NOT NULL DEFAULT 0,
                user_email TEXT
            )
            """
        )
        notif_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(notifications)").fetchall()
        }
        if "user_email" not in notif_cols:
            conn.execute("ALTER TABLE notifications ADD COLUMN user_email TEXT")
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
    user_email: Optional[str] = None,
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
                "user_email": user_email,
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
                lat, lng, user_email
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                user_email,
            ),
        )
        conn.commit()
        return int(cursor.lastrowid)
    finally:
        conn.close()


def get_items(
    item_type: Optional[str] = None,
    user_email: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Retrieve items from Firestore or SQLite, optionally filtered by item_type or user_email."""
    fs = _get_firestore_client()
    if fs is not None:
        query = fs.collection("items")
        if item_type:
            query = query.where("item_type", "==", item_type)
        items = [doc.to_dict() for doc in query.stream() if doc.exists]
        if user_email:
            items = [
                i for i in items
                if i.get("user_email") in (None, "", user_email)
            ]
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
            if user_email and item.get("user_email") not in (None, "", user_email):
                continue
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


def add_notification(
    message: str,
    match_score: float = 0.0,
    user_email: Optional[str] = None,
) -> int:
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
                "user_email": user_email,
            }
        )
        return note_id

    init_db()
    conn = get_connection()
    try:
        cursor = conn.execute(
            """
            INSERT INTO notifications (message, match_score, created_at, is_read, user_email)
            VALUES (?, ?, ?, 0, ?)
            """,
            (message, float(match_score), created_at, user_email),
        )
        conn.commit()
        return int(cursor.lastrowid)
    finally:
        conn.close()


def get_notifications(
    unread_only: bool = False,
    user_email: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Retrieve notifications ordered newest-first, optionally filtered to unread."""
    fs = _get_firestore_client()
    if fs is not None:
        query = fs.collection("notifications")
        if unread_only:
            query = query.where("is_read", "==", 0)
        notes = [doc.to_dict() for doc in query.stream() if doc.exists]
        if user_email:
            notes = [
                n for n in notes
                if n.get("user_email") in (None, "", user_email)
            ]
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
        notes = [dict(row) for row in rows]
        if user_email:
            notes = [
                n for n in notes
                if n.get("user_email") in (None, "", user_email)
            ]
        return notes
    finally:
        conn.close()


def mark_all_read(user_email: Optional[str] = None) -> None:
    """Mark all unread notifications as read."""
    fs = _get_firestore_client()
    if fs is not None:
        for doc in fs.collection("notifications").where("is_read", "==", 0).stream():
            data = doc.to_dict() or {}
            if user_email and data.get("user_email") not in (None, "", user_email):
                continue
            doc.reference.update({"is_read": 1})
        return

    init_db()
    conn = get_connection()
    try:
        if user_email:
            conn.execute(
                "UPDATE notifications SET is_read = 1 WHERE is_read = 0 AND (user_email IS NULL OR user_email = '' OR user_email = ?)",
                (user_email,),
            )
        else:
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
