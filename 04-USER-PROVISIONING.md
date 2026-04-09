# User Provisioning

This document covers creating new client accounts — the full process from script invocation to a working multi-tenant instance.

---

## Client vs Developer Accounts

| Feature | Client Account | Developer Account |
|---------|---------------|-------------------|
| AI Agent | Yes | Yes |
| Voice Interaction | Yes | Yes |
| Canvas Dashboards | Yes | Yes |
| SSH Access | No | Yes |
| Git Workflow | No | Yes |
| Docker Access | No | Yes (restricted) |
| Source Code | No | Yes (clone) |
| Shell | nologin | /bin/bash |
| Home Directory | N/A | /home/<user> → /mnt/clients/<user>/home/ |

---

## Creating a Client Account

**Script**: `scripts/jambot-create-user.sh`
**Run as**: `sudo bash scripts/jambot-create-user.sh <username> <domain> [port] [clerk_user_id]`

### Example
```bash
sudo bash scripts/jambot-create-user.sh acme acme.jam-bot.com
# Auto-assigns next available port (e.g., 5016)

sudo bash scripts/jambot-create-user.sh acme acme.jam-bot.com 5020 user_XXXXX
# Manual port + Clerk ID
```

### What It Creates

#### 1. Linux System User
```bash
useradd --system --no-create-home --shell /usr/sbin/nologin --group openvoiceui <username>
```

#### 2. Directory Structure
```
/mnt/clients/<username>/
├── compose/
│   ├── docker-compose.yml    # From template, substituted
│   ├── .env                  # From template, with generated secrets
│   └── .openclaw.env         # Per-client API key overrides (initially empty)
├── openclaw/
│   ├── openclaw.json         # Gateway config (from template, substituted)
│   └── workspace/
│       ├── TOOLS.md          # Agent tool instructions
│       ├── SOUL.md           # Agent personality
│       ├── IDENTITY.md       # Client identity
│       ├── USER.md           # User profile
│       ├── MEMORY.md         # Agent memory index
│       ├── AGENTS.md         # Sub-agent definitions
│       ├── HEARTBEAT.md      # Heartbeat instructions
│       ├── NIGHTLY-REFLECTION.md
│       ├── DEPARTMENTS.md
│       ├── business/         # Customer data, estimates, jobs
│       ├── marketing/        # Blog posts, campaigns
│       ├── strategy/         # Research, planning
│       ├── memory/           # Agent memory files
│       ├── .agents/          # Sub-agent storage
│       ├── data → business   # Symlink
│       └── canvas → /app/runtime/canvas-pages  # Symlink
├── openvoiceui/
│   ├── canvas-pages/         # HTML dashboard pages
│   ├── canvas-manifest.json  # Page registry (pre-created)
│   ├── transcripts/          # Voice session logs
│   ├── known_faces/          # Face recognition
│   ├── music/                # User music
│   ├── generated_music/      # AI-generated music
│   ├── uploads/              # User uploads
│   ├── icons/                # Custom icons
│   ├── voice-clones/         # TTS voice clones
│   ├── profiles/             # User profiles
│   ├── plugins/              # Installed plugins
│   ├── issue-reports/        # Bug reports
│   └── bighead/              # Avatar data
└── .git/                     # Agent file version control
```

#### 3. Generated Secrets (per-user, unique)
| Secret | Length | Purpose |
|--------|--------|---------|
| `OPENCLAW_GATEWAY_TOKEN` | 64 hex chars | WebSocket auth between OVU ↔ OpenClaw |
| `SECRET_KEY` | 64 hex chars | Flask session encryption |
| `AGENT_API_KEY` | 64 hex chars | Agent → Flask API auth (no JWT needed) |
| `SESSION_KEY` | "main" | Shared session identifier |

#### 4. Docker Compose Configuration
- `name: jambot-<username>` — **CRITICAL**: prevents cross-project interference
- Two services: `openclaw` and `openvoiceui`
- Per-user Docker network: `jambot-<username>`
- Environment variables from `.env` + `.platform-keys.env` + `.openclaw-keys.env`

#### 5. Nginx Configuration
- HTTP → HTTPS redirect
- SSL with wildcard cert
- Canvas pages with no-cache headers
- WebSocket proxy support
- 100MB upload limit
- Security scanner blocking

#### 6. Container Startup
- Starts both containers via `docker compose up -d`
- Connects to `jambot-shared` network (Supertonic TTS access)
- Pre-installs Remotion template
- Creates ByteRover workspace symlink
- Sets up nightly reflection cron (10:30 PM ET)
- Initializes agent file git repo

#### 7. Device Pre-Pairing
- Generates Ed25519 keypair
- Saves to `openvoiceui/uploads/.device-identity.json`
- Pre-pairs in `openclaw/devices/paired.json` with operator scopes
- Prevents `NOT_PAIRED` errors on first connection

#### 8. Registry Update
Appends entry to `/mnt/system/base/registry.json`:
```json
{
  "username": "acme",
  "domain": "acme.jam-bot.com",
  "port": 5016,
  "uid": 995,
  "created": "2026-04-09T15:30:00Z",
  "compose_dir": "/mnt/clients/acme/compose",
  "data_dir": "/mnt/clients/acme",
  "containers": {
    "openclaw": "openclaw-acme",
    "openvoiceui": "openvoiceui-acme"
  }
}
```

#### 9. Canvas Manifest Pre-Population
The script runs a Python snippet to create the initial `canvas-manifest.json` with:
- Categorized page entries (creative, dashboards, research, reference, games)
- Desktop page with embedded state
- Access counts and timestamps

