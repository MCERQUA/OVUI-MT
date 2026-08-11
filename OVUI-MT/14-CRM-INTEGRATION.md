# Twenty CRM Integration

Twenty is an open-source CRM (Salesforce alternative) providing multi-workspace customer management for all JamBot clients.

---

## Architecture

```
crm.jam-bot.com          → Twenty server (login, API)
<user>.crm.jam-bot.com   → Per-workspace UI
```

### Containers
| Container | Memory | CPU | Purpose |
|-----------|--------|-----|---------|
| twenty-server | 1.5 GB | — | API + UI server |
| twenty-worker | 768 MB | — | Background jobs |
| twenty-db | 512 MB | — | PostgreSQL database |
| twenty-redis | 256 MB | — | Cache + queues |

### Configuration
- **Location**: `/mnt/system/base/twenty-crm/`
- **Data**: `/mnt/system/base/twenty-crm/data/` (db/ + server/ bind mounts)
- **Multi-workspace**: `IS_MULTIWORKSPACE_ENABLED=true`

---

## Tenant Isolation

- Each client gets an isolated PostgreSQL schema
- API keys are workspace-scoped
- One client's key CANNOT access another client's data (enforced at database level)
- Nginx wildcard `*.crm.jam-bot.com` routes to the correct workspace

---

## SSL (Let's Encrypt)

The CRM uses a real Let's Encrypt wildcard cert (not the self-signed one):
```
/etc/letsencrypt/live/crm.jam-bot.com/fullchain.pem
/etc/letsencrypt/live/crm.jam-bot.com/privkey.pem
```

Obtained via DNS-01 challenge with Cloudflare DNS API.
**Requires DNS-only (gray cloud) for CRM subdomain in Cloudflare.**

---

## Agent Integration

### Per-Client API Keys
Each client's OpenClaw container gets a CRM API key:
```
TWENTY_CRM_API_KEY=<workspace-scoped-key>
```
Set in docker-compose.yml environment.

### CRM Skill
Located at `/mnt/system/base/skills/crm/SKILL.md` — teaches the agent how to:
- Create/update contacts and companies
- Manage opportunities (pipeline stages)
- Create notes and tasks
- Query data via REST/GraphQL

### Canvas Integration
`crm.html` canvas page embeds `<user>.crm.jam-bot.com` in an iframe. Auto-detects username from hostname.

### API Details
- **REST**: `/rest/{object}` (people, companies, opportunities, notes, tasks)
- **GraphQL**: `/graphql`
- **Rate limit**: 100 requests/minute per workspace
- **Amount field**: `{amountMicros, currencyCode}` — divide by 1,000,000 for dollars
- **Stages**: `NEW`, `PROPOSAL`, `CLOSED_WON`, `CLOSED_LOST`

---

## Provisioning

```bash
# Add API key for a client
bash scripts/jambot-twenty-provision.sh add-key <user> <api_key>

# Check status
bash scripts/jambot-twenty-provision.sh status

# Test a client's connection
bash scripts/jambot-twenty-provision.sh test <user>

# Test all clients
bash scripts/jambot-twenty-provision.sh test-all

# List all keys
bash scripts/jambot-twenty-provision.sh list-keys
```

---

## CRM Pipeline Automations

**Script**: `scripts/jambot-crm-automations.sh`
**Cron**: Daily at 5 AM

### Automation Flows
1. **Stale Deal Detection** — alerts on opportunities idle >7 days
2. **Post-Sale Review Tasks** — creates follow-up tasks after `CLOSED_WON`
3. **Data Refresh** — syncs CRM data with social dashboard
4. **Daily Digest** — summary email of pipeline activity

### CRM Bridge
`crm-bridge.js` in social-dashboard provides:
- API helpers for Twenty REST/GraphQL
- Duplicate detection
- Lead auto-ingest from external sources
- Stale deal processing

### Communication Receivers
| Endpoint | Purpose |
|----------|---------|
| `/api/crm/call-log` | Log phone calls as CRM notes |
| `/api/crm/slack-lead` | Ingest leads from Slack |
| `/api/crm/email-log` | Log emails as CRM notes |
| `/api/crm/estimate-sync` | Move estimate → PROPOSAL stage |
| `/api/crm/invoice-close` | Move invoice → CLOSED_WON stage |

### Kanban Page
`crm-kanban.html` — live pipeline board fetching from `/social-api/api/crm/pipeline`

---

## Nginx Configuration

```nginx
# Wildcard for per-workspace UI
server {
    listen 443 ssl;
    server_name *.crm.jam-bot.com;

    ssl_certificate /etc/letsencrypt/live/crm.jam-bot.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/crm.jam-bot.com/privkey.pem;

    location / {
        proxy_pass http://localhost:3000;
        # iframe embedding allowed from jam-bot.com
        add_header Content-Security-Policy "frame-ancestors https://*.jam-bot.com" always;
        # no-cache for dynamic CRM data
        add_header Cache-Control "no-store, no-cache" always;
    }
}
```

---

## Backup

Twenty CRM data is included in the daily backup:
- Config: `/mnt/system/base/twenty-crm/docker-compose.yml` + `.env`
- Database: `/mnt/system/base/twenty-crm/data/db/`
- Server data: `/mnt/system/base/twenty-crm/data/server/`
