# CareerAI — Early Detection (Flask + Google Gemini API)

An AI-powered career readiness and skill gap analyzer built with a responsive frontend, a Python/Flask backend, and the Google Gemini API (`google-genai` SDK using `gemini-3.5-flash-lite` by default, configurable via `GEMINI_MODEL`).

## Setup

1. **Create and activate a virtual environment** (already created in `.venv` if you used the setup):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Configure your Gemini API key**:
   Copy `.env.example` to `.env` and set your key from [Google AI Studio](https://aistudio.google.com/apikey):
   ```env
   GEMINI_API_KEY=your_actual_gemini_api_key
   ```

3. **Run the Flask server**:
   ```powershell
   .\.venv\Scripts\python.exe app.py
   ```
   Then open <http://127.0.0.1:5000> in your browser.

## API Endpoints

- `GET /` — Serves the CareerAI frontend (`CareerAI_Early_Detection_Frontend/index.html`).
- `GET /api/health` — Returns backend status and whether `GEMINI_API_KEY` is configured.
- `POST /api/analyze` — Accepts the user's career profile and skill ratings, calls Gemini (`gemini-3.5-flash-lite` by default) with a strict JSON schema (`CareerAnalysis`), and returns readiness score, career match percentage, early warnings, and prioritized recommendations.
