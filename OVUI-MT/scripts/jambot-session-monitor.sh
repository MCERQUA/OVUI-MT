#!/usr/bin/env bash
# JamBot Session Monitor — management script
# Usage: bash scripts/jambot-session-monitor.sh <command>
#
# Commands:
#   install   — Create dirs + install systemd service (requires sudo)
#   start     — Start the monitor service
#   stop      — Stop the monitor service
#   restart   — Restart the monitor service
#   status    — Show service status
#   logs      — Tail monitor logs
#   report    — Generate on-demand report
#   alerts    — Show active alerts
#   sessions  — Show recent sessions for a client
#   events    — Tail live events for a client

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
MONITOR_DIR="/mnt/system/monitoring"
MONITOR_PY="$SCRIPT_DIR/jambot-session-monitor.py"
SERVICE="jambot-session-monitor"

case "${1:-help}" in
    install)
        echo "=== Installing JamBot Session Monitor ==="

        # Create directory structure
        mkdir -p "$MONITOR_DIR"/{sessions,reports,alerts,events,dashboards}
        chown -R mike:mike "$MONITOR_DIR"
        chmod -R 755 "$MONITOR_DIR"

        # Create per-client dirs from registry
        if [ -f /mnt/system/base/registry.json ]; then
            for user in $(python3 -c "import json; [print(u['username']) for u in json.load(open('/mnt/system/base/registry.json'))['users']]"); do
                mkdir -p "$MONITOR_DIR/sessions/$user"
                echo "  Session dir: $user"
            done
        fi

        # Install systemd service
        cat > /etc/systemd/system/${SERVICE}.service << UNIT
[Unit]
Description=JamBot Session Monitor — real-time session tracking
After=docker.service
Wants=docker.service

[Service]
Type=simple
User=mike
Group=mike
WorkingDirectory=/home/mike/MIKE-AI
ExecStart=/usr/bin/python3 $MONITOR_PY
Restart=always
RestartSec=10
StandardOutput=append:$MONITOR_DIR/monitor.log
StandardError=append:$MONITOR_DIR/monitor.log
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
UNIT

        systemctl daemon-reload
        systemctl enable ${SERVICE}.service

        echo ""
        echo "=== Installed ==="
        echo "Start:   sudo systemctl start $SERVICE"
        echo "Logs:    tail -f $MONITOR_DIR/monitor.log"
        echo "Reports: ls $MONITOR_DIR/reports/"
        echo "Alerts:  ls $MONITOR_DIR/alerts/"
        ;;

    start)
        sudo systemctl start $SERVICE
        echo "Started $SERVICE"
        sudo systemctl status $SERVICE --no-pager
        ;;

    stop)
        sudo systemctl stop $SERVICE
        echo "Stopped $SERVICE"
        ;;

    restart)
        sudo systemctl restart $SERVICE
        echo "Restarted $SERVICE"
        sudo systemctl status $SERVICE --no-pager
        ;;

    status)
        sudo systemctl status $SERVICE --no-pager 2>/dev/null || true
        echo ""
        echo "=== Active Alerts ==="
        if ls "$MONITOR_DIR/alerts/"*.json 2>/dev/null | head -1 > /dev/null 2>&1; then
            for f in "$MONITOR_DIR/alerts/"*.json; do
                client=$(python3 -c "import json; d=json.load(open('$f')); print(f\"{d['client']}: [{d['type']}] {d['message']}\")" 2>/dev/null || echo "  $f")
                echo "  ⚠️  $client"
            done
        else
            echo "  ✅ No active alerts"
        fi
        echo ""
        echo "=== Today's Events ==="
        for f in "$MONITOR_DIR/events/"*.jsonl; do
            [ -f "$f" ] || continue
            client=$(basename "$f" .jsonl)
            # Skip archived files (contain date in name)
            [[ "$client" == *-20* ]] && continue
            today=$(date -u +%Y-%m-%d)
            count=$(grep -c "\"$today" "$f" 2>/dev/null || echo 0)
            echo "  $client: $count events today"
        done
        ;;

    logs)
        tail -f "$MONITOR_DIR/monitor.log"
        ;;

    report)
        echo "Generating report..."
        python3 "$MONITOR_PY" --report
        echo ""
        today=$(date -u +%Y-%m-%d)
        if [ -f "$MONITOR_DIR/reports/${today}-summary.md" ]; then
            cat "$MONITOR_DIR/reports/${today}-summary.md"
        fi
        ;;

    alerts)
        echo "=== Active Alerts ==="
        if ls "$MONITOR_DIR/alerts/"*.json 2>/dev/null | head -1 > /dev/null 2>&1; then
            for f in "$MONITOR_DIR/alerts/"*.json; do
                python3 -c "
