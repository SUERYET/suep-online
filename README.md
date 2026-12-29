# SUEP Online

English | [简体中文](README.zh-CN.md)

A personal all-in-one campus web platform for students of **Shanghai University of Electric Power (SUEP / SHIEP)**.

Built with a **local-first**, modular architecture (FastAPI backend + React WebUI), SUEP Online is wrapped in an **Electron desktop shell** featuring a built-in VPN-isolated campus browser.

## Core Features

- **Single-Student Personal Tool & Anti-Abuse Safeguards**: Designed strictly for individual use (supports multiple election rounds / `profileId` values under one account) with no multi-account batch sniping. The desktop client enforces a **single-instance lock** (`app.requestSingleInstanceLock()`) to prevent multi-open abuse and displays a **first-run GPL-3.0 free-software & anti-resale notice**.
- **Local-First & Encrypted Credential Option**: Backend and frontend bind exclusively to `127.0.0.1`, sending requests directly from the student's machine to campus servers. Session cookies remain strictly in memory. Account credentials can optionally be stored locally using **Windows DPAPI encryption** (`data/credentials.dpapi.json`, gitignored, never stored in plaintext and never returned to the frontend), enabling **one-click VPN + EAMS login** and optional auto-connect on launch.
- **Full Network Isolation (FlClash Compatible)**: Runs `SHIEP-Pipeline v3.1.0+` as an isolated sidecar providing a dedicated local SOCKS5 proxy at `127.0.0.1:18080`, with automatic Clash Fake-IP detection and coexistence with FlClash system-proxy and TUN modes.
- **Smart Course Selector**:
  - **4-Section Round Discovery**: Automatically detects open rounds, parses 53-bit week bitmasks, highlights wishlist time conflicts directly in the course pool with a "Hide conflicts" filter, and supports manual ID entry.
  - **Dual Dispatch Order & Live Preview**: Supports **Strict Priority** and **Cross-Round Interleaved** scheduling (great for pairing PE and online general-ed courses), plus one-click pin-to-top.
  - **Mutually Exclusive Backup Groups & Optional Conflict Auto-Skip**: Once a higher-priority course in a backup group succeeds, remaining backups in the same group are automatically skipped; time-conflict auto-skip is configurable (default off).
  - **15s Pre-Warm & Dual Sniper Strategies**: Scheduled mode pre-activates rounds and warms Keep-Alive connections 15 seconds before opening. Sniper mode offers **Availability Monitor** (recommended) and **Direct Poll**, requeuing transient failures at position #2 while enforcing a hard `>= 1000ms` interval floor.
  - **Pre-Flight Check & Mini Schedule Grid**: One-click verification of session validity, server clock offset, round activation, and live seat counts, plus an interactive weekly conflict grid.
- **Academic Center**:
  - **Academic-Year / Term Dropdowns**: Replaces raw semester codes with clear human-readable selectors.
  - **Grades & GPA**: Parses the real SHIEP EAMS full grade history (final/makeup scores highlighted, unpublished grades marked clearly, CSV export).
  - **Study Plan Credits**: Collapsible category cards with progress bars, passed-course hiding by default, and separate tracking for extra-curricular/unplanned completed courses.
  - **Exam Schedule**: Filters out calendar noise, sorts scheduled and pending exams chronologically, and exports `.ics` calendar files.
- **Built-in Isolated Campus Browser (Electron)**:
  - Automatically syncs authenticated cookies from the local backend over loopback, rewrites CAS redirects to avoid unregistered-app errors, and renders legacy campus pages on a clean white canvas.
  - **Persistent Custom Bookmarks**: Preloaded with EAMS Home, Course Selection, Grades, Study Plan, Exams, and Academic Affairs Office; supports adding, managing, deleting, and resetting bookmarks.
- **Robustness & Safety**: Zero-risk local **Mock EAMS** drill mode, SQLite run history with idempotent migrations, crash/restart recovery, server clock synchronization, and optional Feishu / DingTalk / ServerChan webhook notifications.

## Dedicated Local Ports

| Service | Bind Address | Purpose |
| :--- | :--- | :--- |
| Production / Daily Backend & UI | `http://127.0.0.1:18000` | FastAPI serves both REST/SSE APIs and the built WebUI |
| Frontend Dev Server (Vite) | `http://127.0.0.1:15173` | Dev mode only; proxies `/api` to port `18000` |
| Built-in VPN (SHIEP-Pipeline) | `socks5h://127.0.0.1:18080` | Isolated campus SOCKS5 tunnel (sidecar process) |

## Getting Started (Windows)

### 1. Prerequisites

Install the following tools before setting up from source:

- **Git**
- **uv** (Python environment & package manager):
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```
- **Node.js 20+ LTS** and **pnpm**:
  ```powershell
  npm install -g pnpm
  ```

> If PowerShell blocks local scripts, run once:
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
> ```

### 2. Clone & Run One-Command Setup

```powershell
git clone https://github.com/SUERYET/suep-online.git
cd suep-online
.\setup.ps1
```

`setup.ps1` performs the following steps automatically:

1. Syncs `backend/` Python dependencies (`uv sync`)
2. Installs the Playwright Chromium kernel (via `npmmirror` mirror)
3. Installs `frontend/` dependencies and builds the static bundle (`pnpm install && pnpm run build`)
4. Installs the `desktop/` Electron runtime (via `npmmirror` mirror)
5. Creates a **SUEP Online** desktop shortcut with the custom app icon
6. Verifies whether `backend/bin/SHIEP-Pipeline.exe` is present

