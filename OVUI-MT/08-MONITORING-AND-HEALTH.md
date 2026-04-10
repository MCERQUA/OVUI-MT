# Monitoring & Health Systems

This document covers all monitoring, health checking, anomaly detection, and auto-recovery systems.

---

## Monitoring Stack Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                    MONITORING LAYER                               │
│                                                                   │
│  ┌──────────────────┐  ┌──────────────────┐  ┌───────────────┐  │
│  │ Session Monitor   │  │ Health Monitor    │  │ Watchdog      │  │
│  │ (systemd, 24/7)  │  │ (cron, 5 min)    │  │ (cron, 2 min) │  │
│  │                   │  │                   │  │               │  │
│  │ Tails ALL logs    │  │ Container status  │  │ Session poison│  │
│  │ Parses events     │  │ NOT_PAIRED fix    │  │ Double-empty  │  │
│  │ Detects anomalies │  │ HTTP health       │  │ Timeout spiral│  │
│  │ Generates reports │  │ TOOLS.md size     │  │ Auto-reset    │  │
│  └────────┬─────────┘  │ Auto-recovery     │  └───────┬───────┘  │
│           │             └──────────┬────────┘          │          │
│           ▼                        ▼                   ▼          │
│  ┌─────────────────────────────────────────────────────────────┐ │
│  │              /mnt/system/monitoring/                          │ │
│  │  events/<client>.jsonl   sessions/<client>/   reports/       │ │
│  │  alerts/                  idle-suspend/       watchdog/      │ │
│  │  heartbeat/               usage-costs.json                   │ │
│  └─────────────────────────────────────────────────────────────┘ │
│                                                                   │
│  ┌──────────────────┐  ┌──────────────────┐  ┌───────────────┐  │
│  │ Monitor Data      │  │ Container Status  │  │ Usage Costs   │  │
│  │ (cron, 1 min)    │  │ (cron, 1 min)    │  │ (cron, 1 hr)  │  │
│  │                   │  │                   │  │               │  │
│  │ Generates JSON    │  │ Docker stats      │  │ Token counting│  │
│  │ for dashboard     │  │ for dashboard     │  │ Cost per user │  │
│  └──────────────────┘  └──────────────────┘  └───────────────┘  │
│                                                                   │
│  ┌──────────────────┐  ┌──────────────────┐                     │
│  │ Idle Suspend      │  │ Wakeup Service   │                     │
│  │ (cron, 5 min)    │  │ (systemd, 5199)  │                     │
│  │                   │  │                   │                     │
│  │ Detect idle >12h  │  │ Auto-start on    │                     │
│  │ Stop containers   │  │ first request    │                     │
│  └──────────────────┘  └──────────────────┘                     │
└─────────────────────────────────────────────────────────────────┘
```

---

## 1. Session Monitor (Continuous)

**Script**: `scripts/jambot-session-monitor.py` (1,028 lines)
**Wrapper**: `scripts/jambot-session-monitor.sh`
**Service**: `jambot-session-monitor` (systemd)

### What It Does
- Tails Docker logs from ALL openclaw and openvoiceui containers
- Parses 60+ event patterns from log lines
- Tracks per-client session state (messages, responses, errors, hangs)
- Writes real-time event streams as JSONL
- Detects anomalies (hangs >60s, double-empty, gateway failures)
- Generates hourly reports and daily summaries
- Auto-clears resolved alerts

### Event Types Tracked (60+)
| Category | Events |
|----------|--------|
| Session | `call_start`, `call_end`, `conversation_request`, `session_recovery` |
| Performance | `llm_inference`, `tts_timing`, `context_timing`, `empty_response` |
| Errors | `gateway_error`, `double_empty`, `session_poisoned`, `zai_fallback_fail` |
| Tools | `tool_start`, `tool_result` (with key=value details) |
| Network | `gateway_start`, `ws_connect_attempt`, `ws_connect_failed` |
| Lifecycle | `startup`, `sigterm`, `claw_sigterm` |

### Output Files
```
/mnt/system/monitoring/
├── events/<client>.jsonl      # Real-time event stream per client
├── sessions/<client>/*.json   # Completed session summaries
├── reports/YYYY-MM-DD.json    # Daily cross-client reports
├── reports/YYYY-MM-DD-summary.md
└── alerts/*.json              # Active alerts (auto-cleared)
```

### Session Summary Structure
```json
{
  "session_id": "session_1774022079410_gjs5vu",
  "started_at": "2026-03-20T15:54:38Z",
  "duration_seconds": 474.0,
  "messages_sent": 9,
  "responses_received": 9,
  "gateway_failures": 0,
  "errors": [{"ts": "...", "type": "stt_error"}],
  "hangs": [],
  "avg_llm_ms": 10534,
  "avg_tts_ms": 6127,
  "event_count": 100,
  "events": [...]
}
```

### Management
```bash
sudo bash scripts/jambot-session-monitor.sh install    # Create service
sudo bash scripts/jambot-session-monitor.sh start      # Start
sudo bash scripts/jambot-session-monitor.sh stop       # Stop
sudo bash scripts/jambot-session-monitor.sh status     # Status + alerts + counts
sudo bash scripts/jambot-session-monitor.sh logs       # Tail monitor logs
sudo bash scripts/jambot-session-monitor.sh report     # Generate on-demand report
sudo bash scripts/jambot-session-monitor.sh alerts     # Show active alerts
sudo bash scripts/jambot-session-monitor.sh sessions <user>  # Recent sessions
sudo bash scripts/jambot-session-monitor.sh events <user>    # Tail live events
```

---

## 2. Health Monitor (Every 5 Minutes)

**Script**: `scripts/jambot-health-monitor.sh` (340 lines)
**Cron**: `*/5 * * * *`

### Checks Performed
1. **Container Status** — openclaw and openvoiceui running
2. **NOT_PAIRED Errors** — auto-fixes via device scope correction + pending device approval + restart
3. **TOOLS.md Size** — alerts if >20KB (bootstrap truncation risk)
4. **HTTP Health** — calls `/health/ready` on each container
5. **AI Response Activity** — checks for LLM inference in last 15 min (if active sessions)

### Auto-Recovery Actions
| Issue | Recovery |
|-------|----------|
| Container down | Restart via docker compose |
| NOT_PAIRED | Fix scopes → approve devices → restart (skips if active conversation) |
| TOOLS.md >20KB | SMS alert via Twilio |
| HTTP health failure | SMS alert |
| No AI responses despite active WebSocket | SMS alert |

### Protected Users
- Idle-suspended users are skipped (checked via `.suspended` marker)
- Active conversations are protected from mid-session restarts (10-minute window)

---

## 3. Watchdog (Every 2 Minutes)

**Script**: `scripts/jambot-watchdog.sh` (260 lines)
**Cron**: `*/2 * * * *`

### Triggers
1. **Session Poisoned (double_empty)** → Session reset via `/api/session/reset`
   - Uses OVU API endpoint, NOT container restart
   - Preserves conversation context
   - 10-minute cooldown between resets
2. **Compaction Failures** → Container restart (only if no active conversation)
3. **Stale Alerts** → Auto-expire `slow_llm` alerts after 24h

### What Was Removed (2026-03-16)
Rate limit and timeout triggers were **removed** because:
- OpenClaw 2026.3.13 has native auth-profile cooldown (60s → 5min → 25min → 1hr cap)
- Restarting containers RESETS the cooldown timer, causing retries
- With 13 containers, synchronized restarts caused cascading stampede

---

## 4. Session Watchdog (Continuous)

**Script**: `scripts/jambot-session-watchdog.sh` (167 lines)
**Service**: `jambot-session-watchdog` (systemd)

### Detection
- Scans for "embedded run timeout" patterns in container logs
- Threshold: 3+ consecutive timeouts in 10-minute window

### Recovery Strategies
1. **Primary**: `openclaw acp --reset-session` (official API)
2. **Fallback**: Delete session JSONL file directly (openclaw creates fresh one)
3. **Full restart**: If `.restart-openclaw.flag` file detected — clears session + restart both + reconnect shared network

---

## 5. Idle Suspension (Every 5 Minutes)

**Script**: `scripts/jambot-idle-suspend.sh` (121 lines)
**Cron**: `*/5 * * * *`

### How It Works
1. Checks last meaningful activity across all container logs for each client
2. **Noise filtering**: Excludes Docker healthchecks, Slack reconnects, Bonjour, memory ENOENT
3. If idle > 720 minutes (12 hours), runs `docker compose down`
4. Also stops webdev containers if present
5. Creates `.suspended` marker file

### State Files
```
/mnt/system/monitoring/idle-suspend/
├── <user>.suspended    # Marker: containers are down
├── <user>.wakeup       # Grace period after wakeup (prevents re-suspend)
```

### Protected Users
- `test-dev` is NEVER suspended

### RAM Savings
Each suspended client frees ~470MB (openclaw ~450MB + openvoiceui ~50MB).

---

## 6. Wakeup Service (Continuous, Port 5199)

**Script**: `scripts/jambot-wakeup-service.py` (386 lines)
**Service**: `jambot-wakeup` (systemd)

### Endpoints
| Method | Path | Purpose |
|--------|------|---------|
| GET | `/wakeup/<username>` | Start containers, return loading page |
| GET | `/status/<username>` | JSON: running, starting, openclaw, openvoiceui |
| POST | `/update/<username>` | Recreate containers with latest image |
| GET | `/health` | Service health |

### Flow
1. Nginx gets 502 from suspended container
2. `wakeup-fallback.conf` rewrites to `/wakeup/<username>`
3. Wakeup service starts containers via docker compose
4. Returns HTML loading page with auto-refresh JavaScript
5. Fixes device scopes, reconnects shared network
6. Removes `.suspended` marker
7. Next browser refresh hits the real app (~50s cold start)

### Duplicate Prevention
In-memory lock tracking prevents simultaneous startup of same user.

---

## 7. Monitor Data Generator (Every 1 Minute)

**Script**: `scripts/jambot-monitor-data.py` (322 lines)
**Cron**: `* * * * *`

Generates 4 JSON files for the live-monitor dashboard:

| File | Content |
|------|---------|
| `monitor-clients.json` | Per-client status, last activity, call state, recent events |
| `monitor-events.json` | Top 500 events today across all clients |
| `monitor-containers.json` | Docker container state |
| `monitor-summary.json` | Aggregated stats (total events, type counts, token estimates) |

Output: `/mnt/clients/test-dev/openvoiceui/canvas-pages/_data/`

---

## 8. Container Status (Every 1 Minute)

**Script**: `scripts/jambot-update-container-status.sh` (34 lines)
**Cron**: `* * * * *` (runs twice with 30s sleep between)

Output: JSON with all container names, states, client mapping.

---

## Alert Types

### High Priority
| Alert ID | Trigger | Action |
|----------|---------|--------|
| `down-oc-<user>` | openclaw container won't start | Auto-restart + SMS |
| `down-ov-<user>` | openvoiceui container won't start | Auto-restart + SMS |
| `paired-<user>` | NOT_PAIRED persists after fixes | SMS |
| `http-<user>` | HTTP health endpoint failing | SMS |
| `stale-<user>` | Requests without responses | SMS |

### Medium Priority
| Alert ID | Trigger | Action |
|----------|---------|--------|
| `toolsmd-<user>` | TOOLS.md exceeds 20KB | SMS |
| Session poisoned | Double-empty response | Auto-reset (no SMS) |

### Low Priority
| Alert ID | Trigger | Action |
|----------|---------|--------|
| `slow_llm` | LLM inference >30 seconds | Log only, auto-expire 24h |

---

## Cron Job Summary

```crontab
# Session monitoring
*/5 * * * * bash scripts/jambot-health-monitor.sh >> logs/health-monitor.log 2>&1
*/2 * * * * bash scripts/jambot-watchdog.sh >> logs/watchdog.log 2>&1
*/5 * * * * bash scripts/jambot-idle-suspend.sh >> logs/idle-suspend.log 2>&1

