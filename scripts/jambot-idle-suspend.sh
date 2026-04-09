#!/bin/bash
# jambot-idle-suspend.sh — Stop containers for idle clients to free RAM
# Cron: */5 * * * * /home/mike/MIKE-AI/scripts/jambot-idle-suspend.sh
#
# Checks last meaningful activity per client. If idle > threshold, stops
# their openclaw + openvoiceui + webdev containers. Data is untouched.
# Containers auto-start via wakeup service when client visits their domain.

set -euo pipefail

IDLE_THRESHOLD_MIN="${1:-720}"  # minutes idle before suspend (default 720 = 12 hours)
REGISTRY="/mnt/system/base/registry.json"
STATE_DIR="/mnt/system/monitoring/idle-suspend"
LOG="/home/mike/MIKE-AI/logs/jambot-idle-suspend.log"
PROTECTED="test-dev"  # never suspend these (space-separated)

mkdir -p "$STATE_DIR" "$(dirname "$LOG")"

log() { echo "$(date -Iseconds) $*" >> "$LOG"; }

# Get list of active users from registry
users=$(python3 -c "
import json
with open('$REGISTRY') as f:
    reg = json.load(f)
for u in reg['users']:
    if u.get('status') != 'disabled':
        print(u['username'])
")

for user in $users; do
    # Skip protected users
    if echo " $PROTECTED " | grep -q " $user "; then
        continue
    fi

    # Check if containers are running
    oc_running=$(sg docker -c "docker inspect -f '{{.State.Running}}' openclaw-$user 2>/dev/null" || echo "false")
    ov_running=$(sg docker -c "docker inspect -f '{{.State.Running}}' openvoiceui-$user 2>/dev/null" || echo "false")

    if [ "$oc_running" != "true" ] && [ "$ov_running" != "true" ]; then
        continue  # already suspended
    fi

    # Find last activity — check multiple signals
    # IMPORTANT: Filter out noise that runs regardless of user activity:
    #   - Docker healthchecks (GET /health/ready every 30s)
    #   - OpenClaw health-monitor restarts (stale-socket every 35min)
    #   - Slack reconnections (missing_scope, socket mode connected)
    #   - Bonjour name conflicts (periodic)
    #   - Memory date file ENOENT errors (daily cron)
    last_activity=0

    # Noise patterns to exclude (grep -v)
    # These fire continuously regardless of user activity:
    #   - Docker healthchecks: GET /health/ready (every 30s)
    #   - OpenClaw health-monitor: stale-socket restarts (every 35min)
    #   - Slack: reconnections, missing_scope errors
    #   - Bonjour: name conflict resolution
    #   - SupertonicProvider: TTS init log on each health check cycle
    #   - Memory ENOENT: daily cron tries to read today's memory file
    #   - Pong timeout: Slack websocket keepalive
    NOISE_FILTER='health/ready\|health-monitor.*restarting\|health-monitor.*stale-socket\|\[slack\]\|socket mode connected\|missing_scope\|bonjour.*conflict\|ENOENT.*memory/.*\.md\|SupertonicProvider.*API mode\|pong.*received.*timeout'

    # 1. Last meaningful openclaw log entry
    if [ "$oc_running" = "true" ]; then
        oc_last=$(sg docker -c "docker logs --tail 500 --timestamps openclaw-$user 2>&1" | grep -v "$NOISE_FILTER" | tail -1 | grep -oP '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}' || echo "")
        if [ -n "$oc_last" ]; then
            ts=$(date -d "$oc_last" +%s 2>/dev/null || echo 0)
            [ "$ts" -gt "$last_activity" ] && last_activity=$ts
        fi
    fi

    # 2. Last meaningful openvoiceui log entry
    if [ "$ov_running" = "true" ]; then
        ov_last=$(sg docker -c "docker logs --tail 500 --timestamps openvoiceui-$user 2>&1" | grep -v "$NOISE_FILTER" | tail -1 | grep -oP '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}' || echo "")
        if [ -n "$ov_last" ]; then
            ts=$(date -d "$ov_last" +%s 2>/dev/null || echo 0)
            [ "$ts" -gt "$last_activity" ] && last_activity=$ts
        fi
    fi

    # 3. Check if wakeup file exists (recently woken — give grace period)
    wake_file="$STATE_DIR/${user}.wakeup"
    if [ -f "$wake_file" ]; then
        wake_ts=$(stat -c %Y "$wake_file" 2>/dev/null || echo 0)
        [ "$wake_ts" -gt "$last_activity" ] && last_activity=$wake_ts
    fi

    now=$(date +%s)
    idle_min=$(( (now - last_activity) / 60 ))

    if [ "$idle_min" -ge "$IDLE_THRESHOLD_MIN" ]; then
        log "SUSPEND $user (idle ${idle_min}m, threshold ${IDLE_THRESHOLD_MIN}m)"

        # Capture RAM usage BEFORE stopping (docker stats won't work after)
        ram_freed=$( (sg docker -c "docker stats --no-stream --format '{{.MemUsage}}' openclaw-$user openvoiceui-$user" 2>/dev/null || true) | grep -oP '[\d.]+MiB' | awk -F'MiB' '{sum+=$1} END {printf "%.0f", sum}')

        # Stop containers (compose down stops all services in the project)
        compose_file="/mnt/clients/$user/compose/docker-compose.yml"
        if [ -f "$compose_file" ]; then
            sg docker -c "docker compose -f $compose_file down" >> "$LOG" 2>&1 || true
        fi

        # Also stop webdev containers (may be in separate compose or standalone)
        for wd in $(sg docker -c "docker ps -q --filter name=webdev-$user" 2>/dev/null); do
            sg docker -c "docker stop $wd" >> "$LOG" 2>&1 || true
        done

        # Record suspension
        echo "$now" > "$STATE_DIR/${user}.suspended"
        log "SUSPEND $user complete — containers stopped"
        [ -n "$ram_freed" ] && [ "$ram_freed" -gt 0 ] 2>/dev/null && log "SUSPEND $user freed ~${ram_freed}MB RAM"
    fi
done

# Summary: count suspended vs running
suspended=$(ls "$STATE_DIR"/*.suspended 2>/dev/null | wc -l)
running_oc=$(sg docker -c "docker ps --filter name=openclaw- --format '{{.Names}}'" 2>/dev/null | wc -l)
log "STATUS running=$running_oc suspended=$suspended threshold=${IDLE_THRESHOLD_MIN}m"
