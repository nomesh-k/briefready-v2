# BriefReady

**CodeCrafters India 2026 — Round 2, Solo Build**

BriefReady turns vague freelance client messages into clear, structured project briefs by separating **CONFIRMED** facts (with exact source phrases), **ASSUMED** interpretations (marked with what is unclear), and **MISSING** details (turned into plain-language client questions).

---

## Technology Stack

- **Frontend:** Single-file HTML5, CSS3, and Vanilla JavaScript (`index.html`) with a built-in rule-based fallback parser and `localStorage` fallback
- **Backend:** Python 3, FastAPI
- **Database & ORM:** SQLite + SQLAlchemy 2.0
- **Validation & Settings:** Pydantic v2 + `pydantic-settings`
- **AI Provider:** Google Gemini (free tier, `gemini-3.5-flash-lite`) via `POST /api/parse`, with automatic fallback to the local rule-based parser when unavailable or rate-limited (`503`)
- **Deployment:** Vercel (static frontend) + Render (FastAPI backend)

---

## Project Structure

```text
BriefReady_1/
├── index.html
├── vercel.json
├── render.yaml
├── README.md
├── .gitignore
├── .vercelignore
└── backend/
    ├── app/
    │   ├── main.py
    │   ├── config.py
    │   ├── database.py
    │   ├── models/
    │   ├── schemas/
    │   ├── api/
    │   ├── services/
    │   └── utils/
    ├── tests/
    ├── requirements.txt
    └── .env.example
```

---

## Local Development Setup

### 1. Backend Setup (Python Virtual Environment)

From `backend/`:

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

Set `GEMINI_API_KEY` in `backend/.env` to enable Gemini (free tier) parsing on `POST /api/parse`. Leave it empty to test the `503` + frontend rule-based fallback. Never commit `.env` or real API keys.

### 2. Start the FastAPI Backend

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- Health check: `http://127.0.0.1:8000/api/health`
- Interactive docs: `http://127.0.0.1:8000/docs`

### 3. Serve the Frontend Locally

From the project root in a separate terminal:

```bash
python -m http.server 5500 --bind 127.0.0.1
```

Open `http://127.0.0.1:5500/index.html` in your browser. On `localhost` / `127.0.0.1`, the frontend targets `http://127.0.0.1:8000` (overridable via `?api=http://127.0.0.1:8001`). When deployed on Vercel, it defaults to `https://briefready-api.onrender.com`.

### 4. Run Backend Tests

From `backend/`:

```bash
pytest -v
```

---

## Deployment (Render + Vercel)

- **Backend (Render):** Defined in `render.yaml` (`rootDir: backend`, `startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT`, `healthCheckPath: /api/health`). Set `GEMINI_API_KEY` in Render's Environment Variables.
- **Frontend (Vercel):** Defined in `vercel.json` as a pure static site serving `index.html`.
- **Known Limitation:** Render's free tier uses an **ephemeral filesystem**, so the SQLite database file (`briefready.db`) resets whenever the Render service restarts or redeploys. The frontend's `localStorage` fallback covers browser-side persistence when the backend is unavailable.
