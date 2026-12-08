import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode

from dotenv import load_dotenv
from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import agents  # noqa: E402
import db  # noqa: E402

load_dotenv()

MAX_TITLE_LEN = 120
MAX_DESC_LEN = 1500
MAX_LOCATION_LEN = 200
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
SESSION_COOKIE = "aegis_session"
_EPHEMERAL_SECRET = secrets.token_hex(32)

app = FastAPI(title="AegisSwarm API", version="2.0.0", redirect_slashes=False)
router = APIRouter()


class _VercelPathMiddleware:
    """Restore the original request path passed through Vercel's rewrite query."""

    def __init__(self, asgi_app: Any) -> None:
        self.asgi_app = asgi_app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") == "http":
            qs = scope.get("query_string", b"").decode("utf-8", errors="ignore")
            params = parse_qsl(qs, keep_blank_values=True)
            original_path = None
            filtered: list[tuple[str, str]] = []
            for k, v in params:
                if k == "__path" and original_path is None:
                    original_path = v
                elif k == "__vpath" and original_path is None:
                    original_path = "/api/" + v.lstrip("/")
                else:
                    filtered.append((k, v))
            if original_path is not None:
                scope["path"] = original_path if original_path.startswith("/") else "/" + original_path
                scope["query_string"] = urlencode(filtered).encode("utf-8")
        await self.asgi_app(scope, receive, send)


app.add_middleware(_VercelPathMiddleware)


# --- Helpers ---
def _auth_secret() -> bytes:
    secret = os.getenv("AUTH_SECRET", "").strip() or _EPHEMERAL_SECRET
    return secret.encode("utf-8")


