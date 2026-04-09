#!/usr/bin/env bash
# Health check for all openclaw containers using openclaw's built-in health system.
# Run via cron every 10 minutes:
#   */10 * * * * bash /home/mike/MIKE-AI/scripts/jambot-health-check.sh >> /home/mike/MIKE-AI/logs/jambot-health.log 2>&1
#
# Outputs JSON per client. Exit 0 = all healthy, exit 1 = at least one unhealthy.

CLIENTS=(test-dev brad nick josh ica src dsf foamology)
ALERTS_DIR="/mnt/system/monitoring/alerts"
UNHEALTHY=0

echo "--- Health check $(date -Iseconds) ---"

for client in "${CLIENTS[@]}"; do
    # Skip if container not running
    if ! sg docker -c "docker ps --format '{{.Names}}' | grep -q openclaw-$client" 2>/dev/null; then
        continue
    fi

    # Run health check (exits non-zero if unhealthy)
    health_json=$(sg docker -c "docker exec openclaw-$client openclaw health --json 2>/dev/null" || echo '{"status":"unreachable"}')
    status=$(echo "$health_json" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('status','unknown'))" 2>/dev/null || echo "parse-error")

    if [ "$status" != "ok" ] && [ "$status" != "healthy" ]; then
        echo "  UNHEALTHY: $client ($status)"
        UNHEALTHY=1

        # Write alert file
        if [ -d "$ALERTS_DIR" ]; then
            echo "{\"type\":\"openclaw_unhealthy\",\"client\":\"$client\",\"status\":\"$status\",\"timestamp\":\"$(date -Iseconds)\"}" > "$ALERTS_DIR/health_${client}.json"
        fi
    else
        echo "  OK: $client"
        # Clear alert if exists
        rm -f "$ALERTS_DIR/health_${client}.json" 2>/dev/null || true
    fi

    # Also check model auth status
    model_exit=$(sg docker -c "docker exec openclaw-$client openclaw models status --check 2>/dev/null"; echo $?)
    if [ "$model_exit" = "1" ]; then
        echo "  WARNING: $client model auth expired!"
    elif [ "$model_exit" = "2" ]; then
        echo "  WARNING: $client model auth expiring within 24h"
    fi
done

exit $UNHEALTHY
