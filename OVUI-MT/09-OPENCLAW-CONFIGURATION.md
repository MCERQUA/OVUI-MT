# OpenClaw Configuration

OpenClaw is the AI agent engine that powers each client's assistant. This document covers its configuration, performance tuning, and critical settings.

---

## Configuration File

**Template**: `/mnt/system/base/templates/openclaw.json`
**Per-client**: `/mnt/clients/<user>/openclaw/openclaw.json`

The template is the **SINGLE SOURCE OF TRUTH**. Scripts MUST copy from this template (with token substitution), NEVER use inline heredocs. The template has been wrong twice due to inline copies drifting out of sync.

---

## Critical Fields (System Breaks Without These)

| Field | Value | Why |
|-------|-------|-----|
| `thinkingDefault` | `"off"` | Z.AI/GLM returns thinking-only blocks with NO visible text without this |
| `trustedProxies` | `["172.16.0.0/12", "10.0.0.0/8"]` | Required for Docker network WebSocket connections |
| `allowInsecureAuth` | `true` | Bypasses control UI auth (acceptable for internal) |
| `dangerouslyDisableDeviceAuth` | `true` | Disables WebSocket device pairing — without this, new devices get `NOT_PAIRED` forever |

---

## Agent Configuration

### Agent List
```json
{
  "agents": {
    "list": [
      {
        "name": "openvoiceui",
        "role": "Default agent with full tool access",
        "workspace": "/home/node/.openclaw/workspace"
      },
      {
        "name": "openvoiceui-fast",
        "role": "Parallel fast-lane agent for quick responses",
        "deny": ["canvas", "nodes", "browser", "gateway"]
      }
    ]
  }
}
```

### Bootstrap Settings
```json
{
  "agents": {
    "defaults": {
      "bootstrapMaxChars": 20000,
      "bootstrapTotalMaxChars": 50000,
      "memorySearchEnabled": true,
      "timeoutSeconds": 120
    }
  }
}
```

**NEVER reduce `bootstrapMaxChars`** below 20000 — the prompt size isn't what causes slowness. The prompt cache handles large system prompts once warm.

**NEVER increase `bootstrapTotalMaxChars`** above 50000 — was 150000, caused 5-minute timeouts.

---

## LLM Model Configuration

### Primary: MiniMax M2.7-highspeed
```json
{
  "models": {
    "mx": {
      "type": "provider",
      "baseUrl": "https://api.minimax.io/anthropic",
      "models": {
        "MiniMax-M2.7-highspeed": {
          "contextWindow": 204800,
          "maxOutput": 131072,
          "pricing": {
            "input": 0.3,
            "output": 1.2,
            "cacheRead": 0.06,
            "cacheWrite": 0.375
          }
        }
      }
    }
  }
}
```

### Fallback: Z.AI GLM-5-turbo
```json
{
  "models": {
    "zai": {
      "type": "provider",
      "baseUrl": "https://api.z.ai/api/anthropic",
      "models": {
        "glm-5-turbo": {
          "supportsExtendedThinking": true,
          "contextWindow": 204800,
          "maxOutput": 131072
        }
      }
    }
  }
}
```

### Model Priority Rules
- **MiniMax M2.7-highspeed = PRIMARY** — always
- **GLM-5-turbo = FALLBACK** — only when MiniMax fails
- **NEVER use GLM as primary** — different rate limits, token limits, behavior
- **NEVER use Groq for LLM** — Groq is TTS only
- **Custom provider name `mx`** (not "minimax") — bypasses `isReasoningTagProvider` text stripping bug

---

## Context Management

### Context Pruning
Trims old tool results (NOT user/assistant messages):
```json
{
  "contextPruning": {
    "mode": "cache-ttl",
    "ttl": "30m",
    "keepLastAssistants": 3,
    "softTrimRatio": 0.3,
    "hardClearRatio": 0.5
  }
}
```

### Compaction
Summarizes old conversation history:
```json
{
  "compaction": {
    "reserveTokens": 80000,
    "keepRecentTokens": 8000,
    "reserveTokensFloor": 80000,
    "memoryFlush": {
      "enabled": true,
      "softThresholdTokens": 6000
    }
  }
}
```

**`reserveTokensFloor` = minimum FREE tokens before compaction triggers.**
- `80000` → compacts when session exceeds ~124K tokens (out of 204K context)
- ByteRover pre-extracts knowledge every turn, reducing compaction loss
- After compaction: ~18K system + ~2K summary + ~8K recent = ~28K total

**NEVER use `mode: "safeguard"`** — delays compaction until 90%+ full, GLM times out first.
**NEVER set `reserveTokensFloor` below 50000** — sessions WILL bloat.

---

## Session Management

```json
{
  "session": {
    "reset": {
      "mode": "daily",
      "atHour": 4,
      "idleMinutes": 180
    }
  },
  "dm": {
    "scope": "per-channel-peer"
  },
  "maintenance": {
    "mode": "enforce",
    "pruneAfterHours": 12,
    "maxEntries": 8,
    "rotateBytes": 10485760
  }
}
```

- Daily reset at 4 AM
- Idle timeout: 3 hours
- Aggressive session pruning: max 8 entries, 12h retention
- `GATEWAY_SESSION_KEY=main` — ALL users share ONE session key name

