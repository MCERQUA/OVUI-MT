#!/usr/bin/env bash
# jambot-health-monitor.sh — Full-stack health monitor for all JamBot clients
#
# Checks every client for:
#   1. openclaw container running
#   2. openvoiceui container running
#   3. NOT_PAIRED errors (openvoiceui can't connect to openclaw)
#   4. TOOLS.md size under bootstrap limit (20000 chars)
#   5. HTTP health endpoint responds
#   6. Recent successful AI response (LLM inference in last 15 min)
#
# Auto-recovery:
#   - NOT_PAIRED → restart openvoiceui + reconnect shared network
#   - Container down → restart it (+ restart openvoiceui if openclaw restarted)
#
# Alerts via Twilio SMS (if configured) + log file. Deduplicates alerts
# so the same issue doesn't spam every 5 minutes.
#
# Run via cron every 5 minutes:
#   */5 * * * * /usr/bin/bash /home/mike/MIKE-AI/scripts/jambot-health-monitor.sh >> /home/mike/MIKE-AI/logs/jambot-health-monitor.log 2>&1
#
set -uo pipefail

REGISTRY="/mnt/system/base/registry.json"
CLIENTS_DIR="/mnt/clients"
STATE_DIR="/home/mike/MIKE-AI/logs/health-state"
LOG_TAG="[health-monitor]"
TOOLS_LIMIT=20000
RESPONSE_STALE_MINUTES=15
ALERT_COOLDOWN_SECONDS=1800  # 30 min — don't re-alert same issue within this window
ACTIVE_CONVERSATION_WINDOW=600  # 10 min — protect active user sessions from restart

# Twilio (sourced from platform keys if available)
PLATFORM_KEYS="/mnt/system/base/.platform-keys.env"
if [[ -f "$PLATFORM_KEYS" ]]; then
    # Only source TWILIO vars
    eval "$(grep '^TWILIO_' "$PLATFORM_KEYS" | grep -v '^#')"
fi

# Ensure state dir exists
mkdir -p "$STATE_DIR"

# ─── Helpers ──────────────────────────────────────────────────────────────────

log() { echo "$(date -Iseconds) $LOG_TAG $*"; }

docker_cmd() {
    sg docker -c "docker $*" 2>/dev/null
}

container_running() {
    local name="$1"
    local state
    state=$(docker_cmd "inspect --format '{{.State.Status}}' $name" 2>/dev/null || echo "missing")
    [[ "$state" == "running" ]]
}

restart_container() {
    local name="$1"
    log "AUTO-RECOVER: restarting $name"
    docker_cmd "restart $name" >/dev/null 2>&1
}

# Check if user has an active conversation (message in last ACTIVE_CONVERSATION_WINDOW seconds)
# Returns 0 (true) if active, 1 (false) if idle
has_active_conversation() {
    local user="$1"
    local events_file="/mnt/system/monitoring/events/${user}.jsonl"
    [[ -f "$events_file" ]] || return 1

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
                dt = datetime.fromisoformat(ts.replace('Z', '+00:00'))
                if dt > cutoff:
                    sys.exit(0)
    except: pass
sys.exit(1)
" 2>/dev/null
}

reconnect_shared_network() {
    local name="$1"
    # Silently reconnect — ignore if already connected
    docker_cmd "network connect jambot-shared $name" 2>/dev/null || true
}

# Alert deduplication — returns 0 if alert should fire, 1 if cooling down
should_alert() {
    local key="$1"
    local state_file="$STATE_DIR/$key"
    local now
    now=$(date +%s)

    if [[ -f "$state_file" ]]; then
        local last_alert
        last_alert=$(cat "$state_file" 2>/dev/null || echo "0")
        if (( now - last_alert < ALERT_COOLDOWN_SECONDS )); then
            return 1  # Still cooling down
        fi
    fi
    echo "$now" > "$state_file"
    return 0
}

# Clear alert state when issue resolves
clear_alert() {
    local key="$1"
    rm -f "$STATE_DIR/$key" 2>/dev/null
}

