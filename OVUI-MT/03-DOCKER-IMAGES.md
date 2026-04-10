# Docker Images

This document covers building, managing, and updating all Docker images in the multi-tenant system.

---

## Image Inventory

| Image | Size | Purpose | Dockerfile Location |
|-------|------|---------|---------------------|
| `jambot/openvoiceui:latest` | ~5.4 GB | Flask web frontend | `/mnt/system/base/OpenVoiceUI/Dockerfile` |
| `jambot/openclaw:latest` | ~3.0 GB | AI agent engine | `/mnt/system/base/openclaw/Dockerfile` |
| `jambot/supertonic:latest` | ~4.0 GB | Shared TTS service | `/mnt/system/base/OpenVoiceUI/deploy/supertonic/Dockerfile` |
| `jambot/webdev:latest` | ~1.5 GB | Node.js dev servers | `/mnt/system/base/webdev/Dockerfile` |
| `jambot/skill-runner:latest` | ~500 MB | Document processing sandbox | `/mnt/system/base/OpenVoiceUI/deploy/skill-runner/Dockerfile` |

---

## Building All Images

**Script**: `scripts/jambot-build-images.sh`
**Run as**: `bash scripts/jambot-build-images.sh [--supertonic] [--no-supertonic]`

### What It Does

1. **Validates source** — checks `/mnt/system/base/OpenVoiceUI/.git` exists
2. **Builds OpenVoiceUI** — stamps git commit, branch, date as Docker labels
3. **Builds OpenClaw** — requires `claude` binary (235MB), syncs Remotion template
4. **Optionally builds Supertonic** — ~4GB model download during build
5. **Verifies templates** — checks 4 required template files exist

### Prerequisites

- Git repo at `/mnt/system/base/OpenVoiceUI/`
- OpenClaw Dockerfile at `/mnt/system/base/openclaw/Dockerfile`
- `claude` binary at `/mnt/system/base/openclaw/claude` (235MB — NEVER delete)
- Docker running with sufficient disk space (~15GB for all images)

### Build Labels

Each image gets metadata labels:
```
jambot.image=openvoiceui
jambot.built=2026-04-09T12:00:00Z
jambot.commit=abc1234
jambot.branch=dev
```

---

## OpenVoiceUI Image Details

**Base**: Python 3.12 slim
**Runtime user**: `appuser` (UID 1001)
**Port**: 5001

### System packages
- Build tools (gcc, libffi-dev)
- Vision (libgl1, libglib2.0)
- Audio (ffmpeg, libsndfile1)
- Version control (git)

### Runtime directories (writable)
```
/app/runtime/
├── uploads/
├── canvas-pages/
├── known_faces/
├── music/
├── generated_music/
├── faces/
└── transcripts/
```

### Startup
```
CMD ["python3", "server.py"]
# Listens on 0.0.0.0:5001
```

---

## OpenClaw Image Details

**Base**: Node.js 22 (Bookworm slim)
**Runtime user**: `node` (UID 1000)
**Port**: 18789

### System Packages (extensive)
- Build tools: gcc, python3, build-essential
- Documents: pandoc, poppler-utils, qpdf, LibreOffice
- Image/Video: imagemagick, ffmpeg
- Browser: Playwright/Chromium dependencies, Canvas libraries
- Utilities: git, curl, jq, zip, sox, sqlite3, SSH

### Python Stack (`/opt/pyenv`)
pillow, matplotlib, numpy, pandas, reportlab, pdfplumber, openpyxl, python-docx, python-pptx, beautifulsoup4, requests, pypdf, markitdown, xlsxwriter

### Pre-installed Tools
- **D2** diagram tool
- **pnpm** package manager
- **OpenClaw** `2026.3.24` (global pnpm install)
- **ByteRover CLI** + ClawHub (long-term memory)
- **Playwright** + Chromium (headless browser)
- **Puppeteer** + Chrome headless shell
- **Mermaid CLI**, Chart.js, Sharp, Canvas
- **Remotion** (video creation framework)

### Coding CLI Tools (baked in)
- `claude` binary (235MB) — Claude Code CLI
- `z-code` script — wraps claude for Z.AI endpoint
- `maxcode` script — wraps claude for MiniMax endpoint

