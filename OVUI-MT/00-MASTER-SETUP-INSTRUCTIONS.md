# OpenVoiceUI Multi-Tenant System — Master Setup Instructions

**This document is a complete reference for Claude Code (or any AI assistant) to set up, operate, and maintain an OpenVoiceUI multi-tenant hosting platform from scratch.**

Provide this document as context when asking an AI to perform any infrastructure, provisioning, or maintenance task.

---

## System Overview

OpenVoiceUI Multi-Tenant hosts autonomous AI agents for multiple clients on a single VPS. Each client gets:
- A personal AI assistant at `<username>.<your-domain>`
- Voice interaction via WebSocket
- Canvas dashboard pages (live HTML dashboards)
- Website development servers
- CRM integration (Twenty)
- 74 shared AI skills
- Long-term memory (ByteRover)
- Daily backups and monitoring

### What This Is NOT
- This is NOT a public website with CDN/distributed clients
- This is a browser-based terminal to a personal AI-powered VPS
- There is ONE server, ONE source of truth, ONE user per subdomain
- ALL state persists on the server filesystem — NEVER in localStorage or browser

---

## Architecture Summary

```
Internet → Cloudflare (DNS + public TLS) → Nginx (self-signed wildcard)
  → Per-client containers (openclaw + openvoiceui)
  → Shared services (Supertonic TTS, Skill Runner)
  → System services (monitoring, wakeup, sysops, social dashboard)
```

**Per client**: 2 containers (AI agent + web frontend), isolated Docker network, ~3.5GB RAM
**Shared**: TTS service, skill runner, skills directory, platform API keys
**Host**: Nginx reverse proxy, systemd services, cron jobs

---

## Prerequisites

- Hetzner Cloud VPS: CX42 (8 vCPU, 16 GB RAM) or larger
- 2 Hetzner Block Storage volumes (50 GB each)
- Hetzner Storage Box for backups (optional)
- Domain with Cloudflare DNS
- Clerk account (Google OAuth)
- API keys: MiniMax, Z.AI, Groq (TTS), Suno (music), plus others as needed

---

## COMPLETE SETUP PROCEDURE

### Phase 1: Server Foundation

#### 1.1 Volume Setup
```bash
sudo bash scripts/jambot-volume-setup.sh
```
- Mounts system volume to `/mnt/system` and clients volume to `/mnt/clients`
- Creates directory structure
- **Update SCSI IDs in script** for your volumes

#### 1.2 Docker Installation
```bash
sudo bash scripts/jambot-docker-install.sh
```
- Installs Docker CE with data root at `/mnt/system/docker`
- Configures log rotation (10MB × 3 files)
- Adds admin user to docker group

#### 1.3 System Group
```bash
sudo groupadd -g 1002 openvoiceui
sudo usermod -aG openvoiceui <admin-user>
sudo usermod -aG docker <admin-user>
```

#### 1.4 Swap (recommended)
```bash
sudo bash scripts/expand-swap.sh
```
Creates 16GB swap on `/mnt/system/swapfile`.

---

### Phase 2: Source Code & Configuration

#### 2.1 Clone Source
```bash
cd /mnt/system/base
git clone https://github.com/MCERQUA/OpenVoiceUI.git
cd OpenVoiceUI && git checkout dev
```

#### 2.2 OpenClaw Setup
```bash
mkdir -p /mnt/system/base/openclaw
# Place Dockerfile and claude binary (235MB) in this directory
# See OVUI-Multitenant-docs/03-DOCKER-IMAGES.md for Dockerfile contents
```

#### 2.3 Templates
```bash
mkdir -p /mnt/system/base/templates
# Place these files (see 18-TEMPLATE-REFERENCE.md for contents):
# - docker-compose.yml
# - .env
# - nginx.conf
# - openclaw.json
# Plus workspace templates: TOOLS.md, SOUL.md, IDENTITY.md, etc.
```

#### 2.4 Platform Keys
```bash
sudo touch /mnt/system/base/.platform-keys.env
sudo chmod 600 /mnt/system/base/.platform-keys.env
# Populate with API keys (see 02-INFRASTRUCTURE-SETUP.md)

sudo touch /mnt/system/base/.openclaw-keys.env
sudo chmod 600 /mnt/system/base/.openclaw-keys.env
# Populate with LLM provider keys (ZAI_API_KEY, MINIMAX_API_KEY, GLM_API_KEY, GROQ_API_KEY)
```

#### 2.5 Registry
```bash
echo '[]' > /mnt/system/base/registry.json
```

---

### Phase 3: SSL & Nginx

#### 3.1 Self-Signed Wildcard Certificate
```bash
sudo mkdir -p /etc/nginx/ssl
sudo openssl req -x509 -nodes -days 3650 -newkey rsa:2048 \
  -keyout /etc/nginx/ssl/jam-bot.key -out /etc/nginx/ssl/jam-bot.crt \
  -subj "/CN=*.your-domain.com/O=YourOrg/C=US"
sudo chmod 600 /etc/nginx/ssl/jam-bot.key
```

