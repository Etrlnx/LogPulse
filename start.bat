@echo off
REM LogPulse: start the API (port 8000) and the dashboard (port 5173).
REM Prerequisites: .venv with requirements.txt installed, frontend\node_modules, Ollama running.
cd /d "%~dp0"
start "LogPulse API" cmd /k ".venv\Scripts\python -m uvicorn backend.main:app --port 8000"
start "LogPulse UI" cmd /k "cd frontend && npx vite --port 5173"
timeout /t 4 >nul
start "" http://localhost:5173