def _sign_token(payload: dict[str, Any]) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    sig = hmac.new(_auth_secret(), raw.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def _verify_token(token: Optional[str]) -> Optional[dict[str, Any]]:
    if not token or "." not in token:
        return None
    raw, sig = token.rsplit(".", 1)
    expected = hmac.new(_auth_secret(), raw.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
        if data.get("exp", 0) < time.time():
            return None
        return data
    except Exception:
        return None


def _get_current_user(request: Request) -> Optional[dict[str, str]]:
    token = request.cookies.get(SESSION_COOKIE)
    data = _verify_token(token)
    if not data or not data.get("email"):
        return None
    return {"email": str(data["email"]), "name": str(data.get("name") or data["email"])}


def _set_session_cookie(response: Response, email: str, name: str, is_https: bool) -> None:
    payload = {
        "email": email,
        "name": name,
        "exp": int(time.time()) + 60 * 60 * 24 * 7,
    }
    token = _sign_token(payload)
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
        max_age=60 * 60 * 24 * 7,
    )


def _base_url(request: Request) -> str:
    """Build scheme + host dynamically from Vercel forwarded headers or request.base_url."""
    fwd_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    fwd_host = request.headers.get("x-forwarded-host", "").split(",")[0].strip()
    host = fwd_host or request.headers.get("host", "").split(",")[0].strip()
    if fwd_proto and host:
        return f"{fwd_proto}://{host}"
    if host:
        return f"{request.url.scheme}://{host}"
    return str(request.base_url).rstrip("/")


def _safe_error(exc: Exception) -> str:
    msg = str(exc)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key:
        msg = msg.replace(api_key, "[REDACTED_API_KEY]")
    return re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[REDACTED_API_KEY]", msg)


def _format_time_delta(lost_ts: str, found_ts: str) -> str:
    try:
        lost_dt = datetime.fromisoformat(lost_ts.strip().replace("Z", "+00:00")).replace(tzinfo=None)
        found_dt = datetime.fromisoformat(found_ts.strip().replace("Z", "+00:00")).replace(tzinfo=None)
        total_seconds = max(0, int((found_dt - lost_dt).total_seconds()))
    except (ValueError, TypeError):
        return "Time delta unavailable"
    if total_seconds < 60:
        return "Found <1m after lost"
    minutes = total_seconds // 60
    if minutes < 60:
        return f"Found {minutes}m after lost"
    hours = minutes // 60
    rem_minutes = minutes % 60
    if hours < 24:
        return f"Found {hours}h {rem_minutes}m after lost" if rem_minutes else f"Found {hours}h after lost"
    days = hours // 24
    rem_hours = hours % 24
    return f"Found {days}d {rem_hours}h after lost" if rem_hours else f"Found {days}d after lost"


def _generate_claim_code(lost_id: int, found_id: int) -> str:
    code_num = 4000 + ((lost_id * 137 + found_id * 53) % 5900)
    return f"AS - {' '.join(str(code_num))}"


def _mask_found_item(item: dict[str, Any]) -> dict[str, Any]:
    """Seal sensitive description & hidden verification traits on open Found items."""
    safe = dict(item)
    safe.pop("embedding", None)
    if safe.get("item_type") == "found" and safe.get("status") != "recovered":
        safe["description"] = None
        tags = dict(safe.get("structured_tags") or {})
        tags.pop("hidden_verification_details", None)
        safe["structured_tags"] = tags
    return safe


def _ensure_initial_data() -> None:
    """Silently seed 3 realistic campus items if the database is empty."""
    if db.get_items():
        return
    now = datetime.now().replace(microsecond=0)
    sample_items = [
        {
            "item_type": "lost",
            "title": "Brown Leather Bifold Wallet",
            "description": (
                "Lost my worn dark brown leather bifold wallet near the Science Library "
                "cafeteria. Has a faint coffee ring stain on the back, a small brass "
                "compass charm tucked in the coin pocket, and a metro card with a "
                "yellow smiley sticker."
            ),
            "location": "Science Library Cafeteria",
            "timestamp": (now - timedelta(hours=4)).isoformat(),
            "lat": 17.4405,
            "lng": 78.3484,
            "fallback_tags": {
                "category": "Wallet",
                "primary_color": "Brown",
                "brand": "Unknown",
                "hidden_verification_details": [
                    "Faint coffee ring stain on back",
                    "Small brass compass charm in coin pocket",
                    "Metro card with yellow smiley sticker",
                ],
            },
            "fallback_embedding": [0.92, 0.35, 0.12, 0.08],
        },
        {
            "item_type": "found",
            "title": "Dark Brown Leather Wallet",
            "description": (
                "Found a dark brown leather bifold wallet under a booth at the Science "
                "Library Cafe. Back leather has a circular coffee stain, inside the "
                "zippered pocket is a tiny brass compass charm, and there is a transit "
                "card with a yellow smiley face sticker."
            ),
            "location": "Science Library Cafe - Booth 4",
            "timestamp": (now - timedelta(hours=2)).isoformat(),
            "lat": 17.4406,
            "lng": 78.3486,
            "fallback_tags": {
                "category": "Wallet",
                "primary_color": "Dark Brown",
                "brand": "Unknown",
                "hidden_verification_details": [
                    "Circular coffee stain on back leather",
                    "Tiny brass compass charm in zippered pocket",
                    "Transit card with yellow smiley face sticker",
                ],
            },
            "fallback_embedding": [0.91, 0.36, 0.14, 0.09],
        },
        {
            "item_type": "found",
            "title": "Silver Wireless Bluetooth Mouse",
            "description": (
                "Found a sleek silver ergonomic wireless mouse left on a desk in "
                "Engineering Hall Room 204. Has a small blue tape label on the bottom "
                "reading 'LAB-7'."
            ),
            "location": "Engineering Hall Room 204",
            "timestamp": (now - timedelta(hours=1)).isoformat(),
            "lat": 17.4394,
            "lng": 78.3498,
            "fallback_tags": {
                "category": "Electronics",
                "primary_color": "Silver",
                "brand": "Unknown",
                "hidden_verification_details": [
                    "Ergonomic wireless silhouette",
                    "Small blue tape label on bottom",
                    "Label reads LAB-7",
                ],
            },
            "fallback_embedding": [0.05, 0.12, 0.94, 0.31],
        },
    ]
    for item in sample_items:
        try:
            tags, embedding = agents.ingestion_agent(
                title=item["title"],
                description=item["description"],
                location=item["location"],
            )
        except Exception:
            tags = item["fallback_tags"]
            embedding = item["fallback_embedding"]
        db.insert_item(
            item_type=item["item_type"],
            title=item["title"],
            description=item["description"],
            location=item["location"],
            timestamp=item["timestamp"],
            structured_tags=tags,
            embedding=embedding,
            lat=item["lat"],
            lng=item["lng"],
        )


# --- Pydantic Schemas ---
class EmailLoginRequest(BaseModel):
    email: str
    password: str


class ItemCreateRequest(BaseModel):
    item_type: str
    title: str
    description: str
    location: str
    timestamp: str
    lat: Optional[float] = None
    lng: Optional[float] = None
    image_base64: Optional[str] = None


class QuestionsRequest(BaseModel):
    found_item_id: int


class VerifyRequest(BaseModel):
    lost_item_id: int
    found_item_id: int
    questions: list[str]
    answers: list[str]


class ContactRequest(BaseModel):
    full_name: str
    email: str
    phone: str = ""
    subject: str = ""
    message: str


# --- Health ---
@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# --- Auth Endpoints ---
@router.get("/auth/me")
def auth_me(request: Request) -> dict[str, Any]:
    user = _get_current_user(request)
    return {"authenticated": bool(user), "user": user}


@router.get("/auth/google")
def auth_google(request: Request) -> RedirectResponse:
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        return RedirectResponse(url="/?page=login&oauth=unconfigured", status_code=302)

    redirect_uri = f"{_base_url(request)}/api/auth/callback"
    state = _sign_token({"nonce": secrets.token_hex(8), "exp": int(time.time()) + 600})
    params = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "access_type": "online",
            "prompt": "select_account",
        }
    )
    return RedirectResponse(url=f"https://accounts.google.com/o/oauth2/v2/auth?{params}", status_code=302)