send_alert() {
    local message="$1"
    log "ALERT: $message"

    # Write to dedicated alerts log
    echo "$(date -Iseconds) ALERT: $message" >> /home/mike/MIKE-AI/logs/jambot-alerts.log

    # Twilio SMS if configured
    if [[ -n "${TWILIO_ACCOUNT_SID:-}" && -n "${TWILIO_AUTH_TOKEN:-}" && -n "${TWILIO_FROM_NUMBER:-}" && -n "${TWILIO_TO_NUMBER:-}" ]]; then
        curl -s -X POST "https://api.twilio.com/2010-04-01/Accounts/${TWILIO_ACCOUNT_SID}/Messages.json" \
            -u "${TWILIO_ACCOUNT_SID}:${TWILIO_AUTH_TOKEN}" \
            --data-urlencode "From=${TWILIO_FROM_NUMBER}" \
            --data-urlencode "To=${TWILIO_TO_NUMBER}" \
            --data-urlencode "Body=🤖 JamBot: ${message}" \
            >/dev/null 2>&1
        log "SMS sent"
    fi
}

# ─── Build client list (skip disabled users) ─────────────────────────────────

USERS=("test-dev")
if [[ -f "$REGISTRY" ]]; then
    while IFS= read -r user; do
        USERS+=("$user")
    done < <(python3 -c "
import json
r = json.load(open('$REGISTRY'))
for u in r.get('users', []):
    if u.get('status') == 'disabled':
        continue
    print(u['username'])
" 2>/dev/null)
fi

# ─── Main health check loop ──────────────────────────────────────────────────

total_ok=0
total_issues=0
total_recovered=0

for user in "${USERS[@]}"; do
    oc="openclaw-${user}"
    ov="openvoiceui-${user}"
    issues=()
    recovered=()

    # Skip idle-suspended users — they are intentionally stopped
    if [[ -f "/mnt/system/monitoring/idle-suspend/${user}.suspended" ]]; then
        (( total_ok++ )) || true
        continue
    fi

    # ── Check 1: openclaw container running ──
    if ! container_running "$oc"; then
        issues+=("openclaw DOWN")
        restart_container "$oc"
        sleep 5
        if container_running "$oc"; then
            recovered+=("openclaw restarted")
            reconnect_shared_network "$oc"
            # ALWAYS restart openvoiceui after openclaw restart (NOT_PAIRED prevention)
            restart_container "$ov"
            sleep 3
            reconnect_shared_network "$ov"
            recovered+=("openvoiceui restarted (pairing)")
        else
            if should_alert "down-oc-${user}"; then
                send_alert "${user}: openclaw won't start"
            fi
        fi
    else
        clear_alert "down-oc-${user}"
    fi

    # ── Check 2: openvoiceui container running ──
    if ! container_running "$ov"; then
        issues+=("openvoiceui DOWN")
        restart_container "$ov"
        sleep 3
        if container_running "$ov"; then
            recovered+=("openvoiceui restarted")
            reconnect_shared_network "$ov"
        else
            if should_alert "down-ov-${user}"; then
                send_alert "${user}: openvoiceui won't start"
            fi
        fi
    else
        clear_alert "down-ov-${user}"
    fi

    # ── Check 3: NOT_PAIRED errors (last 6 minutes to catch issues between runs) ──
    if container_running "$ov"; then
        not_paired_count=$(docker_cmd "logs $ov --since 6m" 2>&1 | grep -c "NOT_PAIRED" || true)
        if (( not_paired_count > 0 )); then
            issues+=("NOT_PAIRED (${not_paired_count}x)")

            # STEP 1: Fix device scopes (root cause — devices paired without operator.admin)
            scope_fix=$(bash /home/mike/MIKE-AI/scripts/jambot-fix-device-scopes.sh "$user" 2>/dev/null || true)
            if echo "$scope_fix" | grep -q "fixed"; then
                log "$user: NOT_PAIRED — fixed device scopes (root cause)"
                recovered+=("device scopes fixed")
            fi

            # STEP 2: Approve any pending devices
            pending_file="$CLIENTS_DIR/$user/openclaw/devices/pending.json"
            if [[ -f "$pending_file" ]]; then
                pcount=$(python3 -c "import json; print(len(json.load(open('$pending_file'))))" 2>/dev/null || echo "0")
                if (( pcount > 0 )); then
                    bash /home/mike/MIKE-AI/scripts/jambot-approve-device.sh "$user" >/dev/null 2>&1 || true
                    log "$user: NOT_PAIRED — approved $pcount pending device(s)"
                    recovered+=("pending devices approved")
                fi
            fi

            # STEP 3: Only restart openvoiceui if scope fix/approval happened AND no active conversation
            if (( ${#recovered[@]} > 0 )); then
                if has_active_conversation "$user"; then
                    log "$user: NOT_PAIRED fixed but ACTIVE CONVERSATION — skipping restart (will reconnect on next attempt)"
                else
                    log "$user: NOT_PAIRED — restarting openvoiceui after scope fix"
                    restart_container "$ov"
                    sleep 5
                    reconnect_shared_network "$ov"
                    recovered+=("openvoiceui restarted")
                fi
                clear_alert "paired-${user}"
            else
                # Scopes were already fine, pending was empty — restart as last resort
                if has_active_conversation "$user"; then
                    log "$user: NOT_PAIRED detected but ACTIVE CONVERSATION — skipping restart to protect session"
                else
                    log "$user: NOT_PAIRED detected (scopes OK) — restarting openvoiceui"
                    restart_container "$ov"
                    sleep 5
                    reconnect_shared_network "$ov"
                    sleep 5
                    recheck=$(docker_cmd "logs $ov --since 8s" 2>&1 | grep -c "NOT_PAIRED" || true)
                    if (( recheck == 0 )); then
                        recovered+=("NOT_PAIRED fixed (openvoiceui restart)")
                        clear_alert "paired-${user}"
                    else
                        if should_alert "paired-${user}"; then
                            send_alert "${user}: NOT_PAIRED persists after scope fix + restart"
                        fi
                    fi
                fi
            fi
        else
            clear_alert "paired-${user}"
        fi
    fi

    # ── Check 4: TOOLS.md size ──
    tools_file="$CLIENTS_DIR/$user/openclaw/workspace/TOOLS.md"
    if [[ -f "$tools_file" ]]; then
        tools_size=$(wc -c < "$tools_file" 2>/dev/null || echo "0")
        if (( tools_size > TOOLS_LIMIT )); then
            issues+=("TOOLS.md ${tools_size}c > ${TOOLS_LIMIT}c limit")
            if should_alert "toolsmd-${user}"; then
                send_alert "${user}: TOOLS.md is ${tools_size} chars (limit ${TOOLS_LIMIT}) — bootstrap truncation!"
            fi
        else
            clear_alert "toolsmd-${user}"
        fi
    fi

    # ── Check 5: HTTP health endpoint ──
    if container_running "$ov"; then
        # Get port from compose .env
        env_file="$CLIENTS_DIR/$user/compose/.env"
        port=""
        if [[ -f "$env_file" ]]; then
            port=$(grep '^OVU_PORT=' "$env_file" 2>/dev/null | cut -d= -f2 | tr -d '"' || true)
        fi
        if [[ -n "$port" ]]; then
            http_code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 "http://127.0.0.1:${port}/health/ready" 2>/dev/null || echo "000")
            if [[ "$http_code" != "200" ]]; then
                issues+=("HTTP health ${http_code}")
                if should_alert "http-${user}"; then
                    send_alert "${user}: HTTP health check failed (${http_code})"
                fi
            else
                clear_alert "http-${user}"
            fi
        fi
    fi

    # ── Check 6: Recent successful AI response ──
    if container_running "$ov"; then
        last_response=$(docker_cmd "logs $ov --since ${RESPONSE_STALE_MINUTES}m" 2>&1 | grep -c "LLM inference completed" || true)
        # Only flag if there are active WS connections (someone is using it)
        ws_connections=$(docker_cmd "logs $ov --since ${RESPONSE_STALE_MINUTES}m" 2>&1 | grep -c "conversation request" || true)
        if (( ws_connections > 0 && last_response == 0 )); then
            issues+=("no AI response in ${RESPONSE_STALE_MINUTES}m (${ws_connections} requests)")
            if should_alert "stale-${user}"; then
                send_alert "${user}: ${ws_connections} conversation requests but 0 successful responses in ${RESPONSE_STALE_MINUTES}m"
            fi
        else
            clear_alert "stale-${user}"
        fi
    fi

    # ── Summary for this user ──
    if (( ${#issues[@]} == 0 )); then
        (( total_ok++ )) || true
    else
        issue_str=$(IFS=", "; echo "${issues[*]}")
        if (( ${#recovered[@]} > 0 )); then
            recover_str=$(IFS=", "; echo "${recovered[*]}")
            log "$user: ISSUES: $issue_str → RECOVERED: $recover_str"
            (( total_recovered++ )) || true
        else
            log "$user: ISSUES: $issue_str"
        fi
        (( total_issues++ )) || true
    fi
done

log "Done: ${#USERS[@]} clients checked — ok=${total_ok} issues=${total_issues} recovered=${total_recovered}"
