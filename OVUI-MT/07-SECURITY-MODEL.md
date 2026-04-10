# Security Model

This document covers all security aspects: tenant isolation, authentication, access control, API key management, and threat mitigations.

---

## Tenant Isolation Layers

### 1. Container Isolation
- Each client gets **separate Docker containers** (openclaw + openvoiceui)
- Containers run on **per-user Docker networks** (`jambot-<username>`)
- Containers cannot communicate with other users' containers
- Only shared network (`jambot-shared`) connects to shared services (TTS, skill runner)

### 2. Filesystem Isolation
- Each client's data is in `/mnt/clients/<username>/` (separate directory tree)
- Permissions: 750 on parent (owner + group only)
- Other users cannot read/write each other's directories
- Shared skills mounted **read-only** (`/mnt/system/base/skills:/mnt/shared-skills:ro`)

### 3. Network Isolation
- Per-user bridge network prevents cross-tenant traffic
- OpenClaw gateway port (18789) is **internal only** — never exposed to host
- All external access goes through nginx reverse proxy
- No direct container-to-container communication across tenants

### 4. Secret Isolation
- Each client has unique secrets (gateway token, session key, API key)
- Platform API keys are in `/mnt/system/base/.platform-keys.env` (root:600)
- Clients cannot read each other's `.env` files
- Per-client overrides in `.openclaw.env` for tenant-specific API keys

---

## Authentication

### Clerk (Frontend Auth)
- **Provider**: Clerk with Google OAuth
- **Integration**: JWT token in `__session` cookie
- **Validation**: Flask backend checks JWT against Clerk public key
- **User IDs**: `ALLOWED_USER_IDS` in `.env` restricts access per subdomain
- **Admin**: Mike's Clerk ID (`user_3AJGqe2Fgn1qD580pg6tt2ysplR`) has access to ALL domains

### OpenClaw Gateway Auth
- **Method**: Token-based WebSocket authentication
- **Token**: `OPENCLAW_GATEWAY_TOKEN` (64-char hex, unique per user)
- **Rate Limit**: 10 attempts per 60 seconds, 5-minute lockout
- **Trusted Proxies**: `172.16.0.0/12`, `10.0.0.0/8` (Docker internal networks)

