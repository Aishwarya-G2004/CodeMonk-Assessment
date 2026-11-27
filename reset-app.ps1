# Deletes ALL uploaded files, tables, documents and chats (for a clean start, e.g. before recording).
$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot\backend"
$answer = Read-Host "This deletes all files and chats. Type YES to continue"
if ($answer -ne "YES") { Write-Host "Cancelled."; exit 1 }
.\.venv\Scripts\python.exe -m scripts.reset_app --yes
