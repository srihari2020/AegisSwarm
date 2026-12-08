from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import streamlit as st

from agents import (
    generate_verification_questions,
    ingestion_agent,
    matcher_agent,
    verify_ownership_and_recover,
)
from db import clear_db, get_items, init_db, insert_item, update_item_status

UPLOADS_DIR = Path(__file__).resolve().parent / "uploads"

st.set_page_config(
    page_title="🕵️ AegisSwarm: The Lost & Found Detective",
    page_icon="🕵️",
    layout="wide",
)

init_db()


def _save_uploaded_image(uploaded_file, item_type: str) -> str:
    """Persist an uploaded image to uploads/ and return its file path."""
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = Path(uploaded_file.name).name
    dest = UPLOADS_DIR / f"{item_type}_{uuid4().hex[:8]}_{safe_name}"
    dest.write_bytes(uploaded_file.getbuffer())
    return str(dest)


def _reset_verification_state() -> None:
    """Clear cached verification questions and results from session state."""
    keys_to_delete = [
        k for k in st.session_state.keys() if k.startswith("verify_")
    ]
    for k in keys_to_delete:
        del st.session_state[k]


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
        )


def _render_report_form(item_type: str) -> None:
    """Render the lost or found item submission form."""
    label = "Lost" if item_type == "lost" else "Found"
    st.subheader(f"Report a {label} Item")

    with st.form(key=f"form_{item_type}", clear_on_submit=True):
        title = st.text_input(
            "Item Title",
            placeholder="e.g., Brown Leather Bifold Wallet",
        )
        description = st.text_area(
            "Detailed Description",
            placeholder=(
                "Include color, brand, unique marks, stickers, contents, or scratches..."
            ),
            height=120,
        )
        location = st.text_input(
            "Location",
            placeholder="e.g., Science Library Cafeteria",
        )

        col_date, col_time = st.columns(2)
        with col_date:
            item_date = st.date_input(
                f"Date {label}",
                value=datetime.now().date(),
                key=f"date_{item_type}",
            )
        with col_time:
            item_time = st.time_input(
                f"Time {label}",
                value=datetime.now().time().replace(microsecond=0),
                key=f"time_{item_type}",
            )

        uploaded_image = st.file_uploader(
            "Optional Photo",
            type=["png", "jpg", "jpeg", "webp"],
            key=f"img_{item_type}",
        )

        submitted = st.form_submit_button(
            f"Submit {label} Report",
            type="primary",
            use_container_width=True,
        )

    if submitted:
        if not title.strip() or not description.strip() or not location.strip():
            st.error("Please fill in Title, Description, and Location.")
            return

        timestamp = datetime.combine(item_date, item_time).isoformat()
        image_path = (
            _save_uploaded_image(uploaded_image, item_type)
            if uploaded_image is not None
            else None
        )

        try:
            with st.spinner("🕵️ Indexing item with Gemini Vision & Multimodal Embeddings..."):
                tags, embedding = ingestion_agent(
                    title=title.strip(),
                    description=description.strip(),
                    location=location.strip(),
                    image_path=image_path,
                )
                item_id = insert_item(
                    item_type=item_type,
                    title=title.strip(),
                    description=description.strip(),
                    location=location.strip(),
                    timestamp=timestamp,
                    image_path=image_path,
                    structured_tags=tags,
                    embedding=embedding,
                )
            st.success(f"{label} item #{item_id} indexed and saved!")
            with st.expander("Extracted Detective Metadata", expanded=False):
                st.json(tags)
        except Exception as exc:
            st.error(f"Failed to index item: {exc}")


# --- Sidebar ---
with st.sidebar:
    st.header("🕵️ Detective Controls")
    st.caption("Manage demo data and inspect database state.")

    if st.button("🌱 Seed Demo Data", use_container_width=True, type="primary"):
        try:
            with st.spinner("Seeding & indexing demo items..."):
                _seed_demo_data()
            st.success("Demo data seeded (1 lost wallet, 2 found items)!")
            st.rerun()
        except Exception as exc:
            st.error(f"Error seeding demo data: {exc}")

    if st.button("🗑️ Clear Database", use_container_width=True):
        clear_db()
        _reset_verification_state()
        st.success("Database cleared.")
        st.rerun()

    st.divider()
    all_items = get_items()
    open_lost = sum(
        1 for i in all_items if i["item_type"] == "lost" and i["status"] == "open"
    )
    open_found = sum(
        1 for i in all_items if i["item_type"] == "found" and i["status"] == "open"
    )
    recovered_count = sum(1 for i in all_items if i["status"] == "recovered")
    st.metric("Open Lost Reports", open_lost)
    st.metric("Open Found Reports", open_found)
    st.metric("Recovered Items", recovered_count)


