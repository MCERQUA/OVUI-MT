#!/bin/bash
# =============================================================================
# jambot-watchdog.sh — Session health watchdog
#
# Runs via cron every 2 minutes. Checks all openclaw containers for:
#   - session_poisoned alerts (double_empty) → SESSION RESET (not container restart)
#   - Compaction failures → auto-restart (only if no active conversation)
#   - Stale slow_llm alerts (>24h) → auto-expire
#
# CRITICAL FIX (2026-03-31): session_poisoned no longer restarts the container.
#   Container restart destroys ALL conversation context — the user loses everything
#   they were working on. Instead, we hit the OVU /api/session/reset endpoint
#   which clears the poisoned session state without killing the container.
#   This was the #1 cause of customer frustration and churn.
#
# REMOVED (2026-03-16): rate_limit and timeout triggers.
#   OpenClaw 2026.3.13 has native auth-profile cooldown (60s→5m→25m→1h)
#   that handles rate limits correctly. Restarting on rate limit RESETS
#   the cooldown and synchronizes heartbeats across all containers,
#   causing a cascading restart loop (133 restarts on 2026-03-16).
#
# Cron: */2 * * * * bash /home/mike/MIKE-AI/scripts/jambot-watchdog.sh >> /home/mike/MIKE-AI/logs/jambot-watchdog.log 2>&1
# =============================================================================

REGISTRY="/mnt/system/base/registry.json"
STATE_DIR="/mnt/system/monitoring/watchdog"
ALERTS_DIR="/mnt/system/monitoring/alerts"
CLIENTS_DIR="/mnt/clients"
LOG_LINES=30          # log lines to check when no restart history exists
COOLDOWN_SECONDS=600     # 10 min between restarts
SLOW_LLM_EXPIRY=86400   # auto-expire slow_llm alerts after 24h
ACTIVE_CONVERSATION_WINDOW=600  # 10 min — if user sent a message in this window, DO NOT restart

mkdir -p "$STATE_DIR"

NOW=$(date +%s)

