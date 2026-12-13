# Cliploom Backend (`clipp`)

FastAPI backend for Cliploom. This repository owns the backend API, SQLite project store, local media storage, and background ingestion worker. The Next.js frontend lives in the `clip-fe` repository.

## Repository Responsibilities

- **`clipp` (this repo):** FastAPI backend (`backend/`), API routes (`/api/v1/*`), SQLite persistence, and media ingestion/storage.
- **`clip-fe`:** Next.js frontend application (`http://localhost:3000`).

## Running the Backend

From `backend/`:

1. Create/activate the Python virtual environment and install dependencies:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. Start the FastAPI server:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```

## API & Integration

- **Base URL:** `http://127.0.0.1:8000` (or `http://localhost:8000`)
- **CORS:** Configured to allow requests from the `clip-fe` frontend origin (`http://localhost:3000`).
- **Key Endpoints:**
  - `GET /api/v1/health` — Service health check
  - `GET /api/v1/projects` — List projects
  - `POST /api/v1/projects` — Create a project
  - `GET /api/v1/projects/{project_id}` — Get project details
  - `GET /api/v1/projects/{project_id}/poster` — Get extracted poster frame
  - `GET /api/v1/projects/{project_id}/source` — Stream or download source video
- **Interactive Docs:** `http://localhost:8000/docs`