# --- Main Header & Tabs ---
st.title("🕵️ AegisSwarm: The Lost & Found Detective")
st.caption(
    "Multimodal Lost & Found matching with spatiotemporal filtering and "
    "zero-leakage ownership verification."
)

tab_lost, tab_found, tab_matches = st.tabs(
    ["🔴 Report Lost", "🟢 Report Found", "🔍 Detective Matches"]
)

with tab_lost:
    _render_report_form("lost")

with tab_found:
    _render_report_form("found")

with tab_matches:
    st.subheader("Potential Matches")
    lost_items = get_items("lost")
    found_items = get_items("found")
    matches = matcher_agent(lost_items, found_items, threshold=0.60)

    if not matches:
        st.info(
            "No open matches above the 60% similarity threshold. "
            "Report items or click 'Seed Demo Data' in the sidebar to test."
        )
    else:
        for match in matches:
            lost = match["lost_item"]
            found = match["found_item"]
            pct = match["match_percentage"]
            pair_key = f"verify_{lost['id']}_{found['id']}"

            if pair_key not in st.session_state:
                st.session_state[pair_key] = {"questions": None, "result": None}

            pair_state = st.session_state[pair_key]
            is_verified = bool(
                pair_state.get("result") and pair_state["result"].get("verified")
            )

            with st.container(border=True):
                st.markdown(
                    f"### Match Confidence: **{pct}%** "
                    f"(Lost #{lost['id']} ↔ Found #{found['id']})"
                )

                col_lost, col_found = st.columns(2)
                with col_lost:
                    st.markdown("#### 🔴 Lost Item")
                    st.write(f"**Title:** {lost['title']}")
                    st.write(f"**Location:** {lost['location']}")
                    st.write(f"**Reported Time:** {lost['timestamp']}")
                    st.write(f"**Description:** {lost['description']}")
                    if lost.get("image_path") and Path(lost["image_path"]).exists():
                        st.image(lost["image_path"], use_container_width=True)

                with col_found:
                    st.markdown("#### 🟢 Found Item")
                    st.write(f"**Title:** {found['title']}")
                    st.write(f"**Location:** {found['location']}")
                    st.write(f"**Found Time:** {found['timestamp']}")
                    if is_verified:
                        st.write(f"**Description:** {found['description']}")
                        if found.get("image_path") and Path(found["image_path"]).exists():
                            st.image(found["image_path"], use_container_width=True)
                    else:
                        st.warning(
                            "🔒 Found item description, photo, and hidden quirks are "
                            "sealed until ownership verification passes."
                        )

                if not is_verified:
                    if st.button(
                        "🔍 Run Detective Verification",
                        key=f"btn_gen_{pair_key}",
                        type="primary",
                    ):
                        try:
                            with st.spinner("Generating targeted ownership questions..."):
                                questions = generate_verification_questions(found)
                            pair_state["questions"] = questions
                            pair_state["result"] = None
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Could not generate questions: {exc}")

                if pair_state.get("questions") and not is_verified:
                    st.markdown("#### 🛡️ Ownership Verification Challenge")
                    with st.form(key=f"qa_form_{pair_key}"):
                        answers: list[str] = []
                        for idx, question in enumerate(pair_state["questions"], start=1):
                            ans = st.text_input(
                                f"Q{idx}: {question}",
                                key=f"ans_{pair_key}_{idx}",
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
                                        answers,
                                    )
                                pair_state["result"] = result
                                if result["verified"]:
                                    update_item_status(
                                        lost["id"], "recovered", result["handoff_plan"]
                                    )
                                    update_item_status(
                                        found["id"], "recovered", result["handoff_plan"]
                                    )
                                    st.balloons()
                                    st.success(
                                        f"✅ Ownership Verified! (Confidence: {result['confidence']}%)"
                                    )
                                    st.write(f"**Reasoning:** {result['reasoning']}")
                                    st.info(
                                        f"**📍 Safe Handoff Plan:** {result['handoff_plan']}"
                                    )
                                else:
                                    st.error(
                                        f"❌ Verification Failed (Confidence: {result['confidence']}%)"
                                    )
                                    st.write(f"**Reasoning:** {result['reasoning']}")
                            except Exception as exc:
                                st.error(f"Verification error: {exc}")

    recovered_items = [i for i in get_items() if i["status"] == "recovered"]
    if recovered_items:
        st.divider()
        with st.expander(f"🎉 Recovered Items ({len(recovered_items)})", expanded=False):
            for rec in recovered_items:
                st.markdown(
                    f"- **[{rec['item_type'].upper()} #{rec['id']}] {rec['title']}** "
                    f"— Handoff: {rec.get('handoff_plan') or 'Completed'}"
                )
