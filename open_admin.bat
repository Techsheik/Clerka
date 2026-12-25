@echo off
cd /d "%~dp0"
echo Starting Clerka Owner Admin Panel (connected to live Neon database)...
start "" http://127.0.0.1:8000/admin
.\.venv\Scripts\uvicorn.exe app:app --host 127.0.0.1 --port 8000
pause
