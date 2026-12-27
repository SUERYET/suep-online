param(
    [switch]$SkipDesktop,
    [switch]$SkipPlaywright,
    [switch]$SkipShortcut
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$DesktopDir = Join-Path $RepoRoot "desktop"
$VpnExe = Join-Path $BackendDir "bin\SHIEP-Pipeline.exe"
$ElectronExe = Join-Path $DesktopDir "node_modules\electron\dist\electron.exe"

Write-Host "=================================================" -ForegroundColor Cyan
Write-Host "  SUEP Online One-Command Environment Setup      " -ForegroundColor Cyan
Write-Host "=================================================" -ForegroundColor Cyan
Write-Host ""

# Pre-flight tool checks
$missing = @()
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { $missing += "uv" }
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { $missing += "node" }
if (-not (Get-Command pnpm -ErrorAction SilentlyContinue)) { $missing += "pnpm" }

if ($missing.Count -gt 0) {
    Write-Host "[ERROR] Missing required tools: $($missing -join ', ')" -ForegroundColor Red
    Write-Host ""
    Write-Host "Please install the missing tools first, then re-run .\setup.ps1:" -ForegroundColor Yellow
    if ($missing -contains "uv") {
        Write-Host "  uv   : powershell -ExecutionPolicy ByPass -c `"irm https://astral.sh/uv/install.ps1 | iex`""
    }
    if ($missing -contains "node") {
        Write-Host "  node : https://nodejs.org/ (install Node.js 20+ LTS)"
    }
    if ($missing -contains "pnpm") {
        Write-Host "  pnpm : npm install -g pnpm"
    }
    exit 1
}

Write-Host "[OK] Detected uv, node, and pnpm." -ForegroundColor Green
Write-Host ""

# 1. Backend Python dependencies
Write-Host "[1/5] Syncing backend Python dependencies (uv sync)..." -ForegroundColor Yellow
Push-Location $BackendDir
try {
    uv sync
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
Write-Host "[1/5] Backend dependencies ready." -ForegroundColor Green

# 2. Playwright Chromium kernel (via China mirror for fast download)
if ($SkipPlaywright) {
    Write-Host "[2/5] Skipped Playwright Chromium installation (-SkipPlaywright)." -ForegroundColor DarkGray
} else {
    Write-Host "[2/5] Installing Playwright Chromium (npmmirror)..." -ForegroundColor Yellow
    $prevPlaywrightHost = $env:PLAYWRIGHT_DOWNLOAD_HOST
    Push-Location $BackendDir
    try {
        if (-not $env:PLAYWRIGHT_DOWNLOAD_HOST) {
            $env:PLAYWRIGHT_DOWNLOAD_HOST = "https://npmmirror.com/mirrors/playwright"
        }
        uv run playwright install chromium
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally {
        if ($null -eq $prevPlaywrightHost) {
            Remove-Item Env:PLAYWRIGHT_DOWNLOAD_HOST -ErrorAction SilentlyContinue
        } else {
            $env:PLAYWRIGHT_DOWNLOAD_HOST = $prevPlaywrightHost
        }
        Pop-Location
    }
    Write-Host "[2/5] Playwright Chromium ready." -ForegroundColor Green
}

# 3. Frontend dependencies and production bundle
Write-Host "[3/5] Installing frontend dependencies and building bundle..." -ForegroundColor Yellow
Push-Location $FrontendDir
try {
    pnpm install
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    pnpm run build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
Write-Host "[3/5] Frontend bundle ready." -ForegroundColor Green

# 4. Electron desktop runtime
if ($SkipDesktop) {
    Write-Host "[4/5] Skipped Electron desktop setup (-SkipDesktop)." -ForegroundColor DarkGray
} else {
    Write-Host "[4/5] Installing Electron desktop runtime (npmmirror)..." -ForegroundColor Yellow
    $prevElectronMirror = $env:ELECTRON_MIRROR
    Push-Location $DesktopDir
    try {
        if (-not $env:ELECTRON_MIRROR) {
            $env:ELECTRON_MIRROR = "https://npmmirror.com/mirrors/electron/"
        }
        pnpm install
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally {
        if ($null -eq $prevElectronMirror) {
            Remove-Item Env:ELECTRON_MIRROR -ErrorAction SilentlyContinue
        } else {
            $env:ELECTRON_MIRROR = $prevElectronMirror
        }
        Pop-Location
    }
    if (Test-Path $ElectronExe) {
        Write-Host "[4/5] Electron desktop runtime ready." -ForegroundColor Green
    } else {
        Write-Host "[4/5] Warning: electron.exe was not found after pnpm install." -ForegroundColor Yellow
        Write-Host "      Try running inside desktop/: pnpm rebuild electron" -ForegroundColor Yellow
    }
}

# 5. Desktop shortcut creation
$IconIco = Join-Path $DesktopDir "assets\icon.ico"
if ($SkipDesktop -or $SkipShortcut) {
    Write-Host "[5/6] Skipped Desktop shortcut creation." -ForegroundColor DarkGray
} elseif (Test-Path $ElectronExe) {
    Write-Host "[5/6] Creating Desktop shortcut..." -ForegroundColor Yellow
    try {
        $DesktopPath = [Environment]::GetFolderPath('Desktop')
        $ShortcutPath = Join-Path $DesktopPath "SUEP Online.lnk"
        $WshShell = New-Object -ComObject WScript.Shell
        $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
        $Shortcut.TargetPath = $ElectronExe
        $Shortcut.Arguments = "."
        $Shortcut.WorkingDirectory = $DesktopDir
        if (Test-Path $IconIco) {
            $Shortcut.IconLocation = "$IconIco,0"
        }
        $Shortcut.Description = "SUEP Online 桌面客户端（GPL-3.0 免费开源）"
        $Shortcut.Save()
        Write-Host "[5/6] Desktop shortcut created: $ShortcutPath" -ForegroundColor Green
    } catch {
        Write-Host "[5/6] Warning: Failed to create Desktop shortcut: $($_.Exception.Message)" -ForegroundColor Yellow
    }
} else {
    Write-Host "[5/6] Skipped Desktop shortcut (electron.exe not found)." -ForegroundColor DarkGray
}

# 6. VPN sidecar check
Write-Host "[6/6] Checking VPN sidecar binary..." -ForegroundColor Yellow
if (Test-Path $VpnExe) {
    $verOut = ""
    try {
        $verOut = (& $VpnExe --version 2>$null | Select-Object -First 1)
    } catch {
        $verOut = ""
    }
    if ($verOut) {
        Write-Host "[6/6] Found SHIEP-Pipeline.exe ($verOut)." -ForegroundColor Green
    } else {
        Write-Host "[6/6] Found SHIEP-Pipeline.exe (note: v3.1.0+ is recommended)." -ForegroundColor Green
    }
} else {
    Write-Host "[6/6] SHIEP-Pipeline.exe not found at: backend\bin\SHIEP-Pipeline.exe" -ForegroundColor Yellow
    Write-Host "      Download v3.1.0+ from: https://github.com/Yan233th/SHIEP-Pipeline/releases" -ForegroundColor Yellow
    Write-Host "      Rename the Windows binary to SHIEP-Pipeline.exe and place it in backend\bin\" -ForegroundColor Yellow
    Write-Host "      (You can still test with local Mock mode before placing the VPN binary.)" -ForegroundColor DarkGray
}

Write-Host ""
Write-Host "=================================================" -ForegroundColor Cyan
Write-Host "  Setup complete! Next steps:                    " -ForegroundColor Green
Write-Host "    Desktop Shortcut             : 'SUEP Online' " -ForegroundColor White
Write-Host "    Desktop Client (CLI)         : .\desktop.ps1 " -ForegroundColor White
Write-Host "    WebUI Only                   : .\start.ps1   " -ForegroundColor White
Write-Host "    Dev Hot-Reload Mode          : .\dev.ps1     " -ForegroundColor White
Write-Host "=================================================" -ForegroundColor Cyan