# Dashboard data
* * * * * python3 scripts/jambot-monitor-data.py >> logs/monitor-data.log 2>&1
* * * * * bash scripts/jambot-update-container-status.sh >> logs/container-status.log 2>&1

# Cost tracking
0 * * * * python3 scripts/jambot-usage-costs.py >> logs/usage-costs.log 2>&1

# Backup & snapshots
0 3 * * * bash scripts/jambot-backup.sh >> logs/backup.log 2>&1
15 4 * * * bash scripts/jambot-init-agent-repos.sh >> logs/agent-repos.log 2>&1
```

---

## Systemd Services

```bash
# Session monitor
sudo systemctl status jambot-session-monitor
sudo systemctl restart jambot-session-monitor

# Wakeup service
sudo systemctl status jambot-wakeup
sudo systemctl restart jambot-wakeup

# SysOps API
sudo systemctl status jambot-sysops
sudo systemctl restart jambot-sysops
```

---

## SysOps API (Port 5198)

**Script**: `scripts/jambot-sysops-api.py` (315 lines)
**Service**: `jambot-sysops` (systemd, binds 127.0.0.1 only)

Provides a REST API for the admin dashboard to trigger jobs, view logs, and manage containers.

### Endpoints
| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health` | Service health |
| GET | `/jobs` | List all jobs with status |
| GET | `/log/<job_id>?lines=50` | Last N lines of job log |
| GET | `/container/<name>` | Container inspect + stats |
| GET | `/container/<name>/logs?lines=30` | Container logs |
| POST | `/trigger/<job_id>` | Run job in background |
| POST | `/toggle/<job_id>` | Enable/disable cron job |
| POST | `/container/<name>/restart` | Restart container |

### Available Jobs
`nightly-report`, `backup`, `agent-snapshots`, `container-status`, `watchdog`, `health-monitor`, `game-catalog`, `idle-suspend`, `usage-costs`, `src-call-processor`

---

## Monitoring Directory Structure

```
/mnt/system/monitoring/
├── events/                    # JSONL per client (can grow large)
│   ├── test-dev.jsonl
│   ├── josh.jsonl
│   └── ...
├── sessions/                  # Completed session summaries
│   ├── test-dev/
│   │   └── 2026-03-20T15-54-38.json
│   └── josh/
├── reports/                   # Daily cross-client reports
│   ├── 2026-04-09.json
│   └── 2026-04-09-summary.md
├── alerts/                    # Active alert files (auto-cleared)
├── idle-suspend/              # Suspension state markers
├── watchdog/                  # Watchdog state (last restart, last reset)
├── heartbeat/                 # Job execution timestamps
├── devsite-watcher/           # DevSite watcher state
├── provision-service/         # Provisioning service state
├── monitor.log                # Session monitor service log
└── usage-costs.json           # Latest cost aggregation
```
