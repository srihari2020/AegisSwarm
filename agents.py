import io
import json
import os
import re
import time
from datetime import datetime, timedelta
from typing import Any, Optional

import numpy as np
from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image

load_dotenv()

FALLBACK_MODELS = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-4-hydrogen"]
EMBEDDING_MODEL = "gemini-embedding-2"
_TRANSIENT_ERROR_TOKENS = ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED")
_CLIENT: Optional[genai.Client] = None
_CLIENT_API_KEY: Optional[str] = None


def _get_client() -> genai.Client:
    """Reuse a Gemini client for the current configured API key."""
    global _CLIENT, _CLIENT_API_KEY
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "your_api_key_here":
        raise ValueError(
            "GEMINI_API_KEY is not configured. Please set a valid key in your .env file."
        )
    if _CLIENT is None or _CLIENT_API_KEY != api_key:
        _CLIENT = genai.Client(api_key=api_key)
        _CLIENT_API_KEY = api_key
    return _CLIENT


def _load_image(image_path: Optional[str]) -> Optional[Image.Image]:
    """Load an image from disk into memory if the path exists."""
    if not image_path or not os.path.exists(image_path):
        return None
    with Image.open(image_path) as img:
        return img.copy()


def _parse_timestamp(ts: str) -> datetime:
    """Parse an ISO 8601 timestamp string into a naive datetime for comparison."""
    normalized = ts.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return dt


def _sanitize_error(exc: Exception) -> str:
    """Redact API keys or sensitive tokens from exception strings."""
    msg = str(exc)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key:
        msg = msg.replace(api_key, "[REDACTED_API_KEY]")
    msg = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[REDACTED_API_KEY]", msg)
    return msg


def _is_transient_error(exc: Exception) -> bool:
    """Return True if the exception message indicates a 503/429/quota spike."""
    msg = str(exc).upper()
    return any(token in msg for token in _TRANSIENT_ERROR_TOKENS)


def generate_with_fallback(
    contents: Any,
    response_mime_type: str = "application/json",
    temperature: float = 0.2,
) -> Any:
    """
    Call Gemini generate_content across FALLBACK_MODELS, retrying each model
    up to 2 times with a 1.5s backoff on transient 503/429/quota errors.
    """
    client = _get_client()
    config = types.GenerateContentConfig(
        response_mime_type=response_mime_type,
        temperature=temperature,
    )
    last_error: Optional[Exception] = None

    for model_name in FALLBACK_MODELS:
        for attempt in range(2):
            try:
                return client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
            except Exception as exc:
                last_error = exc
                if _is_transient_error(exc):
                    if attempt == 0:
                        time.sleep(1.5)
                    continue
                break

    raise RuntimeError(
        f"All Gemini generation models failed ({', '.join(FALLBACK_MODELS)}). "
        f"Last error: {_sanitize_error(last_error) if last_error else 'Unknown error'}"
    ) from last_error


def embed_with_retry(contents: Any) -> Any:
    """
    Call Gemini embed_content with gemini-embedding-2, retrying up to 3 times
    with a 1.5s backoff on 503/429/quota errors.
    """
    client = _get_client()
    last_error: Optional[Exception] = None

    for attempt in range(3):
        try:
            return client.models.embed_content(
                model=EMBEDDING_MODEL,
                contents=contents,
            )
        except Exception as exc:
            last_error = exc
            if _is_transient_error(exc) and attempt < 2:
                time.sleep(1.5)
                continue
            if not _is_transient_error(exc):
                break

    raise RuntimeError(
        f"Embedding model '{EMBEDDING_MODEL}' failed after retries. "
        f"Last error: {_sanitize_error(last_error) if last_error else 'Unknown error'}"
    ) from last_error


def _load_image_from_bytes(image_bytes: Optional[bytes]) -> Optional[Image.Image]:
    """Load an image from raw bytes into memory."""
    if not image_bytes:
        return None
    with Image.open(io.BytesIO(image_bytes)) as img:
        return img.copy()


