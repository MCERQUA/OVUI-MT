# Troubleshooting Guide

Common issues, their root causes, and fixes.

---

## Container Issues

### Container Won't Start
```bash
# Check logs
sg docker -c "docker logs openclaw-<user> --tail 50"
sg docker -c "docker logs openvoiceui-<user> --tail 50"

# Check health
sg docker -c "docker inspect openclaw-<user> --format '{{.State.Health.Status}}'"
```

| Symptom | Cause | Fix |
|---------|-------|-----|
| "Unrecognized key" in openclaw logs | Bad openclaw.json | Compare with template, fix JSON |
| openvoiceui won't start | openclaw unhealthy (depends_on) | Fix openclaw first |
| "Address already in use" | Port conflict | Check `ss -tlnp \| grep <port>`, reassign |
| OOM killed | Exceeds memory limit | Increase `mem_limit` in compose |

### NOT_PAIRED Errors
```bash
# Check device state
sg docker -c "docker exec openclaw-<user> cat /home/node/.openclaw/devices/pending.json"
sg docker -c "docker exec openclaw-<user> cat /home/node/.openclaw/devices/paired.json"
```

**Fix**: Ensure `dangerouslyDisableDeviceAuth: true` in openclaw.json. If missing, add it and restart.

### Container Cross-Project Recreation
**Symptom**: Starting one user's containers recreates/stops another user's containers.
**Cause**: Missing `name: jambot-<username>` in docker-compose.yml.
**Fix**: Add `name: jambot-<username>` as the FIRST LINE of every compose file.

---

## Network Issues

### "Connection Refused" to Supertonic TTS
```bash
# Check if connected to shared network
sg docker -c "docker inspect openvoiceui-<user> --format '{{json .NetworkSettings.Networks}}'" | python3 -m json.tool | grep jambot-shared
```

**Fix**: Reconnect to shared network:
```bash
sg docker -c "docker network connect jambot-shared openvoiceui-<user>"
```

### 502 Bad Gateway
1. **Container suspended**: Wakeup service should auto-start. Check wakeup service:
   ```bash
   sudo systemctl status jambot-wakeup
   curl http://localhost:5199/status/<user>
   ```
2. **Container crashed**: Check logs, restart:
   ```bash
   sg docker -c "docker compose -f /mnt/clients/<user>/compose/docker-compose.yml up -d"
   ```
3. **Nginx misconfigured**: Test config:
   ```bash
   sudo nginx -t
   ```

---

## AI Agent Issues

### Empty Responses
**Symptom**: Agent returns no text, just empty response.
**Causes**:
1. `thinkingDefault` not set to `"off"` — GLM returns thinking-only blocks
2. Session bloated beyond compaction threshold
3. Rate limiting on LLM provider

**Fixes**:
1. Verify `thinkingDefault: "off"` in openclaw.json
2. Reset session: `curl -X POST https://<domain>/api/session/reset`
3. Check watchdog logs for session_poisoned events

### Slow Responses (>30 seconds)
**Causes**:
1. Cold cache (first call after session reset)
2. Session too large (approaching compaction threshold)
3. Workspace root has too many .md files (bootstrap bloat)

**Fixes**:
1. Wait — subsequent calls will be faster once cache warms
2. Check session token count via diagnostics
3. Move non-essential .md files to subdirectories

### Session Poisoning (Double-Empty)
**Symptom**: Agent returns empty, then empty again, enters infinite empty loop.
**Auto-fix**: Watchdog detects and resets session (every 2 min check).
**Manual fix**: `curl -X POST https://<domain>/api/session/reset`

---

## Configuration Issues

### openclaw.json Changes Not Taking Effect
```bash
# Verify the live config inside container
sg docker -c "docker exec openclaw-<user> cat /home/node/.openclaw/openclaw.json"

# Compare with template
diff <(sg docker -c "docker exec openclaw-<user> cat /home/node/.openclaw/openclaw.json") \
     /mnt/system/base/templates/openclaw.json
```