### Browser Paths
```
PUPPETEER_EXECUTABLE_PATH=/opt/browsers/puppeteer/chrome-headless-shell/linux-146.0.7680.31/chrome-headless-shell-linux64/chrome-headless-shell
```

### ByteRover Pre-Configuration
- Provider: Z.AI/GLM-5-turbo via `GLM_API_KEY`
- Config: `/home/node/.config/brv/providers.json`
- Workspace symlink created on startup

### Startup
```bash
CMD ["sh", "-c", "ln -sf /home/node/.openclaw/workspace /home/node/.openclaw/workspace-openvoiceui 2>/dev/null; exec openclaw gateway --allow-unconfigured"]
```

---

## Supertonic TTS Image Details

**Base**: Python 3.12
**Runtime user**: `appuser`
**Port**: 8765

### Setup
- Installs: supertonic==1.1.2, fastapi, uvicorn, soundfile, numpy
- Downloads models during build (~4GB)
- Single instance serves all clients via `jambot-shared` network

### Startup
```
CMD ["python3", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8765"]
```

---

## Webdev Image Details

**Base**: Node.js 22
**Purpose**: Hot-reload development servers for client websites

### Capabilities
- Auto-detects framework: Next.js, Vite, Astro, Nuxt, Gatsby, SvelteKit
- Runs `npm run dev` or `npx next dev` with appropriate settings
- Native build tools for node-gyp packages

---

## Skill Runner Image Details

**Base**: Python 3.12
**Port**: 8900

### Endpoints
- `GET /health` — liveness check
- `POST /extract` — PDF/DOCX/XLSX/PPTX text extraction
- `POST /analyze-csv` — pandas CSV analysis

### Dependencies
pypdf, python-docx, openpyxl, python-pptx, pandas, matplotlib

### Resource Limits
1GB memory, 1.0 CPU

---

## Deploying Updated OpenVoiceUI

**Script**: `scripts/jambot-deploy-ovu.sh`
**Run as**: `bash scripts/jambot-deploy-ovu.sh`

### Process
1. Rebuilds `jambot/openvoiceui:latest` with CPU limit (2 cores max)
2. Captures expected `app.js` MD5 hash from new image
3. Iterates through registry.json, skipping disabled users
4. For each active user:
   - Force-recreates openvoiceui container
   - Reconnects to `jambot-shared` network
   - Verifies app.js hash matches (integrity check)
5. Reports pass/fail count

### Rolling deployment
Containers are updated one at a time to prevent resource spikes and allow rollback if issues are detected.

---

## Upgrading OpenClaw

**Script**: `scripts/jambot-upgrade-openclaw.sh`
**Run as**: `bash scripts/jambot-upgrade-openclaw.sh <version|latest|--check|--rollback>`

### Process
1. **Check**: Compare current vs latest version (`--check` flag)
2. **Backup**: Save current Dockerfile to `upgrade-backups/`
3. **Update**: Modify version in Dockerfile
4. **Build**: Rebuild `jambot/openclaw:latest`
5. **Test on test-dev ONLY**: 7 automated validation tests:
   - Version check
   - Health check (status "ok" or "healthy")
   - Doctor check (no errors)
   - Gateway port 18789 listening
   - WebSocket handshake
   - Config validation (openclaw.json parseable)
   - Container logs (no fatal errors)
6. **Rollout**: If tests pass, prompts for confirmation, then rolls out to all clients (2s stagger)
7. **Rollback**: Auto-rollback if tests fail, or manual via `--rollback`

### Rollback
```bash
bash scripts/jambot-upgrade-openclaw.sh --rollback
# Restores latest backup Dockerfile, you must rebuild and restart manually
```

---

## Important Build Rules

1. **NEVER delete `/mnt/system/base/openclaw/claude`** — 235MB binary required for build
2. **Builds use LOCAL source** — whatever branch is checked out at `/mnt/system/base/OpenVoiceUI/`
3. **No upstream pull during build** — explicitly pull/merge before building
4. **CPU-limited builds** — `--cpu-period=100000 --cpu-quota=200000` prevents server starvation
5. **Image tags are always `:latest`** — no versioned tags (version tracked via labels)
6. **Remotion template** synced from skills into openclaw build context automatically
