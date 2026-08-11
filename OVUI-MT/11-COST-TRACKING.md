# Cost Tracking & Usage Analytics

---

## Cost Tracking Script

**Script**: `scripts/jambot-usage-costs.py` (186 lines)
**Cron**: Hourly (`0 * * * *`)
**Output**: `/mnt/system/monitoring/usage-costs.json`

### Data Sources

1. **Session JSONL files** — each client's openclaw sessions contain per-call cost data
   - Path: `/mnt/clients/<user>/openclaw/agents/openvoiceui/sessions/*.jsonl`
   - Each line with a `"cost"` key is extracted and aggregated
2. **Suno music metadata** — tracks generated songs
   - Path: `/mnt/clients/<user>/openvoiceui/generated_music/generated_metadata.json`
3. **Registry** — client list with domains and ports
   - Path: `/mnt/system/base/registry.json`

### What's Calculated

**Per Client:**
- `total_cost` — sum of all LLM API costs
- `total_tokens` — sum of input + output + cache tokens
- `cache_hit_rate` — `(cache_tokens / total_tokens) * 100%`
- `messages_count` — total API messages
- `suno_songs` — generated music tracks
- `suno_cost` — songs * $0.06 per song
- Per-model breakdown (e.g., "anthropic/claude-3-5-sonnet": {cost, tokens})
- Daily aggregation: cost, tokens, messages per day

**Platform Summary:**
- `total_llm_cost` — sum across all clients
- `total_suno_songs` / `total_suno_cost`
- `total_tokens` / `total_messages` / `total_clients`
- `infrastructure_monthly` — hardcoded monthly costs
- Daily platform-wide aggregation

### Infrastructure Costs (Hardcoded Monthly)

| Item | Monthly Cost |
|------|-------------|
| Hetzner VPS (CX42) | $29.00 |
| Hetzner Volumes (2x 50GB) | $8.80 |
| Z.AI Subscription | $49.00 |
| Cloudflare | $0.00 (free tier) |
| Clerk | $0.00 (free tier) |
| Neon PostgreSQL | $0.00 (free tier) |
| **Total** | **$86.80** |

### Output Structure
```json
{
  "generated_at": "2026-04-09T20:30:02Z",
  "platform": {
    "total_llm_cost": 125.82,
    "total_suno_songs": 210,
    "total_suno_cost": 12.60,
    "total_tokens": 1467788085,
    "total_messages": 19300,
    "total_clients": 18,
    "infrastructure_monthly": 86.80,
    "daily": {
      "2026-04-01": {"cost": 0.29, "tokens": 1681577, "messages": 46},
      "2026-04-02": {"cost": 0.15, "tokens": 800000, "messages": 22}
    }
  },
  "infrastructure": {
    "hetzner_vps": {"name": "CX42", "monthly": 29.00},
    "hetzner_volumes": {"count": 2, "monthly": 8.80},
    "zai_subscription": {"monthly": 49.00}
  },
  "clients": {
    "test-dev": {
      "total_cost": 45.20,
      "total_tokens": 500000000,
      "messages_count": 5000,
      "cache_hit_rate": 72.5,
      "suno_songs": 50,
      "suno_cost": 3.00,
      "models": {
        "mx/MiniMax-M2.7-highspeed": {"cost": 40.00, "tokens": 450000000},
        "zai/glm-5-turbo": {"cost": 5.20, "tokens": 50000000}
      },
      "daily": { ... }
    }
  }
}
```

---

## Cost Dashboard (Canvas Page)

The monitoring dashboard displays cost data from `usage-costs.json`:
- Per-client cost breakdown
- Daily cost trends
- Token usage by model
- Infrastructure cost summary
- Suno music generation tracking

Data refreshes hourly via cron.

---

## Understanding Token Costs

### MiniMax M2.7-highspeed (Primary)
| Token Type | Cost per 1M tokens |
|------------|-------------------|
| Input | $0.30 |
| Output | $1.20 |
| Cache Read | $0.06 |
| Cache Write | $0.375 |

### Z.AI GLM-5-turbo (Fallback)
Free tier via subscription ($49/month flat).

### Suno Music Generation
$0.06 per song (tracked via generated_metadata.json).

---

## Cost Optimization Strategies

1. **Idle Suspension** — suspended containers make zero API calls
2. **Cache Optimization** — MiniMax cache reads are 5x cheaper than input
3. **Bootstrap Limiting** — `bootstrapTotalMaxChars: 50000` reduces per-turn input
4. **Compaction** — keeps sessions lean, reducing redundant context
5. **Disable Heartbeat** — `every: "0m"` prevents wasted polling calls
6. **No Cron LLM** — host scripts for monitoring, not openclaw cron
7. **Session Reset** — daily 4 AM reset clears accumulated context
8. **ByteRover** — pre-extracts knowledge, reducing compaction loss

---

## Per-Client Cost Visibility

Each client's agent has access to cost data via the social dashboard API:
```
GET http://172.17.0.1:6350/api/seo/costs?tenant=<username>
```

This allows agents to report usage to clients when asked.