Optional flags:

- `.\setup.ps1 -SkipDesktop` — skip Electron installation (WebUI-only usage)
- `.\setup.ps1 -SkipPlaywright` — skip Chromium download if already installed
- `.\setup.ps1 -SkipShortcut` — skip creating the Desktop shortcut

### 3. Place the VPN Sidecar Binary (Required for Campus Intranet)

Download the official **`SHIEP-Pipeline` (`v3.1.0+` recommended)** Windows executable, rename it to `SHIEP-Pipeline.exe`, and place it at `backend/bin/SHIEP-Pipeline.exe`. See [backend/bin/README.md](backend/bin/README.md) for details.

> You can launch and explore the entire app without the VPN binary by switching to **Course Selector -> Local Mock Drill Mode**.

### 4. FlClash / Clash TUN Coexistence (Important)

If you run FlClash in **TUN + Fake-IP** mode, `vpn.shiep.edu.cn` may resolve to a `198.18.x.x` fake IP and time out. Add the following to your FlClash Override config (the university uses `shiep.edu.cn` domains only):

```yaml
dns:
  fake-ip-filter:
    - "+.shiep.edu.cn"

prepend-rules:
  - PROCESS-NAME,SHIEP-Pipeline.exe,DIRECT
  - DOMAIN-SUFFIX,shiep.edu.cn,DIRECT
```

Restart FlClash and verify in PowerShell with `Resolve-DnsName vpn.shiep.edu.cn` that a real public IP (not `198.18.x.x`) is returned.

## Launch & Development Commands

### Launch Electron Desktop Client (Recommended)

Use the **SUEP Online** desktop shortcut (no console window), or run from PowerShell:

```powershell
.\desktop.ps1
```

Pass `-Rebuild` after pulling frontend updates (`.\desktop.ps1 -Rebuild`).

### Launch WebUI Only

```powershell
.\start.ps1
```

Starts `http://127.0.0.1:18000` and opens your default browser. Press `Ctrl+C` to stop both backend and VPN processes gracefully. Optional flags: `-Rebuild`, `-NoBrowser`.

### Developer Hot-Reload Mode

```powershell
.\dev.ps1
```

### Lint, Test & Build Checks

```powershell
# Backend lint & unit tests
cd backend
uv run ruff check .
uv run pytest

# Frontend type-check & production build
cd frontend
pnpm run build

# Desktop main/preload syntax check
cd desktop
pnpm run check
```

## License

This project is licensed under the **[GNU General Public License v3.0 (GPL-3.0-only)](LICENSE)**.

Summary of key terms (the verbatim text in [LICENSE](LICENSE) governs):

- **Freedom to use and modify**: You may use, study, copy, and modify this software.
- **Copyleft**: Any derivative work or redistributed modification **must also be licensed under GPL-3.0-only with full corresponding source code disclosed**.
- **Attribution & notice preservation**: Keep copyright notices, the license text, and clear indications of modifications.
- **No warranty**: This software is provided **AS IS**, without warranty of any kind.

## Third-Party Components & Acknowledgements

- **[SHIEP-Pipeline](https://github.com/Yan233th/SHIEP-Pipeline)** (Author: Yan233th, License: **GNU AGPL-3.0**): Pure Rust EasyConnect CLI client. This repository does **not** include its source code; it invokes the official unmodified executable externally as a sidecar process. Any package distributing `SHIEP-Pipeline.exe` must retain its AGPL-3.0 license and upstream source link.
- **[SHIEP-Course-Selection-Script](https://github.com/TEraby-E/SHIEP-Course-Selection-Script)**: Reference for EAMS course-selection activation flow, cross-round interleaving, error requeuing, non-standard JS object parsing, and response classification.
- **[SHIEP-PreSelection-Script](https://github.com/TEraby-E/SHIEP-PreSelection-Script)**: Reference for Playwright IDS login and grades / study plan / exam endpoints and semester ID conventions.
- Built on top of FastAPI, SQLModel, aiohttp, Playwright, React, Vite, Tailwind CSS, Electron, and related open-source libraries under their respective licenses.

## Disclaimer & Compliance Terms

1. **Unofficial Project**: SUEP Online is an independent, student-created open-source learning project. It is **not affiliated with, endorsed by, or authorized by** Shanghai University of Electric Power or any of its administrative or IT departments.
2. **Permitted Use**: Intended strictly for personal study, software engineering practice, and individual campus convenience. **Commercial resale, paid distribution, multi-account batch sniping, stress testing, or any disruption of campus systems is strictly prohibited.** Do not remove or bypass the built-in `>= 1000ms` request interval floor or single-instance lock.
3. **Privacy & Local Security**: SUEP Online operates locally with **no telemetry, analytics, or remote upload** of credentials, cookies, or academic data. If you opt in to saving credentials, they are encrypted exclusively with your current Windows user's DPAPI key in `data/credentials.dpapi.json` (excluded from Git). Do not share your `data/` directory with others.
4. **Limitation of Liability**: The author and contributors assume no liability for missed course selections, parsing discrepancies caused by EAMS updates, account restrictions, or any direct or indirect damages arising from use or misuse of this software. Use at your own risk.
5. **Contact & Takedown**: If university officials or rights holders believe any part of this project is inappropriate, please open a repository issue or contact the maintainer directly for prompt modification or removal.