import json
d = json.load(open('$f'))
print(f\"⚠️  [{d['type']}] {d['client']}: {d['message']}\")
print(f\"   Time: {d['ts']}\")
if d.get('details'):
    print(f\"   Details: {json.dumps(d['details'])[:200]}\")
print()
" 2>/dev/null || echo "  Error reading: $f"
            done
        else
            echo "  ✅ No active alerts"
        fi
        ;;

    sessions)
        client="${2:-}"
        if [ -z "$client" ]; then
            echo "Usage: $0 sessions <client>"
            echo "Available clients:"
            ls "$MONITOR_DIR/sessions/" 2>/dev/null
            exit 1
        fi
        echo "=== Recent Sessions for $client ==="
        for f in $(ls -t "$MONITOR_DIR/sessions/$client/"*.json 2>/dev/null | head -10); do
            python3 -c "
import json
d = json.load(open('$f'))
errs = len(d.get('errors', []))
hangs = len(d.get('hangs', []))
print(f\"  {d['started_at'][:19]} | {d['duration_seconds']}s | msgs={d['messages_sent']} resp={d['responses_received']} | gw_fail={d['gateway_failures']} errs={errs} hangs={hangs} | llm={d['avg_llm_ms']}ms tts={d['avg_tts_ms']}ms\")
" 2>/dev/null || echo "  Error reading: $f"
        done
        ;;

    events)
        client="${2:-}"
        if [ -z "$client" ]; then
            echo "Usage: $0 events <client>"
            exit 1
        fi
        echo "=== Live Events for $client ==="
        tail -f "$MONITOR_DIR/events/${client}.jsonl" 2>/dev/null | python3 -c "
import sys, json
for line in sys.stdin:
    try:
        e = json.loads(line.strip())
        sev = e.get('severity', 'info')
        icon = {'info': '📋', 'warning': '⚠️', 'error': '❌', 'critical': '🔥'}.get(sev, '📋')
        ts = e['ts'][11:19]
        details = json.dumps(e.get('details', ''))[:100] if e.get('details') else ''
        print(f'{icon} {ts} [{e[\"source\"]}] {e[\"type\"]} {details}')
    except:
        pass
"
        ;;

    help|*)
        echo "JamBot Session Monitor"
        echo ""
        echo "Usage: bash scripts/jambot-session-monitor.sh <command>"
        echo ""
        echo "Commands:"
        echo "  install    Create dirs + systemd service (run with sudo)"
        echo "  start      Start the monitor"
        echo "  stop       Stop the monitor"
        echo "  restart    Restart the monitor"
        echo "  status     Show status + alerts + event counts"
        echo "  logs       Tail monitor logs"
        echo "  report     Generate on-demand daily report"
        echo "  alerts     Show active alerts"
        echo "  sessions   Show recent sessions for a client"
        echo "  events     Tail live events for a client"
        echo ""
        echo "Storage: $MONITOR_DIR"
        echo "  events/     JSONL event streams per client"
        echo "  sessions/   Completed session summaries per client"
        echo "  reports/    Daily cross-client reports + markdown summaries"
        echo "  alerts/     Active alerts (auto-cleared on resolution)"
        ;;
esac
