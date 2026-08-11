# Template Reference

Complete reference of all configuration templates used in the multi-tenant system.

---

## Template Location

All templates live at `/mnt/system/base/templates/` (symlinked from `jambot/templates/` in the MIKE-AI repo).

---

## docker-compose.yml

The core orchestration template. Variables substituted by `jambot-create-user.sh`:

```yaml
name: jambot-${USERNAME}

services:

  openclaw:
    image: jambot/openclaw:latest
    container_name: openclaw-${USERNAME}
    restart: unless-stopped
    mem_limit: 2g
    cpus: 1.0
    env_file:
      - /mnt/system/base/.openclaw-keys.env
      - /mnt/clients/${USERNAME}/compose/.openclaw.env
    environment:
      - OPENCLAW_GATEWAY_TOKEN=${OPENCLAW_GATEWAY_TOKEN}
      - OPENCLAW_CONFIG_PATH=/home/node/.openclaw/openclaw.json
      - OPENCLAW_STATE_DIR=/home/node/.openclaw
      - NODE_ENV=production
      - OPENCLAW_WS_DELTA_THROTTLE_MS=20
      - TWENTY_CRM_API_KEY=${TWENTY_CRM_API_KEY:-}
      - OPENCLAW_ALLOW_INSECURE_PRIVATE_WS=1
      - PUPPETEER_EXECUTABLE_PATH=/opt/browsers/puppeteer/chrome-headless-shell/linux-146.0.7680.31/chrome-headless-shell-linux64/chrome-headless-shell
    volumes:
      - /mnt/clients/${USERNAME}/openclaw:/home/node/.openclaw
      - /mnt/system/base/skills:/mnt/shared-skills:ro
      - /mnt/system/base/skills:/home/node/.claude/skills:ro
      - /mnt/system/base/templates:/mnt/system-templates:ro
      - /mnt/clients/${USERNAME}/openvoiceui/canvas-pages:/app/runtime/canvas-pages
      - /mnt/clients/${USERNAME}/openvoiceui/canvas-pages:/home/node/.openclaw/workspace/canvas-pages
    networks:
      - jambot-${USERNAME}
    healthcheck:
      test: ["CMD", "node", "-e", "const net=require('net');const c=net.connect(18789,'127.0.0.1',()=>{c.end();process.exit(0)});c.on('error',()=>process.exit(1))"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 15s

  openvoiceui:
    image: jambot/openvoiceui:latest
    container_name: openvoiceui-${USERNAME}
    restart: unless-stopped
    mem_limit: 3g
    cpus: 0.5
    env_file:
      - /mnt/system/base/.platform-keys.env
      - /mnt/system/base/.openclaw-keys.env
      - .env
    ports:
      - "${OVU_PORT}:5001"
    environment:
      - CLAWDBOT_GATEWAY_URL=ws://openclaw:18789
    volumes:
      - /mnt/clients/${USERNAME}/openvoiceui/canvas-pages:/app/runtime/canvas-pages
      - /mnt/clients/${USERNAME}/openvoiceui/canvas-manifest.json:/app/runtime/canvas-manifest.json
      - /mnt/clients/${USERNAME}/openvoiceui/transcripts:/app/runtime/transcripts
      - /mnt/clients/${USERNAME}/openvoiceui/known_faces:/app/runtime/known_faces
      - /mnt/clients/${USERNAME}/openvoiceui/music:/app/runtime/music
      - /mnt/clients/${USERNAME}/openvoiceui/generated_music:/app/runtime/generated_music
      - /mnt/clients/${USERNAME}/openvoiceui/uploads:/app/runtime/uploads
      - /mnt/clients/${USERNAME}/openvoiceui/voice-clones:/app/runtime/voice-clones
      - /mnt/clients/${USERNAME}/openvoiceui/icons:/app/runtime/icons
      - /mnt/clients/${USERNAME}/openvoiceui/bighead:/app/runtime/bighead
      - /mnt/clients/${USERNAME}/openvoiceui/profiles:/app/runtime/profiles
      - /mnt/clients/${USERNAME}/openvoiceui/issue-reports:/app/runtime/issue-reports
      - /mnt/clients/${USERNAME}/openvoiceui/plugins:/app/plugins
      - /mnt/system/base/plugin-catalog:/app/plugin-catalog:ro
      - /mnt/system/base/icons/lucide:/mnt/system/base/icons/lucide:ro
      - /mnt/clients/${USERNAME}/openclaw/openclaw.json:/app/runtime/openclaw.json
      - /mnt/clients/${USERNAME}/openclaw/workspace:/app/runtime/workspace/Agent
      - /mnt/clients/${USERNAME}/openclaw/workspace/Websites:/app/runtime/workspace/Websites:ro
      - /mnt/clients/${USERNAME}/openvoiceui/uploads:/app/runtime/workspace/Uploads:ro
      - /mnt/clients/${USERNAME}/openvoiceui/canvas-pages:/app/runtime/workspace/Canvas:ro
      - /mnt/clients/${USERNAME}/openvoiceui/music:/app/runtime/workspace/Music:ro
      - /mnt/clients/${USERNAME}/openvoiceui/generated_music:/app/runtime/workspace/AI-Music:ro
      - /mnt/clients/${USERNAME}/openvoiceui/transcripts:/app/runtime/workspace/Transcripts:ro
      - /mnt/clients/${USERNAME}/openvoiceui/voice-clones:/app/runtime/workspace/Voice-Clones:ro
      - /mnt/clients/${USERNAME}/openvoiceui/icons:/app/runtime/workspace/Icons:ro
    depends_on:
      openclaw:
        condition: service_healthy
    networks:
      - jambot-${USERNAME}
    healthcheck:
      test: ["CMD", "python3", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:5001/health/ready', timeout=5)"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 20s

networks:
  jambot-${USERNAME}:
    name: jambot-${USERNAME}
# NOTE: Supertonic shared network is connected AFTER container startup
# via: docker network connect jambot-shared openvoiceui-${USERNAME}
```