# ── Auto-expire stale slow_llm alerts ────────────────────────────────────────
# slow_llm is informational — if the client hasn't had activity to clear it
# naturally, expire after 24h to keep the alert view clean.
for alert_file in "$ALERTS_DIR"/*-slow_llm.json; do
    [ -f "$alert_file" ] || continue
    ALERT_TS=$(python3 -c "import json; d=json.load(open('$alert_file')); print(d.get('ts',''))" 2>/dev/null)
    if [ -n "$ALERT_TS" ]; then
        ALERT_EPOCH=$(date -d "$ALERT_TS" +%s 2>/dev/null)
        if [ -n "$ALERT_EPOCH" ]; then
            AGE=$((NOW - ALERT_EPOCH))
            if [ "$AGE" -gt "$SLOW_LLM_EXPIRY" ]; then
                CLIENT=$(basename "$alert_file" | sed 's/-slow_llm.json//')
                echo "[$(date -Is)] WATCHDOG: Expiring stale slow_llm alert for $CLIENT (${AGE}s old)"
                rm -f "$alert_file"
            fi
        fi
    fi
done

# ── Helper: check if user has an active conversation ────────────────────────
# Returns 0 (true) if there was a user message within ACTIVE_CONVERSATION_WINDOW
_has_active_conversation() {
    local user="$1"
    local events_file="/mnt/system/monitoring/events/${user}.jsonl"
    [ -f "$events_file" ] || return 1

    # Check if any conversation_request or user_message in last N seconds
    local cutoff
    cutoff=$(date -d "-${ACTIVE_CONVERSATION_WINDOW} seconds" -Iseconds 2>/dev/null)
    if [ -z "$cutoff" ]; then return 1; fi

    # Tail last 50 events and check timestamps of user messages
    tail -50 "$events_file" 2>/dev/null | python3 -c "
import sys, json
from datetime import datetime, timezone, timedelta
cutoff = datetime.now(timezone.utc) - timedelta(seconds=${ACTIVE_CONVERSATION_WINDOW})
for line in sys.stdin:
    try:
        d = json.loads(line)
        if d.get('type') in ('conversation_request', 'user_message'):
            ts = d.get('ts', '')
            if ts:
                # Parse ISO timestamp
                dt = datetime.fromisoformat(ts.replace('Z', '+00:00'))
                if dt > cutoff:
                    sys.exit(0)  # Active conversation found
    except: pass
sys.exit(1)  # No active conversation
" 2>/dev/null
}

# ── Helper: reset session via OVU API (no container restart) ─────────────────
_do_session_reset() {
    local user="$1"
    local reason="$2"

    # Get host-mapped port from registry (NOT .env — .env has internal port 5001)
    local port=""
    port=$(python3 -c "
import json
with open('$REGISTRY') as f:
    reg = json.load(f)
for u in reg.get('users', []):
    if u.get('username') == '$user':
        print(u.get('port', ''))
        break
" 2>/dev/null)

    if [ -z "$port" ]; then
        echo "[$(date -Is)] WATCHDOG: Cannot reset $user session — not found in registry"
        return 1
    fi

    # Get agent API key from client's .env for auth bypass
    local env_file="$CLIENTS_DIR/$user/compose/.env"
    local agent_key=""
    if [ -f "$env_file" ]; then
        agent_key=$(grep '^AGENT_API_KEY=' "$env_file" 2>/dev/null | cut -d= -f1 --complement | tr -d '"')
    fi

    echo "[$(date -Is)] WATCHDOG: Session reset for $user on port $port — $reason (NOT restarting container)"

    local http_code
    local auth_header=""
    if [ -n "$agent_key" ]; then
        auth_header="-H X-Agent-Key:${agent_key}"
    fi
    http_code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 10 \
        $auth_header -X POST "http://127.0.0.1:${port}/api/session/reset" 2>/dev/null || echo "000")

    if [ "$http_code" = "200" ]; then
        echo "[$(date -Is)] WATCHDOG: Session reset successful for $user (HTTP $http_code)"
        date +%s > "$STATE_DIR/${user}.last_reset"
        RESET_COUNT=$((RESET_COUNT + 1))
        return 0
    else
        echo "[$(date -Is)] WATCHDOG: Session reset FAILED for $user (HTTP $http_code) — will retry next cycle"
        return 1
    fi
}

# ── Helper: restart openclaw + openvoiceui, reconnect shared network ──────────
# ONLY used for compaction failures and truly crashed containers.
# NEVER used for session_poisoned — use _do_session_reset instead.
_do_restart() {
    local user="$1"
    local reason="$2"
    local CONTAINER="openclaw-$user"

    # GUARD: if user has an active conversation, DO NOT restart
    if _has_active_conversation "$user"; then
        echo "[$(date -Is)] WATCHDOG: SKIPPING restart of $CONTAINER — active conversation detected (reason: $reason)"
        return 1
    fi

    echo "[$(date -Is)] WATCHDOG: Restarting $CONTAINER — $reason"

    sg docker -c "docker restart $CONTAINER" 2>/dev/null
    sleep 5
    sg docker -c "docker restart openvoiceui-$user" 2>/dev/null
    sleep 3
    sg docker -c "docker network connect jambot-shared openvoiceui-$user" 2>/dev/null || true
    sg docker -c "docker network connect jambot-shared openclaw-$user" 2>/dev/null || true

    date +%s > "$STATE_DIR/${user}.last_restart"
    RESTART_COUNT=$((RESTART_COUNT + 1))
    echo "[$(date -Is)] WATCHDOG: $CONTAINER restarted successfully"
}

# ── Get all usernames from registry (skip disabled users) ────────────────────
USERS=$(python3 -c "
import json
with open('$REGISTRY') as f:
    reg = json.load(f)
users = reg.get('users', reg) if isinstance(reg, dict) else reg
for u in (users if isinstance(users, list) else []):
    if u.get('status') == 'disabled':
        continue
    print(u.get('username',''))
" 2>/dev/null | grep -v '^$')

if [ -z "$USERS" ]; then
    echo "[$(date -Is)] ERROR: No users found in registry"
    exit 1
fi

RESTART_COUNT=0
RESET_COUNT=0

for user in $USERS; do
    CONTAINER="openclaw-$user"

    # Skip if container not running
    if ! sg docker -c "docker inspect -f '{{.State.Running}}' $CONTAINER" 2>/dev/null | grep -q true; then
        continue
    fi

    COOLDOWN_FILE="$STATE_DIR/${user}.last_restart"
    RESET_COOLDOWN_FILE="$STATE_DIR/${user}.last_reset"

    # ── Check session_poisoned alert ──────────────────────────────────────────
    # double_empty events are logged by openvoiceui, not openclaw, so they
    # don't appear in openclaw logs. The session monitor raises this alert
    # file instead.
    #
    # FIX (2026-03-31): Reset the session via OVU API instead of restarting
    # the container. Container restart destroys all conversation context and
    # is the #1 cause of customer frustration ("you left me hanging again").
    POISON_ALERT="$ALERTS_DIR/${user}-session_poisoned.json"
    if [ -f "$POISON_ALERT" ]; then
        # Respect cooldown for session resets too
        SKIP=false
        if [ -f "$RESET_COOLDOWN_FILE" ]; then
            LAST_RESET=$(cat "$RESET_COOLDOWN_FILE")
            ELAPSED_RESET=$((NOW - LAST_RESET))
            if [ "$ELAPSED_RESET" -lt "$COOLDOWN_SECONDS" ]; then
                SKIP=true
            fi
        fi

        if [ "$SKIP" = false ]; then
            if _do_session_reset "$user" "session_poisoned"; then
                rm -f "$POISON_ALERT"
                echo "[$(date -Is)] WATCHDOG: Cleared session_poisoned alert for $user"
            else
                echo "[$(date -Is)] WATCHDOG: Reset failed for $user — alert kept, will retry next cycle"
            fi
        fi
        continue  # skip log-based checks this cycle
    fi

    # ── Cooldown check for log-based triggers ─────────────────────────────────
    ELAPSED=0
    if [ -f "$COOLDOWN_FILE" ]; then
        LAST_RESTART=$(cat "$COOLDOWN_FILE")
        ELAPSED=$((NOW - LAST_RESTART))
        if [ "$ELAPSED" -lt "$COOLDOWN_SECONDS" ]; then
            continue
        fi
    fi

    # ── Get recent logs ───────────────────────────────────────────────────────
    # When we have a restart history, use --since to avoid re-reading
    # pre-restart error lines (which caused the restart loop on edi).
    if [ "$ELAPSED" -gt 0 ]; then
        RECENT_LOGS=$(sg docker -c "docker logs --since ${ELAPSED}s $CONTAINER" 2>&1)
    else
        RECENT_LOGS=$(sg docker -c "docker logs --tail $LOG_LINES $CONTAINER" 2>&1)
    fi

    # Count triggers — only compaction failures warrant a restart.
    # Rate limits and timeouts are handled by openclaw's native auth cooldown system.
    COMPACTION_FAILS=$(echo "$RECENT_LOGS" | grep -c "timed out during compaction\|max_completion_tokens.*must be less")

    if [ "$COMPACTION_FAILS" -ge 2 ]; then
        _do_restart "$user" "compaction_fail($COMPACTION_FAILS)"
    fi
done

if [ "$RESTART_COUNT" -gt 0 ] || [ "$RESET_COUNT" -gt 0 ]; then
    echo "[$(date -Is)] WATCHDOG: Session complete — $RESTART_COUNT container restart(s), $RESET_COUNT session reset(s)"
fi
