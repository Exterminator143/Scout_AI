# ScoutAI — Intelligent Recruitment & Interview Pipeline

ScoutAI is a multi-agent AI recruitment platform built with Python, Flask, LangChain, Google Gemini, and a browser-native Web Speech API voice interviewer. It automates the end-to-end hiring workflow from parsing job descriptions and screening resumes to generating tailored interview questions, conducting voice or text interviews, evaluating answers, and drafting candidate outreach emails.

---

## Architecture Overview

ScoutAI is organized around six specialized agents connected through a Flask REST API and a browser-based interview stage:

| Component | Role | Location |
| :--- | :--- | :--- |
| **Agent 1 — JD Parser** | Extracts structured job requirements (title, skills, experience, responsibilities, education) from raw text or uploaded PDF/DOCX/TXT files. | [`backend/agent_1/`](backend/agent_1/jd_parser.py) |
| **Agent 2 — Resume Screener** | Scores candidate resumes (`0–100`) against parsed job requirements using a deterministic rubric, returning matched/missing skills, recommendation, and reasoning. | [`backend/agent_2/`](backend/agent_2/resume_matcher.py) |
| **Agent 3 — Question Generator** | Generates 8 personalized interview questions (3 technical, 3 behavioral, 2 gap-focused) chained directly from Agent 2's screening output. | [`backend/agent_3/`](backend/agent_3/interview_question.py) |
| **Agent 4 — Outreach & Email** | Drafts personalized interview invitation emails without leaking internal scores or questions, and delivers them via Resend with idempotency tracking. | [`backend/agent_4/`](backend/agent_4/email_content.py) |
| **Agent 5 — Answer Evaluator** | Evaluates spoken transcripts and code submissions with separate rubrics, then synthesizes an overall score and hiring recommendation. | [`backend/agent_5/`](backend/agent_5/answer_evaluator.py) |
| **Agent 6 — AI Interviewer UI** | Browser-native voice interviewer (TTS + STT) with a live microphone-reactive waveform orb (`VoiceOrb`), plus a text-answer fallback mode and full pipeline workspace. | [`backend/agent_6/`](backend/agent_6/Demo.html) |

### Data & Auth Layer
* **Backend Server:** Flask + Flask-CORS + Flask-JWT-Extended ([`backend/app.py`](backend/app.py))
* **Database:** MongoDB via PyMongo ([`backend/utils/db.py`](backend/utils/db.py)), with an automatic persistent local JSON fallback (`backend/.local_db/`) if MongoDB is not running locally.
* **File Extraction:** Supports `.pdf`, `.docx`, and `.txt` uploads via [`backend/utils/file_extractor.py`](backend/utils/file_extractor.py).
* **Windows Launcher:** [`scout_launcher.cs`](scout_launcher.cs) compiles to `ScoutAI.exe` to start the Flask backend and open the web UI automatically.

---

## Project Structure

```text
ScoutAI/
├── scout_launcher.cs              # Windows launcher source (compiles to ScoutAI.exe)
├── backend/
│   ├── app.py                     # Flask entry point & static UI host (port 5000)
│   ├── config.py                  # Centralized environment configuration
│   ├── .env.example               # Template environment variables
│   ├── agent_1/                   # JD Parser (LangChain + Gemini)
│   ├── agent_2/                   # Resume Screener + candidate/agent Flask blueprint (bp.py)
│   ├── agent_3/                   # Personalized Interview Question Generator
│   ├── agent_4/                   # Email Content Generator + Resend Sender
│   ├── agent_5/                   # Speech & Code Answer Evaluator
│   ├── agent_6/                   # Web UI (Demo.html, AI_interviewer.js, voice_orb.js, CSS, React wrappers)
│   ├── routes/
│   │   ├── auth.py                # Company registration, login, demo auth, JWT identity
│   │   ├── jobs.py                # Job creation & listing (/jobs)
│   │   ├── interview.py           # Live interview session & transcript logging (/interview)
│   │   └── pipeline.py            # Pipeline audit log & optional Resend alerts (/pipeline)
│   └── utils/
│       ├── auth_helper.py         # JWT company lookup helper
│       ├── db.py                  # MongoDB client with local JSON fallback
│       └── file_extractor.py      # PDF / DOCX / TXT text extraction
└── .gitignore
```

---

## Getting Started

### 1. Prerequisites
* **Python 3.10+** (existing virtual environment at `backend/source/` or create your own)
* **Google Gemini API key**
* **MongoDB** (optional — ScoutAI automatically uses `backend/.local_db/` if MongoDB is unavailable)
* **Resend API key** (optional — only required for sending real emails via Agent 4)

### 2. Configure Environment Variables
Copy `backend/.env.example` to `backend/.env` and fill in your keys:

```ini
GOOGLE_API_KEY=your_google_api_key_here
MONGODB_URI=mongodb://localhost:27017
DB_NAME=hireflow

# Optional overrides
JD_PARSER_MODEL=gemini-flash-latest
GEMINI_MODEL=gemini-flash-latest
RESEND_API_KEY=your_resend_api_key_here
SECRET_KEY=change-this-in-production
JWT_SECRET_KEY=change-this-in-production
```

### 3. Run the Application

**Option A — Run the Flask server directly:**
```powershell
d:\ScoutAI\backend\source\Scripts\python.exe d:\ScoutAI\backend\app.py
```
Then open **http://localhost:5000/** in Chrome or Edge (recommended for Web Speech API voice interviews; Text Interview mode works in any browser).

**Option B — Build and run the Windows launcher (`ScoutAI.exe`):**
```powershell
C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /out:ScoutAI.exe scout_launcher.cs
.\ScoutAI.exe
```

**Option C — Run individual agents standalone:**
```powershell
cd backend
..\backend\source\Scripts\python.exe agent_1\jd_parser.py
..\backend\source\Scripts\python.exe agent_2\main.py
..\backend\source\Scripts\python.exe agent_3\main.py
..\backend\source\Scripts\python.exe agent_4\main.py
..\backend\source\Scripts\python.exe agent_5\main.py
```

---

## API Endpoints Summary

| Group | Endpoints | Description |
| :--- | :--- | :--- |
| **Health & UI** | `GET /health`, `GET /` | Service/DB status and Agent 6 web interface |
| **Auth** | `POST /auth/register`, `POST /auth/login`, `POST /auth/demo`, `GET /auth/me` | Company accounts & JWT authentication |
| **Jobs (Agent 1)** | `POST /jobs/`, `GET /jobs/`, `GET /jobs/<job_id>` | Parse and store job descriptions |
| **Screening (Agent 2)** | `POST /<job_id>/candidates`, `GET /<job_id>/candidates`, `GET /candidates/<candidate_id>` | Screen resumes against a job |
| **Questions (Agent 3)** | `POST /candidates/<candidate_id>/questions`, `GET /candidates/<candidate_id>/questions` | Generate personalized interview questions |
| **Outreach (Agent 4)** | `POST /candidates/<candidate_id>/email/generate`, `POST /candidates/<candidate_id>/email/send` | Draft and send candidate invite emails |
| **Interview (Agent 6)** | `POST /interview/session/start`, `POST /interview/session/transcribe` | Track session start and live transcript turns |
| **Evaluation (Agent 5)** | `POST /candidates/<candidate_id>/evaluate`, `POST /candidates/<candidate_id>/evaluate/finalize` | Score individual answers and synthesize final verdict |
| **Pipeline** | `POST /pipeline/notify` | Record pipeline audit logs and optional alert emails |