#### 3.2 Security Snippets
Create `/etc/nginx/snippets/security-block-scanners.conf`:
```nginx
location ~ /\.(?!well-known) { return 403; }
location ~ \.php$ { return 403; }
location ~* ^/(docker-compose|wp-admin|wp-login|phpmyadmin|actuator) { return 403; }
location ~* \.(bak|sql|tar\.gz|zip|log|old|swp)$ { return 403; }
```

#### 3.3 Cloudflare DNS
- Add wildcard A record: `*.your-domain.com` → VPS IP (proxied)
- SSL mode: Full (not Full Strict)

---

### Phase 4: Build Docker Images

```bash
bash scripts/jambot-build-images.sh --supertonic
```
Builds:
- `jambot/openvoiceui:latest` (~5.4 GB)
- `jambot/openclaw:latest` (~3.0 GB)
- `jambot/supertonic:latest` (~4.0 GB, optional)

---

### Phase 5: Start Shared Services

```bash
bash scripts/jambot-supertonic.sh start
# Optional:
bash scripts/jambot-skill-runner.sh start
```

---

### Phase 6: Provision First Client

```bash
sudo bash scripts/jambot-create-user.sh test-dev test-dev.your-domain.com
```

Verify:
```bash
curl -k https://test-dev.your-domain.com/health/ready
sg docker -c "docker ps --filter name=test-dev"
```

---

### Phase 7: Monitoring & Services

#### 7.1 Session Monitor
```bash
sudo bash scripts/jambot-session-monitor.sh install
sudo systemctl start jambot-session-monitor
```

#### 7.2 Idle Suspension
```bash
sudo bash scripts/jambot-idle-setup.sh
```

#### 7.3 SysOps API
```bash
sudo bash scripts/jambot-sysops-setup.sh
```

#### 7.4 Cron Jobs
```bash
crontab -e
```
Add:
```
*/5 * * * * bash /path/to/scripts/jambot-health-monitor.sh >> logs/health-monitor.log 2>&1
*/2 * * * * bash /path/to/scripts/jambot-watchdog.sh >> logs/watchdog.log 2>&1
*/5 * * * * bash /path/to/scripts/jambot-idle-suspend.sh >> logs/idle-suspend.log 2>&1
* * * * * python3 /path/to/scripts/jambot-monitor-data.py >> logs/monitor-data.log 2>&1
* * * * * bash /path/to/scripts/jambot-update-container-status.sh >> logs/container-status.log 2>&1
0 * * * * python3 /path/to/scripts/jambot-usage-costs.py >> logs/usage-costs.log 2>&1
0 3 * * * bash /path/to/scripts/jambot-backup.sh >> logs/backup.log 2>&1
15 4 * * * bash /path/to/scripts/jambot-init-agent-repos.sh >> logs/agent-repos.log 2>&1
```

---

### Phase 8: Additional Clients

For each new client:
```bash
# 1. Provision
sudo bash scripts/jambot-create-user.sh <username> <username>.your-domain.com [port] [clerk_user_id]

# 2. Add Cloudflare DNS A record

# 3. Add subdomain to Clerk dashboard

# 4. Customize IDENTITY.md
nano /mnt/clients/<username>/openclaw/workspace/IDENTITY.md
```

---

## CRITICAL RULES

### Container Isolation
- Every `docker-compose.yml` MUST have `name: jambot-<username>` as first line
- NEVER put `external: true` shared networks in compose files
- Connect to `jambot-shared` network manually AFTER startup

### Configuration
- `openclaw.json` template is SINGLE SOURCE OF TRUTH — never use inline heredocs
- Always verify live config inside container: `docker exec openclaw-<user> cat /home/node/.openclaw/openclaw.json`
- `thinkingDefault: "off"` is REQUIRED
- `dangerouslyDisableDeviceAuth: true` is REQUIRED
- `heartbeat: { every: "0m" }` — never use `enabled: false` (invalid key)
- Workspace root files = bootstrap context — only core agent files belong there

### LLM Models
- **MiniMax M2.7-highspeed = PRIMARY** (provider name: `mx`)
- **Z.AI GLM-5-turbo = FALLBACK** (provider name: `zai`)
- NEVER use GLM as primary, NEVER use Groq for LLM (Groq = TTS only)

### Performance
- `reserveTokensFloor: 80000` — NEVER below 50000
- `bootstrapTotalMaxChars: 50000` — NEVER above this
- NEVER restart containers to fix rate limits (resets cooldown timer)
- NEVER use openclaw cron for monitoring (host scripts only)

### Data Safety
- NEVER delete files — rename with .old if needed
- ALL AI-generated content saved to server IMMEDIATELY on generation
- NEVER use localStorage for any state — server is the database
- Every paid API response is PERMANENT

### Security
- Platform keys: root:600, injected at runtime, never in client .env
- Docker wrapper validates all dev operations
- Nginx scanner blocking on all sites
- Clerk JWT required for canvas pages by default

---

## COMMON OPERATIONS

### Add a Client
```bash
sudo bash scripts/jambot-create-user.sh <user> <user>.domain.com [port] [clerk_id]
```

### Add a Website to a Client
```bash
bash scripts/jambot-build-webdev.sh  # one-time
sudo bash scripts/jambot-add-website.sh <user> <git-url> [--name <name>]
```

