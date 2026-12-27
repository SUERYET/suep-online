param(
    [switch]$Rebuild,
    [switch]$NoBrowser,
    [int]$Port = 18000
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
$FrontendDir = Join-Path $RepoRoot "frontend"
$BackendDir = Join-Path $RepoRoot "backend"
$DistIndex = Join-Path $FrontendDir "dist\index.html"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  SUEP Online Local Startup (Phase 3)   " -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

if ($Rebuild -or -not (Test-Path $DistIndex)) {
    Write-Host "[1/2] Building frontend static bundle..." -ForegroundColor Yellow
    Push-Location $FrontendDir
    try {
        if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
            pnpm install
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        }
        pnpm run build
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[1/2] Frontend bundle found (use -Rebuild to rebuild)." -ForegroundColor Green
}

if (-not (Test-Path $VenvPython)) {
    Write-Host "[2/2] Syncing backend Python dependencies..." -ForegroundColor Yellow
    Push-Location $BackendDir
    try {
        uv sync
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[2/2] Backend virtualenv ready." -ForegroundColor Green
}

$Url = "http://127.0.0.1:$Port"
Write-Host ""
Write-Host "  WebUI URL : $Url" -ForegroundColor Green
Write-Host "  Stop      : Press Ctrl+C (auto-stops VPN sidecar)" -ForegroundColor DarkGray
Write-Host ""

if (-not $NoBrowser) {
    Start-Job -ScriptBlock {
        param($TargetUrl)
        for ($i = 0; $i -lt 30; $i++) {
            Start-Sleep -Milliseconds 300
            try {
                Invoke-RestMethod -Uri "$TargetUrl/api/health" -TimeoutSec 1 -Proxy $null | Out-Null
                Start-Process $TargetUrl
                return
            } catch {}
        }
    } -ArgumentList $Url | Out-Null
}

Push-Location $BackendDir
try {
    $env:SUEP_PORT = "$Port"
    uv run uvicorn app.main:app --host 127.0.0.1 --port $Port
} finally {
    Remove-Item Env:SUEP_PORT -ErrorAction SilentlyContinue
    Pop-Location
}
