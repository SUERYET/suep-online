param(
    [switch]$Rebuild,
    [int]$Port = 18000
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
$FrontendDir = Join-Path $RepoRoot "frontend"
$BackendDir = Join-Path $RepoRoot "backend"
$DesktopDir = Join-Path $RepoRoot "desktop"
$DistIndex = Join-Path $FrontendDir "dist\index.html"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$ElectronExe = Join-Path $DesktopDir "node_modules\electron\dist\electron.exe"

Write-Host "=============================================" -ForegroundColor Cyan
Write-Host "  SUEP Online Desktop Client (Phase 4)       " -ForegroundColor Cyan
Write-Host "=============================================" -ForegroundColor Cyan

if ($Rebuild -or -not (Test-Path $DistIndex)) {
    Write-Host "[1/3] Building frontend static bundle..." -ForegroundColor Yellow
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
    Write-Host "[1/3] Frontend bundle ready." -ForegroundColor Green
}

if (-not (Test-Path $VenvPython)) {
    Write-Host "[2/3] Syncing backend Python environment..." -ForegroundColor Yellow
    Push-Location $BackendDir
    try {
        uv sync
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[2/3] Backend virtualenv ready." -ForegroundColor Green
}

if (-not (Test-Path $ElectronExe)) {
    Write-Host "[3/3] Installing Electron desktop runtime..." -ForegroundColor Yellow
    Push-Location $DesktopDir
    try {
        $env:ELECTRON_MIRROR = "https://npmmirror.com/mirrors/electron/"
        pnpm install
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[3/3] Electron runtime ready." -ForegroundColor Green
}

Write-Host ""
Write-Host "  Launching Electron desktop window (port $Port)..." -ForegroundColor Green
Write-Host ""

Push-Location $DesktopDir
try {
    $env:SUEP_PORT = "$Port"
    pnpm run start
} finally {
    Remove-Item Env:SUEP_PORT -ErrorAction SilentlyContinue
    Pop-Location
}
