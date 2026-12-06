@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python not found on PATH. Install Python 3.12+ first.
  pause & exit /b 1
)
where npm >nul 2>nul
if errorlevel 1 (
  echo ERROR: npm not found on PATH. Install Node.js 20+ first.
  pause & exit /b 1
)

rem Guard against a POSIX-layout venv (created by run.sh under WSL/Git Bash)
if not exist ".venv\Scripts\python.exe" (
  echo Creating Python virtual environment...
  python -m venv .venv
  if errorlevel 1 (
    echo ERROR: failed to create .venv
    pause & exit /b 1
  )
)

echo Installing backend dependencies...
".venv\Scripts\python.exe" -m pip install -q -r backend\requirements.txt
if errorlevel 1 (
  echo ERROR: backend dependency install failed
  pause & exit /b 1
)

if not exist "frontend\node_modules" (
  echo Installing frontend dependencies...
  npm --prefix frontend install
  if errorlevel 1 (
    echo ERROR: npm install failed
    pause & exit /b 1
  )
)

start "SupportSphere API" cmd /k "cd /d "%~dp0backend" && "%~dp0.venv\Scripts\python.exe" -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload"
start "SupportSphere UI" cmd /k "cd /d "%~dp0frontend" && npm run dev"
timeout /t 6 /nobreak >nul
start "" http://localhost:5173
echo SupportSphere is starting. API docs: http://localhost:8000/docs
endlocal
