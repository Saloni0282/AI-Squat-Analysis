# Convenience launcher for SquatCheck (starts backend & frontend in separate windows)
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "Starting SquatCheck Backend (FastAPI on :8000)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root'; .\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --port 8000"

Write-Host "Starting SquatCheck Frontend (Vite on :5173)..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\frontend'; npm run dev"

Write-Host "Open http://localhost:5173 once both servers show ready." -ForegroundColor Yellow
