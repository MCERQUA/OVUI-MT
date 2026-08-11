# OpenVoiceUI Multi-Tenant Architecture Overview

## What This System Is

OpenVoiceUI (OVU) Multi-Tenant is a platform that hosts autonomous AI agents for multiple clients on a single VPS. Each client gets their own AI assistant accessible at `<username>.jam-bot.com`, complete with voice interaction, canvas dashboards, website dev servers, CRM integration, and a full suite of AI tools.

**This is NOT a public website.** It is a browser-based terminal UI where each client connects to their own AI-powered environment on a shared VPS.

---

## System Diagram

```
                    ┌──────────────────────────────────────────────┐
                    │              CLOUDFLARE                       │
                    │  DNS: *.jam-bot.com → VPS Public IP          │
                    │  SSL: Full mode (CF handles public cert)     │
                    └────────────────────┬─────────────────────────┘
                                         │
                    ┌────────────────────▼─────────────────────────┐
                    │              NGINX (Port 443)                 │
                    │  Self-signed wildcard *.jam-bot.com           │
                    │  Per-user vhost configs                       │
                    │  WebSocket proxy, 100MB upload limit          │
                    │  Wakeup fallback for suspended containers     │
                    │  Scanner blocking snippet                     │
                    └────────┬──────────┬──────────┬───────────────┘
                             │          │          │
              ┌──────────────▼──┐  ┌────▼────┐  ┌─▼──────────────┐
              │  Client Sites    │  │ Dev Sites│  │ System Services│
              │  :5001-5099      │  │ :4001-99 │  │ :5198 SysOps   │
              │  user.jam-bot.com│  │ dev-user │  │ :5199 Wakeup   │
              └────────┬────────┘  └────┬─────┘  │ :6350 Social   │
                       │                │         │ :3000 CRM      │
                       │                │         └────────────────┘
          ┌────────────▼────────────────▼──────────────────────────┐
          │                    DOCKER ENGINE                        │
          │  Data root: /mnt/system/docker                         │
          │                                                        │
          │  ┌─────────────────────────────────────────────┐       │
          │  │  PER-CLIENT CONTAINER SET                    │       │
          │  │                                              │       │
          │  │  ┌─────────────────┐  ┌──────────────────┐  │       │
          │  │  │  openclaw-user   │  │ openvoiceui-user │  │       │
          │  │  │  (AI Agent)      │  │ (Flask Frontend) │  │       │
          │  │  │  Port: 18789     │◄─│ Port: 5001       │  │       │
          │  │  │  2GB RAM / 1 CPU │  │ 3GB RAM / 0.5CPU │  │       │
          │  │  └─────────────────┘  └──────────────────┘  │       │
          │  │                                              │       │
          │  │  Network: jambot-<user> (isolated bridge)    │       │
          │  └─────────────────────────────────────────────┘       │
          │                                                        │
          │  ┌─────────────────────────────────────────────┐       │
          │  │  SHARED SERVICES (jambot-shared network)     │       │
          │  │                                              │       │
          │  │  ┌──────────────┐  ┌───────────────────┐    │       │
          │  │  │ supertonic-tts│  │ skill-runner      │    │       │
          │  │  │ Port: 8765   │  │ Port: 8900        │    │       │
          │  │  │ TTS Engine   │  │ PDF/Doc/CSV proc  │    │       │
          │  │  └──────────────┘  └───────────────────┘    │       │
          │  └─────────────────────────────────────────────┘       │
          │                                                        │
          │  ┌─────────────────────────────────────────────┐       │
          │  │  OPTIONAL PER-CLIENT                         │       │
          │  │  webdev-<user>  (Node.js dev server, :4001+) │       │
          │  │  postgres-<user> (DB for websites, 512MB)    │       │
          │  └─────────────────────────────────────────────┘       │
          └────────────────────────────────────────────────────────┘

          ┌────────────────────────────────────────────────────────┐
          │                   HETZNER VOLUMES                       │
          │                                                        │
          │  /mnt/system (50GB)           /mnt/clients (50GB)      │
          │  ├── base/                    ├── <user>/               │
          │  │   ├── OpenVoiceUI/         │   ├── compose/          │
          │  │   ├── openclaw/            │   ├── openclaw/         │
          │  │   ├── skills/ (74 shared)  │   │   └── workspace/    │
          │  │   ├── templates/           │   ├── openvoiceui/      │
          │  │   ├── .platform-keys.env   │   │   ├── canvas-pages/ │
          │  │   └── registry.json        │   │   ├── uploads/      │
          │  ├── docker/                  │   │   └── music/        │
          │  └── monitoring/              │   └── home/ (devs only) │
          └────────────────────────────────────────────────────────┘
```

---

## Component Summary

### Per-Client (2 containers minimum)

| Component | Container | Image | Purpose | Resources |
|-----------|-----------|-------|---------|-----------|
| AI Agent Gateway | `openclaw-<user>` | `jambot/openclaw:latest` | AI reasoning, tool execution, voice processing | 2GB RAM, 1 CPU |
| Web Frontend | `openvoiceui-<user>` | `jambot/openvoiceui:latest` | Flask UI, canvas pages, file uploads, voice I/O | 3GB RAM, 0.5 CPU |
| Dev Server (optional) | `webdev-<user>` | `jambot/webdev:latest` | Hot-reload Node.js website dev | 3GB RAM, 1 CPU |
| Database (optional) | `postgres-<user>` | `postgres:16` | Website database (Prisma/Next.js) | 512MB RAM, 0.25 CPU |

