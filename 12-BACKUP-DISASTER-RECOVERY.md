# Backup & Disaster Recovery

---

## Backup System

**Script**: `scripts/jambot-backup.sh`
**Cron**: Daily at 3:00 AM (`0 3 * * *`)
**Destination**: Hetzner Storage Box (1TB, BX11)
**Transport**: rsync over SSH (port 23)

### Connection
```
Host: u556647@u556647.your-storagebox.de
Port: 23
Auth: SSH key
Path: ./jambot/daily/<TIMESTAMP>/
```

### Backup Tiers

| Tier | Priority | What | Size (approx) |
|------|----------|------|----------------|
| 1 | Critical | `.platform-keys.env`, `registry.json`, Docker config, templates | <1 MB |
| 2 | High | `/mnt/clients/` (all tenant data) | 5-20 GB |
| 3 | High | Shared skills, OpenClaw, OpenVoiceUI source, Twenty CRM | 2-5 GB |
| 4 | Medium | Nginx configs + SSL certs | <10 MB |
| 5 | Medium | MIKE-AI scripts and docs | <100 MB |
| 6 | Low | Claude Code memory + skills | <50 MB |
| 7 | Low | System configs (containerd, docker wrapper, sudoers, SSH) | <10 MB |

### Retention Policy

| Period | Kept | Description |
|--------|------|-------------|
| Daily | 7 | Last 7 days of backups |
| Weekly | 4 | Sunday snapshots, last 4 weeks |
| Monthly | 6 | 1st of month, last 6 months |

### SMS Alerts

On critical backup failure, Twilio sends SMS:
```
Source: TWILIO_FROM_NUMBER
To: Admin phone number
Message: "[JamBot Backup] CRITICAL: Tier 1 backup failed at <timestamp>"
```

Requires `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` in `.platform-keys.env`.

### Usage
```bash
bash scripts/jambot-backup.sh              # Run full backup
bash scripts/jambot-backup.sh --status     # Show backup status
bash scripts/jambot-backup.sh --restore    # Show restore instructions
bash scripts/jambot-backup.sh --test-sms   # Test SMS alerts
```

---

## Restore Procedures

### Restore Single User
```bash
# 1. Find latest backup
ssh -p 23 u556647@u556647.your-storagebox.de ls jambot/daily/

# 2. Restore user data
rsync -avz -e 'ssh -p 23' \
  u556647@u556647.your-storagebox.de:jambot/daily/<TIMESTAMP>/clients/<username>/ \
  /mnt/clients/<username>/

# 3. Fix permissions
sudo chown -R <username>:openvoiceui /mnt/clients/<username>/
chmod 777 /mnt/clients/<username>/openvoiceui/*
chown -R 1000:1000 /mnt/clients/<username>/openclaw/

# 4. Restart containers
sg docker -c "docker compose -f /mnt/clients/<username>/compose/docker-compose.yml up -d"
sg docker -c "docker network connect jambot-shared openvoiceui-<username>"
```

### Restore All Users
```bash
# 1. Restore entire clients volume
rsync -avz -e 'ssh -p 23' \
  u556647@u556647.your-storagebox.de:jambot/daily/<TIMESTAMP>/clients/ \
  /mnt/clients/

# 2. Fix permissions for all users (iterate registry)
for user in $(jq -r '.[].username' /mnt/system/base/registry.json); do
  sudo chown -R $user:openvoiceui /mnt/clients/$user/
  chmod 777 /mnt/clients/$user/openvoiceui/*
  chown -R 1000:1000 /mnt/clients/$user/openclaw/
done

# 3. Restart all containers
bash scripts/jambot-restart-all-openclaw.sh
```

### Restore System Configuration
```bash
# Platform keys
rsync -avz -e 'ssh -p 23' \
  u556647@u556647.your-storagebox.de:jambot/daily/<TIMESTAMP>/system/.platform-keys.env \
  /mnt/system/base/.platform-keys.env
sudo chmod 600 /mnt/system/base/.platform-keys.env

# Registry
rsync -avz -e 'ssh -p 23' \
  u556647@u556647.your-storagebox.de:jambot/daily/<TIMESTAMP>/system/registry.json \
  /mnt/system/base/registry.json

# Docker daemon config
rsync -avz -e 'ssh -p 23' \
  u556647@u556647.your-storagebox.de:jambot/daily/<TIMESTAMP>/system/daemon.json \
  /etc/docker/daemon.json
sudo systemctl restart docker
```

### Restore Nginx
```bash
rsync -avz -e 'ssh -p 23' \
  u556647@u556647.your-storagebox.de:jambot/daily/<TIMESTAMP>/nginx/ \
  /etc/nginx/
sudo nginx -t && sudo systemctl reload nginx
```

### Full Server Rebuild
```bash
# 1. Provision new Hetzner VPS
# 2. Attach same volumes (or restore from backup)
# 3. Run infrastructure setup
sudo bash scripts/jambot-volume-setup.sh
sudo bash scripts/jambot-docker-install.sh
sudo bash scripts/expand-swap.sh

# 4. Restore system data
rsync -avz -e 'ssh -p 23' \
  u556647@u556647.your-storagebox.de:jambot/daily/<TIMESTAMP>/system/ \
  /mnt/system/base/

# 5. Restore client data
rsync -avz -e 'ssh -p 23' \
  u556647@u556647.your-storagebox.de:jambot/daily/<TIMESTAMP>/clients/ \
  /mnt/clients/

# 6. Build Docker images
bash scripts/jambot-build-images.sh

# 7. Restore nginx
# (see above)

# 8. Install system services
sudo bash scripts/jambot-session-monitor.sh install
sudo bash scripts/jambot-idle-setup.sh
sudo bash scripts/jambot-sysops-setup.sh

# 9. Start all containers
bash scripts/jambot-restart-all-openclaw.sh

# 10. Start shared services
bash scripts/jambot-supertonic.sh start
bash scripts/jambot-skill-runner.sh start

# 11. Install cron jobs
crontab -e  # Restore from backup
```

---

## Agent File Version Control

**Script**: `scripts/jambot-init-agent-repos.sh`
**Cron**: Daily at 4:15 AM (`15 4 * * *`)

### What's Tracked (per-client git repos)
```
/mnt/clients/<user>/openclaw/workspace/.git
├── TOOLS.md, SOUL.md, IDENTITY.md, USER.md
├── MEMORY.md, AGENTS.md, HEARTBEAT.md
├── openclaw.json
├── memory/ (agent memory files)
├── business/, marketing/, strategy/
└── compose-env.txt (redacted copy of .env)
```

### What's NOT Tracked
- Projects with own git repos (Websites/)
- `skills/` (shared, read-only)
- Canvas pages (too large, binary content)
- Binaries, caches, node_modules

### Usage
```bash
bash scripts/jambot-init-agent-repos.sh              # Snapshot all clients
bash scripts/jambot-init-agent-repos.sh <username>    # Snapshot one client
```

### Why Both Backup AND Git?
- **Backup** = full data recovery (binary files, uploads, music, everything)
- **Git** = agent identity/memory history (see exactly what changed, when, diff-friendly)

---

## Backup Verification

After running a backup:
```bash
# Check latest backup timestamp
bash scripts/jambot-backup.sh --status

# Verify critical files exist on storage box
ssh -p 23 u556647@u556647.your-storagebox.de ls -la jambot/daily/latest/system/.platform-keys.env
ssh -p 23 u556647@u556647.your-storagebox.de ls -la jambot/daily/latest/system/registry.json
ssh -p 23 u556647@u556647.your-storagebox.de du -sh jambot/daily/latest/clients/
```