**Fix**: Config is a bind mount — changes on host are immediately visible. Restart openclaw to reload:
```bash
sg docker -c "docker compose -f /mnt/clients/<user>/compose/docker-compose.yml restart openclaw"
```

### "Unrecognized key" Errors
**Cause**: Invalid field in openclaw.json.
**Common offenders**:
- `heartbeat: { enabled: false }` → use `every: "0m"`
- `contextTokens` on agent list item → put on `agents.defaults`
- Typos in JSON keys

### Skills Not Loading
```bash
# Check if extraDirs is configured
sg docker -c "docker exec openclaw-<user> cat /home/node/.openclaw/openclaw.json" | grep extraDirs

# Check if mount exists
sg docker -c "docker exec openclaw-<user> ls /mnt/shared-skills/"
```

---

## Permission Issues

### Permission Denied on Uploads
```bash
ls -la /mnt/clients/<user>/openvoiceui/uploads/
# Should be 777

# Fix
chmod 777 /mnt/clients/<user>/openvoiceui/uploads/
```

### OpenClaw Can't Write to Workspace
```bash
ls -la /mnt/clients/<user>/openclaw/
# Should be owned by 1000:1000 (node user inside container)

# Fix
chown -R 1000:1000 /mnt/clients/<user>/openclaw/
```

### Canvas Manifest Permission Denied
```bash
ls -la /mnt/clients/<user>/openvoiceui/canvas-manifest.json
# Should be 666

# Fix
chmod 666 /mnt/clients/<user>/openvoiceui/canvas-manifest.json
```

---

## Monitoring Issues

### Session Monitor Not Running
```bash
sudo systemctl status jambot-session-monitor
sudo systemctl restart jambot-session-monitor
# Check logs
tail -f /mnt/system/monitoring/monitor.log
```

### Wakeup Service Not Working
```bash
sudo systemctl status jambot-wakeup
curl http://localhost:5199/health

# Test wakeup
curl http://localhost:5199/wakeup/<user>
```

### Dashboard Data Not Updating
Check cron jobs:
```bash
crontab -l | grep monitor
# Should show jambot-monitor-data.py running every minute
```

---

## Rate Limiting Issues

### LLM Rate Limits
**NEVER restart containers to "fix" rate limits.** OpenClaw has native cooldown:
- 60s → 5min → 25min → 1hr cap
- Restarting RESETS the cooldown timer, causing immediate retries
- With multiple containers, this creates a cascading stampede

**Fix**: Wait for cooldown to expire naturally.

### API Rate Limits
- MiniMax: Check provider-specific limits
- Z.AI: Subscription-based, less likely to rate limit
- Suno: Per-song limits

---

## Disk Space Issues

```bash
# Check volume usage
df -h /mnt/system /mnt/clients

# Find large files
du -sh /mnt/clients/*/openvoiceui/uploads/ | sort -rh | head

# Docker disk usage
sg docker -c "docker system df"
```

**Common space consumers**:
- Docker images: ~15 GB total
- Client uploads: varies
- Session JSONL files: can grow large (events)
- Docker logs: limited by daemon.json (10m × 3 files)

---

## Recovery Commands Cheat Sheet

```bash
# Reset a single user's session
curl -X POST https://<domain>/api/session/reset

# Restart a user's containers
sg docker -c "docker compose -f /mnt/clients/<user>/compose/docker-compose.yml down"
sg docker -c "docker compose -f /mnt/clients/<user>/compose/docker-compose.yml up -d"
sg docker -c "docker network connect jambot-shared openvoiceui-<user>"

# Run doctor on openclaw
sg docker -c "docker exec openclaw-<user> openclaw doctor --fix"

# Check all container health
sg docker -c "docker ps --format 'table {{.Names}}\t{{.Status}}'"

# Force wake a suspended user
curl http://localhost:5199/wakeup/<user>

# Regenerate dashboard data
python3 scripts/jambot-monitor-data.py

# Run health monitor manually
bash scripts/jambot-health-monitor.sh
```
