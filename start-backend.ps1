# Starts PostgreSQL (Docker), applies migrations, and runs the FastAPI backend on http://localhost:8000
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
Write-Host "Starting the database (Docker Desktop must be running)..." -ForegroundColor Cyan
docker compose up -d db
Set-Location "$PSScriptRoot\backend"
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating the Python environment (first run only)..." -ForegroundColor Cyan
    py -3.11 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.lock
}
Write-Host "Applying database migrations..." -ForegroundColor Cyan
.\.venv\Scripts\python.exe -m alembic upgrade head
Write-Host "Backend running at http://localhost:8000  (Ctrl+C to stop)" -ForegroundColor Green
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
