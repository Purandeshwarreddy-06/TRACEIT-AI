# TRACEIT AI — The Intelligent Lost & Found Detective

**Built for the PromptWars Competition at NIAT**

TRACEIT AI is a lightweight, full-stack AI-powered Lost & Found platform built with **Python, Flask, HTML, CSS, Vanilla JavaScript, Google Gemini API, Google Cloud Firestore, Google Cloud Storage, and Google Cloud Run**.

---

## Core Architecture & Agentic Workflow

TRACEIT AI coordinates four backend agents through a single unified workflow (`services/agents.py`):

1. **Agent A — Vision Analyst (`VisionAnalystAgent`)**: Analyses uploaded item photographs with Google Gemini multimodal vision (`gemini-2.5-flash`) to extract object type, colors, materials, brand cues, condition, and distinctive features.
2. **Agent B — Match Investigator (`MatchInvestigatorAgent`)**: Compares lost and found records across visual traits (35 pts), descriptions (30 pts), category (15 pts), location (10 pts), and temporal plausibility (10 pts) with transparent confidence scoring and conflicting-evidence detection.
3. **Agent C — Verification Agent (`VerificationAgent`)**: Generates private ownership verification questions using the owner's hidden clue without leaking it, and produces an advisory assessment of claimant answers. **AI alone never certifies ownership.**
4. **Agent D — Recovery Coordinator (`RecoveryCoordinatorAgent`)**: Enforces mandatory human confirmation before transitioning cases to `verified` and `recovered`, updates chronological case timelines, and emits system notifications.

---

## Features & Pages

- **Dashboard**: Real-time counts (Lost, Found, AI Matches, Pending Verifications, Recovered), agent pipeline telemetry, and recent activity. Clearly separates `SAMPLE DEMO` fixtures from `LIVE REPORT` user records.
- **Interactive Detective Mode**: Select any Lost and Found report pair and click **INVESTIGATE MATCH** for a 6-point forensic comparison, confidence breakdown, conflicts, and recommended next verification step.
- **Report Lost & Report Found**: Public zero-login reporting with optional photograph upload (JPEG/PNG/WEBP/GIF, max 1 MB, magic-byte verified, random UUID filename) and server-side-only private ownership clues.
- **AI Detective & Evidence Report**: Full candidate match ranking and transparent forensic dossiers.
- **Ownership Verification**: Zero-leak challenge questions, advisory AI evaluation, and mandatory human confirmation gate.
- **Notifications & Recovery History**: Event stream (`match_discovered`, `verification_requested`, `verification_completed`, `recovery_updated`) and per-case timelines.

---

## Security Controls

- **Public access without passwords**; no private contact info collected or exposed.
- **Private ownership clues** are stripped by `sanitize_report_public()` and never returned in API responses or frontend DOM.
- **Strict image validation**: MIME allowlist (`image/jpeg`, `image/png`, `image/webp`, `image/gif`), magic-byte inspection, 1 MB strict max size, and random `uuid4().hex` filenames.
- **HTML/XSS protection**: Server-side HTML tag stripping, strict `Content-Security-Policy` headers, `X-Content-Type-Options: nosniff`, and pure `textContent` DOM rendering in Vanilla JS.
- **Tamper-resistant workflow**: Clients cannot directly mutate verification outcomes or jump to `verified`/`recovered` states.

---

## Local Development Setup

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

Set environment variables (optional for local memory/fallback testing; recommended for live AI):

```bash
# PowerShell
$env:GEMINI_API_KEY="your-gemini-api-key"
$env:PORT="8080"
```

Run the server:

```bash
python app.py
```

Open `http://localhost:8080` in your browser.

---

## Automated Testing

Run the Python `unittest` suite:

```bash
python -m unittest discover -s tests -v
```

---

## Google Cloud Configuration Requirements

1. **Create / Select a GCP Project** and enable required APIs:
   ```bash
   gcloud services enable \
     run.googleapis.com \
     firestore.googleapis.com \
     storage.googleapis.com \
     secretmanager.googleapis.com \
     cloudbuild.googleapis.com
   ```
2. **Create a Firestore Database (Native Mode)**:
   ```bash
   gcloud firestore databases create --location=asia-south1 --type=firestore-native
   ```
3. **Create a Private Google Cloud Storage Bucket** for uploaded photographs:
   ```bash
   gcloud storage buckets create gs://YOUR_PROJECT_ID-traceit-media --location=asia-south1 --uniform-bucket-level-access
   ```
4. **Store your Gemini API Key in Google Secret Manager** (recommended):
   ```bash
   printf "YOUR_GEMINI_API_KEY" | gcloud secrets create gemini-api-key --data-file=-
   ```
   Grant the Cloud Run runtime service account `Secret Manager Secret Accessor`, `Cloud Datastore User` (Firestore), and `Storage Object Admin` (on the media bucket).

---

## GitHub Publishing Instructions (Single `main` Branch, < 10 MB)

```bash
git init -b main
git status   # Verify .venv, .env, uploads/, and credentials are ignored
git add .
git commit -m "Initial release: TRACEIT AI Lost & Found Detective"
git remote add origin https://github.com/<your-username>/traceit-ai.git
git push -u origin main
```

---

## Google Cloud Run Deployment Instructions

Deploy directly from source using the included `Dockerfile` and `.gcloudignore`:

```bash
gcloud run deploy traceit-ai \
  --source . \
  --region asia-south1 \
  --platform managed \
  --allow-unauthenticated \
  --port 8080 \
  --set-env-vars "GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID,GCS_BUCKET_NAME=YOUR_PROJECT_ID-traceit-media,DB_BACKEND=firestore,STORAGE_BACKEND=gcs,GEMINI_MODEL=gemini-2.5-flash" \
  --set-secrets "GEMINI_API_KEY=gemini-api-key:latest"
```