@router.get("/auth/callback")
async def auth_callback(request: Request, code: Optional[str] = None, state: Optional[str] = None) -> RedirectResponse:
    if not code or not _verify_token(state):
        return RedirectResponse(url="/?page=login&error=oauth_state", status_code=302)

    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    redirect_uri = f"{_base_url(request)}/api/auth/callback"

    import httpx

    async with httpx.AsyncClient(timeout=15.0) as client:
        token_res = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if token_res.status_code != 200:
            return RedirectResponse(url="/?page=login&error=oauth_token", status_code=302)
        access_token = token_res.json().get("access_token")
        user_res = await client.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if user_res.status_code != 200:
            return RedirectResponse(url="/?page=login&error=oauth_user", status_code=302)
        profile = user_res.json()

    email = profile.get("email", "")
    name = profile.get("name") or email
    resp = RedirectResponse(url="/?page=home", status_code=302)
    is_https = _base_url(request).startswith("https://")
    _set_session_cookie(resp, email, name, is_https)
    return resp


@router.post("/auth/email")
def auth_email(body: EmailLoginRequest, request: Request) -> JSONResponse:
    clean_email = body.email.strip()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", clean_email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    if not body.password.strip():
        raise HTTPException(status_code=400, detail="Please enter your password.")

    name = clean_email.split("@")[0].replace(".", " ").title()
    resp = JSONResponse({"user": {"email": clean_email, "name": name}})
    _set_session_cookie(resp, clean_email, name, _base_url(request).startswith("https://"))
    return resp


@router.post("/auth/demo")
def auth_demo(request: Request) -> JSONResponse:
    email = "srihari@niat.edu.in"
    name = "Srihari"
    resp = JSONResponse({"user": {"email": email, "name": name}})
    _set_session_cookie(resp, email, name, _base_url(request).startswith("https://"))
    return resp


