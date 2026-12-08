# 🕵️ AegisSwarm: The Lost & Found Detective

An autonomous, multimodal Lost & Found platform built for **PromptWars x NIAT_KKH**. AegisSwarm combines Gemini vision/text understanding, multimodal embeddings, spatiotemporal filtering, and zero-leakage ownership verification to reunite lost items with their true owners.

## Google Services Used

AegisSwarm is powered by the official **`google-genai` Python SDK** (`from google import genai`):

| Google Service / Model | Role in Lost & Found Workflow |
| :--- | :--- |
| **`gemini-2.5-flash`** *(with automatic fallback to `gemini-2.0-flash` and `gemini-4-hydrogen`)* | **Ingestion Agent:** Extracts structured item metadata (`category`, `primary_color`, `brand`) and 3 `hidden_verification_details` from text and optional photos.<br>**Detective Verification Agent:** Generates 2 targeted ownership questions without leaking hidden traits.<br>**Recovery Agent:** Evaluates claimant answers, scores confidence, and proposes a safe public campus/hub handoff plan. |
| **`gemini-embedding-2`** | **Multimodal Embedding Engine:** Generates unified vector embeddings combining item text and photos so the **Matcher Agent** can rank Lost vs. Found candidates via cosine similarity. |

## Architecture

- **Ingestion Agent**: Extracts structured metadata and multimodal embeddings stored in SQLite (`aegisswarm.db`) with transient 503/429 retry and model fallback logic.
- **Matcher Agent**: Ranks open Lost vs. Found pairs using `numpy` cosine similarity while enforcing the spatiotemporal constraint (`found_time >= lost_time - 5 min`) and skipping `'recovered'` items.
- **Detective Verification Agent**: Keeps Found item details sealed until ownership verification passes via 2 hidden-trait questions.
- **Recovery Agent**: Marks verified pairs as `'recovered'` and records a safe public handoff plan in the **Recovered Items** tracker.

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

4. **Run the test suite:**
   ```bash
   pytest
   ```
