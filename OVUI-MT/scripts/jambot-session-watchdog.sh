#!/bin/bash
# jambot-session-watchdog.sh
# Monitors openclaw containers for timeout spirals and resets the main session
# without restarting the container.
#
# How it works:
#   1. Every CHECK_INTERVAL seconds, scans logs of all running openclaw-* containers
#   2. Counts "embedded run timeout" lines in the past WINDOW_MINUTES
#   3. If count >= THRESHOLD, the main session JSONL is deleted
#   4. Openclaw creates a fresh session on the next request
#
# Session reset vs container restart:
#   Reset: clears conversation history only. Workspace, heartbeat, and agent
#          identity files are untouched. Agent resumes with clean context.
#   Restart: clears everything, requires shared-network reconnect.
#
# Install: sudo bash scripts/install-service.sh (or copy systemd unit manually)

set -euo pipefail

THRESHOLD=3            # consecutive timeouts to trigger reset
WINDOW_MINUTES=10      # look-back window for timeout detection
CHECK_INTERVAL=30      # seconds between checks
LOG_FILE="/home/mike/MIKE-AI/logs/jambot-session-watchdog.log"
SESSIONS_PATH="/home/node/.openclaw/agents/openvoiceui/sessions"
SESSIONS_JSON="$SESSIONS_PATH/sessions.json"

mkdir -p "$(dirname "$LOG_FILE")"

log() {
    echo "$(date -u '+%Y-%m-%dT%H:%M:%SZ') $*"
}

# Reset the main session for a given openclaw container.
# Deletes the JSONL file — openclaw will create a fresh one on next request.
reset_session() {
    local container="$1"
    local username="${container#openclaw-}"

    local tokens
    tokens=$(sg docker -c "docker exec $container python3 -c \"
import json
try:
    with open('$SESSIONS_JSON') as f:
        d = json.load(f)
    print(d.get('agent:openvoiceui:main', {}).get('totalTokens', 0))
except:
    print(0)
\"" 2>/dev/null || echo 0)

    log "INFO [$username] Resetting main session — ${tokens} tokens"

    # Strategy 1: official reset via openclaw acp --reset-session (resets in-memory state)
    if sg docker -c "docker exec $container timeout 3 openclaw acp --reset-session --session agent:openvoiceui:main" 2>/dev/null; then
        log "INFO [$username] Session reset via openclaw acp --reset-session"
    else
        log "WARN [$username] acp reset failed — falling back to JSONL deletion"

        # Strategy 2: delete the session JSONL (openclaw creates fresh one on next request)
        local session_file
        session_file=$(sg docker -c "docker exec $container python3 -c \"
import json
try:
    with open('$SESSIONS_JSON') as f:
        d = json.load(f)
    print(d.get('agent:openvoiceui:main', {}).get('sessionFile', ''))
except:
    print('')
\"" 2>/dev/null)

        if [ -n "$session_file" ]; then
            sg docker -c "docker exec $container rm -f '$session_file'" 2>/dev/null && \
                log "INFO [$username] Session JSONL deleted — fresh session on next request" || \
                log "ERROR [$username] Both reset strategies failed"
        else
            log "ERROR [$username] Could not find session file"
        fi
    fi
}

CLIENTS_DIR="/mnt/clients"

# Full restart: clear session file on host, restart both containers, reconnect shared network.
# Used when session state is unrecoverably poisoned (double-empty responses).
full_restart() {
    local username="$1"
    log "INFO [$username] Starting full restart (session clear + container restart)"

    # Clear the session JSONL file directly on the host volume
    local sessions_dir="$CLIENTS_DIR/$username/openclaw/agents/openvoiceui/sessions"
    if [ -d "$sessions_dir" ] && [ -f "$sessions_dir/sessions.json" ]; then
        local main_sid
        main_sid=$(python3 -c "
import json
try:
    data = json.load(open('$sessions_dir/sessions.json'))
    for key, val in data.items():
        if 'main' in key:
            print(val.get('sessionId', ''))
            break
except: pass
" 2>/dev/null || true)
        if [ -n "$main_sid" ] && [ -f "$sessions_dir/$main_sid.jsonl" ]; then
            head -1 "$sessions_dir/$main_sid.jsonl" > "$sessions_dir/$main_sid.jsonl.tmp"
            mv "$sessions_dir/$main_sid.jsonl.tmp" "$sessions_dir/$main_sid.jsonl"
            chown 1000:1000 "$sessions_dir/$main_sid.jsonl"
            log "INFO [$username] Truncated session transcript $main_sid"
        fi
    fi

    # Restart openclaw
    if sg docker -c "docker restart openclaw-$username" >> "$LOG_FILE" 2>&1; then
        log "INFO [$username] Restarted openclaw-$username"
    else
        log "ERROR [$username] Failed to restart openclaw-$username"
    fi

    # Restart openvoiceui so it reconnects to fresh openclaw
    if sg docker -c "docker restart openvoiceui-$username" >> "$LOG_FILE" 2>&1; then
        log "INFO [$username] Restarted openvoiceui-$username"
    else
        log "ERROR [$username] Failed to restart openvoiceui-$username"
    fi

    # Reconnect to shared network
    sleep 5
    sg docker -c "docker network connect jambot-shared openvoiceui-$username" 2>/dev/null || true
    sg docker -c "docker network connect jambot-shared openclaw-$username" 2>/dev/null || true
    log "INFO [$username] Full restart complete"
}

log "INFO Watchdog started (threshold=${THRESHOLD} timeouts in ${WINDOW_MINUTES}m, check every ${CHECK_INTERVAL}s)"

while true; do
    # ── Check 1: Restart flag files (double-empty session corruption) ──
    shopt -s nullglob
    flags=("$CLIENTS_DIR"/*/openvoiceui/uploads/.restart-openclaw.flag)
    shopt -u nullglob

    for flag in "${flags[@]}"; do
        username=$(echo "$flag" | sed 's|^/mnt/clients/||' | cut -d'/' -f1)
        reason=$(cat "$flag" 2>/dev/null || echo "unknown")
        log "WARN [$username] Restart flag detected: $reason"
        full_restart "$username"
        rm -f "$flag"
        log "INFO [$username] Flag cleared — auto-heal complete"
    done

    # ── Check 2: Timeout spiral detection (original watchdog logic) ──
    containers=$(sg docker -c "docker ps --filter 'name=openclaw-' --format '{{.Names}}'" 2>/dev/null || true)

    for container in $containers; do
        username="${container#openclaw-}"

        # Count timeout lines in the look-back window
        timeout_count=$(sg docker -c "docker logs $container --since ${WINDOW_MINUTES}m" 2>&1 | \
            grep -c "embedded run timeout" || true)

        if [ "$timeout_count" -ge "$THRESHOLD" ]; then
            log "WARN [$username] Timeout spiral detected: $timeout_count timeouts in last ${WINDOW_MINUTES}m"
            reset_session "$container"
        fi
    done

    sleep "$CHECK_INTERVAL"
done