### Agent API Auth
- **Method**: `X-Agent-Key` header or `AGENT_API_KEY` env var
- **Purpose**: OpenClaw agent can call Flask APIs without Clerk JWT
- **Scope**: Internal only (agent → Flask within same user's container set)

### Canvas Page Auth
- `CANVAS_REQUIRE_AUTH=true` — all canvas pages require Clerk JWT by default
- Pages can be marked `is_public: true` for anonymous access
- Admin can lock pages (`is_locked: true`) to prevent agent from changing visibility
- Agent must wait 30s after creation before making a page public

---

## API Key Management

### Tiered Key System

| Tier | File | Access | Purpose |
|------|------|--------|---------|
| Platform Keys | `.platform-keys.env` | root:600 | Shared paid API keys (Gemini, Clerk, Suno, etc.) |
| OpenClaw Keys | `.openclaw-keys.env` | root:600 | LLM provider keys (Z.AI, MiniMax, Groq) |
| Per-Client Keys | `.openclaw.env` | per-user | Client-specific overrides (e.g., their own API keys) |

### Key Injection Flow
```
docker-compose.yml:
  openclaw:
    env_file:
      - /mnt/system/base/.openclaw-keys.env    # LLM keys
      - /mnt/clients/<user>/compose/.openclaw.env  # Per-client overrides

  openvoiceui:
    env_file:
      - /mnt/system/base/.platform-keys.env    # All platform keys
      - /mnt/system/base/.openclaw-keys.env    # LLM keys
      - .env                                    # Per-user config
```

### Rules
- Platform keys are **NEVER** stored in client `.env` files
- Clients cannot access `.platform-keys.env` or `.openclaw-keys.env` directly
- Per-client `.openclaw.env` can override specific keys (e.g., bring-your-own-key)
- All keys injected at container runtime, not baked into images

---

## Developer Access Security

### Docker Wrapper (`/usr/local/bin/jambot-docker`)

The wrapper script validates ALL Docker operations by developer accounts:

#### Input Validation
1. **Username format**: `^[a-z][a-z0-9-]{1,30}$` (prevents injection)
2. **Caller verification**: Only the user matching the username can call
3. **Container allowlisting**: Only `openvoiceui-<user>` and `openclaw-<user>`
4. **Path validation**: `realpath()` prevents `../` traversal

#### Allowed Commands
```
exec, logs, restart, stop, start, ps, inspect, compose
```

#### Blocked Commands
```
run, pull, create, rm, kill, push, images, network, volume
```

#### Compose Security
- `-f <file>` path must be in `/mnt/clients/<username>/compose/`
- `--env-file` path must be in `/mnt/clients/<username>/`
- Validated with `realpath` to prevent traversal

#### `docker ps` Filtering
Output is **filtered to show only the user's containers**. Other users' containers are invisible. This prevents information leakage about tenant presence or activity.

#### Sudoers Rule
```
<username> ALL=(root) NOPASSWD: /usr/local/bin/jambot-docker <username> *
```
- NOPASSWD for usability
- First arg enforces user identity match
- Wrapper does all validation

---

## Nginx Security

### Scanner Blocking
`/etc/nginx/snippets/security-block-scanners.conf`:
- Blocks dotfiles (except `.well-known`)
- Blocks PHP probes
- Blocks common scanner targets (wp-admin, phpmyadmin, actuator, etc.)
- Blocks backup/archive files (.bak, .sql, .tar.gz, etc.)

### Headers
| Header | Value | Purpose |
|--------|-------|---------|
| Content-Security-Policy | `frame-ancestors https://*.jam-bot.com` | Prevent clickjacking |
| Cache-Control (pages) | `no-store, no-cache, must-revalidate` | Prevent stale dashboards |
| Cross-Origin-Opener-Policy | `same-origin` (games) | Prevent cross-origin window access |
| Cross-Origin-Embedder-Policy | `require-corp` (games) | Enable SharedArrayBuffer |

### X-Frame-Options
Explicitly removed (`proxy_hide_header X-Frame-Options`) to allow iframe embedding within `*.jam-bot.com` — controlled by CSP `frame-ancestors` instead.

### Rate Limiting
```nginx
limit_req_zone $binary_remote_addr zone=general:10m rate=20r/s;
```

---

## OpenClaw Security Settings

```json
{
  "gateway": {
    "auth": { "mode": "token" },
    "rateLimit": {
      "maxAttempts": 10,
      "windowSeconds": 60,
      "lockoutSeconds": 300
    },
    "trustedProxies": ["172.16.0.0/12", "10.0.0.0/8"],
    "allowedOrigins": ["http://localhost:*", "http://127.0.0.1:*", "https://<domain>"]
  },
  "allowInsecureAuth": true,
  "dangerouslyDisableDeviceAuth": true
}
```

### Why `dangerouslyDisableDeviceAuth: true`?
Without this, every new device (browser, phone, different IP) goes to `devices/pending.json` and sessions get `NOT_PAIRED` errors until manually approved. Since clients connect from various devices and locations, manual approval is not viable. The gateway token provides the authentication layer instead.

---

## CRM Tenant Isolation (Twenty)

- **Multi-workspace**: `IS_MULTIWORKSPACE_ENABLED=true`
- Each client gets isolated PostgreSQL schema
- API keys are workspace-scoped
- Nick's key cannot query Josh's schema (enforced at database level)

---

## Backup Security

- Backup destination: Hetzner Storage Box via SSH (port 23)
- SSH key authentication (no passwords)
- Backup includes API keys file — **Storage Box should have restricted access**
- Twilio SMS alerts on backup failure (uses stored credentials)

---

## Threat Model

| Threat | Mitigation |
|--------|-----------|
| Cross-tenant data access | Separate containers, networks, directories, filtered `docker ps` |
| API key exposure | Keys in root:600 files, injected at runtime, never in client .env |
| Privilege escalation (dev) | Docker wrapper validates user + container + path with realpath |
| Cross-tenant iframe | CSP `frame-ancestors` restricted to `*.jam-bot.com` |
| Scanner/bot probes | Nginx snippet blocks dotfiles, PHP, WordPress, common exploits |
| DDoS | Nginx rate limiting (20 req/s), Cloudflare proxy |
| SSL downgrade | Only TLSv1.2+ accepted |
| WebSocket hijacking | Token auth + trusted proxy validation |
| Suspended container data | Data preserved on stop, volumes are bind mounts |
| Container resource abuse | Memory + CPU limits per container |
| Session poisoning | Watchdog detects double-empty, auto-resets session |

---

## Security Checklist for New Deployments

- [ ] `.platform-keys.env` is root:600
- [ ] `.openclaw-keys.env` is root:600
- [ ] Client `.env` files are 640 (owner + group)
- [ ] Docker wrapper installed at `/usr/local/bin/jambot-docker`
- [ ] Sudoers file created for dev users
- [ ] Nginx security snippet included in all site configs
- [ ] Cloudflare SSL mode set to Full
- [ ] Rate limiting enabled in nginx.conf
- [ ] Container resource limits set
- [ ] Scanner blocking snippet included
- [ ] Wakeup fallback configured (prevents 502 info leak)
- [ ] Registry.json has correct clerk_user_ids
- [ ] ALLOWED_USER_IDS set in each client's .env
