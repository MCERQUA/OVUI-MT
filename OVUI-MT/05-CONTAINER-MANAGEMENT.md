# Container Management & Lifecycle

This document covers starting, stopping, restarting, and managing containers across the multi-tenant system.

---

## Container Naming Convention

| Container | Pattern | Example |
|-----------|---------|---------|
| AI Agent | `openclaw-<username>` | `openclaw-josh` |
| Web Frontend | `openvoiceui-<username>` | `openvoiceui-josh` |
| Dev Server | `webdev-<username>` | `webdev-josh` |
| Database | `postgres-<username>` | `postgres-josh` |

---

## Docker Compose Project Name

**CRITICAL**: Every `docker-compose.yml` MUST have `name: jambot-<username>` at the top.

Without this, Docker Compose uses the directory name as the project name. Since all users have compose files in directories called `compose/`, they all get project name "compose" and `docker compose up -d` for one user will **recreate other users' containers**.

```yaml
name: jambot-josh   # ← MUST be first line

services:
  openclaw:
    ...
  openvoiceui:
    ...
```

---

## Starting Containers

```bash
# Full startup with env file
sg docker -c "docker compose -f /mnt/clients/<user>/compose/docker-compose.yml \
  --env-file /mnt/clients/<user>/compose/.env up -d"

# Then connect to shared network (Supertonic TTS, skill runner)
sg docker -c "docker network connect jambot-shared openvoiceui-<user>"
sg docker -c "docker network connect jambot-shared openclaw-<user>"
```

**Note on `sg docker`**: The `mike` user is in the docker group, but non-login shells (like cron or scripts) don't inherit group membership. `sg docker -c "..."` provides the docker group context.

---

## Stopping Containers

```bash
sg docker -c "docker compose -f /mnt/clients/<user>/compose/docker-compose.yml down"
```

This stops AND removes containers (but preserves volumes/data since we use bind mounts).

---

## Restarting Individual Containers

```bash
# Restart openclaw only
sg docker -c "docker compose -f /mnt/clients/<user>/compose/docker-compose.yml \
  restart openclaw"

# Restart openvoiceui only
sg docker -c "docker compose -f /mnt/clients/<user>/compose/docker-compose.yml \
  restart openvoiceui"
```

After restarting, reconnect to shared network:
```bash
sg docker -c "docker network connect jambot-shared openvoiceui-<user>"
```

---

## Restarting All Clients

**Script**: `scripts/jambot-restart-all-openclaw.sh`
**Run as**: `bash scripts/jambot-restart-all-openclaw.sh`

Process:
1. Reads active clients from `registry.json`
2. Restarts openclaw first, then openvoiceui (per client)
3. Reconnects to `jambot-shared` network
4. Runs `openclaw doctor --fix` on each container
5. Verifies health

---

## Container Health Checks

Both containers have Docker health checks:

### OpenClaw
```yaml
healthcheck:
  test: ["CMD", "node", "-e", "const net=require('net');const c=net.connect(18789,'127.0.0.1',()=>{c.end();process.exit(0)});c.on('error',()=>process.exit(1))"]
  interval: 30s
  timeout: 10s
  retries: 3
  start_period: 15s
```
Checks TCP connectivity to gateway port 18789.

### OpenVoiceUI
```yaml
healthcheck:
  test: ["CMD", "python3", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:5001/health/ready', timeout=5)"]
  interval: 30s
  timeout: 10s
  retries: 3
  start_period: 20s
```
Checks HTTP health endpoint.

---

## Resource Limits

| Container | Memory | CPU | Typical Usage |
|-----------|--------|-----|---------------|
| openclaw | 2 GB | 1.0 | ~450-530 MB |
| openvoiceui | 3 GB | 0.5 | ~50-150 MB |
| webdev | 3 GB | 1.0 | ~2.5 GB (Next.js) |
| postgres | 512 MB | 0.25 | ~37 MB |
| supertonic-tts | none | none | ~371 MB |

### Setting Limits

**Script**: `scripts/jambot-set-resource-limits.sh`
**Run as**: `sudo bash scripts/jambot-set-resource-limits.sh`

Adds `mem_limit` and `cpus` to all client compose files. Idempotent (skips already-limited files).

