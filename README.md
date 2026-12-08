# 🕵️ AegisSwarm: The Lost & Found Detective

An autonomous, multimodal Lost & Found platform built for **PromptWars x NIAT_KKH**. AegisSwarm combines Gemini vision/text understanding, multimodal embeddings, spatiotemporal filtering, and zero-leakage ownership verification to reunite lost items with their true owners.

## Architecture

- **Ingestion Agent (`gemini-2.5-flash` + `gemini-embedding-2`)**: Extracts structured metadata (`category`, `primary_color`, `brand`, and `hidden_verification_details`) from text and optional photos, and generates unified multimodal embeddings stored in SQLite (`aegisswarm.db`). Includes resilient fallback/retry handling across `gemini-2.5-flash`, `gemini-2.0-flash`, and `gemini-4-hydrogen`.
- **Matcher Agent**: Ranks open Lost vs. Found pairs using `numpy` cosine similarity while enforcing the spatiotemporal constraint `found_time >= lost_time` and skipping already-recovered items.
- **Detective Verification Agent**: Keeps Found item details sealed and generates 2 targeted ownership questions from `hidden_verification_details` without leaking answers.
- **Recovery Agent**: Evaluates claimant answers, marks matched items as `recovered` on verification pass, and proposes a safe public handoff spot and time window near the found location.

## Setup & Run

1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

2. **Configure your API key:**
   Copy `.env.example` to `.env` and add your Gemini API key:
   ```env
   GEMINI_API_KEY=your_api_key_here
   ```

3. **Launch the application:**
   ```bash
   streamlit run app.py
   ```