@router.post("/auth/logout")
def auth_logout_post() -> JSONResponse:
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


@router.get("/auth/logout")
def auth_logout_get() -> RedirectResponse:
    resp = RedirectResponse(url="/?page=home", status_code=302)
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


# --- Core Lost & Found Endpoints ---
@router.get("/bootstrap")
def bootstrap(request: Request) -> dict[str, Any]:
    _ensure_initial_data()
    user = _get_current_user(request)
    user_email = user["email"] if user else None

    all_items = db.get_items(user_email=user_email)
    lost_items = [i for i in all_items if i.get("item_type") == "lost"]
    found_items = [i for i in all_items if i.get("item_type") == "found"]
    recovered_items = [_mask_found_item(i) for i in all_items if i.get("status") == "recovered"]

    raw_matches = agents.matcher_agent(lost_items, found_items, threshold=0.60)
    matches = [
        {
            "lost_item": _mask_found_item(m["lost_item"]),
            "found_item": _mask_found_item(m["found_item"]),
            "score": m["score"],
            "match_percentage": m["match_percentage"],
            "time_delta": _format_time_delta(
                m["lost_item"]["timestamp"], m["found_item"]["timestamp"]
            ),
        }
        for m in raw_matches
    ]

    notifications = db.get_notifications(unread_only=False, user_email=user_email)
    unread = [n for n in notifications if n.get("is_read", 0) == 0]

    return {
        "user": user,
        "items": [_mask_found_item(i) for i in all_items],
        "recovered_items": recovered_items,
        "matches": matches,
        "notifications": notifications,
        "unread_notifications": unread,
    }


@router.post("/items")
def create_item(body: ItemCreateRequest, request: Request) -> dict[str, Any]:
    item_type = body.item_type.strip().lower()
    if item_type not in ("lost", "found"):
        raise HTTPException(status_code=400, detail="item_type must be 'lost' or 'found'.")

    clean_title = body.title.strip()
    clean_desc = body.description.strip()
    clean_loc = body.location.strip()
    if not clean_title or not clean_desc or not clean_loc:
        raise HTTPException(status_code=400, detail="Title, Description, and Location are required.")
    if len(clean_title) > MAX_TITLE_LEN:
        raise HTTPException(status_code=400, detail=f"Title must be {MAX_TITLE_LEN} characters or fewer.")
    if len(clean_desc) > MAX_DESC_LEN:
        raise HTTPException(status_code=400, detail=f"Description must be {MAX_DESC_LEN} characters or fewer.")
    if len(clean_loc) > MAX_LOCATION_LEN:
        raise HTTPException(status_code=400, detail=f"Location must be {MAX_LOCATION_LEN} characters or fewer.")

    image_bytes: Optional[bytes] = None
    if body.image_base64:
        b64_str = body.image_base64.split(",", 1)[-1]
        try:
            image_bytes = base64.b64decode(b64_str, validate=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid base64 image payload.") from exc
        if len(image_bytes) >= MAX_IMAGE_BYTES:
            raise HTTPException(status_code=400, detail="Uploaded image must be smaller than 5 MB.")
        try:
            with Image.open(io.BytesIO(image_bytes)) as img:
                img.verify()
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="Invalid or corrupted image file.") from exc

    user = _get_current_user(request)
    user_email = user["email"] if user else None

    try:
        tags, embedding = agents.ingestion_agent(
            title=clean_title,
            description=clean_desc,
            location=clean_loc,
            image_bytes=image_bytes,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to index item: {_safe_error(exc)}") from exc

    item_id = db.insert_item(
        item_type=item_type,
        title=clean_title,
        description=clean_desc,
        location=clean_loc,
        timestamp=body.timestamp,
        structured_tags=tags,
        embedding=embedding,
        lat=body.lat,
        lng=body.lng,
        user_email=user_email,
    )

    all_items = db.get_items(user_email=user_email)
    lost_items = [item for item in all_items if item.get("item_type") == "lost"]
    found_items = [item for item in all_items if item.get("item_type") == "found"]
    matches = agents.matcher_agent(lost_items, found_items, threshold=0.60)
    new_matches = [
        m
        for m in matches
        if (
            (item_type == "lost" and m["lost_item"]["id"] == item_id)
            or (item_type == "found" and m["found_item"]["id"] == item_id)
        )
    ]

    for m in new_matches:
        msg = (
            f"New Match Detected ({m['match_percentage']}%): "
            f"{m['lost_item']['title']} ↔ {m['found_item']['title']}"
        )
        db.add_notification(msg, m["match_percentage"], user_email=user_email)

    return {
        "item_id": item_id,
        "tags": tags,
        "match_count": len(new_matches),
    }


@router.post("/matches/questions")
def match_questions(body: QuestionsRequest) -> dict[str, Any]:
    found_items = db.get_items("found")
    found_item = next((i for i in found_items if int(i["id"]) == body.found_item_id), None)
    if not found_item:
        raise HTTPException(status_code=404, detail="Found item not found.")
    try:
        questions = agents.generate_verification_questions(found_item)
        return {"questions": questions}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=_safe_error(exc)) from exc


