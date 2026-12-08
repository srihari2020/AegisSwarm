import base64
import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

import agents
import db
from api import index as api_index


def _make_fake_request(cookies: dict[str, str] | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        cookies=cookies or {},
        headers={},
        url=SimpleNamespace(scheme="https", netloc="aegisswarm.vercel.app"),
        base_url="https://aegisswarm.vercel.app/",
    )


class TestAegisSwarm(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.test_db_path = Path(self._tmp_dir.name) / "test_aegisswarm.db"
        self._db_patch = patch.object(db, "DB_PATH", self.test_db_path)
        self._db_patch.start()
        db.init_db()

    def tearDown(self) -> None:
        self._db_patch.stop()
        self._tmp_dir.cleanup()

    def test_db_crud_and_notifications(self) -> None:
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

        self.assertEqual(len(db.get_items()), 2)
        self.assertEqual(len(db.get_items("lost")), 1)
        self.assertEqual(len(db.get_items("found")), 1)

        db.update_item_status(lost_id, "recovered", "Library Front Desk at 2 PM")
        db.update_item_status(found_id, "recovered", "Library Front Desk at 2 PM")
        lost_items = db.get_items("lost")
        self.assertEqual(lost_items[0]["status"], "recovered")
        self.assertEqual(lost_items[0]["handoff_plan"], "Library Front Desk at 2 PM")
        self.assertTrue(math.isclose(lost_items[0]["lat"], 17.4401, rel_tol=1e-5))
        self.assertTrue(math.isclose(lost_items[0]["lng"], 78.3489, rel_tol=1e-5))

        note_id = db.add_notification("Match found!", 92.5)
        self.assertGreater(note_id, 0)
        self.assertEqual(len(db.get_notifications(unread_only=True)), 1)
        db.mark_all_read()
        self.assertEqual(len(db.get_notifications(unread_only=True)), 0)
        self.assertEqual(len(db.get_notifications(unread_only=False)), 1)

        db.clear_db()
        self.assertEqual(db.get_items(), [])
        self.assertEqual(db.get_notifications(), [])

    def test_cosine_similarity_accuracy(self) -> None:
        """Verify cosine_similarity handles identical, orthogonal, opposite, and edge vectors."""
        self.assertTrue(math.isclose(agents.cosine_similarity([1.0, 0.0], [1.0, 0.0]), 1.0, rel_tol=1e-5))
        self.assertTrue(math.isclose(agents.cosine_similarity([1.0, 0.0], [0.0, 1.0]), 0.0, abs_tol=1e-6))
        self.assertTrue(math.isclose(agents.cosine_similarity([1.0, 0.0], [-1.0, 0.0]), -1.0, rel_tol=1e-5))
        self.assertEqual(agents.cosine_similarity([], [1.0, 0.0]), 0.0)
        self.assertEqual(agents.cosine_similarity([0.0, 0.0], [1.0, 0.0]), 0.0)
        self.assertEqual(agents.cosine_similarity([1.0], [1.0, 0.0]), 0.0)

    def test_matcher_agent_spatiotemporal_and_recovered_filtering(self) -> None:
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
            {
                "id": 10,
                "title": "Found Keys (Same-Minute Grace)",
                "status": "open",
                "timestamp": "2026-12-08T09:57:00",
                "embedding": [0.98, 0.2],
            },
            {
                "id": 11,
                "title": "Found Keys (Too Early)",
                "status": "open",
                "timestamp": "2026-12-08T09:30:00",
                "embedding": [1.0, 0.0],
            },
            {
                "id": 12,
                "title": "Recovered Keys",
                "status": "recovered",
                "timestamp": "2026-12-08T11:00:00",
                "embedding": [1.0, 0.0],
            },
        ]

        matches = agents.matcher_agent(lost_items, found_items, threshold=0.60)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["lost_item"]["id"], 1)
        self.assertEqual(matches[0]["found_item"]["id"], 10)
        self.assertGreater(matches[0]["match_percentage"], 90.0)

    def test_mocked_ingestion_and_verification_agents(self) -> None:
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

        self.assertEqual(tags["category"], "Wallet")
        self.assertEqual(len(tags["hidden_verification_details"]), 3)
        self.assertEqual(embedding, [0.1, 0.2, 0.3])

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

        self.assertTrue(result["verified"])
        self.assertEqual(result["confidence"], 94)
        self.assertIn("Science Library", result["handoff_plan"])

    def test_api_health_and_bootstrap_sealing(self) -> None:
        """Verify /api/health and that /api/bootstrap seals open Found item secrets."""
        self.assertEqual(api_index.health(), {"status": "ok"})

        with patch.object(
            agents,
            "ingestion_agent",
            return_value=({"category": "Wallet", "hidden_verification_details": ["secret"]}, [0.9, 0.1]),
        ):
            data = api_index.bootstrap(_make_fake_request())

        self.assertGreaterEqual(len(data["items"]), 3)
        open_found = [
            i for i in data["items"] if i["item_type"] == "found" and i["status"] == "open"
        ]
        self.assertTrue(open_found)
        for f_item in open_found:
            self.assertIsNone(f_item["description"])
            self.assertNotIn("hidden_verification_details", f_item["structured_tags"])

    def test_api_items_image_validation_and_matching_flow(self) -> None:
        """Verify /api/items rejects >5MB or invalid images, and verify full Q&A recovery."""
        req = _make_fake_request()

        oversized_b64 = base64.b64encode(b"0" * (5 * 1024 * 1024)).decode("ascii")
        with self.assertRaises(HTTPException) as ctx_size:
            api_index.create_item(
                api_index.ItemCreateRequest(
                    item_type="lost",
                    title="Big Image Item",
                    description="Testing size limit",
                    location="Library",
                    timestamp="2026-12-08T10:00:00",
                    image_base64=oversized_b64,
                ),
                req,
            )
        self.assertEqual(ctx_size.exception.status_code, 400)

        corrupt_b64 = base64.b64encode(b"not-a-real-image").decode("ascii")
        with self.assertRaises(HTTPException) as ctx_corrupt:
            api_index.create_item(
                api_index.ItemCreateRequest(
                    item_type="found",
                    title="Corrupt Image Item",
                    description="Testing image verify",
                    location="Library",
                    timestamp="2026-12-08T10:05:00",
                    image_base64=corrupt_b64,
                ),
                req,
            )
        self.assertEqual(ctx_corrupt.exception.status_code, 400)

        with patch.object(
            agents,
            "ingestion_agent",
            return_value=(
                {"category": "Wallet", "hidden_verification_details": ["Brass charm"]},
                [1.0, 0.0],
            ),
        ):
            lost_res = api_index.create_item(
                api_index.ItemCreateRequest(
                    item_type="lost",
                    title="Lost Wallet",
                    description="Brown wallet with brass charm",
                    location="Cafe",
                    timestamp="2026-12-08T10:00:00",
                ),
                req,
            )
            found_res = api_index.create_item(
                api_index.ItemCreateRequest(
                    item_type="found",
                    title="Found Wallet",
                    description="Found brown wallet with brass charm",
                    location="Cafe",
                    timestamp="2026-12-08T10:30:00",
                ),
                req,
            )

        self.assertEqual(found_res["match_count"], 1)

        with patch.object(
            agents,
            "generate_verification_questions",
            return_value=["What charm is inside?", "What color is the leather?"],
        ):
            q_res = api_index.match_questions(
                api_index.QuestionsRequest(found_item_id=found_res["item_id"])
            )
        self.assertEqual(len(q_res["questions"]), 2)

        with patch.object(
            agents,
            "verify_ownership_and_recover",
            return_value={
                "verified": True,
                "confidence": 96,
                "reasoning": "Exact match on charm and color.",
                "handoff_plan": "Cafe Front Desk at 2 PM",
            },
        ):
            v_res = api_index.verify_match(
                api_index.VerifyRequest(
                    lost_item_id=lost_res["item_id"],
                    found_item_id=found_res["item_id"],
                    questions=q_res["questions"],
                    answers=["Brass charm", "Brown"],
                ),
                req,
            )

        self.assertTrue(v_res["verified"])
        self.assertTrue(v_res["claim_code"].startswith("AS - "))
        recovered = [i for i in db.get_items() if i["status"] == "recovered"]
        self.assertEqual(len(recovered), 2)


if __name__ == "__main__":
    unittest.main()