### Shared Services (1 instance, all clients)

| Service | Container/Process | Port | Purpose |
|---------|-------------------|------|---------|
| Supertonic TTS | `supertonic-tts` | 8765 | Text-to-speech for voice responses |
| Skill Runner | `skill-runner` | 8900 | PDF/DOCX/CSV extraction sandbox |
| Social Dashboard | systemd service | 6350 | Blog research, SEO topical maps, social scheduling |
| SysOps API | systemd service | 5198 | Job triggers, container management, log access |
| Wakeup Service | systemd service | 5199 | Auto-start suspended containers |
| Twenty CRM | Docker stack | 3000 | Multi-workspace CRM |

### Host-Level Services

| Service | Type | Frequency | Purpose |
|---------|------|-----------|---------|
| Session Monitor | systemd | continuous | Tail logs, track events, detect anomalies |
| Health Monitor | cron | every 5 min | Container health, auto-recovery |
| Watchdog | cron | every 2 min | Session poisoning detection, reset |
| Idle Suspend | cron | every 5 min | Suspend inactive clients (>12h) |
| Monitor Data | cron | every 1 min | Generate dashboard JSON |
| Usage Costs | cron | every 1 hour | Aggregate cost data per client |
| Backup | cron | daily 3 AM | Rsync to Hetzner Storage Box |
| Agent Snapshots | cron | daily 4:15 AM | Git snapshot agent files |

---

## Data Flow

### Voice Conversation Flow
```
User Browser → HTTPS → Nginx → OpenVoiceUI (Flask)
                                     │
                         ┌───────────┴───────────┐
                         │                       │
                    WebSocket                  REST API
                    (voice stream)         (canvas, uploads)
                         │
                         ▼
                    OpenClaw Gateway
                    (AI Agent Engine)
                         │
              ┌──────────┼──────────┐
              │          │          │
         LLM API    Tool Exec   TTS Engine
      (MiniMax/Z.AI) (bash/web) (Supertonic)
              │          │          │
              └──────────┼──────────┘
                         │
                         ▼
                    Response back via
                    WebSocket → Browser
```

### Authentication Flow
```
User visits <user>.jam-bot.com
        │
        ▼
    Clerk OAuth (Google Sign-In)
        │
        ▼
    JWT token in __session cookie
        │
        ▼
    Flask validates JWT + checks ALLOWED_USER_IDS
        │
        ▼
    Load tenant data from /mnt/clients/<user>/
```

---

## Key Design Decisions

1. **One VPS, Many Tenants**: Cost-effective ($87/month infrastructure) — each client adds ~3.5GB RAM
2. **Container Isolation**: Separate Docker networks per client prevent cross-tenant access
3. **Shared Skills**: 74 skills mounted read-only into all containers from a single source
4. **Idle Suspension**: Containers suspended after 12h idle, auto-wake on first request (~50s cold start)
5. **Platform Keys**: API keys injected at runtime, never stored in client .env files
6. **Self-Signed SSL**: Cloudflare handles public TLS; origin uses self-signed wildcard
7. **Volume-Based Storage**: All data on Hetzner block storage volumes (not root filesystem)
8. **Registry-Driven**: Central `registry.json` is source of truth for all tenant metadata

---

## Port Map

| Range | Purpose | Assignment |
|-------|---------|------------|
| 5001-5099 | OpenVoiceUI (per-client) | Auto-assigned, starting 5001 |
| 4001-4099 | Website dev servers | Auto-assigned, starting 4001 |
| 18789 | OpenClaw gateway (internal) | Same for all, Docker-internal only |
| 8765 | Supertonic TTS (internal) | Singleton, jambot-shared network |
| 8900 | Skill Runner (internal) | Singleton, jambot-shared network |
| 5198 | SysOps API | localhost only, nginx proxied |
| 5199 | Wakeup Service | localhost only, nginx proxied |
| 6350 | Social Dashboard | localhost, nginx proxied |
| 3000 | Twenty CRM | localhost, nginx proxied |

---

## Technology Stack

| Layer | Technology |
|-------|-----------|
| VPS | Hetzner Cloud CX42 (8 vCPU, 16GB RAM) |
| OS | Ubuntu 24.04 LTS |
| Container Runtime | Docker CE + Compose v2 |
| Reverse Proxy | Nginx 1.24 |
| CDN/DNS | Cloudflare (Full SSL mode) |
| Auth | Clerk (Google OAuth) |
| AI Agent | OpenClaw 2026.3.24 |
| Primary LLM | MiniMax M2.7-highspeed |
| Fallback LLM | Z.AI GLM-5-turbo |
| TTS | Supertonic (local), Groq Orpheus (cloud) |
| Frontend | Flask (Python 3.12) |
| CRM | Twenty (open-source Salesforce alternative) |
| Database | Neon PostgreSQL (social), PostgreSQL 16 (per-client websites) |
| Memory | ByteRover context engine (per-agent long-term memory) |
| Storage | Hetzner Block Storage (2x 50GB volumes) |
| Backup | Hetzner Storage Box (1TB, rsync + SSH) |
| Monitoring | Custom Python/Bash + systemd services |
