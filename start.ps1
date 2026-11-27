# Launches the backend and frontend in separate PowerShell windows with one command.
# Docker Desktop must be running.
$root = $PSScriptRoot

Write-Host "Starting VoltKart Assistant..." -ForegroundColor Cyan
Write-Host ""

Start-Process powershell -ArgumentList "-NoExit", "-File", "$root\start-backend.ps1" `
    -WorkingDirectory $root

# Give the backend a moment to start pulling Docker and creating the venv before the
# frontend window opens (purely cosmetic — they're independent).
Start-Sleep -Seconds 2

Start-Process powershell -ArgumentList "-NoExit", "-File", "$root\start-frontend.ps1" `
    -WorkingDirectory $root

Write-Host "Two windows opened:" -ForegroundColor Green
Write-Host "  Backend  -> http://localhost:8000" -ForegroundColor Green
Write-Host "  Frontend -> http://localhost:3000" -ForegroundColor Green
Write-Host ""
Write-Host "First run takes ~3 min (Docker image + Python packages + npm install)."
Write-Host "Open http://localhost:3000 once both windows say they are ready."
