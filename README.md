# AegisSwarm — AI-Powered Lost & Found Detective

**Live app:** [https://aegisswarm.vercel.app](https://aegisswarm.vercel.app)  
Built for PromptWars x NIAT_KKH, AegisSwarm helps people report, find, and safely recover lost belongings with AI-assisted matching and ownership verification.

## Problem Statement & Solution

Lost-and-found reports are often scattered, incomplete, and difficult to compare. AegisSwarm analyzes item images and descriptions, then uses timestamps and locations to rank likely lost/found matches. When a match is found, Gemini generates questions based on private item details to help verify ownership without exposing those details publicly. The app records recovery status and sends users notifications about new matches and verified claims.

## Architecture & Google Services

- **Backend:** FastAPI, served on Vercel from [`api/index.py`](api/index.py).
- **AI engine:** Gemini API through [`agents.py`](agents.py) for item ingestion, multimodal embeddings and matching, and ownership verification.
- **Database:** Firebase Firestore through [`db.py`](db.py), with a local SQLite fallback for development and offline testing.
- **Authentication:** Google OAuth 2.0, configured with a Google OAuth client.
- **Frontend:** Static web app in [`public/`](public/).

## Screenshots

### Report a found item

![AegisSwarm found item report](docs/screenshots/report-found.jpg)

### Detective matches

![AegisSwarm detective matches and campus map](docs/screenshots/detective-matches.jpg)

### Recovered items

![AegisSwarm recovered items and claim status](docs/screenshots/recovered-items.jpg)

### Notifications and how it works

![AegisSwarm notifications and workflow](docs/screenshots/notifications-and-how-it-works.jpg)

## Local Setup & Environment Variables

1. Use Python 3.10 or newer and install the dependencies:

   ```bash
   python -m pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and set the values for the services you want to use:

   ```env
   GEMINI_API_KEY=your_gemini_api_key
   AUTH_SECRET=your_random_secret
   GOOGLE_CLIENT_ID=your_google_oauth_client_id
   GOOGLE_CLIENT_SECRET=your_google_oauth_client_secret
   FIREBASE_PROJECT_ID=your_firebase_project_id
   FIREBASE_PRIVATE_KEY_ID=your_firebase_private_key_id
   FIREBASE_PRIVATE_KEY="your_firebase_private_key_with_escaped_newlines"
   FIREBASE_CLIENT_EMAIL=your_firebase_service_account_email
   FIREBASE_CLIENT_ID=your_firebase_client_id
   ```

   Keep real credentials out of source control. Firebase settings use the `FIREBASE_*` variables shown in `.env.example`; without working Firebase credentials, the app falls back to local SQLite. Gemini-powered features require `GEMINI_API_KEY`. Google sign-in requires the OAuth client ID and secret, with the deployed callback URL configured in Google Cloud.

3. Start the FastAPI app locally:

   ```bash
   uvicorn api.index:app --reload
   ```

   The API is available at `http://127.0.0.1:8000`; the static frontend is served by Vercel in deployment.

## Running Tests

Run the unit tests from the repository root:

```bash
python -m unittest discover -s tests -v
```