@router.post("/matches/verify")
def verify_match(body: VerifyRequest, request: Request) -> dict[str, Any]:
    if len(body.answers) < 2 or any(not a.strip() for a in body.answers):
        raise HTTPException(status_code=400, detail="Please answer all verification questions.")

    lost_items = db.get_items("lost")
    found_items = db.get_items("found")
    lost_item = next((i for i in lost_items if int(i["id"]) == body.lost_item_id), None)
    found_item = next((i for i in found_items if int(i["id"]) == body.found_item_id), None)
    if not lost_item or not found_item:
        raise HTTPException(status_code=404, detail="Match items not found.")

    user = _get_current_user(request)
    user_email = user["email"] if user else None

    try:
        result = agents.verify_ownership_and_recover(
            found_item,
            body.questions,
            [a.strip() for a in body.answers],
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=_safe_error(exc)) from exc

    claim_code = ""
    if result["verified"]:
        claim_code = _generate_claim_code(int(lost_item["id"]), int(found_item["id"]))
        full_plan = f"Claim Code: {claim_code} — {result['handoff_plan']}"
        db.update_item_status(int(lost_item["id"]), "recovered", full_plan)
        db.update_item_status(int(found_item["id"]), "recovered", full_plan)
        db.add_notification(
            f"Ownership Verified ({claim_code}): {lost_item['title']}",
            100.0,
            user_email=user_email,
        )

    return {
        "verified": result["verified"],
        "confidence": result["confidence"],
        "reasoning": result["reasoning"],
        "handoff_plan": result["handoff_plan"],
        "claim_code": claim_code,
        "found_description": found_item.get("description") if result["verified"] else None,
    }


@router.get("/notifications")
def list_notifications(request: Request) -> dict[str, Any]:
    user = _get_current_user(request)
    user_email = user["email"] if user else None
    notes = db.get_notifications(unread_only=False, user_email=user_email)
    unread = [n for n in notes if n.get("is_read", 0) == 0]
    return {"notifications": notes, "unread": unread}


@router.post("/notifications/read")
def read_notifications(request: Request) -> dict[str, bool]:
    user = _get_current_user(request)
    user_email = user["email"] if user else None
    db.mark_all_read(user_email=user_email)
    return {"ok": True}


@router.post("/contact")
def submit_contact(body: ContactRequest) -> dict[str, Any]:
    if not body.full_name.strip() or not body.email.strip() or not body.message.strip():
        raise HTTPException(status_code=400, detail="Please fill in your name, email, and message.")
    return {
        "ok": True,
        "message": "Message received. Campus Lost & Found support has been notified.",
    }


@app.exception_handler(404)
async def custom_404_handler(request: Request, exc: Any) -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={"detail": "Not Found", "path": request.url.path},
    )


app.include_router(router, prefix="/api")
app.include_router(router)
