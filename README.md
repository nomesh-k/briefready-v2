# BriefReady

BriefReady turns vague, unstructured freelance client messages into clear, actionable project briefs. It separates **CONFIRMED** facts (backed by exact quotes from the client's message) from **ASSUMED** interpretations (marked with what is still unclear) and **MISSING** details (turned into plain-language questions). You can send clients a no-login question link to fill the gaps, track a server-computed completeness score, generate a confirmed-only estimate and proposal, detect scope creep, and export a clean PDF.

**Live App:** <https://briefready-v2.vercel.app>  
**Live API Health:** <https://briefready-api-37fw.onrender.com/api/health>

---

## Try It in 2 Minutes

1. Open <https://briefready-v2.vercel.app> (no login required).
2. On **New Brief**, click **Try the boutique example ↓** and click **Generate brief** — BriefReady parses the message and opens **Brief Review** at **62% complete** (5 questions left).
3. Click **Save brief**, then click **Preview client link** (or **Share**) to open the no-login client view (`?client=<id>`).
4. Answer one open question (for example, *Pages needed*: `Home, About, Services, Booking, Contact`) and click **Submit answer**.
5. Return to **Brief Review** and refresh (or click **Refresh brief** on the update banner) to watch the completeness score rise to **69%**, the estimate update, and the Scope Creep Detector flag the newly confirmed work.

---

## Features

1. **Four-page, no-login workflow** — Focused single-workspace navigation across **New Brief**, **Brief Review**, **Client Questions**, and **My Briefs** (plus the standalone `?client=<id>` link view).
2. **Dual-layer request parsing (Gemini + rule-based fallback)** — Parses client messages via Google Gemini (`gemini-3.5-flash-lite`) with automatic fallback to a deterministic browser rule-based parser when offline, unconfigured, or rate-limited.
3. **Three-state fact separation & verbatim-source validation** — Classifies every extracted field as `CONFIRMED`, `ASSUMED`, or `MISSING`; the backend downgrades any `CONFIRMED` claim whose source phrase is not a verbatim substring of the original request to `ASSUMED`.
4. **Server-side completeness scoring** — Computes `100 - (missing × 7) - (assumed × 3)` (clamped to `0–100`) and `questions_left` server-side so scores stay consistent across edits and client answers.
5. **Inline Brief Review actions** — Edit any non-missing field inline, accept an `ASSUMED` interpretation to confirm it, reject/remove an assumption, or answer `MISSING` questions directly on the brief.
6. **No-login shareable Client Questions link (`?client=<id>`)** — Generates a focused client form showing only unanswered `MISSING` questions; submitted answers mark fields `CONFIRMED`, recompute the score, and surface an update banner in the freelancer's tab.
7. **Deterministic Project Estimate & Proposal Draft** — Calculates complexity (`Low` / `Medium` / `High`), hours range, timeline (`~25 focused hours/week`), INR cost range (`hours × hourly_rate`, editable rate defaulting to `₹1,000/hour`), required skills, risk level/reason, and a copyable Proposal Draft strictly from `CONFIRMED` fields.
8. **Scope Creep Detector** — Locks the first valid estimate as a scope baseline and flags later confirmed additions or changes with exact extra hours and INR cost deltas, plus a **Reset baseline** action.
9. **AI Ambiguity Simulator** — Uses Gemini (with automatic transient retries) to surface 3–5 specific scope ambiguities (`unclear_point`, `if_correct`, `if_wrong`, `clarify_question`) linked to brief fields.
10. **Ask AI About This Brief (Follow-up Chat)** — Multi-turn AI advisor for open gaps; suggested values can only target `MISSING` or `ASSUMED` fields and stay marked `AI suggestion — not confirmed` (`ASSUMED`) when accepted.
11. **Immutable Version History & Restore** — Records numbered snapshots (`v1`, `v2`, …) on save, edits, client answers, accepted AI suggestions, and restores; lets you preview older snapshots or restore one as a new version without erasing history.
12. **PDF & Markdown Export + Clipboard Copy** — Generates formatted PDFs (`fpdf2` with embedded Inter fonts on the backend, plus an offline client-side PDF generator fallback), `.md` file downloads, and one-click brief/proposal copy.
13. **Persistent My Briefs with Offline Resilience** — Persists briefs, baselines, and version histories in SQLite with automatic `localStorage` mirroring, `sessionStorage` refresh recovery, confirmation-guarded deletion, double-click guards, and inline retry states.

---

## Tech Stack & Architecture

- **Frontend:** Single-file HTML5, CSS3, and Vanilla JavaScript (`index.html`) with 4 main views, a built-in rule-based fallback parser, `sessionStorage` refresh recovery, `localStorage` offline mirroring, and an offline PDF builder.
- **Backend:** Python 3 + FastAPI (`backend/app/main.py`) with Pydantic v2 validation and centralized JSON error envelopes.
- **AI Provider:** Google Gemini free tier (`gemini-3.5-flash-lite`) via `POST /api/parse`, `POST /api/ambiguities`, `GET /api/briefs/{id}/ambiguities`, and `POST /api/briefs/{id}/chat` using structured JSON schemas.
- **Validation & Scoring:** Server-side verbatim substring verification on `CONFIRMED` fields (`validate_and_score_fields`) and server-side score calculation (`compute_score`).
- **Database:** SQLite + SQLAlchemy 2.0 (`backend/briefready.db`) with automatic schema migration for baseline columns and `localStorage` fallback when unreachable.
- **PDF Generation:** `fpdf2` + `fontTools` using bundled Inter Regular/Bold fonts (`backend/app/assets/fonts/`).
- **Deployment:** Vercel static site (`vercel.json`) serving `index.html` + Render free web service (`render.yaml`) running FastAPI.

```text
+----------------------------------+        HTTPS / JSON / PDF         +----------------------------------+
|  Frontend (index.html)           | --------------------------------> |  Backend (FastAPI)               |
|  - 4 pages + ?client=<id> view   |                                   |  - Verbatim-source validation    |
|  - Rule-based fallback parser    | <-------------------------------- |  - Server-side score & estimate  |
|  - localStorage / sessionStorage |                                   |  - Scope creep & fpdf2 exporter  |
+----------------------------------+                                   +----------------+-----------------+
                                                                                        |
                                                                       +----------------+----------------+
                                                                       |                                 |
                                                                       v                                 v
                                                        +-----------------------------+   +-----------------------------+
                                                        |  Google Gemini API          |   |  SQLite (briefready.db)     |
                                                        |  (gemini-3.5-flash-lite)    |   |  - briefs & brief_versions  |
                                                        +-----------------------------+   +-----------------------------+
```

---

## Run It Locally

### 1. Clone the repository

```bash
git clone https://github.com/nomesh-k/briefready-v2.git
cd briefready-v2/BriefReady_2
```

### 2. Create the Python environment and install dependencies

From `BriefReady_2/backend`:

**Windows (PowerShell):**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

**macOS / Linux:**

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### 3. Configure `GEMINI_API_KEY` in `backend/.env`

Open `backend/.env` and set your Google Gemini API key (free tier keys are available from Google AI Studio at <https://aistudio.google.com/apikey>):

```env
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
```

Never commit `backend/.env` or a real API key. If you leave `GEMINI_API_KEY=` blank, the app still runs cleanly: `POST /api/parse` returns `503` and the frontend automatically falls back to its built-in rule-based parser (while AI Chat and the Ambiguity Simulator display a clear unavailable message with a retry option).

### 4. Start the FastAPI backend

From `BriefReady_2/backend` (with the virtual environment active):

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- Health check: <http://127.0.0.1:8000/api/health>
- Interactive API docs: <http://127.0.0.1:8000/docs>

### 5. Serve and open the frontend

From `BriefReady_2/` in a second terminal:

```bash
python -m http.server 5500 --bind 127.0.0.1
```

Open <http://127.0.0.1:5500/index.html> in your browser. When served from `localhost` or `127.0.0.1`, the frontend automatically targets `http://127.0.0.1:8000` (overridable via `?api=http://127.0.0.1:8001`).

---

## API Endpoints

All routes are mounted under `/api`:

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Verify FastAPI readiness and SQLite database connectivity |
| `POST` | `/api/parse` | Parse client request text via Gemini, enforce verbatim sources, and compute score |
| `POST` | `/api/estimate` | Compute hours, timeline, INR cost range, skills, risk, and proposal draft from fields |
| `POST` | `/api/ambiguities` | Identify 3–5 specific scope ambiguities via Gemini for a request and brief fields |
| `POST` | `/api/scope-creep` | Compare current brief fields against a draft/offline baseline deterministically |
| `POST` | `/api/briefs` | Save a brief to SQLite and record version `v1` |
| `GET` | `/api/briefs` | List saved briefs ordered newest first |
| `GET` | `/api/briefs/{brief_id}` | Fetch one saved brief with fields and stored scope baseline |
| `PATCH` | `/api/briefs/{brief_id}` | Update brief fields or title, recompute score server-side, and append a version |
| `DELETE` | `/api/briefs/{brief_id}` | Delete a saved brief and all of its version snapshots |
| `GET` | `/api/briefs/{brief_id}/questions` | Fetch unanswered `MISSING` questions for a no-login client link |
| `POST` | `/api/briefs/{brief_id}/answers` | Submit client answers, confirm `MISSING` fields, recompute score, and record a version |
| `GET` | `/api/briefs/{brief_id}/versions` | List immutable version snapshots for a brief ordered newest first |
| `POST` | `/api/briefs/{brief_id}/versions/{version_id}/restore` | Restore an earlier version's fields as a new version |
| `POST` | `/api/briefs/{brief_id}/chat` | Ask follow-up AI questions about a saved brief and receive validated unconfirmed suggestions |
| `GET` | `/api/briefs/{brief_id}/estimate` | Compute an estimate and proposal draft for a saved brief |
| `GET` | `/api/briefs/{brief_id}/pdf` | Export a saved brief as a downloadable PDF |
| `POST` | `/api/briefs/pdf` | Export an unsaved draft brief as a downloadable PDF |
| `GET` | `/api/briefs/{brief_id}/ambiguities` | Run the AI Ambiguity Simulator for a saved brief |
| `GET` | `/api/briefs/{brief_id}/scope-creep` | Check scope creep for a saved brief against its persisted baseline |
| `POST` | `/api/briefs/{brief_id}/baseline` | Set the initial scope baseline or reset it to the current brief state |

---

## Tests

Run the backend test suite from `BriefReady_2/backend`:

```bash
pytest -v
```

Current status: **50 tests passing** covering parsing, Gemini 429/503 handling, verbatim-source validation, server-side scoring, client questions/answers, AI chat suggestion filtering, version history & restore, estimation & proposal math, PDF export, scope creep detection, schema migration, health checks, and bad/oversized/missing-ID edge cases.

---

## Roadmap (Not Built Yet)

The following items are planned future work and are **not implemented yet**:

1. **AI Reference Finder** — Surface live reference websites matched to the brief's business type and style keywords so clients can react to concrete examples instead of subjective words like "premium" or "modern".
2. **User Accounts & Multi-Device Sync** — Optional freelancer accounts so saved briefs, baselines, and client links sync across browsers and devices without relying on browser storage.
3. **Industry & Project-Type Templates** — Starter question packs and hour benchmarks tailored for SaaS MVPs, Shopify/WooCommerce stores, brand identity packages, and mobile apps.
4. **Proposal Approval & Payment/Invoicing Links** — One-click client sign-off on the final confirmed brief and deposit payment links (UPI / Stripe / Razorpay) tied to proposal milestones.
5. **Team & Agency Workspaces** — Shared brief pipelines, reviewer comments, and custom hourly rate cards across multi-freelancer teams.

---

## Known Limitations

- **Free-tier backend cold start:** The hosted Render API spins down after inactivity on the free plan, so the first API request after an idle period can take up to ~30–50 seconds before waking.
- **Ephemeral SQLite storage on free hosting:** Render's free tier does not persist local disk across restarts or redeploys, so `briefready.db` resets whenever the backend service restarts. BriefReady mirrors saved briefs, versions, and baselines in the browser's `localStorage` as a fallback.
- **AI output depends on the free-tier Gemini model:** Extraction quality, chat answers, and ambiguity checks vary with `gemini-3.5-flash-lite` responses and free-tier rate limits (`429`). Strict server-side validation ensures unverified AI claims are never promoted to `CONFIRMED`.
- **Client link requires backend availability:** Sharing `?client=<id>` with a remote client requires the FastAPI backend to be reachable so the client's browser can fetch questions and post answers to the shared database.
