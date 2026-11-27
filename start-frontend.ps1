# Runs the Next.js frontend on http://localhost:3000
$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot\frontend"
if (-not (Test-Path "node_modules")) { npm install }
if (-not (Test-Path ".env.local")) { Copy-Item ".env.example" ".env.local" }
Write-Host "Frontend running at http://localhost:3000  (Ctrl+C to stop)" -ForegroundColor Green
npm run dev