### Key Volume Mounts Explained

| Host Path | Container Path | Purpose |
|-----------|---------------|---------|
| `openclaw/` | `/home/node/.openclaw` | Agent workspace, config, sessions |
| `skills/` | `/mnt/shared-skills:ro` | Shared skills (read-only) |
| `skills/` | `/home/node/.claude/skills:ro` | Same skills for Claude Code CLI |
| `templates/` | `/mnt/system-templates:ro` | Config templates (read-only) |
| `canvas-pages/` | `/app/runtime/canvas-pages` | Canvas pages (both containers) |
| `canvas-pages/` | `/home/node/.openclaw/workspace/canvas-pages` | Agent writes canvas here too |
| `workspace/` | `/app/runtime/workspace/Agent` | Plugin lore deployment |
| Various OVU dirs | `/app/runtime/workspace/*:ro` | Read-only workspace views |

---

## .env Template

```env
PORT=5001
DOMAIN=${DOMAIN}
SECRET_KEY=${SECRET_KEY}
CLAWDBOT_GATEWAY_URL=ws://openclaw:18789
CLAWDBOT_AUTH_TOKEN=${OPENCLAW_GATEWAY_TOKEN}
CLAWDBOT_CLIENT_ID=openvoiceui
GATEWAY_SESSION_KEY=${SESSION_KEY}
OPENCLAW_GATEWAY_TOKEN=${OPENCLAW_GATEWAY_TOKEN}
##SUPERTONIC## SUPERTONIC_API_URL=http://supertonic-tts:8765
ALLOWED_USER_IDS=${ALLOWED_USER_IDS}
CORS_ORIGINS=https://${DOMAIN}
RATELIMIT_DEFAULT=200/minute
CLIENT_NAME=${CLIENT_NAME}
CANVAS_REQUIRE_AUTH=true
AGENT_API_KEY=${AGENT_API_KEY}
DEVSITE_MAP={}
```

### Variables Substituted at Provisioning
| Variable | Source |
|----------|--------|
| `${DOMAIN}` | CLI argument |
| `${SECRET_KEY}` | Generated (64 hex chars) |
| `${OPENCLAW_GATEWAY_TOKEN}` | Generated (64 hex chars) |
| `${SESSION_KEY}` | Hardcoded "main" |
| `${ALLOWED_USER_IDS}` | Clerk ID + admin ID |
| `${CLIENT_NAME}` | Capitalized username |
| `${AGENT_API_KEY}` | Generated (64 hex chars) |

### Supertonic Activation
The `##SUPERTONIC##` prefix is a comment marker. If Supertonic is detected during provisioning, the script removes the marker to uncomment the line.

---

## nginx.conf Template

```nginx
server {
    listen 80;
    server_name ${DOMAIN};
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    server_name ${DOMAIN};
    ssl_certificate /etc/nginx/ssl/jam-bot.crt;
    ssl_certificate_key /etc/nginx/ssl/jam-bot.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;

    location /pages/ {
        # No-cache headers for live dashboards
        proxy_pass http://127.0.0.1:${OVU_PORT}/pages/;
        add_header Cache-Control "no-store, no-cache, must-revalidate" always;
    }

    location / {
        proxy_pass http://127.0.0.1:${OVU_PORT};
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 300s;
    }

    client_max_body_size 100M;
}
```

### Variables Substituted
| Variable | Source |
|----------|--------|
| `${DOMAIN}` | CLI argument |
| `${OVU_PORT}` | Auto-assigned or manual |

---

## openclaw.json Template

See `09-OPENCLAW-CONFIGURATION.md` for the full template with all settings explained.

### Variables Substituted
| Variable | Source |
|----------|--------|
| `${OPENCLAW_GATEWAY_TOKEN}` | Generated per user |
| `${DOMAIN}` | CLI argument |

---

## Agent Workspace Templates

Files copied to `/mnt/clients/<user>/openclaw/workspace/` on first provisioning (never overwritten):

| File | Purpose |
|------|---------|
| `TOOLS.md` | Agent tool instructions (what tools available, how to use) |
| `SOUL.md` | Agent personality and behavior |
| `IDENTITY.md` | Client-specific identity (customized post-provision) |
| `USER.md` | User profile information |
| `MEMORY.md` | Agent memory index |
| `AGENTS.md` | Sub-agent definitions |
| `HEARTBEAT.md` | Heartbeat behavior instructions |
| `NIGHTLY-REFLECTION.md` | Daily reflection routine |
| `DEPARTMENTS.md` | Business department structure |

---

## Business Data Templates

Located at `jambot/templates/business/`:

| File | Purpose |
|------|---------|
| `config.json` | Company info, technician roster, hours, workflows |
| `customers.json` | Customer database (starts empty) |
| `estimates.json` | Estimate records (starts empty) |
| `jobs.json` | Job tracking (starts empty) |
| `reviews.json` | Review summary with platform tracking |
| `financials.json` | Daily/monthly financial summaries |
| `metrics.json` | KPI snapshots |

---

## Dev Override Template

`docker-compose.dev-override.yml` — for developer source mounting:
```yaml
services:
  openvoiceui:
    volumes:
      - /home/${USERNAME}/OpenVoiceUI/app:/app/app
      - /home/${USERNAME}/OpenVoiceUI/static:/app/static
      - /home/${USERNAME}/OpenVoiceUI/templates:/app/templates
```

This allows devs to edit source locally and see changes live (via `jb mount`).
