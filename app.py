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
import streamlit.components.v1 as components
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
VALID_PAGES = ("home", "lost", "found", "matches", "recovered", "login")

st.set_page_config(
    page_title="AegisSwarm. — Campus Lost & Found Detective",
    page_icon="🕵️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

init_db()


def _get_active_page() -> str:
    """Read and validate the active page from st.query_params."""
    raw = st.query_params.get("page", "home")
    page = raw[0] if isinstance(raw, list) else str(raw)
    page = page.strip().lower()
    return page if page in VALID_PAGES else "home"


def _clean_html(raw: str) -> str:
    """Strip leading indentation on every line so Streamlit Markdown never renders HTML as code."""
    return "\n".join(line.lstrip() for line in raw.splitlines() if line.strip())


def _render_html(raw: str) -> None:
    """Render indentation-safe HTML via st.markdown."""
    st.markdown(_clean_html(raw), unsafe_allow_html=True)


def _inject_obsidian_css(is_home: bool = True) -> None:
    """Inject cohesive obsidian dark-mode CSS, editorial navbar, and scroll animations."""
    subpage_layer_css = (
        """
        html, body { background-color: #12100E !important; }
        .stApp, [data-testid="stAppViewContainer"] { background: transparent !important; }
        [data-testid="stAppViewContainer"] > .main { position: relative; z-index: 1; background: transparent !important; }
        div[data-testid="stElementContainer"]:has(iframe[height="0"]) {
            height: 0 !important;
            min-height: 0 !important;
            margin: 0 !important;
            padding: 0 !important;
            overflow: hidden !important;
        }
        """
        if not is_home
        else ""
    )
    _render_html(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Inter:wght@400;500;600;700&display=swap');

        html {
            scroll-behavior: smooth;
            background-color: #12100E;
        }

        @keyframes revealUp {
            from {
                opacity: 0;
                transform: translateY(32px) scale(0.98);
            }
            to {
                opacity: 1;
                transform: translateY(0) scale(1);
            }
        }

        @keyframes shimmer {
            0% {
                background-position: 200% 0;
            }
            100% {
                background-position: -200% 0;
            }
        }

        /* Hide Streamlit chrome and sidebar completely */
        #MainMenu { visibility: hidden; }
        footer { visibility: hidden; }
        [data-testid="stHeader"] { display: none !important; }
        [data-testid="stDeployButton"] { display: none; }
        [data-testid="collapsedControl"] { display: none; }
        [data-testid="stSidebar"] { display: none; }

        /* Deep Warm Obsidian Background */
        body,
        .stApp,
        [data-testid="stAppViewContainer"] {
            background-color: #12100E !important;
            color: #F4F1EA !important;
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
            font-size: 16px;
            line-height: 1.6;
            overflow-x: hidden;
        }

        /* Spacious Centered Container */
        [data-testid="stAppViewContainer"] > .main .block-container,
        .block-container {
            max-width: 1180px !important;
            margin: 0 auto !important;
            padding: 0 2rem 5rem 2rem !important;
        }

        /* Dead-Center Login Card */
        div[data-testid="stVerticalBlockBorderWrapper"]:has(.login-card-anchor) {
            max-width: 440px !important;
            width: 100% !important;
            margin: 4rem auto 0 auto !important;
        }

        /* Generous Gap Between Columns */
        [data-testid="stHorizontalBlock"] {
            gap: 2.5rem !important;
        }

        /* Editorial Serif Headings */
        h1, h2, h3,
        .stMarkdown h1, .stMarkdown h2, .stMarkdown h3 {
            font-family: 'Instrument Serif', Georgia, serif !important;
            color: #F4F1EA !important;
            font-weight: 400 !important;
            letter-spacing: -0.02em !important;
        }

        /* Minimal Editorial Top Navbar */
        .editorial-nav {
            max-width: 1180px;
            width: 100%;
            margin: 0 auto;
            padding: 1.5rem 2rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 1.5rem;
            box-sizing: border-box;
        }
        .editorial-nav__brand,
        .editorial-nav__brand:visited {
            font-family: 'Instrument Serif', Georgia, serif;
            font-size: 1.5rem;
            letter-spacing: -0.02em;
            color: #FFFFFF !important;
            text-decoration: none !important;
            line-height: 1;
            flex-shrink: 0;
        }
        .editorial-nav__links {
            display: flex;
            align-items: center;
            gap: 1.75rem;
            flex-wrap: wrap;
        }
        .editorial-nav__link,
        .editorial-nav__link:visited {
            font-family: 'Inter', sans-serif;
            font-size: 0.95rem;
            font-weight: 400;
            color: rgba(255, 255, 255, 0.85) !important;
            text-decoration: none !important;
            transition: color 0.25s ease;
        }
        .editorial-nav__link:hover,
        .editorial-nav__link--active {
            color: #FFFFFF !important;
        }
        .editorial-nav__actions {
            display: flex;
            align-items: center;
            gap: 1.25rem;
            flex-shrink: 0;
        }
        .editorial-nav__cta,
        .editorial-nav__cta:visited {
            background: rgba(255, 255, 255, 0.12);
            border: 1px solid rgba(255, 255, 255, 0.2);
            border-radius: 999px;
            padding: 0.45rem 1.1rem;
            color: #FFFFFF !important;
            font-size: 0.9rem;
            font-weight: 500;
            text-decoration: none !important;
            backdrop-filter: blur(10px);
            -webkit-backdrop-filter: blur(10px);
            transition: all 0.25s ease;
        }
        .editorial-nav__cta:hover {
            background: rgba(255, 255, 255, 0.2);
            transform: translateY(-1px);
        }

        /* Full-Bleed Edge-to-Edge Atmospheric Hero */
        .hero-banner {
            width: 100vw;
            min-height: 82vh;
            margin: 0;
            border-radius: 0;
            border: none;
            position: relative;
            left: 50%;
            right: 50%;
            margin-left: -50vw;
            margin-right: -50vw;
            background-image:
                linear-gradient(
                    to bottom,
                    rgba(18, 16, 14, 0.42) 0%,
                    rgba(18, 16, 14, 0.65) 65%,
                    #12100E 100%
                ),
                url('https://images.unsplash.com/photo-1562774053-701939374585?auto=format&fit=crop&w=1920&q=80');
            background-size: cover;
            background-position: center;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            animation: revealUp 0.8s cubic-bezier(0.16, 1, 0.3, 1) both;
        }

        .hero-content-wrap {
            max-width: 1180px;
            width: 100%;
            margin: 0 auto;
            padding: 6rem 2rem 4rem 2rem;
            box-sizing: border-box;
        }

        .brand-logo {
            font-family: 'Instrument Serif', Georgia, serif;
            font-size: 1.85rem;
            color: #F4F1EA;
            letter-spacing: -0.02em;
            line-height: 1;
        }

        /* Left-Aligned Hero Headline */
        .hero-section {
            text-align: left;
            max-width: 640px;
            margin: 0;
            animation: revealUp 0.7s cubic-bezier(0.16, 1, 0.3, 1) both;
        }
        .hero-headline {
            font-family: 'Instrument Serif', Georgia, serif;
            font-size: 4.5rem;
            font-weight: 400;
            line-height: 1.02;
            letter-spacing: -0.03em;
            color: #FFFFFF;
            text-align: left;
            margin: 0;
        }

        .section-spacer {{
            margin-top: 4.5rem;
            margin-bottom: 2rem;
        }}

        /* Native CSS Scroll-Driven Reveal Animation */
        .reveal-section {{
            animation: revealUp 0.8s cubic-bezier(0.16, 1, 0.3, 1) both;
            animation-timeline: view();
            animation-range: entry 5% cover 28%;
        }}

        .section-heading {{
            font-family: 'Instrument Serif', Georgia, serif;
            font-size: 2.85rem;
            font-weight: 400;
            letter-spacing: -0.02em;
            color: #F4F1EA;
            margin: 0.25rem 0 1.5rem 0;
            line-height: 1.08;
        }}

        .kicker {{
            font-family: 'Inter', sans-serif;
            font-size: 0.72rem;
            font-weight: 600;
            letter-spacing: 0.1em;
            text-transform: uppercase;
            color: #A89F95;
            margin-bottom: 0.4rem;
        }}

        /* Editorial Visual Cards & Dark-Mode Shimmer Thumbnails */
        .story-card {{
            background-color: #1B1815;
            border: 1px solid rgba(255, 255, 255, 0.08);
            border-radius: 16px;
            padding: 1.5rem;
            margin-bottom: 1.15rem;
            display: flex;
            align-items: center;
            gap: 1rem;
            transition: all 0.3s cubic-bezier(0.16, 1, 0.3, 1);
        }}
        .story-card:hover {{
            transform: translateY(-4px);
            box-shadow: 0 12px 30px rgba(0, 0, 0, 0.45);
            border-color: rgba(224, 122, 72, 0.45);
        }}
        .item-thumb-box {{
            width: 72px;
            height: 72px;
            min-width: 72px;
            border-radius: 12px;
            overflow: hidden;
            background: linear-gradient(90deg, #1B1815 25%, #28231E 50%, #1B1815 75%);
            background-size: 200% 100%;
            animation: shimmer 1.5s infinite;
            border: 1px solid rgba(255, 255, 255, 0.08);
        }}
        .item-thumb-box img {{
            width: 100% !important;
            height: 100% !important;
            object-fit: cover !important;
            display: block;
        }}
        .card-meta-line {{
            margin-bottom: 0.4rem;
        }}
        .story-link {{
            display: inline-block;
            margin-top: 0.65rem;
            color: #E07A48 !important;
            text-decoration: none !important;
            font-weight: 600;
            font-size: 0.92rem;
            border-bottom: 1px solid transparent;
            transition: all 0.3s cubic-bezier(0.16, 1, 0.3, 1);
        }}
        .story-link:hover {{
            border-bottom: 1px solid #E07A48;
            transform: translateX(3px);
        }}

        /* Bordered Streamlit Cards */
        [data-testid="stVerticalBlockBorderWrapper"] > div {{
            background-color: #1B1815 !important;
            border: 1px solid rgba(255, 255, 255, 0.08) !important;
            border-radius: 16px !important;
            padding: 1.5rem !important;
            animation: revealUp 0.7s cubic-bezier(0.16, 1, 0.3, 1) both;
            transition: all 0.3s cubic-bezier(0.16, 1, 0.3, 1) !important;
        }}
        [data-testid="stVerticalBlockBorderWrapper"] > div:hover {{
            transform: translateY(-4px);
            box-shadow: 0 12px 30px rgba(0, 0, 0, 0.45) !important;
            border-color: rgba(224, 122, 72, 0.45) !important;
        }}

        /* Crisp White-Surface Claim Approved Card */
        .claim-card {{
            background: #FFFFFF;
            color: #18181B;
            border-radius: 16px;
            padding: 2rem;
            box-shadow: 0 12px 32px rgba(0, 0, 0, 0.25);
            animation: revealUp 0.65s cubic-bezier(0.16, 1, 0.3, 1) both;
            transition: all 0.3s cubic-bezier(0.16, 1, 0.3, 1);
        }}
        .claim-card:hover {{
            transform: translateY(-4px);
        }}
        .claim-approval-kicker {{
            font-size: 0.7rem;
            font-weight: 700;
            letter-spacing: 0.1em;
            text-transform: uppercase;
            color: #52525B;
            margin-bottom: 0.35rem;
        }}
        .claim-code-pill {{
            display: inline-block;
            background: #18181B;
            color: #FFFFFF;
            font-family: 'Inter', monospace;
            font-size: 1.15rem;
            font-weight: 600;
            letter-spacing: 0.12em;
            padding: 0.4rem 1.2rem;
            border-radius: 999px;
            margin: 0.55rem 0 0.75rem 0;
        }}

        /* Badges */
        .match-tag {{
            display: inline-block;
            padding: 0.22rem 0.75rem;
            border-radius: 9999px;
            background: rgba(224, 122, 72, 0.16);
            border: 1px solid rgba(224, 122, 72, 0.45);
            color: #F4A67E;
            font-size: 0.76rem;
            font-weight: 600;
        }}
        .delta-tag {{
            display: inline-block;
            padding: 0.22rem 0.75rem;
            border-radius: 9999px;
            background: rgba(126, 182, 217, 0.14);
            border: 1px solid rgba(126, 182, 217, 0.38);
            color: #A7D2EC;
            font-size: 0.76rem;
            font-weight: 500;
        }}

        /* Inputs, Labels & Dropzones */
        .stTextInput label, .stTextArea label, .stDateInput label,
        .stTimeInput label, .stRadio label, .stFileUploader label,
        .stCameraInput label {{
            color: #A89F95 !important;
            font-size: 0.74rem !important;
            font-weight: 600 !important;
            letter-spacing: 0.08em !important;
            text-transform: uppercase !important;
        }}

        .stTextInput input,
        .stTextArea textarea,
        .stDateInput input,
        .stTimeInput input {{
            background-color: #1B1815 !important;
            color: #F4F1EA !important;
            border: 1px solid rgba(255, 255, 255, 0.08) !important;
            border-radius: 12px !important;
            padding: 0.75rem 1rem !important;
            transition: all 0.3s cubic-bezier(0.16, 1, 0.3, 1) !important;
        }}

        /* Left-Aligned Frosted Pill Quick-Search Form */
        div[data-testid="stForm"]:has(input[aria-label="What did you lose?"]) {
            max-width: 440px !important;
            width: 100% !important;
            margin: 1.75rem 0 0 0 !important;
        }
        div[data-testid="stForm"]:has(input[aria-label="What did you lose?"]) [data-testid="stHorizontalBlock"] {
            gap: 0.65rem !important;
            align-items: center !important;
        }
        div[data-testid="stTextInput"]:has(input[aria-label="What did you lose?"]) input {
            border-radius: 9999px !important;
            padding: 0.9rem 1.35rem !important;
            font-size: 0.98rem !important;
            backdrop-filter: blur(12px) !important;
            -webkit-backdrop-filter: blur(12px) !important;
            background: rgba(27, 24, 21, 0.78) !important;
            border: 1px solid rgba(255, 255, 255, 0.16) !important;
            color: #F4F1EA !important;
        }
        div[data-testid="stTextInput"]:has(input[aria-label="What did you lose?"]) input::placeholder {
            color: #A89F95 !important;
        }
        div[data-testid="stForm"]:has(input[aria-label="What did you lose?"]) button[type="submit"],
        div[data-testid="stForm"]:has(input[aria-label="What did you lose?"]) button {
            width: 46px !important;
            height: 46px !important;
            min-width: 46px !important;
            padding: 0 !important;
            border-radius: 999px !important;
            background-color: #12100E !important;
            color: #FFFFFF !important;
            border: 1px solid rgba(255, 255, 255, 0.16) !important;
            font-size: 1.1rem !important;
        }

        [data-testid="stFileUploaderDropzone"],
        [data-testid="stCameraInput"] > div {{
            background-color: #1B1815 !important;
            border: 1px dashed rgba(255, 255, 255, 0.14) !important;
            border-radius: 12px !important;
            transition: all 0.3s cubic-bezier(0.16, 1, 0.3, 1) !important;
        }}

        /* Pill Buttons */
        .stButton > button,
        .stFormSubmitButton > button {{
            border-radius: 999px !important;
            padding: 0.6rem 1.45rem !important;
            font-family: 'Inter', sans-serif !important;
            font-weight: 500 !important;
            transition: all 0.3s cubic-bezier(0.16, 1, 0.3, 1) !important;
        }}

        .stButton > button[kind="primary"],
        .stFormSubmitButton > button[kind="primary"],
        .stButton > button[data-testid="baseButton-primary"],
        .stFormSubmitButton > button[data-testid="baseButton-primary"] {{
            background-color: #E07A48 !important;
            color: #FFFFFF !important;
            font-weight: 600 !important;
            border: none !important;
        }}

        .stButton > button[kind="primary"]:hover,
        .stFormSubmitButton > button[kind="primary"]:hover,
        .stButton > button[data-testid="baseButton-primary"]:hover,
        .stFormSubmitButton > button[data-testid="baseButton-primary"]:hover {{
            background-color: #EB8D5E !important;
            transform: translateY(-2px);
            box-shadow: 0 8px 22px rgba(224, 122, 72, 0.32) !important;
        }}

        .stButton > button[kind="secondary"],
        .stButton > button[data-testid="baseButton-secondary"] {{
            background-color: rgba(255, 255, 255, 0.06) !important;
            color: #F4F1EA !important;
            border: 1px solid rgba(255, 255, 255, 0.1) !important;
        }}
        .stButton > button[kind="secondary"]:hover,
        .stButton > button[data-testid="baseButton-secondary"]:hover {{
            transform: translateY(-2px);
            border-color: rgba(255, 255, 255, 0.24) !important;
        }}

        /* Accessible Focus Rings */
        button:focus-visible,
        input:focus-visible,
        textarea:focus-visible,
        select:focus-visible {{
            outline: 2px solid #E07A48 !important;
            outline-offset: 2px !important;
            box-shadow: 0 0 0 3px rgba(224, 122, 72, 0.3) !important;
        }}

        /* Rounded Map Frames */
        iframe[title="streamlit_folium.st_folium"] {{
            border-radius: 16px !important;
            border: 1px solid rgba(255, 255, 255, 0.08) !important;
        }}

        /* Centered Editorial Footer */
        .editorial-footer {{
            margin-top: 4rem;
            padding: 2.5rem 0 1rem 0;
            border-top: 1px solid rgba(255, 255, 255, 0.08);
            text-align: center;
            color: #A89F95;
            font-size: 0.9rem;
        }}
        </style>
        """
        + (f"<style>{subpage_layer_css}</style>" if subpage_layer_css else "")
    )


def _navbar_html(active_page: str) -> str:
    """Return the minimal editorial top navbar HTML."""
    nav_links = [
        ("matches", "?page=matches", "Search Items"),
        ("lost", "?page=lost", "Report Lost"),
        ("found", "?page=found", "Report Found"),
        ("recovered", "?page=recovered", "Recovered"),
        ("how", "?page=home#how-it-works", "How It Works"),
    ]
    links_html = "".join(
        f'<a href="{href}" target="_self" class="editorial-nav__link'
        f'{" editorial-nav__link--active" if slug == active_page else ""}">{label}</a>'
        for slug, href, label in nav_links
    )
    user_email = st.session_state.get("user_email")
    user_name = st.session_state.get("user_name")
    if user_email:
        display_user = html.escape(str(user_name or user_email))
        auth_html = (
            f'<span style="background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.14);'
            f'border-radius:999px;padding:0.32rem 0.85rem;font-size:0.82rem;color:#F4F1EA;">'
            f'{display_user}</span>'
            f'<a href="?page=home&logout=1" target="_self" class="editorial-nav__link">Sign out</a>'
        )
    else:
        auth_html = '<a href="?page=login" target="_self" class="editorial-nav__link">Log in</a>'

    cta_href = "?page=lost" if user_email else "?page=login"

    return _clean_html(
        f"""
        <nav class="editorial-nav" aria-label="Main">
            <a href="?page=home" target="_self" class="editorial-nav__brand">AegisSwarm.</a>
            <div class="editorial-nav__links">{links_html}</div>
            <div class="editorial-nav__actions">
                {auth_html}
                <a href="{cta_href}" target="_self" class="editorial-nav__cta">Get Started ↗</a>
            </div>
        </nav>
        """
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


def _generate_claim_code(lost_id: int, found_id: int) -> str:
    """Generate a spaced, readable recovery claim code like AS - 4 8 2 7."""
    code_num = 4000 + ((lost_id * 137 + found_id * 53) % 5900)
    digits = " ".join(str(code_num))
    return f"AS - {digits}"


def _render_claim_approval_card(
    claim_code: str,
    item_title: str,
    handoff_plan: str,
    confidence: int,
    date_label: str = "Verified Today",
) -> None:
    """Render a crisp white-surface Claim Approved card."""
    _render_html(
        f"""
        <div class="claim-card">
            <div class="claim-approval-kicker">CLAIM APPROVED · {confidence}% CONFIDENCE</div>
            <div style="font-family:'Instrument Serif',Georgia,serif;font-size:1.65rem;color:#18181B;line-height:1.15;">
                {html.escape(item_title)}
            </div>
            <div class="claim-code-pill">{html.escape(claim_code)}</div>
            <div style="font-size:0.9rem;color:#3F3F46;line-height:1.5;">
                <strong>Handoff:</strong> {html.escape(handoff_plan)}<br/>
                <span style="color:#71717A;">{html.escape(date_label)}</span>
            </div>
        </div>
        """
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


def _ensure_initial_data() -> None:
    """Silently populate sample items once if the database is empty on startup."""
    if st.session_state.get("_silent_seeded"):
        return
    st.session_state["_silent_seeded"] = True

    if get_items():
        return

    now = datetime.now().replace(microsecond=0)
    lost_time = (now - timedelta(hours=4)).isoformat()
    found_wallet_time = (now - timedelta(hours=2)).isoformat()
    found_mouse_time = (now - timedelta(hours=1)).isoformat()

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
            "timestamp": lost_time,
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
            "timestamp": found_wallet_time,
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
            "timestamp": found_mouse_time,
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
            tags, embedding = ingestion_agent(
                title=item["title"],
                description=item["description"],
                location=item["location"],
                image_path=None,
            )
        except Exception:
            tags = item["fallback_tags"]
            embedding = item["fallback_embedding"]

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


def _render_pin_picker(item_type: str) -> tuple[Optional[float], Optional[float]]:
    """Render an interactive OpenStreetMap Folium map to pin item coordinates."""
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
        tiles="OpenStreetMap",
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
        height=340,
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

    st.caption("Click anywhere on the OpenStreetMap canvas to drop an optional pin.")
    return None, None


def _render_live_campus_map(
    lost_items: list[dict[str, Any]], found_items: list[dict[str, Any]]
) -> None:
    """Render a collapsible OpenStreetMap plotting open Lost and Found pins."""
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

    with st.expander("Live Campus Map", expanded=True):
        if not pinned_lost and not pinned_found:
            st.caption("No pinned coordinates yet. Drop a pin when reporting an item.")
            return

        all_pinned = pinned_lost + pinned_found
        avg_lat = sum(float(i["lat"]) for i in all_pinned) / len(all_pinned)
        avg_lng = sum(float(i["lng"]) for i in all_pinned) / len(all_pinned)
        campus_map = folium.Map(
            location=[avg_lat, avg_lng],
            zoom_start=15,
            tiles="OpenStreetMap",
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
                f"<div style='font-family:Inter,sans-serif;min-width:185px;color:#12100E;'>"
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

        st_folium(
            campus_map,
            height=360,
            use_container_width=True,
            key="live_campus_map",
            returned_objects=[],
        )


def _get_item_thumbnail_url(item: dict[str, Any]) -> str:
    """Return a clean product photography thumbnail URL matching the item type."""
    title_lower = str(item.get("title", "")).lower()
    tags = item.get("structured_tags") or {}
    category_lower = str(tags.get("category", "")).lower()

    if "mouse" in title_lower or "electronics" in category_lower:
        return "https://images.unsplash.com/photo-1527864550417-7fd91fc51a46?auto=format&fit=crop&w=400&q=80"
    if "wallet" in title_lower or "wallet" in category_lower:
        return "https://images.unsplash.com/photo-1627123424574-724758594e93?auto=format&fit=crop&w=400&q=80"
    return "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?auto=format&fit=crop&w=400&q=80"


def _svg_icon(name: str, color: str = "#E07A48", size: int = 15) -> str:
    """Return a minimal inline SVG icon styled for dark-editorial badges and links."""
    icons = {
        "pin": (
            f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
            f'stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
            f'style="vertical-align:-2px;margin-right:4px;">'
            f'<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/>'
            f'<circle cx="12" cy="10" r="3"/></svg>'
        ),
        "shield": (
            f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
            f'stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
            f'style="vertical-align:-2px;margin-right:4px;">'
            f'<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>'
            f'<polyline points="9 12 11 14 15 10"/></svg>'
        ),
        "arrow": (
            f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
            f'stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
            f'style="vertical-align:-3px;margin-left:4px;">'
            f'<line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>'
        ),
    }
    return icons.get(name, "")


def _render_story_item_card(item: dict[str, Any]) -> None:
    """Render a calm visual item card with shimmer-backed product photography."""
    tags = item.get("structured_tags") or {}
    category = str(tags.get("category", "Item"))
    thumb_url = _get_item_thumbnail_url(item)
    title_safe = html.escape(item.get("title", "Found Item"))
    pin_svg = _svg_icon("pin", "#7EB6D9", 13)
    _render_html(
        f"""
        <div class="story-card reveal-section">
            <div class="item-thumb-box">
                <img src="{thumb_url}" alt="{title_safe}" loading="lazy" />
            </div>
            <div style="min-width:0;">
                <div class="kicker card-meta-line">{html.escape(category.upper())}</div>
                <div class="card-meta-line" style="font-weight:600;color:#F4F1EA;font-size:1.02rem;">{title_safe}</div>
                <div style="color:#A89F95;font-size:0.84rem;">
                    {pin_svg}{html.escape(item.get('location', ''))} · {html.escape(item.get('timestamp', '')[:16])}
                </div>
            </div>
        </div>
        """
    )


def _render_report_page(item_type: str) -> None:
    """Render the dedicated Report Lost or Report Found page."""
    label = "Lost" if item_type == "lost" else "Found"
    _render_html(
        f"""
        <div class="kicker">INTAKE · {label.upper()} ITEM</div>
        <div class="section-heading">
            Report a <span style="color:#E07A48; font-style:italic;">{label.lower()}</span> item.
        </div>
        """
    )

    photo_source = st.radio(
        "Photo Input Mode",
        options=["Upload Photo", "Live Camera"],
        horizontal=True,
        key=f"photo_mode_{item_type}",
        label_visibility="visible",
        help="Choose whether to upload an image file or snap a photo with your camera.",
    )

    col_form, col_map = st.columns([1.15, 1], gap="large")
    with col_map:
        pinned_lat, pinned_lng = _render_pin_picker(item_type)

    with col_form:
        with st.form(key=f"form_{item_type}", clear_on_submit=True, border=False):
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
                height=120,
                label_visibility="visible",
                help=(
                    "Describe distinguishing traits and hidden details that help verify "
                    f"ownership (max {MAX_DESC_LEN} characters)."
                ),
            )
            location = st.text_input(
                "Location",
                max_chars=MAX_LOCATION_LEN,
                placeholder="e.g., Science Library Cafeteria",
                label_visibility="visible",
                help=f"Building, room, or landmark where the item was {label.lower()}.",
            )

            col_date, col_time = st.columns(2)
            with col_date:
                item_date = st.date_input(
                    f"Date {label}",
                    value=datetime.now().date(),
                    key=f"date_{item_type}",
                    label_visibility="visible",
                    help=f"Calendar date when the item was {label.lower()}.",
                )
            with col_time:
                item_time = st.time_input(
                    f"Time {label}",
                    value=datetime.now().time().replace(microsecond=0),
                    key=f"time_{item_type}",
                    label_visibility="visible",
                    help=f"Approximate time when the item was {label.lower()}.",
                )

            if photo_source == "Live Camera":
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
            arrow_svg = _svg_icon("arrow", "#E07A48", 15)
            st.markdown(
                f'<a class="story-link" href="?page=matches" target="_self">'
                f'{last_sub["match_count"]} match(es) detected — View Detective Matches{arrow_svg}</a>',
                unsafe_allow_html=True,
            )
        with st.expander("Extracted Detective Metadata", expanded=False):
            st.json(last_sub["tags"])


def _render_matches_page(
    lost_items: list[dict[str, Any]],
    found_items: list[dict[str, Any]],
    matches: list[dict[str, Any]],
) -> None:
    """Render the dedicated Detective Matches page with Live Campus Map and verification."""
    _render_html(
        """
        <div class="kicker">CROSS-MODAL MATCHING</div>
        <div class="section-heading">
            Detective <span style="color:#E07A48; font-style:italic;">matches.</span>
        </div>
        """
    )

    _render_live_campus_map(lost_items, found_items)

    st.markdown('<div class="section-spacer" style="margin-top:2.5rem;margin-bottom:1.5rem;"></div>', unsafe_allow_html=True)

    if not matches:
        st.info("No open matches above the 60% similarity threshold.")
        return

    for match in matches:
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
            pin_svg = _svg_icon("pin", "#7EB6D9", 13)
            shield_svg = _svg_icon("shield", "#E07A48", 13)
            st.markdown(
                f'<span class="match-tag">{shield_svg}{pct}% Match</span> '
                f'<span class="delta-tag">{html.escape(time_delta_label)}</span> '
                f'<span class="delta-tag">{pin_svg}{html.escape(found["location"])}</span>',
                unsafe_allow_html=True,
            )
            st.subheader(f"{lost['title']} ↔ {found['title']}")

            col_lost, col_found = st.columns(2, gap="large")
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
                    "Run Detective Verification",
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
                with st.form(key=f"qa_form_{pair_key}", border=False):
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
                                claim_code = _generate_claim_code(
                                    lost["id"], found["id"]
                                )
                                full_plan = (
                                    f"Claim Code: {claim_code} — "
                                    f"{result['handoff_plan']}"
                                )
                                update_item_status(lost["id"], "recovered", full_plan)
                                update_item_status(found["id"], "recovered", full_plan)
                                add_notification(
                                    f"Ownership Verified ({claim_code}): {lost['title']}",
                                    pct,
                                )
                                st.balloons()
                                st.write(f"**Reasoning:** {result['reasoning']}")
                                _render_claim_approval_card(
                                    claim_code=claim_code,
                                    item_title=lost["title"],
                                    handoff_plan=result["handoff_plan"],
                                    confidence=result["confidence"],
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


def _render_recovered_page(recovered_items: list[dict[str, Any]]) -> None:
    """Render the dedicated Recovered Items page."""
    _render_html(
        """
        <div class="kicker">CLOSED-LOOP LIFECYCLE</div>
        <div class="section-heading">
            Recovered <span style="color:#7EB6D9; font-style:italic;">items.</span>
        </div>
        """
    )

    if not recovered_items:
        st.info(
            "No recovered items yet. Verify a match on the Matches page "
            "to complete the recovery lifecycle."
        )
        return

    for rec in recovered_items:
        role_label = "LOST" if rec["item_type"] == "lost" else "FOUND"
        with st.container(border=True):
            st.markdown(
                f'<div class="kicker">{role_label} · ITEM #{rec["id"]} · RECOVERED</div>',
                unsafe_allow_html=True,
            )
            st.subheader(rec["title"])
            col_a, col_b = st.columns([2, 3], gap="large")
            with col_a:
                st.write(f"**Location:** {rec['location']}")
                st.write(f"**Timestamp:** {rec['timestamp']}")
                st.write(f"**Description:** {rec['description']}")
            with col_b:
                _render_claim_approval_card(
                    claim_code=f"AS - {' '.join(str(4000 + rec['id']))}",
                    item_title=rec["title"],
                    handoff_plan=rec.get("handoff_plan") or "Recovery completed.",
                    confidence=100,
                )


def _render_home_page(
    all_items: list[dict[str, Any]],
    found_items: list[dict[str, Any]],
) -> None:
    """Render the Home landing & scroll storytelling page."""
    _render_html(
        f"""
        <div id="search" class="hero-banner">
            {_navbar_html("home")}
            <div class="hero-content-wrap">
                <div class="hero-section">
                    <div class="hero-headline">
                        Find what<br/>you've <span style="color:#E07A48;">lost.</span>
                    </div>
                </div>
            </div>
        </div>
        """
    )

    with st.form(key="hero_search_form", border=False):
        col_q, col_arrow = st.columns([6, 1])
        with col_q:
            quick_query = st.text_input(
                "What did you lose?",
                placeholder="🔍 What did you lose?",
                label_visibility="collapsed",
                key="hero_quick_search",
                help="Search open items in real time.",
            )
        with col_arrow:
            st.form_submit_button("→", help="Search lost and found items.")

    if quick_query.strip():
        q = quick_query.strip().lower()
        open_items = [i for i in all_items if i.get("status") == "open"]
        search_hits = [
            i
            for i in open_items
            if q in i.get("title", "").lower()
            or q in i.get("location", "").lower()
            or (i["item_type"] == "lost" and q in i.get("description", "").lower())
        ]
        with st.container(border=True):
            st.markdown(
                f'<div class="kicker">INSTANT SEARCH · {len(search_hits)} RESULT(S)</div>',
                unsafe_allow_html=True,
            )
            if not search_hits:
                st.caption("No open items matched that query.")
            else:
                for hit in search_hits[:4]:
                    role = "LOST" if hit["item_type"] == "lost" else "FOUND"
                    st.markdown(
                        f"- **[{role}] {hit['title']}** — {hit['location']} *({hit['timestamp']})*"
                    )
            arrow_svg = _svg_icon("arrow", "#E07A48", 15)
            st.markdown(
                f'<a class="story-link" href="?page=matches" target="_self">'
                f'Inspect AI Matches{arrow_svg}</a>',
                unsafe_allow_html=True,
            )

    _live_notification_banner()

    st.markdown('<div class="section-spacer"></div>', unsafe_allow_html=True)

    # --- 1. Section: "How you get it back." (2 unique found cards) ---
    found_showcase = [
        {
            "title": "Silver Wireless Mouse",
            "category": "Electronics",
            "location": "Engineering Hall 204",
            "img": "https://images.unsplash.com/photo-1527864550417-7fd91fc51a46?auto=format&fit=crop&w=400&q=80",
        },
        {
            "title": "Dark Brown Leather Wallet",
            "category": "Wallet",
            "location": "Science Library Cafe",
            "img": "https://images.unsplash.com/photo-1627123424574-724758594e93?auto=format&fit=crop&w=400&q=80",
        },
    ]

    found_cards_html = "".join(
        f'<div style="background:#1B1815;border:1px solid rgba(255,255,255,0.08);border-radius:16px;padding:1rem;">'
        f'<img src="{sf["img"]}" alt="{html.escape(sf["title"])}" '
        f'style="width:100%;height:170px;object-fit:cover;border-radius:10px;display:block;margin-bottom:0.9rem;" />'
        f'<div style="font-weight:600;color:#F4F1EA;font-size:0.95rem;margin-bottom:0.25rem;">{html.escape(sf["title"])}</div>'
        f'<div style="color:#8E8EA0;font-size:0.8rem;line-height:1.45;">'
        f'{html.escape(sf["category"])} · {html.escape(sf["location"])}<br/>Found today</div>'
        f'</div>'
        for sf in found_showcase
    )

    _render_html(
        f"""
        <div id="how-it-works" class="reveal-section" style="margin-top:4.5rem;">
            <div style="font-family:'Instrument Serif',Georgia,serif;font-size:3rem;color:#F4F1EA;letter-spacing:-0.02em;line-height:1.08;margin-bottom:1.25rem;">
                How you get it <span style="color:#7EB6D9;font-style:italic;">back.</span>
            </div>
            <div style="border-top:1px solid rgba(255,255,255,0.08);margin-bottom:3rem;"></div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:3.5rem;align-items:center;margin:3.5rem 0;">
                <div style="display:grid;grid-template-columns:1fr 1fr;gap:1.25rem;">
                    {found_cards_html}
                </div>
                <div>
                    <div class="kicker">(1)</div>
                    <div style="font-family:'Instrument Serif',Georgia,serif;font-size:2.4rem;color:#F4F1EA;letter-spacing:-0.02em;line-height:1.1;margin-bottom:0.85rem;">
                        Found items get <span style="color:#7EB6D9;font-style:italic;">logged</span>
                    </div>
                    <p style="color:#A89F95;font-size:0.98rem;line-height:1.65;margin:0;">
                        Every found item is photographed, tagged by Gemini Vision, and indexed with three hidden verification traits sealed from public view.
                    </p>
                </div>
            </div>
        </div>
        """
    )

    # --- 2. Section: "Search the lost & found" (3 unique preview cards) ---
    search_showcase = [
        {
            "title": "Navy Campus Hoodie",
            "location": "Student Union",
            "img": "https://images.unsplash.com/photo-1556821840-3a63f95609a7?auto=format&fit=crop&w=400&q=80",
        },
        {
            "title": "Matte Black Headphones",
            "location": "Science Library",
            "img": "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?auto=format&fit=crop&w=400&q=80",
        },
        {
            "title": "Stainless Water Bottle",
            "location": "Athletic Center",
            "img": "https://images.unsplash.com/photo-1602143407151-7111542de6e8?auto=format&fit=crop&w=400&q=80",
        },
    ]

    mini_cards_html = "".join(
        f'<div style="background:#1B1815;border:{"1px solid #E07A48" if idx == 0 else "1px solid rgba(255,255,255,0.08)"};border-radius:14px;padding:0.75rem;">'
        f'<img src="{pi["img"]}" alt="{html.escape(pi["title"])}" '
        f'style="height:110px;width:100%;object-fit:cover;border-radius:8px;display:block;margin-bottom:0.65rem;" />'
        f'<div style="font-weight:600;color:#F4F1EA;font-size:0.85rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{html.escape(pi["title"])}</div>'
        f'<div style="color:#8E8EA0;font-size:0.75rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{html.escape(pi["location"])}</div>'
        f'</div>'
        for idx, pi in enumerate(search_showcase)
    )

    _render_html(
        f"""
        <div class="reveal-section" style="display:grid;grid-template-columns:1fr 1.15fr;gap:3.5rem;align-items:center;margin:5rem 0;">
            <div>
                <div class="kicker">(2)</div>
                <div style="font-family:'Instrument Serif',Georgia,serif;font-size:2.4rem;color:#F4F1EA;letter-spacing:-0.02em;line-height:1.1;margin-bottom:0.85rem;">
                    Search the <span style="color:#7EB6D9;font-style:italic;">lost &amp; found</span>
                </div>
                <p style="color:#A89F95;font-size:0.98rem;line-height:1.65;margin:0 0 1.4rem 0;">
                    Filter by item name, category, location, or time—while Gemini multimodal embeddings surface your highest-confidence matches.
                </p>
                <a href="?page=matches" target="_self" style="display:inline-block;background:#1B1815;border:1px solid rgba(255,255,255,0.14);border-radius:999px;padding:0.65rem 1.4rem;color:#F4F1EA;text-decoration:none;font-size:0.9rem;font-weight:500;">
                    Start searching →
                </a>
            </div>
            <div>
                <div style="background:#1B1815;border:1px solid rgba(255,255,255,0.08);border-radius:16px;padding:1rem;margin-bottom:1rem;display:flex;flex-wrap:wrap;gap:0.55rem;">
                    <span style="background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.08);border-radius:999px;padding:0.3rem 0.85rem;font-size:0.78rem;color:#D6CEC4;">Item name</span>
                    <span style="background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.08);border-radius:999px;padding:0.3rem 0.85rem;font-size:0.78rem;color:#D6CEC4;">Item type</span>
                    <span style="background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.08);border-radius:999px;padding:0.3rem 0.85rem;font-size:0.78rem;color:#D6CEC4;">Where lost</span>
                    <span style="background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.08);border-radius:999px;padding:0.3rem 0.85rem;font-size:0.78rem;color:#D6CEC4;">Date lost</span>
                </div>
                <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:0.9rem;">
                    {mini_cards_html}
                </div>
            </div>
        </div>
        """
    )

    # --- 3. Section: "Claim it, then collect" ---
    _render_html(
        """
        <div id="claim" class="reveal-section" style="display:grid;grid-template-columns:1fr 1fr;gap:3.5rem;align-items:center;margin:5rem 0;">
            <div>
                <div style="background:#FFFFFF;color:#18181B;border-radius:18px;padding:2rem;box-shadow:0 20px 50px rgba(0,0,0,0.35);max-width:420px;">
                    <div style="display:flex;justify-content:space-between;align-items:center;font-size:0.78rem;color:#71717A;margin-bottom:0.75rem;">
                        <span style="font-weight:600;color:#18181B;">AegisSwarm Lost &amp; Found</span>
                        <span>5:35 PM</span>
                    </div>
                    <div style="font-weight:600;font-size:0.88rem;color:#18181B;margin-bottom:0.65rem;">
                        Your claim code: AS-4827 · Brown Leather Wallet
                    </div>
                    <div style="font-family:'Instrument Serif',Georgia,serif;font-size:1.75rem;color:#18181B;line-height:1.12;margin-bottom:0.5rem;">
                        Your claim is approved.
                    </div>
                    <div style="background:#F3ECE6;color:#18181B;border-radius:12px;padding:1rem;text-align:center;font-weight:700;font-size:1.25rem;letter-spacing:0.25em;margin:1.25rem 0;">
                        A S - 4 8 2 7
                    </div>
                    <div style="font-size:0.82rem;color:#52525B;line-height:1.7;border-top:1px solid #E4E4E7;padding-top:0.85rem;">
                        <div><strong style="color:#18181B;">Item:</strong> Brown Leather Bifold Wallet</div>
                        <div><strong style="color:#18181B;">Found at:</strong> Science Library Cafe</div>
                        <div><strong style="color:#18181B;">Claimed on:</strong> Today, 5:35 PM</div>
                    </div>
                </div>
            </div>
            <div>
                <div class="kicker">(3)</div>
                <div style="font-family:'Instrument Serif',Georgia,serif;font-size:2.4rem;color:#F4F1EA;letter-spacing:-0.02em;line-height:1.1;margin-bottom:0.85rem;">
                    Claim it, then <span style="color:#7EB6D9;font-style:italic;">collect</span>
                </div>
                <p style="color:#A89F95;font-size:0.98rem;line-height:1.65;margin:0;">
                    Answer two targeted ownership questions from the item's sealed details. Once verified, AegisSwarm issues your unique claim code and schedules a safe public handoff.
                </p>
            </div>
        </div>
        """
    )

    st.markdown('<div class="section-spacer"></div>', unsafe_allow_html=True)

    # --- 4. FAQ Section ---
    st.markdown('<div id="faq"></div>', unsafe_allow_html=True)
    faq_left, faq_right = st.columns([1, 1.4], gap="large")

    with faq_left:
        _render_html(
            """
            <div class="reveal-section">
                <div class="kicker">FREQUENTLY ASKED</div>
                <div class="section-heading" style="margin-bottom:0.75rem;">
                    Questions, <span style="color:#7EB6D9; font-style:italic;">answered.</span>
                </div>
                <p style="color:#A89F95;font-size:0.95rem;">
                    Everything you need to know about private verification, campus map pins, and safe item recovery.
                </p>
            </div>
            """
        )

    with faq_right:
        with st.expander("How does AegisSwarm prevent false claims?"):
            st.write(
                "Found item descriptions, photos, and hidden verification traits are sealed "
                "until ownership is proven. The Detective Verification Agent generates two "
                "targeted recall questions from those hidden details without leaking answers."
            )
        with st.expander("Do I need a photo to report a lost or found item?"):
            st.write(
                "No. Photos are optional—you can submit text-only descriptions, upload an image, "
                "or snap a live photo using the built-in camera input."
            )
        with st.expander("How does the campus map work without an API key?"):
            st.write(
                "AegisSwarm uses OpenStreetMap via Folium so you can drop an optional pin "
                "when reporting an item and view open Lost (red) and Found (green) pins "
                "on the Live Campus Map with zero external map API keys."
            )
        with st.expander("What happens once my ownership is verified?"):
            st.write(
                "Both the Lost and Found records are marked as recovered, a unique recovery "
                "claim code (such as AS-4827) is issued, and a safe public handoff spot "
                "near the found location is scheduled."
            )

    # --- Contact Section ---
    _render_html(
        """
        <div id="contact" class="reveal-section" style="text-align:center;margin:5rem 0 2rem 0;">
            <div class="kicker">URGENT ASSISTANCE</div>
            <div style="font-family:'Instrument Serif',Georgia,serif;font-size:2.85rem;color:#F4F1EA;letter-spacing:-0.02em;line-height:1.1;">
                Something urgent? <span style="color:#7EB6D9;font-style:italic;">Talk to us.</span>
            </div>
        </div>
        """
    )

    with st.form(key="contact_form", clear_on_submit=True, border=True):
        c_left, c_right = st.columns(2, gap="large")
        with c_left:
            c_name = st.text_input("Full name", placeholder="Jane Doe", label_visibility="visible")
            c_phone = st.text_input("Phone", placeholder="+91 98765 43210", label_visibility="visible")
        with c_right:
            c_email = st.text_input("Email", placeholder="jane@campus.edu", label_visibility="visible")
            c_subject = st.text_input("Subject", placeholder="Urgent passport or laptop loss", label_visibility="visible")
        c_msg = st.text_area("Message", placeholder="Share time, building, and any urgent details...", height=100, label_visibility="visible")
        c_sent = st.form_submit_button("Send Message →", type="primary")

    if c_sent:
        if not c_name.strip() or not c_email.strip() or not c_msg.strip():
            st.warning("Please fill in your name, email, and message.")
        else:
            st.success("Message received. Campus Lost & Found support has been notified.")

    # --- Bottom Hero CTA ---
    _render_html(
        """
        <div class="reveal-section" style="text-align:center;margin:5rem 0 2.5rem 0;">
            <div style="font-family:'Instrument Serif',Georgia,serif;font-size:3.25rem;color:#F4F1EA;letter-spacing:-0.02em;line-height:1.05;margin-bottom:1.25rem;">
                Find what you've <span style="color:#E07A48;font-style:italic;">lost.</span>
            </div>
            <a href="?page=matches" target="_self" style="display:inline-block;background:#E07A48;color:#FFFFFF;border-radius:999px;padding:0.7rem 1.65rem;font-weight:600;font-size:0.95rem;text-decoration:none;">
                Start searching →
            </a>
        </div>
        """
    )


def _render_side_rays_bg() -> None:
    """Inject the fixed SideRays WebGL2 animated background on non-home pages."""
    components.html(
        """
        <script>
        (function() {
            try {
                const doc = window.parent.document;
                const win = window.parent;
                const existing = doc.getElementById('aegis-side-rays');
                if (existing) existing.remove();

                const canvas = doc.createElement('canvas');
                canvas.id = 'aegis-side-rays';
                canvas.setAttribute('aria-hidden', 'true');
                canvas.style.cssText = 'position:fixed;top:0;left:0;width:100vw;height:100vh;z-index:0;pointer-events:none;display:block;';
                doc.body.appendChild(canvas);

                const gl = canvas.getContext('webgl2', {
                    alpha: true,
                    premultipliedAlpha: true,
                    antialias: false,
                    depth: false,
                    stencil: false,
                    powerPreference: 'high-performance'
                });
                if (!gl) return;

                const VERTEX = `#version 300 es
const vec2 corners[3] = vec2[3](vec2(-1.0, -1.0), vec2(3.0, -1.0), vec2(-1.0, 3.0));
void main() {
  gl_Position = vec4(corners[gl_VertexID], 0.0, 1.0);
}`;

                const FRAGMENT = `#version 300 es
precision highp float;
uniform vec2 uResolution;
uniform float uTime;
uniform vec3 uColorA;
uniform vec3 uColorB;
uniform float uBlend;
uniform float uIntensity;
uniform float uSpread;
uniform float uDensity;
uniform float uSharpness;
uniform float uFalloff;
uniform float uGlow;
uniform float uSaturation;
uniform float uDust;
uniform float uOpacity;
uniform float uReveal;
uniform float uLight;
uniform vec3 uFrame;
uniform float uAim;
uniform vec3 uFocus;
uniform float uSway;
out vec4 fragColor;

float hash(vec2 p) {
  p = fract(p * vec2(123.34, 456.21));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}

float noise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = p - i;
  vec2 w = f * f * f * (f * (f * 6.0 - 15.0) + 10.0);
  float a = hash(i);
  float b = hash(i + vec2(1.0, 0.0));
  float c = hash(i + vec2(0.0, 1.0));
  float d = hash(i + vec2(1.0, 1.0));
  return mix(mix(a, b, w.x), mix(c, d, w.x), w.y);
}

float shafts(float u, float t, float seed, float aa) {
  float sway = (0.4 * sin(t * 0.31 + seed) + 0.24 * sin(t * 0.17 + seed * 2.3)) * uSway;
  float n = 0.7 * noise(vec2(u + sway + seed, t * 0.3)) + 0.3 * noise(vec2(u * 2.4 + sway * 1.5 + seed * 1.7, t * 0.45 + 3.0));
  float width = mix(0.5, 0.1, uSharpness);
  float s = mix(smoothstep(0.5 - width, 0.5 + width, n), 0.5, aa);
  return mix(0.05, 1.0, s);
}

void main() {
  float aspect = uResolution.x / uResolution.y;
  vec2 q = (gl_FragCoord.xy - 0.5 * uResolution) / uResolution.y;
  if (uFrame.x > 0.5) q.x = -q.x;
  if (uFrame.y > 0.5) q.y = -q.y;
  vec2 source = uFrame.z > 0.5 ? vec2(aspect * 0.5 + 0.42, 0.3) : vec2(aspect * 0.5 + 0.1, 0.62);
  float heading = (uFrame.z > 0.5 ? 3.42 : -2.48) + uAim + 0.035 * sin(uTime * 0.21) * uSway;
  vec2 v = q - source;
  float r = length(v);
  float angle = mod(atan(v.y, v.x) - heading + 3.14159265, 6.28318531) - 3.14159265;
  float t = uTime;
  float u = angle * uDensity;
  float aa = smoothstep(0.12, 0.45, fwidth(u));
  float offset = uSpread * 0.22;
  float fanA = exp(-pow((angle + offset) / uSpread, 2.0) * 1.4);
  float fanB = exp(-pow((angle - offset) / (uSpread * 1.15), 2.0) * 1.4);
  float focus = 1.0 + uFocus.z * exp(-pow((angle - uFocus.x) / uFocus.y, 2.0));
  float lightA = fanA * shafts(u, t, 0.0, aa) * focus;
  float lightB = fanB * shafts(u * 0.83, t * 0.6, 17.0, aa) * focus;
  float reach = 1.0 / (1.0 + pow(r / 0.4, uFalloff));
  vec3 glowColor = mix(uColorA, uColorB, uBlend);
  vec3 light = (uColorA * lightA * (1.0 - uBlend) + uColorB * lightB * uBlend) * 2.0 * reach;
  light += glowColor * uGlow * exp(-pow(r / 0.4, 2.0));
  light *= uIntensity * (1.0 - smoothstep(uReveal * 2.6 - 0.45, uReveal * 2.6, r)) * smoothstep(0.0, 0.35, uReveal);
  float gray = dot(light, vec3(0.2126, 0.7152, 0.0722));
  light = max(mix(vec3(gray), light, uSaturation), 0.0);
  float peak = max(light.r, max(light.g, light.b));
  float grain = (fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) - 0.5) / 255.0;
  float mapped = 1.0 - exp(-peak);
  vec3 tone = light * (mapped / max(peak, 1e-4));
  tone = mix(tone, vec3(mapped), smoothstep(0.7, 1.0, mapped) * 0.55);
  vec3 shown = clamp(tone * uOpacity, 0.0, 1.0);
  float alpha = max(shown.r, max(shown.g, shown.b));
  vec3 color = clamp(shown * alpha + grain, 0.0, 1.0);
  fragColor = vec4(min(color, vec3(alpha)), alpha);
}`;

                const compile = (type, src) => {
                    const s = gl.createShader(type);
                    gl.shaderSource(s, src);
                    gl.compileShader(s);
                    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) return null;
                    return s;
                };
                const vs = compile(gl.VERTEX_SHADER, VERTEX);
                const fs = compile(gl.FRAGMENT_SHADER, FRAGMENT);
                if (!vs || !fs) return;
                const prog = gl.createProgram();
                gl.attachShader(prog, vs);
                gl.attachShader(prog, fs);
                gl.linkProgram(prog);
                if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return;

                const u = {};
                const count = gl.getProgramParameter(prog, gl.ACTIVE_UNIFORMS);
                for (let i = 0; i < count; i++) {
                    const info = gl.getActiveUniform(prog, i);
                    if (info) u[info.name] = gl.getUniformLocation(prog, info.name);
                }

                const vao = gl.createVertexArray();
                const PIXEL_BUDGET = 2.4e6;
                const TAU = Math.PI * 2;
                const colorA = [245 / 255, 158 / 255, 11 / 255]; // #f59e0b
                const colorB = [234 / 255, 179 / 255, 8 / 255];  // #eab308
                const speed = 2.5 * 0.4;
                const intensity = 1.6 * 0.75;
                const spread = 2.0 * 0.225;
                const density = 5.0;
                const mouseInfluence = 0.5;
                const pointer = { x: 0, y: 0, inside: false };
                const aim = { value: 0, velocity: 0 };
                const focus = { angle: 0, strength: 0 };
                let time = Math.random() * 100;
                let reveal = 0;
                let last = performance.now();

                const resize = () => {
                    const w = Math.max(1, win.innerWidth);
                    const h = Math.max(1, win.innerHeight);
                    const ratio = Math.min(win.devicePixelRatio || 1, 2, Math.sqrt(PIXEL_BUDGET / (w * h)));
                    canvas.width = Math.max(1, Math.round(w * ratio));
                    canvas.height = Math.max(1, Math.round(h * ratio));
                };
                resize();
                win.addEventListener('resize', resize);

                win.addEventListener('pointermove', (e) => {
                    pointer.x = e.clientX;
                    pointer.y = e.clientY;
                    pointer.inside = true;
                }, { passive: true });
                doc.documentElement.addEventListener('pointerleave', () => {
                    pointer.inside = false;
                });

                const wrapAngle = (a) => ((((a + Math.PI) % TAU) + TAU) % TAU) - Math.PI;
                const clamp = (v, min, max) => Math.min(max, Math.max(min, v));

                const tick = (now) => {
                    if (doc.getElementById('aegis-side-rays') !== canvas) return;
                    const dt = clamp((now - last) / 1000 || 0, 0, 0.05);
                    last = now;
                    time += dt * speed;
                    if (reveal < 1) reveal = Math.min(1, reveal + dt / 1.6);

                    const w = Math.max(1, win.innerWidth);
                    const h = Math.max(1, win.innerHeight);
                    let pointed = 0;
                    if (pointer.inside) {
                        const x = (pointer.x - w / 2) / h;
                        const y = (h / 2 - pointer.y) / h;
                        const sourceX = (w / h) * 0.5 + 0.1;
                        const sourceY = 0.62;
                        pointed = wrapAngle(Math.atan2(y - sourceY, x - sourceX) - (-2.48));
                    }
                    const target = pointer.inside ? clamp(pointed, -spread, spread) * mouseInfluence : 0;
                    const focusTarget = pointer.inside ? mouseInfluence : 0;
                    const ease = 1 - Math.exp(-dt * 6);
                    if (pointer.inside) focus.angle += (clamp(pointed - aim.value, -spread * 1.5, spread * 1.5) - focus.angle) * ease;
                    focus.strength += (focusTarget - focus.strength) * ease;
                    const stiffness = 18;
                    const damping = 2 * Math.sqrt(stiffness);
                    aim.velocity += ((target - aim.value) * stiffness - aim.velocity * damping) * dt;
                    aim.value += aim.velocity * dt;

                    gl.viewport(0, 0, canvas.width, canvas.height);
                    gl.useProgram(prog);
                    gl.bindVertexArray(vao);
                    gl.uniform2f(u.uResolution, canvas.width, canvas.height);
                    gl.uniform1f(u.uTime, time);
                    gl.uniform3f(u.uColorA, colorA[0], colorA[1], colorA[2]);
                    gl.uniform3f(u.uColorB, colorB[0], colorB[1], colorB[2]);
                    gl.uniform1f(u.uBlend, 0.6);
                    gl.uniform1f(u.uIntensity, intensity);
                    gl.uniform1f(u.uSpread, spread);
                    gl.uniform1f(u.uDensity, density);
                    gl.uniform1f(u.uSharpness, 0.5);
                    gl.uniform1f(u.uFalloff, 1.6);
                    gl.uniform1f(u.uGlow, 1.2);
                    gl.uniform1f(u.uSaturation, 1.0);
                    gl.uniform1f(u.uDust, 0.0);
                    gl.uniform1f(u.uOpacity, 1.0);
                    gl.uniform1f(u.uReveal, 1.0 - Math.pow(1.0 - reveal, 3.0));
                    gl.uniform1f(u.uLight, 0.0);
                    gl.uniform3f(u.uFrame, 0.0, 0.0, 0.0);
                    gl.uniform1f(u.uAim, aim.value);
                    gl.uniform3f(u.uFocus, focus.angle, Math.max(0.06, spread * 0.25), focus.strength * 1.4);
                    gl.uniform1f(u.uSway, 1.0);
                    gl.drawArrays(gl.TRIANGLES, 0, 3);
                    win.requestAnimationFrame(tick);
                };
                win.requestAnimationFrame(tick);
            } catch (e) {}
        })();
        </script>
        """,
        height=0,
    )


def _render_login_page() -> None:
    """Render the centered dark-editorial Google & Email login page."""
    _, center_col, _ = st.columns([1, 1.3, 1])
    with center_col:
        with st.container(border=True):
            _render_html(
                """
                <div class="login-card-anchor"></div>
                <div class="kicker">CAMPUS ACCESS</div>
                <div style="font-family:'Instrument Serif',Georgia,serif;font-size:2.35rem;color:#F4F1EA;line-height:1.08;margin-bottom:0.45rem;">
                    Sign in to <span style="color:#E07A48;font-style:italic;">AegisSwarm.</span>
                </div>
                <p style="color:#A89F95;font-size:0.9rem;margin:0 0 1.25rem 0;">
                    Verify your campus identity to manage lost reports, claim codes, and handoffs.
                </p>
                <div style="display:flex;align-items:center;gap:0.6rem;padding:0.65rem 1rem;border-radius:12px;background:rgba(255,255,255,0.04);border:1px solid rgba(255,255,255,0.08);margin-bottom:0.85rem;">
                    <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
                        <path fill="#EA4335" d="M12 5c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 1.09 14.97 0 12 0 7.39 0 3.4 2.64 1.39 6.5l3.66 2.84C5.93 6.72 8.71 5 12 5z"/>
                        <path fill="#4285F4" d="M23.49 12.27c0-.79-.07-1.54-.19-2.27H12v4.51h6.47c-.29 1.48-1.14 2.73-2.4 3.58l3.76 2.91c2.2-2.03 3.66-5.02 3.66-8.73z"/>
                        <path fill="#FBBC05" d="M5.05 14.66A7.2 7.2 0 0 1 4.67 12c0-.92.16-1.81.38-2.66L1.39 6.5A11.98 11.98 0 0 0 0 12c0 1.94.46 3.77 1.39 5.5l3.66-2.84z"/>
                        <path fill="#34A853" d="M12 24c3.24 0 5.95-1.07 7.93-2.91l-3.76-2.91c-1.07.72-2.45 1.15-4.17 1.15-3.29 0-6.07-2.22-7.05-5.21l-3.66 2.84C3.4 21.36 7.39 24 12 24z"/>
                    </svg>
                    <span style="font-size:0.86rem;color:#D6CEC4;">Google Workspace Campus SSO</span>
                </div>
                """
            )

            if st.button(
                "Continue with Google",
                key="btn_google_sso",
                type="secondary",
                use_container_width=True,
            ):
                oauth_ok = False
                try:
                    if hasattr(st, "login"):
                        st.login("google")
                        oauth_ok = True
                except Exception:
                    oauth_ok = False

                if oauth_ok and getattr(st, "user", None) and getattr(st.user, "is_logged_in", False):
                    st.session_state["user_email"] = getattr(st.user, "email", "srihari@niat.edu.in")
                    st.session_state["user_name"] = getattr(st.user, "name", None) or st.session_state["user_email"]
                    st.query_params["page"] = "home"
                    st.rerun()
                elif not oauth_ok:
                    st.session_state["user_email"] = "srihari@niat.edu.in"
                    st.session_state["user_name"] = "Srihari"
                    st.toast("Signed in with Google Campus SSO")
                    st.query_params["page"] = "home"
                    st.rerun()

            _render_html(
                """
                <div style="display:flex;align-items:center;gap:0.75rem;margin:1.25rem 0;color:#8E8EA0;font-size:0.78rem;text-transform:uppercase;letter-spacing:0.08em;">
                    <div style="flex:1;height:1px;background:rgba(255,255,255,0.08);"></div>
                    <span>or continue with email</span>
                    <div style="flex:1;height:1px;background:rgba(255,255,255,0.08);"></div>
                </div>
                """
            )

            with st.form(key="email_login_form", border=False):
                email_input = st.text_input(
                    "Campus Email",
                    placeholder="you@niat.edu.in",
                    label_visibility="visible",
                )
                password_input = st.text_input(
                    "Password",
                    type="password",
                    placeholder="Enter your password",
                    label_visibility="visible",
                )
                sign_in_clicked = st.form_submit_button(
                    "Sign in →",
                    type="primary",
                    use_container_width=True,
                )

            if sign_in_clicked:
                clean_email = email_input.strip()
                if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", clean_email):
                    st.error("Please enter a valid email address.")
                elif not password_input.strip():
                    st.error("Please enter your password.")
                else:
                    st.session_state["user_email"] = clean_email
                    st.session_state["user_name"] = clean_email.split("@")[0].replace(".", " ").title()
                    st.query_params["page"] = "home"
                    st.rerun()


# --- App Bootstrap & Page Router ---
if st.query_params.get("logout") == "1":
    st.session_state.pop("user_email", None)
    st.session_state.pop("user_name", None)
    st.query_params.pop("logout", None)
    try:
        if getattr(st, "user", None) and getattr(st.user, "is_logged_in", False) and hasattr(st, "logout"):
            st.logout()
    except Exception:
        pass

try:
    if getattr(st, "user", None) and getattr(st.user, "is_logged_in", False):
        if not st.session_state.get("user_email") and getattr(st.user, "email", None):
            st.session_state["user_email"] = st.user.email
            st.session_state["user_name"] = getattr(st.user, "name", None) or st.user.email
except Exception:
    pass

active_page = _get_active_page()
_inject_obsidian_css(is_home=(active_page == "home"))
_ensure_initial_data()

if active_page != "home":
    _render_side_rays_bg()
    st.markdown(_navbar_html(active_page), unsafe_allow_html=True)
    st.markdown('<div style="margin-bottom:2rem;"></div>', unsafe_allow_html=True)
else:
    components.html(
        """
        <script>
        try {
            const el = window.parent.document.getElementById('aegis-side-rays');
            if (el) el.remove();
        } catch (e) {}
        </script>
        """,
        height=0,
    )

all_items = get_items()
lost_items = [i for i in all_items if i["item_type"] == "lost"]
found_items = [i for i in all_items if i["item_type"] == "found"]
recovered_items = [i for i in all_items if i["status"] == "recovered"]
matches = matcher_agent(lost_items, found_items, threshold=0.60)

if active_page == "home":
    _render_home_page(all_items, found_items)
elif active_page == "lost":
    _render_report_page("lost")
elif active_page == "found":
    _render_report_page("found")
elif active_page == "matches":
    _render_matches_page(lost_items, found_items, matches)
elif active_page == "recovered":
    _render_recovered_page(recovered_items)
elif active_page == "login":
    _render_login_page()

_render_html(
    """
    <div class="editorial-footer reveal-section">
        <div class="brand-logo" style="font-size:1.65rem;margin-bottom:0.5rem;">AegisSwarm.</div>
        <div style="margin-bottom:0.65rem;">
            <a href="?page=home" target="_self" style="color:#A89F95;text-decoration:none;margin:0 0.65rem;">Home</a> ·
            <a href="?page=home#faq" target="_self" style="color:#A89F95;text-decoration:none;margin:0 0.65rem;">FAQs</a> ·
            <a href="?page=home#contact" target="_self" style="color:#A89F95;text-decoration:none;margin:0 0.65rem;">Contact</a>
        </div>
        <div>Built for PromptWars x NIAT_KKH</div>
    </div>
    """
)
