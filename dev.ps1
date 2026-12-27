$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"

Write-Host "Starting SUEP Online development servers..." -ForegroundColor Cyan
Write-Host "  Backend  : http://127.0.0.1:18000 (--reload)" -ForegroundColor Green
Write-Host "  Frontend : http://127.0.0.1:15173 (Vite Proxy -> 18000)" -ForegroundColor Green

Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$BackendDir'; uv run uvicorn app.main:app --host 127.0.0.1 --port 18000 --reload"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$FrontendDir'; pnpm run dev"
