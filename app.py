import html
import io
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

import folium
import streamlit as st
from PIL import Image, UnidentifiedImageError
from streamlit_folium import st_folium

from agents import (
    generate_verification_questions,
    ingestion_agent,
    matcher_agent,
    verify_ownership_and_recover,
)
from db import (
    add_notification,
    clear_db,
    get_items,
    get_notifications,
    init_db,
    insert_item,
    mark_all_read,
    update_item_status,
)

UPLOADS_DIR = Path(__file__).resolve().parent / "uploads"
MAX_TITLE_LEN = 120
MAX_DESC_LEN = 1500
MAX_LOCATION_LEN = 200
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
DEFAULT_MAP_CENTER = [17.4401, 78.3489]  # Hyderabad / NIAT

NAV_ITEMS = [
    "🔴 Report Lost",
    "🟢 Report Found",
    "🔍 Detective Matches",
    "🗺️ Campus Map",
    "✅ Recovered",
]

st.set_page_config(
    page_title="AegisSwarm. — Campus Lost & Found Detective",
    page_icon="🕵️",
    layout="wide",
)

init_db()


def _inject_editorial_css() -> None:
    """Inject Skald/Reunited-inspired dark-editorial CSS and accessibility styles."""
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Inter:wght@400;500;600;700&display=swap');

        #MainMenu { visibility: hidden; }
        footer { visibility: hidden; }
        [data-testid="stDeployButton"] { display: none; }

        /* Deepest Obsidian Background */
        .stApp,
        [data-testid="stAppViewContainer"],
        [data-testid="stHeader"] {
            background-color: #08080D !important;
            color: #F4F4F6 !important;
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
            font-size: 16px;
            line-height: 1.55;
        }

        [data-testid="stSidebar"] {
            background-color: #0D0D15 !important;
            border-right: 1px solid rgba(255, 255, 255, 0.06) !important;
        }

        /* Editorial Serif Typography */
        h1, h2, h3,
        .stMarkdown h1, .stMarkdown h2, .stMarkdown h3 {
            font-family: 'Instrument Serif', Georgia, serif !important;
            color: #F4F4F6 !important;
            font-weight: 400 !important;
            letter-spacing: -0.025em !important;
        }

        /* Top Minimal Navbar */
        .top-nav {
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 0.35rem 0 1.25rem 0;
            border-bottom: 1px solid rgba(255, 255, 255, 0.06);
            margin-bottom: 1.75rem;
        }
        .nav-logo {
            font-family: 'Instrument Serif', Georgia, serif;
            font-size: 1.85rem;
            color: #F4F4F6;
            letter-spacing: -0.02em;
            line-height: 1;
        }
        .nav-ticker {
            font-family: 'Inter', sans-serif;
            font-size: 0.72rem;
            font-weight: 600;
            letter-spacing: 0.12em;
            text-transform: uppercase;
            color: #8A8A9D;
        }

        /* Hero Headline */
        .hero-wrap {
            padding: 0.5rem 0 1.25rem 0;
        }
        .hero-headline {
            font-family: 'Instrument Serif', Georgia, serif;
            font-size: 3.8rem;
            font-weight: 400;
            line-height: 1.02;
            letter-spacing: -0.03em;
            color: #F4F4F6;
            margin: 0 0 0.65rem 0;
        }
        .hero-sub {
            color: #8A8A9D;
            font-size: 1rem;
            margin: 0;
        }

        /* Section Kickers & Micro-Badges */
        .kicker {
            font-family: 'Inter', sans-serif;
            font-size: 0.72rem;
            font-weight: 600;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            color: #8A8A9D;
            margin-bottom: 0.35rem;
        }
        .micro-badge {
            display: inline-flex;
            align-items: center;
            gap: 0.45rem;
            padding: 0.28rem 0.75rem;
            border-radius: 9999px;
            background: rgba(255, 255, 255, 0.04);
            border: 1px solid rgba(255, 255, 255, 0.08);
            color: #C7C7D4;
            font-size: 0.75rem;
            font-weight: 500;
        }
        .match-glow-tag {
            display: inline-block;
            padding: 0.22rem 0.7rem;
            border-radius: 9999px;
            background: rgba(94, 92, 230, 0.18);
            border: 1px solid rgba(94, 92, 230, 0.5);
            color: #C4C3FF;
            font-size: 0.75rem;
            font-weight: 600;
            box-shadow: 0 0 16px rgba(94, 92, 230, 0.25);
        }
        .delta-badge {
            display: inline-block;
            padding: 0.22rem 0.65rem;
            border-radius: 9999px;
            background: rgba(255, 138, 61, 0.12);
            border: 1px solid rgba(255, 138, 61, 0.35);
            color: #FFB27D;
            font-size: 0.74rem;
            font-weight: 500;
        }

        /* Glassmorphic Card Surfaces */
        [data-testid="stVerticalBlockBorderWrapper"] > div {
            background-color: #11111B !important;
            border: 1px solid rgba(255, 255, 255, 0.06) !important;
            border-radius: 16px !important;
            padding: 1.75rem !important;
        }

        /* Form Labels: Small, Uppercase, Spaced */
        .stTextInput label, .stTextArea label, .stDateInput label,
        .stTimeInput label, .stRadio label, .stFileUploader label,
        .stCameraInput label {
            color: #8A8A9D !important;
            font-size: 0.72rem !important;
            font-weight: 600 !important;
            letter-spacing: 0.08em !important;
            text-transform: uppercase !important;
            margin-bottom: 0.35rem !important;
        }

        /* Inputs & Dropzones */
        .stTextInput input,
        .stTextArea textarea,
        .stDateInput input,
        .stTimeInput input {
            background-color: #151522 !important;
            color: #F4F4F6 !important;
            border: 1px solid rgba(255, 255, 255, 0.08) !important;
            border-radius: 12px !important;
            padding: 0.7rem 0.95rem !important;
        }

        [data-testid="stFileUploaderDropzone"],
        [data-testid="stCameraInput"] > div {
            background-color: #151522 !important;
            border: 1px dashed rgba(255, 255, 255, 0.14) !important;
            border-radius: 12px !important;
        }

        /* Segmented Pill Radio */
        div[role="radiogroup"] {
            gap: 0.5rem !important;
        }
        div[role="radiogroup"] > label {
            background-color: #151522 !important;
            border: 1px solid rgba(255, 255, 255, 0.08) !important;
            border-radius: 9999px !important;
            padding: 0.35rem 0.9rem !important;
        }

        /* Pill Buttons with Gradient */
        .stButton > button,
        .stFormSubmitButton > button {
            border-radius: 9999px !important;
            padding: 0.55rem 1.35rem !important;
            font-family: 'Inter', sans-serif !important;
            font-weight: 500 !important;
            transition: all 0.2s ease !important;
        }

        .stButton > button[kind="primary"],
        .stFormSubmitButton > button[kind="primary"],
        .stButton > button[data-testid="baseButton-primary"],
        .stFormSubmitButton > button[data-testid="baseButton-primary"] {
            background: linear-gradient(135deg, #5E5CE6, #4F46E5) !important;
            color: #F4F4F6 !important;
            border: 1px solid rgba(255, 255, 255, 0.12) !important;
            box-shadow: 0 4px 18px rgba(94, 92, 230, 0.28) !important;
        }

        .stButton > button[kind="primary"]:hover,
        .stFormSubmitButton > button[kind="primary"]:hover,
        .stButton > button[data-testid="baseButton-primary"]:hover,
        .stFormSubmitButton > button[data-testid="baseButton-primary"]:hover {
            box-shadow: 0 6px 24px rgba(94, 92, 230, 0.45) !important;
            transform: translateY(-1px);
        }

        .stButton > button[kind="secondary"],
        .stButton > button[data-testid="baseButton-secondary"] {
            background-color: #151522 !important;
            color: #E2E2EC !important;
            border: 1px solid rgba(255, 255, 255, 0.1) !important;
        }

        .stButton > button[kind="secondary"]:hover,
        .stButton > button[data-testid="baseButton-secondary"]:hover {
            border-color: rgba(255, 255, 255, 0.24) !important;
            background-color: #1B1B2B !important;
        }

        /* Accessible Focus Rings */
        button:focus-visible,
        input:focus-visible,
        textarea:focus-visible,
        select:focus-visible {
            outline: 2px solid #5E5CE6 !important;
            outline-offset: 2px !important;
            box-shadow: 0 0 0 3px rgba(94, 92, 230, 0.35) !important;
        }

        /* Rounded Map Frames */
        iframe[title="streamlit_folium.st_folium"] {
            border-radius: 14px !important;
            border: 1px solid rgba(255, 255, 255, 0.08) !important;
        }

        /* Metrics */
        [data-testid="stMetricLabel"] {
            color: #8A8A9D !important;
            font-size: 0.72rem !important;
            text-transform: uppercase !important;
            letter-spacing: 0.08em !important;
        }
        [data-testid="stMetricValue"] {
            color: #F4F4F6 !important;
            font-weight: 600 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _safe_error_message(exc: Exception) -> str:
    """Return a user-safe error string with any API keys redacted."""
    msg = str(exc)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key:
        msg = msg.replace(api_key, "[REDACTED_API_KEY]")
    return re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[REDACTED_API_KEY]", msg)


def _validate_submission(
    title: str, description: str, location: str
) -> tuple[str, str, str]:
    """Strip and validate form text inputs against required and max-length rules."""
    clean_title = title.strip()
    clean_desc = description.strip()
    clean_loc = location.strip()

    if not clean_title or not clean_desc or not clean_loc:
        raise ValueError("Title, Description, and Location are required.")
    if len(clean_title) > MAX_TITLE_LEN:
        raise ValueError(f"Title must be {MAX_TITLE_LEN} characters or fewer.")
    if len(clean_desc) > MAX_DESC_LEN:
        raise ValueError(f"Description must be {MAX_DESC_LEN} characters or fewer.")
    if len(clean_loc) > MAX_LOCATION_LEN:
        raise ValueError(f"Location must be {MAX_LOCATION_LEN} characters or fewer.")

    return clean_title, clean_desc, clean_loc


def _save_uploaded_image(uploaded_file: Any, item_type: str) -> str:
    """Validate (<5 MB and valid image via PIL) and save an image to uploads/."""
    raw_bytes = bytes(uploaded_file.getbuffer())
    if len(raw_bytes) >= MAX_IMAGE_BYTES:
        raise ValueError("Uploaded image must be smaller than 5 MB.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValueError("Invalid or corrupted image file.") from exc

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    raw_name = getattr(uploaded_file, "name", None) or "camera_capture.jpg"
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(raw_name).name)
    dest = UPLOADS_DIR / f"{item_type}_{uuid4().hex[:8]}_{safe_name}"
    dest.write_bytes(raw_bytes)
    return str(dest)


def _reset_verification_state() -> None:
    """Clear cached verification questions, results, pins, and submission banners."""
    keys_to_delete = [
        k
        for k in st.session_state.keys()
        if k.startswith("verify_") or k.startswith("pin_")
    ]
    for k in keys_to_delete:
        del st.session_state[k]
    st.session_state.pop("last_submission", None)


def _format_time_delta(lost_ts: str, found_ts: str) -> str:
    """Format the elapsed time between a lost report and a found report."""
    try:
        lost_dt = datetime.fromisoformat(lost_ts.strip().replace("Z", "+00:00"))
        found_dt = datetime.fromisoformat(found_ts.strip().replace("Z", "+00:00"))
        if lost_dt.tzinfo is not None:
            lost_dt = lost_dt.replace(tzinfo=None)
        if found_dt.tzinfo is not None:
            found_dt = found_dt.replace(tzinfo=None)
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
        return (
            f"Found {hours}h {rem_minutes}m after lost"
            if rem_minutes
            else f"Found {hours}h after lost"
        )
    days = hours // 24
    rem_hours = hours % 24
    return (
        f"Found {days}d {rem_hours}h after lost"
        if rem_hours
        else f"Found {days}d after lost"
    )


def _check_and_notify_matches(
    new_item_id: int, new_item_type: str, show_toast: bool = True
) -> list[dict[str, Any]]:
    """Run matcher_agent for a newly submitted item and emit real-time notifications."""
    lost_items = get_items("lost")
    found_items = get_items("found")
    matches = matcher_agent(lost_items, found_items, threshold=0.60)

    new_matches = [
        m
        for m in matches
        if (
            (new_item_type == "lost" and m["lost_item"]["id"] == new_item_id)
            or (new_item_type == "found" and m["found_item"]["id"] == new_item_id)
        )
    ]

    for m in new_matches:
        msg = (
            f"New Match Detected ({m['match_percentage']}%): "
            f"{m['lost_item']['title']} ↔ {m['found_item']['title']}"
        )
        add_notification(msg, m["match_percentage"])
        if show_toast:
            st.toast(msg, icon="🚨")

    return new_matches


def _seed_demo_data() -> None:
    """Clear the database and seed 1 lost wallet and 2 found items."""
    clear_db()
    _reset_verification_state()

    now = datetime.now().replace(microsecond=0)
    lost_time = (now - timedelta(hours=4)).isoformat()
    found_wallet_time = (now - timedelta(hours=2)).isoformat()
    found_mouse_time = (now - timedelta(hours=1)).isoformat()

    demo_items = [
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
            "timestamp": lost_time,
            "lat": 17.4405,
            "lng": 78.3484,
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
            "timestamp": found_wallet_time,
            "lat": 17.4406,
            "lng": 78.3486,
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
            "timestamp": found_mouse_time,
            "lat": 17.4394,
            "lng": 78.3498,
        },
    ]

    for item in demo_items:
        tags, embedding = ingestion_agent(
            title=item["title"],
            description=item["description"],
            location=item["location"],
            image_path=None,
        )
        insert_item(
            item_type=item["item_type"],
            title=item["title"],
            description=item["description"],
            location=item["location"],
            timestamp=item["timestamp"],
            image_path=None,
            structured_tags=tags,
            embedding=embedding,
            lat=item["lat"],
            lng=item["lng"],
        )

    matches = matcher_agent(get_items("lost"), get_items("found"), threshold=0.60)
    for m in matches:
        msg = (
            f"New Match Detected ({m['match_percentage']}%): "
            f"{m['lost_item']['title']} ↔ {m['found_item']['title']}"
        )
        add_notification(msg, m["match_percentage"])


@st.fragment(run_every=5)
def _live_notification_banner() -> None:
    """Auto-refreshing banner polling unread match notifications every 5 seconds."""
    unread = get_notifications(unread_only=True)
    if not unread:
        return

    with st.container(border=True):
        col_msg, col_btn = st.columns([5, 1])
        with col_msg:
            st.markdown(
                f'<div class="kicker">LIVE DETECTIVE ALERTS · {len(unread)} UNREAD</div>',
                unsafe_allow_html=True,
            )
            for note in unread[:3]:
                st.markdown(f"● **{note['message']}** · *{note['created_at']}*")
            if len(unread) > 3:
                st.caption(f"+ {len(unread) - 3} more unread alert(s)")
        with col_btn:
            if st.button(
                "Mark All Read",
                key="btn_mark_all_read_banner",
                use_container_width=True,
                type="primary",
                help="Dismiss all unread match alerts.",
            ):
                mark_all_read()
                st.rerun()


def _build_campus_map(
    lost_items: list[dict[str, Any]], found_items: list[dict[str, Any]]
) -> Optional[folium.Map]:
    """Build a dark-terrain Folium campus map with illuminated Lost & Found pins."""
    pinned_lost = [
        i
        for i in lost_items
        if i.get("status") == "open"
        and i.get("lat") is not None
        and i.get("lng") is not None
    ]
    pinned_found = [
        i
        for i in found_items
        if i.get("status") == "open"
        and i.get("lat") is not None
        and i.get("lng") is not None
    ]
    all_pinned = pinned_lost + pinned_found
    if not all_pinned:
        return None

    avg_lat = sum(float(i["lat"]) for i in all_pinned) / len(all_pinned)
    avg_lng = sum(float(i["lng"]) for i in all_pinned) / len(all_pinned)
    campus_map = folium.Map(
        location=[avg_lat, avg_lng],
        zoom_start=15,
        tiles="CartoDB dark_matter",
    )

    for item in all_pinned:
        is_lost = item["item_type"] == "lost"
        tags = item.get("structured_tags") or {}
        category = html.escape(str(tags.get("category", "Unknown")))
        title = html.escape(str(item.get("title", "Untitled")))
        location_txt = html.escape(str(item.get("location", "")))
        timestamp = html.escape(str(item.get("timestamp", "")))
        status = html.escape(str(item.get("status", "open")).upper())
        role_badge = "LOST" if is_lost else "FOUND"

        popup_html = (
            f"<div style='font-family:Inter,sans-serif;min-width:185px;color:#111;'>"
            f"<strong>[{role_badge}] {title}</strong><br/>"
            f"<span>Category: {category}</span><br/>"
            f"<span>Location: {location_txt}</span><br/>"
            f"<span>Time: {timestamp}</span><br/>"
            f"<span>Status: {status}</span>"
            f"</div>"
        )
        folium.Marker(
            location=[float(item["lat"]), float(item["lng"])],
            popup=folium.Popup(popup_html, max_width=260),
            tooltip=f"[{role_badge}] {item.get('title', '')}",
            icon=folium.Icon(
                color="red" if is_lost else "green",
                icon="exclamation-sign" if is_lost else "ok-sign",
            ),
        ).add_to(campus_map)

    return campus_map


def _render_pin_picker(item_type: str) -> tuple[Optional[float], Optional[float]]:
    """Render an interactive dark-terrain Folium map to pin exact item coordinates."""
    pin_key = f"pin_{item_type}"
    current_pin = st.session_state.get(pin_key)
    center = list(current_pin) if current_pin else DEFAULT_MAP_CENTER

    st.markdown(
        '<div class="kicker">PIN EXACT LOCATION (OPTIONAL)</div>',
        unsafe_allow_html=True,
    )
    pin_map = folium.Map(
        location=center,
        zoom_start=15,
        tiles="CartoDB dark_matter",
    )
    if current_pin:
        folium.Marker(
            location=list(current_pin),
            tooltip="Pinned location",
            icon=folium.Icon(
                color="red" if item_type == "lost" else "green",
                icon="map-marker",
            ),
        ).add_to(pin_map)

    st_data = st_folium(
        pin_map,
        height=240,
        use_container_width=True,
        key=f"map_picker_{item_type}",
    )

    if st_data and st_data.get("last_clicked"):
        clicked = st_data["last_clicked"]
        new_pin = (float(clicked["lat"]), float(clicked["lng"]))
        if new_pin != current_pin:
            st.session_state[pin_key] = new_pin
            current_pin = new_pin

    if current_pin:
        col_coords, col_clear = st.columns([4, 1])
        with col_coords:
            st.caption(
                f"Pinned Coordinates: `{current_pin[0]:.5f}, {current_pin[1]:.5f}`"
            )
        with col_clear:
            if st.button(
                "Clear Pin",
                key=f"btn_clear_pin_{item_type}",
                use_container_width=True,
                help="Remove the selected map pin.",
            ):
                st.session_state.pop(pin_key, None)
                st.rerun()
        return current_pin

    st.caption("Click anywhere on the map to drop an optional location pin.")
    return None, None


def _render_intake_panel(item_type: str) -> None:
    """Render the left-column intake form for Lost or Found items."""
    label = "Lost" if item_type == "lost" else "Found"
    with st.container(border=True):
        st.markdown(
            f'<div class="kicker">INTAKE · {label.upper()} REPORT</div>',
            unsafe_allow_html=True,
        )
        st.subheader(f"Report a {label} Item.")

        photo_source = st.radio(
            "Photo Input Mode",
            options=["Upload Photo", "📸 Live Camera"],
            horizontal=True,
            key=f"photo_mode_{item_type}",
            label_visibility="visible",
            help="Choose whether to upload an image file or snap a photo with your camera.",
        )

        with st.form(key=f"form_{item_type}", clear_on_submit=True):
            title = st.text_input(
                "Item Title",
                max_chars=MAX_TITLE_LEN,
                placeholder="e.g., Brown Leather Bifold Wallet",
                label_visibility="visible",
                help=f"Short name for the item (max {MAX_TITLE_LEN} characters).",
            )
            description = st.text_area(
                "Detailed Description",
                max_chars=MAX_DESC_LEN,
                placeholder=(
                    "Include color, brand, unique marks, stickers, contents, or scratches..."
                ),
                height=115,
                label_visibility="visible",
                help=(
                    "Describe distinguishing traits and hidden details that help verify "
                    f"ownership (max {MAX_DESC_LEN} characters)."
                ),
            )

            col_loc, col_dt = st.columns([1.1, 1])
            with col_loc:
                location = st.text_input(
                    "Location",
                    max_chars=MAX_LOCATION_LEN,
                    placeholder="e.g., Science Library Cafeteria",
                    label_visibility="visible",
                    help=f"Building, room, or landmark where the item was {label.lower()}.",
                )
            with col_dt:
                c_d, c_t = st.columns(2)
                with c_d:
                    item_date = st.date_input(
                        f"Date {label}",
                        value=datetime.now().date(),
                        key=f"date_{item_type}",
                        label_visibility="visible",
                        help=f"Date when the item was {label.lower()}.",
                    )
                with c_t:
                    item_time = st.time_input(
                        f"Time {label}",
                        value=datetime.now().time().replace(microsecond=0),
                        key=f"time_{item_type}",
                        label_visibility="visible",
                        help=f"Time when the item was {label.lower()}.",
                    )

            if photo_source == "📸 Live Camera":
                captured_image = st.camera_input(
                    "Snap a photo of the item",
                    key=f"cam_{item_type}",
                    label_visibility="visible",
                    help="Capture a clear photo (< 5 MB) to enable visual matching.",
                )
            else:
                captured_image = st.file_uploader(
                    "Optional Photo",
                    type=["png", "jpg", "jpeg", "webp"],
                    key=f"img_{item_type}",
                    label_visibility="visible",
                    help="Upload a PNG, JPG, or WEBP image (< 5 MB) for multimodal matching.",
                )

            submitted = st.form_submit_button(
                f"Submit {label} Report",
                type="primary",
                use_container_width=True,
            )

        pinned_lat, pinned_lng = _render_pin_picker(item_type)

        if submitted:
            try:
                clean_title, clean_desc, clean_loc = _validate_submission(
                    title, description, location
                )
                timestamp = datetime.combine(item_date, item_time).isoformat()
                image_path = (
                    _save_uploaded_image(captured_image, item_type)
                    if captured_image is not None
                    else None
                )

                with st.spinner("Indexing item with Gemini Vision & Multimodal Embeddings..."):
                    tags, embedding = ingestion_agent(
                        title=clean_title,
                        description=clean_desc,
                        location=clean_loc,
                        image_path=image_path,
                    )
                    item_id = insert_item(
                        item_type=item_type,
                        title=clean_title,
                        description=clean_desc,
                        location=clean_loc,
                        timestamp=timestamp,
                        image_path=image_path,
                        structured_tags=tags,
                        embedding=embedding,
                        lat=pinned_lat,
                        lng=pinned_lng,
                    )
                st.session_state.pop(f"pin_{item_type}", None)
                new_matches = _check_and_notify_matches(
                    item_id, item_type, show_toast=False
                )
                st.session_state["last_submission"] = {
                    "item_type": item_type,
                    "success_msg": f"{label} item #{item_id} indexed and saved.",
                    "tags": tags,
                    "match_count": len(new_matches),
                    "toasts": [
                        f"New Match Detected ({m['match_percentage']}%): "
                        f"{m['lost_item']['title']} ↔ {m['found_item']['title']}"
                        for m in new_matches
                    ],
                }
                st.rerun()
            except ValueError as val_err:
                st.error(str(val_err))
            except Exception as exc:
                st.error(f"Failed to index item: {_safe_error_message(exc)}")

        last_sub = st.session_state.get("last_submission")
        if last_sub and last_sub.get("item_type") == item_type:
            for toast_msg in last_sub.pop("toasts", []):
                st.toast(toast_msg, icon="🚨")
            st.success(last_sub["success_msg"])
            if last_sub.get("match_count"):
                st.info(
                    f"{last_sub['match_count']} real-time match(es) detected. "
                    "Click Verify Ownership or open Detective Matches."
                )
            with st.expander("Extracted Detective Metadata", expanded=False):
                st.json(last_sub["tags"])


def _render_right_swarm_panel(
    lost_items: list[dict[str, Any]],
    found_items: list[dict[str, Any]],
    matches: list[dict[str, Any]],
    recent_events: list[dict[str, Any]],
) -> None:
    """Render the right-column Live Swarm Map, Match previews, and Activity feed."""
    open_reports = sum(
        1 for i in (lost_items + found_items) if i.get("status") == "open"
    )
    with st.container(border=True):
        st.markdown(
            '<div class="kicker">REAL-TIME INTELLIGENCE</div>',
            unsafe_allow_html=True,
        )
        col_hdr, col_badge = st.columns([2, 1.4])
        with col_hdr:
            st.subheader("Live Swarm Map & Matches.")
        with col_badge:
            st.markdown(
                f'<div style="text-align:right;padding-top:0.5rem;">'
                f'<span class="micro-badge">● {open_reports} Open Reports | {len(matches)} Matches</span>'
                f"</div>",
                unsafe_allow_html=True,
            )

        campus_map = _build_campus_map(lost_items, found_items)
        if campus_map is not None:
            st_folium(
                campus_map,
                height=260,
                use_container_width=True,
                key="split_live_campus_map",
                returned_objects=[],
            )
        else:
            st.caption(
                "No pinned coordinates yet. Drop a pin or click Seed Demo Data in the sidebar."
            )

        st.markdown(
            '<div class="kicker" style="margin-top:1rem;">TOP DETECTIVE MATCHES</div>',
            unsafe_allow_html=True,
        )
        if not matches:
            st.caption("No open matches above 60% similarity yet.")
        else:
            for m in matches[:2]:
                lost = m["lost_item"]
                found = m["found_item"]
                pct = m["match_percentage"]
                delta = _format_time_delta(lost["timestamp"], found["timestamp"])
                with st.container(border=True):
                    c_info, c_act = st.columns([3, 1.2])
                    with c_info:
                        st.markdown(
                            f'<span class="match-glow-tag">{pct}% Match</span> '
                            f'<span class="delta-badge">{html.escape(delta)}</span>',
                            unsafe_allow_html=True,
                        )
                        st.markdown(
                            f"**{lost['title']}** ↔ **{found['title']}**"
                        )
                        st.caption(f"Found near: {found['location']}")
                    with c_act:
                        if st.button(
                            "Verify Ownership",
                            key=f"quick_verify_{lost['id']}_{found['id']}",
                            use_container_width=True,
                            type="primary",
                            help="Jump to Detective Matches to verify ownership.",
                        ):
                            st.session_state["active_nav"] = "🔍 Detective Matches"
                            st.rerun()

        st.markdown(
            '<div class="kicker" style="margin-top:1rem;">LIVE SWARM ACTIVITY</div>',
            unsafe_allow_html=True,
        )
        if not recent_events:
            st.caption("No swarm activity yet.")
        else:
            for ev in recent_events[:4]:
                prefix = "✓" if "Verified" in ev["message"] or "Recovered" in ev["message"] else "●"
                st.markdown(f"{prefix} **{ev['message']}**")
                st.caption(ev["created_at"])


def _render_matches_view(
    lost_items: list[dict[str, Any]],
    found_items: list[dict[str, Any]],
    matches: list[dict[str, Any]],
) -> None:
    """Render full Detective Matches view with verification Q&A and optional search filter."""
    search_q = st.session_state.get("global_search_query", "").strip()
    filtered_matches = matches
    if search_q:
        q_lower = search_q.lower()
        filtered_matches = [
            m
            for m in matches
            if q_lower in m["lost_item"]["title"].lower()
            or q_lower in m["lost_item"]["description"].lower()
            or q_lower in m["found_item"]["title"].lower()
            or q_lower in m["lost_item"]["location"].lower()
            or q_lower in m["found_item"]["location"].lower()
        ]
        col_f1, col_f2 = st.columns([4, 1])
        with col_f1:
            st.info(f"Filtering matches by query: **{search_q}**")
        with col_f2:
            if st.button("Clear Filter", use_container_width=True):
                st.session_state["global_search_query"] = ""
                st.rerun()

    st.markdown('<div class="kicker">CROSS-MODAL MATCHING</div>', unsafe_allow_html=True)
    st.subheader("Detective Matches.")

    if not filtered_matches:
        st.info(
            "No open matches above the 60% similarity threshold. "
            "Report items or click Seed Demo Data in the sidebar to test."
        )
        return

    for match in filtered_matches:
        lost = match["lost_item"]
        found = match["found_item"]
        pct = match["match_percentage"]
        time_delta_label = _format_time_delta(lost["timestamp"], found["timestamp"])
        pair_key = f"verify_{lost['id']}_{found['id']}"

        if pair_key not in st.session_state:
            st.session_state[pair_key] = {"questions": None, "result": None}

        pair_state = st.session_state[pair_key]
        is_verified = bool(
            pair_state.get("result") and pair_state["result"].get("verified")
        )

        with st.container(border=True):
            st.markdown(
                f'<div class="kicker">MATCH CANDIDATE · LOST #{lost["id"]} ↔ FOUND #{found["id"]}</div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                f'<span class="match-glow-tag">{pct}% Match</span> '
                f'<span class="delta-badge">{html.escape(time_delta_label)}</span> '
                f'<span class="micro-badge">📍 {html.escape(found["location"])}</span>',
                unsafe_allow_html=True,
            )
            st.subheader(f"{lost['title']} ↔ {found['title']}")

            col_lost, col_found = st.columns(2)
            with col_lost:
                st.markdown('<div class="kicker">LOST REPORT</div>', unsafe_allow_html=True)
                st.write(f"**Title:** {lost['title']}")
                st.write(f"**Location:** {lost['location']}")
                st.write(f"**Reported Time:** {lost['timestamp']}")
                st.write(f"**Description:** {lost['description']}")
                if lost.get("image_path") and Path(lost["image_path"]).exists():
                    st.image(
                        lost["image_path"],
                        caption=f"Photo of lost item: {lost['title']}",
                        use_container_width=True,
                    )

            with col_found:
                st.markdown('<div class="kicker">FOUND REPORT</div>', unsafe_allow_html=True)
                st.write(f"**Title:** {found['title']}")
                st.write(f"**Location:** {found['location']}")
                st.write(f"**Found Time:** {found['timestamp']}")
                if is_verified:
                    st.write(f"**Description:** {found['description']}")
                    if found.get("image_path") and Path(found["image_path"]).exists():
                        st.image(
                            found["image_path"],
                            caption=f"Photo of found item: {found['title']}",
                            use_container_width=True,
                        )
                else:
                    st.warning(
                        "Found item description, photo, and hidden quirks are "
                        "sealed until ownership verification passes."
                    )

            if not is_verified:
                if st.button(
                    "Verify Ownership",
                    key=f"btn_gen_{pair_key}",
                    type="primary",
                    help="Generate 2 targeted ownership questions from sealed traits.",
                ):
                    try:
                        with st.spinner("Generating targeted ownership questions..."):
                            questions = generate_verification_questions(found)
                        pair_state["questions"] = questions
                        pair_state["result"] = None
                        st.rerun()
                    except Exception as exc:
                        st.error(
                            f"Could not generate questions: {_safe_error_message(exc)}"
                        )

            if pair_state.get("questions") and not is_verified:
                st.markdown(
                    '<div class="kicker" style="margin-top:0.75rem;">OWNERSHIP VERIFICATION CHALLENGE</div>',
                    unsafe_allow_html=True,
                )
                with st.form(key=f"qa_form_{pair_key}"):
                    answers: list[str] = []
                    for idx, question in enumerate(pair_state["questions"], start=1):
                        ans = st.text_input(
                            f"Q{idx}: {question}",
                            key=f"ans_{pair_key}_{idx}",
                            label_visibility="visible",
                            help="Provide specific details only the true owner would know.",
                        )
                        answers.append(ans)
                    verify_submitted = st.form_submit_button(
                        "Submit Verification Answers",
                        type="primary",
                    )

                if verify_submitted:
                    if any(not a.strip() for a in answers):
                        st.warning("Please answer all verification questions.")
                    else:
                        try:
                            with st.spinner("Evaluating ownership claim..."):
                                result = verify_ownership_and_recover(
                                    found,
                                    pair_state["questions"],
                                    [a.strip() for a in answers],
                                )
                            pair_state["result"] = result
                            if result["verified"]:
                                update_item_status(
                                    lost["id"], "recovered", result["handoff_plan"]
                                )
                                update_item_status(
                                    found["id"], "recovered", result["handoff_plan"]
                                )
                                add_notification(
                                    f"Ownership Verified: {lost['title']} & handoff scheduled.",
                                    pct,
                                )
                                st.balloons()
                                st.success(
                                    f"Ownership Verified (Confidence: {result['confidence']}%)"
                                )
                                st.write(f"**Reasoning:** {result['reasoning']}")
                                st.info(
                                    f"**Safe Handoff Plan:** {result['handoff_plan']}"
                                )
                            else:
                                st.error(
                                    f"Verification Failed (Confidence: {result['confidence']}%)"
                                )
                                st.write(f"**Reasoning:** {result['reasoning']}")
                        except Exception as exc:
                            st.error(
                                f"Verification error: {_safe_error_message(exc)}"
                            )


# --- Apply CSS & Fetch Shared State ---
_inject_editorial_css()

if "active_nav" not in st.session_state:
    st.session_state["active_nav"] = NAV_ITEMS[0]

all_items = get_items()
lost_items = [i for i in all_items if i["item_type"] == "lost"]
found_items = [i for i in all_items if i["item_type"] == "found"]
recovered_items = [i for i in all_items if i["status"] == "recovered"]
matches = matcher_agent(lost_items, found_items, threshold=0.60)
recent_events = get_notifications(unread_only=False)

# --- Sidebar ---
with st.sidebar:
    st.markdown('<div class="kicker">AEGISSWARM WORKSPACE</div>', unsafe_allow_html=True)
    st.subheader("Detective Controls.")
    st.caption("Manage demo records and monitor live swarm activity.")

    if st.button(
        "Seed Demo Data",
        use_container_width=True,
        type="primary",
        help="Reset database and index 1 lost wallet + 2 found items for testing.",
    ):
        try:
            with st.spinner("Seeding & indexing demo items..."):
                _seed_demo_data()
            st.success("Demo data seeded (1 lost wallet, 2 found items).")
            st.rerun()
        except Exception as exc:
            st.error(f"Error seeding demo data: {_safe_error_message(exc)}")

    if st.button(
        "Clear Database",
        use_container_width=True,
        help="Delete all stored items and notifications.",
    ):
        clear_db()
        _reset_verification_state()
        st.success("Database cleared.")
        st.rerun()

    st.divider()
    open_lost = sum(1 for i in lost_items if i["status"] == "open")
    open_found = sum(1 for i in found_items if i["status"] == "open")

    c1, c2, c3 = st.columns(3)
    c1.metric("Lost", open_lost)
    c2.metric("Found", open_found)
    c3.metric("Recovered", len(recovered_items))

    st.divider()
    st.markdown('<div class="kicker">LIVE SWARM ACTIVITY</div>', unsafe_allow_html=True)
    if not recent_events:
        st.caption("No swarm activity yet.")
    else:
        for ev in recent_events[:5]:
            indicator = "✓" if "Verified" in ev["message"] or "Recovered" in ev["message"] else "●"
            st.markdown(f"{indicator} **{ev['message']}**")
            st.caption(ev["created_at"])


# --- Minimal Top Navbar & Hero Identity ---
st.markdown(
    """
    <div class="top-nav">
        <div class="nav-logo">AegisSwarm.</div>
        <div class="nav-ticker">INTAKE · CAMPUS LOST &amp; FOUND DETECTIVE</div>
    </div>
    <div class="hero-wrap">
        <div class="hero-headline">
            Find what you've <span style="color: #FF8A3D; font-style: italic; text-shadow: 0 0 28px rgba(255, 138, 61, 0.35);">lost.</span>
        </div>
        <p class="hero-sub">
            Multimodal Lost &amp; Found intelligence with spatiotemporal filtering and zero-leakage ownership verification.
        </p>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- Sleek Pill-Shaped Global Quick-Search Bar ---
with st.form(key="global_quick_search_form", border=False):
    col_q, col_go = st.columns([6, 0.8])
    with col_q:
        quick_query = st.text_input(
            "Quick Search",
            value=st.session_state.get("global_search_query", ""),
            placeholder="🔍 What did you lose?",
            label_visibility="collapsed",
            help="Search open matches by item name, description, or campus location.",
        )
    with col_go:
        search_clicked = st.form_submit_button(
            "→",
            type="primary",
            use_container_width=True,
        )

if search_clicked:
    st.session_state["global_search_query"] = quick_query.strip()
    st.session_state["active_nav"] = "🔍 Detective Matches"
    st.rerun()

_live_notification_banner()

# --- High-Contrast Minimal Navigation ---
nav_cols = st.columns(len(NAV_ITEMS))
for idx, nav_label in enumerate(NAV_ITEMS):
    is_active = st.session_state["active_nav"] == nav_label
    with nav_cols[idx]:
        if st.button(
            nav_label,
            key=f"nav_btn_{idx}",
            use_container_width=True,
            type="primary" if is_active else "secondary",
        ):
            st.session_state["active_nav"] = nav_label
            st.rerun()

st.markdown(
    '<hr style="border:none;border-top:1px solid rgba(255,255,255,0.06);margin:0.5rem 0 1.5rem 0;" />',
    unsafe_allow_html=True,
)

active_view = st.session_state["active_nav"]

if active_view in ("🔴 Report Lost", "🟢 Report Found"):
    item_mode = "lost" if active_view == "🔴 Report Lost" else "found"
    col_left, col_right = st.columns([1.15, 1], gap="large")
    with col_left:
        _render_intake_panel(item_mode)
    with col_right:
        _render_right_swarm_panel(lost_items, found_items, matches, recent_events)

elif active_view == "🔍 Detective Matches":
    _render_matches_view(lost_items, found_items, matches)

elif active_view == "🗺️ Campus Map":
    with st.container(border=True):
        st.markdown('<div class="kicker">SPATIAL INTELLIGENCE</div>', unsafe_allow_html=True)
        st.subheader("Live Campus Map.")
        campus_map = _build_campus_map(lost_items, found_items)
        if campus_map is None:
            st.info(
                "No pinned coordinates yet. Drop a pin when reporting an item "
                "or click Seed Demo Data in the sidebar."
            )
        else:
            st_folium(
                campus_map,
                height=480,
                use_container_width=True,
                key="full_campus_map",
                returned_objects=[],
            )

elif active_view == "✅ Recovered":
    st.markdown('<div class="kicker">CLOSED-LOOP LIFECYCLE</div>', unsafe_allow_html=True)
    st.subheader("Recovered Items.")

    if not recovered_items:
        st.info(
            "No recovered items yet. Verify a match in Detective Matches "
            "to complete the recovery lifecycle."
        )
    else:
        for rec in recovered_items:
            role_label = "LOST" if rec["item_type"] == "lost" else "FOUND"
            with st.container(border=True):
                st.markdown(
                    f'<div class="kicker">{role_label} · ITEM #{rec["id"]} · RECOVERED</div>',
                    unsafe_allow_html=True,
                )
                st.subheader(rec["title"])
                col_a, col_b = st.columns([2, 3])
                with col_a:
                    st.write(f"**Location:** {rec['location']}")
                    st.write(f"**Timestamp:** {rec['timestamp']}")
                    st.write(f"**Description:** {rec['description']}")
                with col_b:
                    st.success(
                        f"**Safe Handoff Plan:** "
                        f"{rec.get('handoff_plan') or 'Recovery completed.'}"
                    )