---

## Creating a Developer Account

**Script**: `scripts/jambot-create-dev.sh`
**Run as**: `sudo bash scripts/jambot-create-dev.sh <username> <domain> <github-user> [port]`

### Example
```bash
sudo bash scripts/jambot-create-dev.sh john john.jam-bot.com johndoe
```

### What It Adds (on top of client account)

#### 1. Shell Upgrade
```bash
usermod --shell /bin/bash <username>
```

#### 2. Home Directory (on volume, not root)
```
/home/<username> → symlink → /mnt/clients/<username>/home/
```
This keeps the root filesystem clean. All dev home data is on the clients volume.

#### 3. SSH Key Authentication
```
~/.ssh/authorized_keys   # 600 perms
~/.ssh/                   # 700 perms
```
After provisioning, manually add their public key:
```bash
echo 'ssh-ed25519 AAAA...' >> /home/<username>/.ssh/authorized_keys
```

#### 4. Git Setup
```bash
git config --global user.name "johndoe"
git config --global user.email "johndoe@users.noreply.github.com"
git config --global init.defaultBranch dev
```
Clones upstream OpenVoiceUI with `origin` (upstream) and `fork` (their GitHub) remotes.

#### 5. Restricted Docker Access
Creates `/etc/sudoers.d/jambot-dev-<username>`:
```
<username> ALL=(root) NOPASSWD: /usr/local/bin/jambot-docker <username> *
```

The `jambot-docker` wrapper (see Security doc) restricts:
- **Allowed containers**: only `openvoiceui-<user>` and `openclaw-<user>`
- **Allowed commands**: exec, logs, restart, stop, start, ps, inspect, compose
- **Compose paths**: only from `/mnt/clients/<user>/compose/`
- **Build contexts**: only under `/home/<user>/`
- **ps output**: filtered to their containers only (no info leak)

#### 6. Dev CLI Tool (`jb`)
Installed at `~/bin/jb`:
```bash
jb exec voiceui    # Shell into openvoiceui container
jb exec openclaw   # Shell into openclaw container
jb logs [service]  # Follow container logs
jb restart [svc]   # Restart container
jb status          # Show health + mount status
jb rebuild         # Build custom image from ~/OpenVoiceUI
jb mount           # Bind-mount source for live development
jb unmount         # Switch back to standard image
```

---

## Port Assignment

Ports are auto-assigned starting from 5001. The script checks both:
1. `ss -tlnp` — kernel-level listening ports
2. `registry.json` — claimed ports (container might be stopped)

This prevents port collision even if containers are suspended.

### Port Ranges
- **5001-5099**: OpenVoiceUI instances
- **4001-4099**: Website dev servers

---

## Post-Provisioning Steps

### 1. Add Clerk Subdomain
Go to Clerk Dashboard → Configure → Domains → Allowed Subdomains:
- Add `<username>.jam-bot.com`

### 2. Add Cloudflare DNS
Add A record: `<username>.jam-bot.com` → VPS Public IP (proxied)

### 3. Customize Agent Identity
Edit `/mnt/clients/<username>/openclaw/workspace/IDENTITY.md` with client-specific info.

### 4. Set Clerk User ID (if not provided during provisioning)
Update `ALLOWED_USER_IDS` in `/mnt/clients/<username>/compose/.env` with the client's Clerk user ID.

### 5. Connect to Shared Network (if not automatic)
```bash
sg docker -c "docker network connect jambot-shared openvoiceui-<username>"
sg docker -c "docker network connect jambot-shared openclaw-<username>"
```

---

## Permissions Reference

| Path | Perms | Owner | Why |
|------|-------|-------|-----|
| `/mnt/clients/<user>/` | 750 | `<user>:openvoiceui` | Parent directory |
| `/mnt/clients/<user>/openvoiceui/*` | 777 | `<user>:openvoiceui` | Container runs as appuser (UID 1001), host user different |
| `/mnt/clients/<user>/openvoiceui/canvas-manifest.json` | 666 | `<user>:openvoiceui` | Both container and host need write |
| `/mnt/clients/<user>/openclaw/` | recursive 1000:1000 | node:node | OpenClaw runs as node (UID 1000) |
| `/mnt/clients/<user>/compose/.env` | 640 | `<user>:openvoiceui` | Contains secrets |
| `/mnt/system/base/.platform-keys.env` | 600 | root:root | Shared API keys |

---

## Disabling a User

**Script**: `scripts/jambot-disable-user.sh`

To manually stop a user's containers without deleting data:
```bash
sg docker -c "docker compose -f /mnt/clients/<user>/compose/docker-compose.yml down"
```

Update registry.json to set `"status": "disabled"` — this prevents deployment scripts from touching them.

---

## Troubleshooting Provisioning

| Issue | Cause | Fix |
|-------|-------|-----|
| Port already in use | Collision with existing service | Use manual port: `sudo bash jambot-create-user.sh user domain.com 5025` |
| Container won't start | Missing platform keys | Check `/mnt/system/base/.platform-keys.env` exists and is readable |
| NOT_PAIRED error | Device pairing failed | Run `scripts/jambot-approve-device.sh <user>` or check `openclaw/devices/` |
| 502 Bad Gateway | Container not healthy yet | Wait 30s, check `docker logs openclaw-<user>` |
| Permission denied on uploads | Wrong ownership | `chmod 777 /mnt/clients/<user>/openvoiceui/uploads` |
