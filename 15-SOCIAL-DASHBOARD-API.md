# Social Dashboard API

A Node.js Express server providing content management, SEO tools, and blog research pipeline for all clients.

---

## Service Details

| Property | Value |
|----------|-------|
| Service | `jambot-social-dashboard` (systemd) |
| Port | 6350 (internal), 6351 (SSL standalone) |
| Server | `/mnt/system/base/social-dashboard/jambot-server/server.js` |
| Runtime | Node.js (ESM) |
| Database | Neon PostgreSQL (connection string in `.platform-keys.env`) |

### Management
```bash
sudo bash scripts/jambot-social-dashboard.sh install    # Install + systemd
sudo bash scripts/jambot-social-dashboard.sh start
sudo bash scripts/jambot-social-dashboard.sh stop
sudo bash scripts/jambot-social-dashboard.sh restart
sudo bash scripts/jambot-social-dashboard.sh status
sudo bash scripts/jambot-social-dashboard.sh logs
```

### Health Check
```bash
curl -s http://localhost:6350/health
```

---

## Three Core Systems

### 1. Social Media (Neon PostgreSQL)
- Post scheduling and publishing
- Content calendar management
- Platform analytics (Instagram, Facebook, Twitter, LinkedIn)
- OneUp integration for scheduling

### 2. Website SEO (Filesystem-Based)
- Topical maps: organized keyword clusters per client
- Content pipeline: research → outline → draft → publish
- SEO snapshots: periodic ranking data captures
- DataForSEO API integration for keyword/SERP data

### 3. Blog Research Pipeline (z-code Spawn)
- 10-phase autonomous article workflow
- Spawns `z-code` CLI inside `openclaw-<tenant>` container
- Phases: topic research → keyword analysis → competitor review → outline → draft → optimize → publish
- `docker exec` into container for execution

---

## Tenant Resolution

Every request identifies the tenant via:
1. `X-Tenant` header (set by nginx proxy)
2. `?tenant=` query parameter

Per-tenant data paths on filesystem:
```
/mnt/clients/<tenant>/openclaw/workspace/ai/knowledge/  # SEO topical maps
/mnt/clients/<tenant>/openclaw/workspace/marketing/      # Blog content
```

---

## Nginx Integration

Each client's nginx config includes:
```nginx
location /social-api/ {
    proxy_pass http://127.0.0.1:6350/;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Tenant <username>;
}
```

Agents access via: `http://172.17.0.1:6350/api/...` (Docker host IP, not through nginx)

---

## Key Endpoints

### Content Management
| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/api/content/posts` | GET/POST | List/create blog posts |
| `/api/content/calendar` | GET | Content calendar |
| `/api/content/pipeline` | GET | Content pipeline status |

### SEO
| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/api/seo/topical-map` | GET/POST | Topical map CRUD |
| `/api/seo/keywords` | GET | Keyword data |
| `/api/seo/projects` | GET/POST | SEO project management |
| `/api/seo/projects/batch` | POST | Batch add projects |
| `/api/seo/costs` | GET | Usage costs per tenant |

### CRM Pipeline
| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/api/crm/pipeline` | GET | Pipeline overview |
| `/api/crm/digest` | GET | Daily digest |
| `/api/crm/stale-deals` | GET | Stale opportunity alerts |
| `/api/crm/call-log` | POST | Log phone call |
| `/api/crm/slack-lead` | POST | Ingest Slack lead |
| `/api/crm/email-log` | POST | Log email |
| `/api/crm/estimate-sync` | POST | Sync estimate to pipeline |
| `/api/crm/invoice-close` | POST | Close deal on invoice |

### Research
| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/api/research/trigger` | POST | Start blog research pipeline |
| `/api/research/status` | GET | Pipeline status |

---

## Environment Variables

Required in `.platform-keys.env`:
```
DATABASE_URL=postgresql://user:pass@host/db    # Neon PostgreSQL
GEMINI_API_KEY=...                              # Title optimization (optional)
```

---

## Skill Integration

Skill deployed to all clients: `/mnt/system/base/skills/social-dashboard/SKILL.md`

Agent skill API base URL: `http://172.17.0.1:6350/api/seo`
(**NOT** `openvoiceui:5001/social-api/` — Flask doesn't proxy to this)
