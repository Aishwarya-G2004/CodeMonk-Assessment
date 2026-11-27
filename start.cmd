@echo off
echo Starting VoltKart Assistant...
start "VoltKart Backend"  powershell -NoExit -File "%~dp0start-backend.ps1"
timeout /t 2 /nobreak >nul
start "VoltKart Frontend" powershell -NoExit -File "%~dp0start-frontend.ps1"
echo.
echo Two windows opened:
echo   Backend  -^> http://localhost:8000
echo   Frontend -^> http://localhost:3000
echo.
echo First run takes ~3 min. Open http://localhost:3000 once both say they are ready.
