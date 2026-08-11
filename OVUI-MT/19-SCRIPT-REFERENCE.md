# Script Reference

Complete reference of all provisioning, management, and monitoring scripts.

---

## Core Provisioning

| Script | Usage | Purpose |
|--------|-------|---------|
| `jambot-volume-setup.sh` | `sudo bash` | Mount Hetzner volumes, create directory structure |
| `jambot-docker-install.sh` | `sudo bash` | Install Docker CE, set data root to `/mnt/system/docker` |
| `jambot-build-images.sh` | `bash [--supertonic]` | Build all Docker images from local source |
| `jambot-build-webdev.sh` | `bash` | Build `jambot/webdev:latest` image |
| `jambot-create-user.sh` | `sudo bash <user> <domain> [port] [clerk_id]` | Full client provision |
| `jambot-create-dev.sh` | `sudo bash <user> <domain> <github_user> [port]` | Upgrade to developer account |

### Build Order (Fresh Server)
```
1. jambot-volume-setup.sh
2. jambot-docker-install.sh
3. jambot-build-images.sh
4. jambot-supertonic.sh start
5. jambot-create-user.sh test-dev test-dev.jam-bot.com
```

---

## Container Lifecycle

| Script | Usage | Purpose |
|--------|-------|---------|
| `jambot-restart-all-openclaw.sh` | `bash` | Restart all clients (openclaw + OVU) |
| `jambot-deploy-ovu.sh` | `bash` | Rebuild + rolling deploy OVU to all clients |
| `jambot-upgrade-openclaw.sh` | `bash <version\|latest\|--check\|--rollback>` | Upgrade OpenClaw with test + rollback |
| `jambot-set-resource-limits.sh` | `sudo bash` | Add mem/cpu limits to all compose files |
| `jambot-reconnect-shared.sh` | `bash` | Reconnect all containers to jambot-shared |

---

## Shared Services

| Script | Usage | Purpose |
|--------|-------|---------|
| `jambot-supertonic.sh` | `bash <build\|start\|stop\|status\|logs>` | Manage Supertonic TTS |
| `jambot-skill-runner.sh` | `bash <build\|start\|stop\|status\|logs>` | Manage Skill Runner |
| `jambot-social-dashboard.sh` | `sudo bash <install\|start\|stop\|restart\|status\|logs>` | Social Dashboard API |

---

## Website Management

| Script | Usage | Purpose |
|--------|-------|---------|
| `jambot-add-website.sh` | `sudo bash <user> <source> [opts]` | Add website to client |
| `jambot-switch-devsite.sh` | `bash <user> <project>` | Switch active website (no sudo) |
| `jambot-switch-website.sh` | `sudo bash <user> <project> [opts]` | Legacy: static builds + port switching |
| `jambot-devsite-watcher.sh` | `bash <status\|install\|remove>` | Manage devsite watcher service |
| `jambot-setup-client-websites.sh` | `bash` | Bulk website setup from GitHub |

---

## Monitoring & Health

| Script | Usage | Purpose |
|--------|-------|---------|
| `jambot-session-monitor.sh` | `bash <install\|start\|stop\|status\|report\|alerts\|sessions\|events>` | Session monitoring service |
| `jambot-session-monitor.py` | systemd service | Real-time log parsing daemon |
| `jambot-health-monitor.sh` | `bash` (cron 5min) | Container health + auto-recovery |
| `jambot-health-check.sh` | `bash` (cron 10min) | Lightweight health check |
| `jambot-watchdog.sh` | `bash` (cron 2min) | Session poisoning detection |
| `jambot-session-watchdog.sh` | systemd service | Timeout spiral detection |
| `jambot-monitor-data.py` | `python3` (cron 1min) | Generate dashboard JSON |
| `jambot-update-container-status.sh` | `bash` (cron 1min) | Docker status JSON |

---

## Resource Management

| Script | Usage | Purpose |
|--------|-------|---------|
| `jambot-idle-suspend.sh` | `bash` (cron 5min) | Suspend idle clients (>12h) |
| `jambot-wakeup-service.py` | systemd service (port 5199) | Auto-start suspended containers |
| `jambot-idle-setup.sh` | `sudo bash` | Install idle suspension system |
| `expand-swap.sh` | `sudo bash` | Create 16GB swap on volume |

---

## Cost & Analytics

| Script | Usage | Purpose |
|--------|-------|---------|
| `jambot-usage-costs.py` | `python3` (cron 1hr) | Aggregate usage costs per client |
| `jambot-sysops-api.py` | systemd service (port 5198) | System ops REST API |

---

## Skills & Configuration

| Script | Usage | Purpose |
|--------|-------|---------|
| `jambot-update-skills.sh` | `bash [--clean] [user]` | Sync shared skills to clients |
| `jambot-sync-client-configs.sh` | `sudo bash [user]` | Sync compose/env to match template |
| `jambot-per-client-openclaw-env.sh` | `bash` | Setup per-client env overrides |

---

## Backup & Recovery

| Script | Usage | Purpose |
|--------|-------|---------|
| `jambot-backup.sh` | `bash [--status\|--restore\|--test-sms]` | Full backup to Storage Box |
| `jambot-init-agent-repos.sh` | `bash [user]` (cron daily 4:15am) | Git snapshot agent files |

---

## CRM

| Script | Usage | Purpose |
|--------|-------|---------|
| `jambot-twenty-provision.sh` | `bash <status\|add-key\|list-keys\|test\|test-all>` | Manage CRM workspaces |
| `jambot-crm-automations.sh` | `bash [action] [tenant]` (cron daily 5am) | Pipeline automations |
| `deploy-crm-pipeline.sh` | `sudo bash` | Full CRM pipeline deployment |

---

## Security

| Script | Usage | Purpose |
|--------|-------|---------|
| `jambot-docker-wrapper.sh` | installed to `/usr/local/bin/jambot-docker` | Restricted Docker access for devs |
| `jambot-security-fix.sh` | `sudo bash` | Apply security patches |

---

## SEO Platform

| Script | Usage | Purpose |
|--------|-------|---------|
| `jambot-deploy-seo-platform.sh` | `bash` | Deploy SEO dashboard |
| `jambot-seo-snapshots.sh` | `bash` | Capture SEO snapshots |
| `jambot-seo-refresh.sh` | `bash` | Refresh SEO data |
| `jambot-seo-firewall.sh` | `bash` | SEO platform firewall rules |
| `jambot-seo-proxy-lockdown.sh` | `bash` | Lock down SEO proxy |

---

## System Operations

| Script | Usage | Purpose |
|--------|-------|---------|
| `jambot-sysops-setup.sh` | `sudo bash` | Install sysops services |
| `jambot-system-ops-status.sh` | `bash` | Report sysops status |
| `jambot-dashboard-setup.sh` | `sudo bash <install\|start\|stop\|restart\|status\|logs\|collect>` | Admin dashboard |
| `jambot-provision-service.py` | systemd service (port 5200) | Plugin container provisioning |

---

## Migration & One-Time

| Script | Status | Purpose |
|--------|--------|---------|
| `jambot-migrate-containerd.sh` | DONE | Move containerd to volume |
| `jambot-migrate-platform-keys.sh` | DONE | Split shared → platform keys |
| `jambot-add-social-api-proxy.sh` | DONE | Add /social-api/ to all nginx |
| `jambot-setup-twenty-nginx.sh` | DONE | Wildcard CRM nginx |