### Deploy Updated OpenVoiceUI
```bash
bash scripts/jambot-deploy-ovu.sh
```

### Upgrade OpenClaw
```bash
bash scripts/jambot-upgrade-openclaw.sh latest
# Tests on test-dev first, prompts for rollout
```

### Sync Skills to All Clients
```bash
bash scripts/jambot-update-skills.sh
```

### Check System Health
```bash
bash scripts/jambot-health-monitor.sh
bash scripts/jambot-session-monitor.sh alerts
sg docker -c "docker ps --format 'table {{.Names}}\t{{.Status}}'"
```

### Wake a Suspended Client
```bash
curl http://localhost:5199/wakeup/<username>
```

### Reset a Client's Session
```bash
curl -X POST https://<domain>/api/session/reset
```

### View Client Logs
```bash
sg docker -c "docker logs -f openclaw-<user>"
sg docker -c "docker logs -f openvoiceui-<user>"
```

### Backup Status
```bash
bash scripts/jambot-backup.sh --status
```

---

## DIRECTORY MAP

```
/mnt/system/base/
├── OpenVoiceUI/          # App source (git repo)
├── openclaw/             # OpenClaw Dockerfile + binary + z-code
├── skills/               # 74 shared skills (mounted read-only into all containers)
├── templates/            # Config templates (docker-compose, .env, nginx, openclaw.json)
├── social-dashboard/     # Social Dashboard API server
├── twenty-crm/           # Twenty CRM Docker stack
├── plugin-catalog/       # Plugin definitions
├── webdev/               # Webdev Dockerfile + entrypoint
├── .platform-keys.env    # Shared API keys (root:600)
├── .openclaw-keys.env    # LLM provider keys (root:600)
└── registry.json         # User registry (all clients)

/mnt/clients/<username>/
├── compose/              # docker-compose.yml + .env + .openclaw.env
├── openclaw/             # Agent workspace, config, sessions
│   ├── openclaw.json     # Gateway config
│   └── workspace/        # Agent files, business data, websites
├── openvoiceui/          # Canvas pages, uploads, music, transcripts
└── home/                 # SSH home for developers (optional)

/mnt/system/monitoring/
├── events/               # JSONL event streams per client
├── sessions/             # Completed session summaries
├── reports/              # Daily cross-client reports
├── alerts/               # Active alerts (auto-cleared)
├── idle-suspend/         # Suspension state markers
├── watchdog/             # Watchdog state
├── heartbeat/            # Job execution timestamps
└── usage-costs.json      # Latest cost aggregation
```

---

## PORT MAP

| Range | Purpose |
|-------|---------|
| 5001-5099 | OpenVoiceUI per-client |
| 4001-4099 | Website dev servers |
| 18789 | OpenClaw gateway (Docker internal) |
| 8765 | Supertonic TTS (Docker internal) |
| 8900 | Skill Runner (Docker internal) |
| 5198 | SysOps API (localhost) |
| 5199 | Wakeup Service (localhost) |
| 5200 | Provision Service (localhost) |
| 6350 | Social Dashboard (localhost) |
| 3000 | Twenty CRM (localhost) |

---

## DOCUMENTATION INDEX

| Document | Topic |
|----------|-------|
| `01-ARCHITECTURE-OVERVIEW.md` | System diagram, components, data flow, tech stack |
| `02-INFRASTRUCTURE-SETUP.md` | Volumes, Docker, swap, keys, nginx, Cloudflare |
| `03-DOCKER-IMAGES.md` | Building, deploying, upgrading all images |
| `04-USER-PROVISIONING.md` | Client + developer account creation |
| `05-CONTAINER-MANAGEMENT.md` | Start/stop/restart, networking, resource limits |
| `06-NGINX-SSL-NETWORKING.md` | Nginx config, SSL, security snippets, wakeup |
| `07-SECURITY-MODEL.md` | Tenant isolation, auth, API keys, threat model |
| `08-MONITORING-AND-HEALTH.md` | Session monitor, health checks, watchdog, alerts |
| `09-OPENCLAW-CONFIGURATION.md` | openclaw.json, models, compaction, performance |
| `10-SKILLS-SYSTEM.md` | Shared skills, custom skills, deployment |
| `11-COST-TRACKING.md` | Usage costs, infrastructure costs, optimization |
| `12-BACKUP-DISASTER-RECOVERY.md` | Backup tiers, retention, restore procedures |
| `13-WEBSITE-DEV-SERVERS.md` | Multi-website support, framework detection, HMR |
| `14-CRM-INTEGRATION.md` | Twenty CRM, multi-workspace, pipeline |
| `15-SOCIAL-DASHBOARD-API.md` | Content management, SEO, blog research |
| `16-CANVAS-PAGES-AND-AUTH.md` | Page auth, locking, CSP, caching rules |
| `17-TROUBLESHOOTING.md` | Common issues, root causes, fixes |
| `18-TEMPLATE-REFERENCE.md` | Full template file contents |
| `19-SCRIPT-REFERENCE.md` | All scripts with usage and purpose |