---

## Heartbeat

**Currently DISABLED** across all containers:
```json
{
  "heartbeat": {
    "every": "0m"
  }
}
```

**CRITICAL**: `enabled` is NOT a valid heartbeat key. Using `heartbeat: { enabled: false }` causes `"Unrecognized key"` errors that block ALL config reloads.

---

## Sub-Agents

```json
{
  "subagents": {
    "maxConcurrent": 8,
    "maxSpawnDepth": 2,
    "maxChildren": 4,
    "archiveMinutes": 60,
    "executionCapSeconds": 900
  }
}
```

---

## Tool Configuration

```json
{
  "tools": {
    "deny": ["canvas", "nodes", "browser", "gateway"],
    "webSearch": {
      "maxResults": 5,
      "timeout": 30,
      "cacheMinutes": 15
    },
    "webFetch": {
      "maxChars": 50000,
      "timeout": 30,
      "cacheMinutes": 15,
      "maxRedirects": 3,
      "readability": true
    },
    "exec": {
      "timeout": 120
    },
    "loopDetection": {
      "warningThreshold": 10,
      "criticalThreshold": 20,
      "globalThreshold": 30
    }
  }
}
```

### PATH Prepend
```json
{
  "tools": {
    "exec": {
      "pathPrepend": ["/home/node/.local/bin"]
    }
  }
}
```
This puts `claude`, `z-code`, `maxcode`, `brv` on PATH inside containers.

---

## Gateway Configuration

```json
{
  "gateway": {
    "mode": "local",
    "port": 18789,
    "bind": "lan",
    "auth": {
      "mode": "token",
      "token": "${OPENCLAW_GATEWAY_TOKEN}"
    },
    "rateLimit": {
      "maxAttempts": 10,
      "windowSeconds": 60,
      "lockoutSeconds": 300
    },
    "controlUi": {
      "enabled": true,
      "path": "/openclaw-ui"
    },
    "allowedOrigins": [
      "http://localhost:*",
      "http://127.0.0.1:*",
      "https://${DOMAIN}"
    ]
  }
}
```

---

## Plugins (ByteRover)

```json
{
  "plugins": {
    "allowList": ["byterover"],
    "slots": {
      "contextEngine": "byterover"
    }
  }
}
```

ByteRover provides long-term structured memory:
- Plugin: `@byterover/byterover` v1.1.2
- CLI: `brv` v2.5.2
- Provider: Z.AI/GLM-5-turbo via `GLM_API_KEY`
- Context tree: `.brv/context-tree/` (human-readable markdown)
- `brv query` runs before each LLM call (10s timeout)
- `brv curate --detach` runs async after each turn

---

## Cron

```json
{
  "cron": {
    "enabled": true,
    "maxConcurrent": 1,
    "sessionRetentionHours": 24
  }
}
```

**NEVER use openclaw cron for monitoring/watchdog tasks.** All clients share ONE API key. Cron LLM calls eat from the same rate-limit bucket as user requests. Use host-side scripts instead.

---

## Workspace Root = Bootstrap Context

OpenClaw auto-bootstraps ALL `.md` files in the workspace root (`/home/node/.openclaw/workspace/`). Every file there is loaded into EVERY conversation turn.

**Only these files belong in workspace root:**
- TOOLS.md, SOUL.md, AGENTS.md, AGENT.md
- CLIENT.md, IDENTITY.md, USER.md
- MEMORY.md, SPEC.md, BOOTSTRAP.md

**Everything else MUST go in subdirectories:**
- `workspace/docs/` — build specs, marketing reports, plans
- `workspace/business/` — customer data
- `workspace/marketing/` — campaigns
- `workspace/strategy/` — research

Target: <50K chars total bootstrap.

---

## Performance Metrics

| State | LLM Inference Time |
|-------|-------------------|
| Warm cache, session < 30K tokens | 1.8-3 seconds |
| Warm cache, session ~80K tokens | 8-15 seconds (compaction fires) |
| Cold cache (first call after reset) | 60-80+ seconds |

---

## Common Configuration Mistakes

| Mistake | Consequence | Fix |
|---------|------------|-----|
| `skipBootstrap: true` | Agent starts with zero context | Remove the field entirely |
| `heartbeat: { enabled: false }` | Config reload blocked | Use `every: "0m"` |
| `contextTokens` on agent list item | Config rejected | Put on `agents.defaults` |
| `mode: "safeguard"` for compaction | Sessions bloat to 200K+ | Use `mode: "default"` |
| `reserveTokensFloor < 50000` | Session never compacts in time | Keep at 80000 |
| Inline openclaw.json in scripts | Drifts from template | Always copy from template |
| `.md` files in workspace root | Bootstrap bloat, slow responses | Move to subdirectories |
| `bootstrapTotalMaxChars: 150000` | 5-minute timeouts | Keep at 50000 |

---

## Verifying Configuration

Always verify the LIVE config inside the container, not just the template:
```bash
sg docker -c "docker exec openclaw-<user> cat /home/node/.openclaw/openclaw.json" | python3 -m json.tool
```

Run the doctor:
```bash
sg docker -c "docker exec openclaw-<user> openclaw doctor --fix"
```

Check health:
```bash
sg docker -c "docker exec openclaw-<user> openclaw health --json"
```
