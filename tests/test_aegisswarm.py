import json
import math
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import agents
import db


@pytest.fixture()
def temp_db(tmp_path, monkeypatch):
    """Point db.DB_PATH at an isolated temporary SQLite database for each test."""
    test_db_path = tmp_path / "test_aegisswarm.db"
    monkeypatch.setattr(db, "DB_PATH", test_db_path)
    db.init_db()
    return test_db_path


def test_db_crud_and_notifications(temp_db):
    """Verify init_db, insert_item, get_items, update_item_status, add_notification, and clear_db."""
    lost_id = db.insert_item(
        item_type="lost",
        title="Leather Wallet",
        description="Brown bifold wallet",
        location="Library",
        timestamp="2026-12-08T10:00:00",
        structured_tags={"category": "Wallet", "primary_color": "Brown"},
        embedding=[0.8, 0.6],
        lat=17.4401,
        lng=78.3489,
    )
    found_id = db.insert_item(
        item_type="found",
        title="Brown Wallet",
        description="Found near desk",
        location="Library Desk",
        timestamp="2026-12-08T11:00:00",
        structured_tags={"category": "Wallet", "primary_color": "Brown"},
        embedding=[0.8, 0.6],
    )

    assert len(db.get_items()) == 2
    assert len(db.get_items("lost")) == 1
    assert len(db.get_items("found")) == 1

    db.update_item_status(lost_id, "recovered", "Library Front Desk at 2 PM")
    db.update_item_status(found_id, "recovered", "Library Front Desk at 2 PM")
    lost_items = db.get_items("lost")
    assert lost_items[0]["status"] == "recovered"
    assert lost_items[0]["handoff_plan"] == "Library Front Desk at 2 PM"
    assert math.isclose(lost_items[0]["lat"], 17.4401, rel_tol=1e-5)
    assert math.isclose(lost_items[0]["lng"], 78.3489, rel_tol=1e-5)

    note_id = db.add_notification("Match found!", 92.5)
    assert note_id > 0
    assert len(db.get_notifications(unread_only=True)) == 1
    db.mark_all_read()
    assert len(db.get_notifications(unread_only=True)) == 0
    assert len(db.get_notifications(unread_only=False)) == 1

    db.clear_db()
    assert db.get_items() == []
    assert db.get_notifications() == []


def test_cosine_similarity_accuracy():
    """Verify cosine_similarity handles identical, orthogonal, opposite, and edge vectors."""
    assert math.isclose(agents.cosine_similarity([1.0, 0.0], [1.0, 0.0]), 1.0, rel_tol=1e-5)
    assert math.isclose(agents.cosine_similarity([1.0, 0.0], [0.0, 1.0]), 0.0, abs_tol=1e-6)
    assert math.isclose(agents.cosine_similarity([1.0, 0.0], [-1.0, 0.0]), -1.0, rel_tol=1e-5)
    assert agents.cosine_similarity([], [1.0, 0.0]) == 0.0
    assert agents.cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0
    assert agents.cosine_similarity([1.0], [1.0, 0.0]) == 0.0


def test_matcher_agent_spatiotemporal_and_recovered_filtering():
    """Verify 5-minute grace window, rejection of earlier finds, and skipping recovered items."""
    lost_items = [
        {
            "id": 1,
            "title": "Lost Keys",
            "status": "open",
            "timestamp": "2026-12-08T10:00:00",
            "embedding": [1.0, 0.0],
        },
        {
            "id": 2,
            "title": "Recovered Watch",
            "status": "recovered",
            "timestamp": "2026-12-08T10:00:00",
            "embedding": [1.0, 0.0],
        },
    ]
    found_items = [
        # Valid: 3 minutes before lost_time (within 5-minute grace window)
        {
            "id": 10,
            "title": "Found Keys (Same-Minute Grace)",
            "status": "open",
            "timestamp": "2026-12-08T09:57:00",
            "embedding": [0.98, 0.2],
        },
        # Invalid: 30 minutes before lost_time (outside 5-minute grace window)
        {
            "id": 11,
            "title": "Found Keys (Too Early)",
            "status": "open",
            "timestamp": "2026-12-08T09:30:00",
            "embedding": [1.0, 0.0],
        },
        # Invalid: already recovered
        {
            "id": 12,
            "title": "Recovered Keys",
            "status": "recovered",
            "timestamp": "2026-12-08T11:00:00",
            "embedding": [1.0, 0.0],
        },
    ]

    matches = agents.matcher_agent(lost_items, found_items, threshold=0.60)
    assert len(matches) == 1
    assert matches[0]["lost_item"]["id"] == 1
    assert matches[0]["found_item"]["id"] == 10
    assert matches[0]["match_percentage"] > 90.0


def test_mocked_ingestion_and_verification_agents():
    """Verify ingestion_agent and verify_ownership_and_recover with mocked Gemini responses."""
    fake_tags = {
        "category": "Wallet",
        "primary_color": "Brown",
        "brand": "Fossil",
        "hidden_verification_details": [
            "Coffee ring stain on back",
            "Brass compass charm",
            "Smiley sticker on metro card",
        ],
    }
    fake_gen_resp = SimpleNamespace(text=json.dumps(fake_tags))
    fake_embed_resp = SimpleNamespace(
        embeddings=[SimpleNamespace(values=[0.1, 0.2, 0.3])]
    )

    with (
        patch.object(agents, "generate_with_fallback", return_value=fake_gen_resp),
        patch.object(agents, "embed_with_retry", return_value=fake_embed_resp),
    ):
        tags, embedding = agents.ingestion_agent(
            title="  Brown Wallet  ",
            description="  Leather wallet with charm  ",
            location="  Library  ",
        )

    assert tags["category"] == "Wallet"
    assert len(tags["hidden_verification_details"]) == 3
    assert embedding == [0.1, 0.2, 0.3]

    fake_verify_resp = SimpleNamespace(
        text=json.dumps(
            {
                "verified": True,
                "confidence": 94,
                "reasoning": "Matches hidden compass charm and sticker.",
                "handoff_plan": "Science Library Info Desk at 3:00 PM",
            }
        )
    )
    found_item = {
        "title": "Brown Wallet",
        "description": "Found wallet",
        "location": "Science Library",
        "structured_tags": fake_tags,
    }
    with patch.object(agents, "generate_with_fallback", return_value=fake_verify_resp):
        result = agents.verify_ownership_and_recover(
            found_item,
            ["What charm is inside?", "What sticker is on the card?"],
            ["Brass compass charm", "Yellow smiley sticker"],
        )

    assert result["verified"] is True
    assert result["confidence"] == 94
    assert "Science Library" in result["handoff_plan"]