### Live Apply (no restart)
```bash
sg docker -c "docker update --memory=2g --memory-swap=2g --cpus=1.0 openclaw-<user>"
sg docker -c "docker update --memory=3g --memory-swap=3g --cpus=0.5 openvoiceui-<user>"
```

---

## Network Topology

### Per-User Network (Isolated Bridge)
```
jambot-<username>
├── openclaw-<username>      # AI agent
├── openvoiceui-<username>   # Web frontend
├── webdev-<username>        # Dev server (optional)
└── postgres-<username>      # Database (optional)
```

### Shared Network
```
jambot-shared
├── supertonic-tts           # TTS service
├── skill-runner             # Document processing
├── openvoiceui-user1        # Connected post-startup
├── openvoiceui-user2        # Connected post-startup
├── openclaw-user1           # Connected post-startup
└── ...
```

**NEVER put `jambot-shared` as an external network in docker-compose.yml.** Docker Compose sees ALL containers on that network and tries to manage them, causing cross-project interference. Always connect manually after startup.

---

## Shared Services

### Supertonic TTS

**Script**: `scripts/jambot-supertonic.sh`

```bash
bash scripts/jambot-supertonic.sh build    # Build image (4GB model download)
bash scripts/jambot-supertonic.sh start    # Start container
bash scripts/jambot-supertonic.sh stop     # Stop container
bash scripts/jambot-supertonic.sh status   # Show health + connections
bash scripts/jambot-supertonic.sh logs     # Follow logs
```

- Singleton container on `jambot-shared` network
- Accessed by clients via `http://supertonic-tts:8765`
- Health check: HTTP GET /health every 30s
- Restart policy: `unless-stopped`
- Enabled per-client via `SUPERTONIC_API_URL` in `.env`

### Skill Runner

**Script**: `scripts/jambot-skill-runner.sh`

```bash
bash scripts/jambot-skill-runner.sh build
bash scripts/jambot-skill-runner.sh start
bash scripts/jambot-skill-runner.sh stop
bash scripts/jambot-skill-runner.sh status
bash scripts/jambot-skill-runner.sh logs
```

- Port 8900 on `jambot-shared` network
- Endpoints: `/health`, `/extract` (PDF/DOCX/XLSX/PPTX), `/analyze-csv`
- Resource limits: 1GB memory, 1.0 CPU

---

## Viewing Logs

```bash
# Single container
sg docker -c "docker logs -f openclaw-<user>"
sg docker -c "docker logs -f openvoiceui-<user>"

# Last 100 lines
sg docker -c "docker logs --tail 100 openclaw-<user>"

# Via compose
sg docker -c "docker compose -f /mnt/clients/<user>/compose/docker-compose.yml logs -f"
```

---

## Executing Commands Inside Containers

```bash
# Shell into openclaw
sg docker -c "docker exec -it openclaw-<user> bash"

# Shell into openvoiceui
sg docker -c "docker exec -it openvoiceui-<user> bash"

# Run a specific command
sg docker -c "docker exec openclaw-<user> openclaw health --json"
sg docker -c "docker exec openclaw-<user> openclaw doctor --fix"
```

---

## Container Status Overview

```bash
# All containers
sg docker -c "docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'"

# Only jambot containers
sg docker -c "docker ps --filter 'name=openclaw-' --filter 'name=openvoiceui-' --format 'table {{.Names}}\t{{.Status}}'"

# Resource usage
sg docker -c "docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}'"
```

---

## Troubleshooting

| Symptom | Likely Cause | Fix |
|---------|-------------|-----|
| Container keeps restarting | Bad config, missing env vars | Check `docker logs openclaw-<user>` |
| openvoiceui won't start | openclaw unhealthy (depends_on) | Fix openclaw first, then OVU auto-starts |
| "network not found" | Shared network doesn't exist | `sg docker -c "docker network create jambot-shared"` |
| Cross-project container recreation | Missing `name:` in compose | Add `name: jambot-<user>` as first line |
| Container can't reach Supertonic | Not on shared network | `sg docker -c "docker network connect jambot-shared openvoiceui-<user>"` |
| Resource exhaustion | Missing limits | Run `sudo bash scripts/jambot-set-resource-limits.sh` |