def ingestion_agent(
    title: str,
    description: str,
    location: str,
    image_path: Optional[str] = None,
    image_bytes: Optional[bytes] = None,
) -> tuple[dict[str, Any], list[float]]:
    """
    Extract structured verification metadata and generate a multimodal embedding
    for a lost or found item.
    """
    title = title.strip()[:120]
    description = description.strip()[:1500]
    location = location.strip()[:200]
    image = _load_image_from_bytes(image_bytes) if image_bytes else _load_image(image_path)

    prompt = f"""
You are the AegisSwarm Ingestion Detective.
Analyze the following reported item (and attached image, if provided) and extract structured metadata.

Item Title: {title}
Description: {description}
Location: {location}

Return ONLY valid JSON with this exact schema:
{{
  "category": "string (e.g. Wallet, Electronics, Keys, Bag, ID Card, Accessories, Other)",
  "primary_color": "string",
  "brand": "string (or 'Unknown' if not identifiable)",
  "hidden_verification_details": [
    "3 specific visual, internal, or contextual quirks/marks/contents that only the true owner would know"
  ]
}}
""".strip()

    contents: list[Any] = [prompt]
    if image is not None:
        contents.append(image)

    tag_response = generate_with_fallback(
        contents=contents,
        response_mime_type="application/json",
        temperature=0.2,
    )

    try:
        structured_tags = json.loads(tag_response.text)
    except (json.JSONDecodeError, TypeError):
        structured_tags = {
            "category": "Unknown",
            "primary_color": "Unknown",
            "brand": "Unknown",
            "hidden_verification_details": [],
        }

    # Ensure hidden_verification_details is always a list of up to 3 strings
    details = structured_tags.get("hidden_verification_details", [])
    if not isinstance(details, list):
        details = [str(details)]
    structured_tags["hidden_verification_details"] = [str(d) for d in details[:3]]

    embed_text = (
        f"Title: {title}\n"
        f"Description: {description}\n"
        f"Location: {location}\n"
        f"Category: {structured_tags.get('category', '')}\n"
        f"Color: {structured_tags.get('primary_color', '')}\n"
        f"Brand: {structured_tags.get('brand', '')}"
    )

    embed_contents: list[Any] = [embed_text]
    if image is not None:
        embed_contents.append(image)

    embed_response = embed_with_retry(embed_contents)
    embedding = list(embed_response.embeddings[0].values)

    return structured_tags, embedding


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity between two embedding vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    a = np.asarray(vec_a, dtype=np.float32)
    b = np.asarray(vec_b, dtype=np.float32)
    norm_a = float(np.linalg.norm(a))
    norm_b = float(np.linalg.norm(b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return float(np.dot(a, b) / (norm_a * norm_b))


_cosine_similarity = cosine_similarity


def _prepare_unit_vector(embedding: Any) -> Optional[np.ndarray]:
    """Convert an embedding sequence to a unit-normalized float32 vector."""
    if not embedding:
        return None
    vec = np.asarray(embedding, dtype=np.float32)
    if vec.ndim != 1 or vec.size == 0:
        return None
    norm = float(np.linalg.norm(vec))
    if norm == 0.0:
        return None
    return vec / norm


def matcher_agent(
    lost_items: list[dict[str, Any]],
    found_items: list[dict[str, Any]],
    threshold: float = 0.60,
) -> list[dict[str, Any]]:
    """
    Match open lost items against open found items using spatiotemporal constraints
    (found_time >= lost_time - 5 min) and multimodal cosine similarity.
    """
    prepared_found: list[tuple[dict[str, Any], datetime, Optional[np.ndarray]]] = []
    for found in found_items:
        if found.get("status") == "recovered":
            continue
        try:
            found_time = _parse_timestamp(found["timestamp"])
        except (KeyError, ValueError, TypeError):
            continue
        prepared_found.append(
            (found, found_time, _prepare_unit_vector(found.get("embedding")))
        )

    matches: list[dict[str, Any]] = []
    grace_window = timedelta(minutes=5)

    for lost in lost_items:
        if lost.get("status") == "recovered":
            continue
        try:
            lost_time = _parse_timestamp(lost["timestamp"])
        except (KeyError, ValueError, TypeError):
            continue
        lost_vec = _prepare_unit_vector(lost.get("embedding"))

        for found, found_time, found_vec in prepared_found:
            # Spatiotemporal check: allow a 5-minute grace window for same-minute demos
            if found_time < lost_time - grace_window:
                continue

            if (
                lost_vec is None
                or found_vec is None
                or lost_vec.shape != found_vec.shape
            ):
                similarity = 0.0
            else:
                similarity = float(np.dot(lost_vec, found_vec))

            if similarity >= threshold:
                matches.append(
                    {
                        "lost_item": lost,
                        "found_item": found,
                        "score": similarity,
                        "match_percentage": round(similarity * 100, 1),
                    }
                )

    matches.sort(key=lambda m: m["score"], reverse=True)
    return matches


def generate_verification_questions(found_item: dict[str, Any]) -> list[str]:
    """
    Generate 2 targeted ownership verification questions from the found item's
    hidden_verification_details without leaking the answers.
    """
    tags = found_item.get("structured_tags") or {}
    hidden_details = tags.get("hidden_verification_details", [])

    prompt = f"""
You are the AegisSwarm Verification Detective.
Based on the hidden details of a found item, generate exactly 2 targeted ownership verification questions.
CRITICAL: Do NOT reveal or hint at the answers inside the questions. Ask open-ended or specific recall questions that only the true owner could answer.

Item Title: {found_item.get('title', 'Unknown')}
Category: {tags.get('category', 'Unknown')}
Hidden Verification Details: {json.dumps(hidden_details)}

Return ONLY valid JSON matching:
{{
  "questions": ["Question 1?", "Question 2?"]
}}
""".strip()

    response = generate_with_fallback(
        contents=prompt,
        response_mime_type="application/json",
        temperature=0.3,
    )

    try:
        data = json.loads(response.text)
        questions = data.get("questions", [])
        if isinstance(questions, list) and questions:
            return [str(q) for q in questions[:2]]
    except (json.JSONDecodeError, TypeError):
        pass

    return [
        "What unique markings, stickers, scratches, or custom features are on this item?",
        "What specific contents or accessories were inside or attached to the item when lost?",
    ]


def verify_ownership_and_recover(
    found_item: dict[str, Any],
    questions: list[str],
    answers: list[str],
) -> dict[str, Any]:
    """
    Evaluate claimant answers against the found item's description and hidden details.
    If verified, generate a safe public handoff plan near found_item['location'].
    """
    tags = found_item.get("structured_tags") or {}
    qa_pairs = [
        {"question": q, "claimant_answer": a}
        for q, a in zip(questions, answers)
    ]

    prompt = f"""
You are the AegisSwarm Ownership Adjudicator.
Compare the claimant's answers against the found item's actual description and hidden verification details.

Found Item Title: {found_item.get('title', '')}
Found Item Description: {found_item.get('description', '')}
Found Location: {found_item.get('location', '')}
Structured Tags & Hidden Details: {json.dumps(tags)}

Verification Q&A:
{json.dumps(qa_pairs, indent=2)}

Evaluate whether the claimant is the true owner.
- Be fair to minor wording differences if the core facts match.
- Reject vague, guessed, or contradicting answers.
- If verified is true, propose a safe, well-lit public campus/hub meeting spot near "{found_item.get('location', 'the main reception desk')}" and a practical daytime time window for handoff.
- If verified is false, set handoff_plan to "".

Return ONLY valid JSON matching:
{{
  "verified": true,
  "confidence": 85,
  "reasoning": "Concise explanation of the decision.",
  "handoff_plan": "Safe public meeting spot and time window if verified, else empty string."
}}
""".strip()

    response = generate_with_fallback(
        contents=prompt,
        response_mime_type="application/json",
        temperature=0.1,
    )

    try:
        result = json.loads(response.text)
    except (json.JSONDecodeError, TypeError):
        result = {
            "verified": False,
            "confidence": 0,
            "reasoning": "Failed to parse verification response.",
            "handoff_plan": "",
        }

    return {
        "verified": bool(result.get("verified", False)),
        "confidence": int(result.get("confidence", 0)),
        "reasoning": str(result.get("reasoning", "")),
        "handoff_plan": str(result.get("handoff_plan", "")),
    }
