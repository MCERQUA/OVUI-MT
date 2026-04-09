#!/usr/bin/env python3
"""
JamBot Session Monitor — Real-time session tracking across all clients.

Tails docker logs from all openvoiceui + openclaw containers.
Parses events, tracks sessions, detects anomalies, writes reports.

Run as: systemd service (jambot-session-monitor)
Manual: python3 scripts/jambot-session-monitor.py [--report]

Storage: /mnt/system/monitoring/
  events/<client>.jsonl    — raw event stream per client
  sessions/<client>/       — completed session summaries
  reports/YYYY-MM-DD.json  — daily cross-client report
  alerts/                  — active alerts (auto-cleared when resolved)
"""

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

# ── Paths ──────────────────────────────────────────────────────────────────────
REGISTRY = Path('/mnt/system/base/registry.json')
MONITOR_DIR = Path('/mnt/system/monitoring')
EVENTS_DIR = MONITOR_DIR / 'events'
SESSIONS_DIR = MONITOR_DIR / 'sessions'
REPORTS_DIR = MONITOR_DIR / 'reports'
ALERTS_DIR = MONITOR_DIR / 'alerts'
CLIENTS_DIR = Path('/mnt/clients')

# ── Constants ──────────────────────────────────────────────────────────────────
SESSION_GAP_SECONDS = 300       # 5 min gap = new session
HANG_THRESHOLD_SECONDS = 60     # 60s without response = potential hang
REPORT_INTERVAL_SECONDS = 3600  # Generate hourly reports
DOCKER_CMD = ['sg', 'docker', '-c']

# ── OVU Log Patterns ──────────────────────────────────────────────────────────
OVU_PATTERNS = [
    # Session / message events
    ('call_start', re.compile(
        r"### CALL_START session=(\S+)")),
    ('call_end', re.compile(
        r"### CALL_END session=(\S+)")),
    ('conversation_request', re.compile(
        r"Received conversation request: (.+)")),
    ('gateway_start', re.compile(
        r"### Starting Gateway connection\.\.\.")),
    ('ws_connect_attempt', re.compile(
        r"### WS connect attempt (\d+)/(\d+)\.\.\.")),
    ('ws_connect_failed', re.compile(
        r"### WS connect failed \((.+?)\), retrying")),

    # Performance / timing
    ('context_timing', re.compile(
        r"### CONTEXT BUILD TIMING: (\d+)ms \((\d+) parts, (\d+) chars\)")),
    ('llm_inference', re.compile(
        r"### LLM inference completed in (\d+)ms \(tools=(\d+)\)(?: \(tokens~(\d+)in/(\d+)out\))?")),
    ('tts_timing', re.compile(
        r"### TTS TIMING: clean=(\d+)ms generate=(\d+)ms total=(\d+)ms text=(\d+) chars")),
    ('tts_sentence', re.compile(
        r"### TTS sentence \(streaming\): (.+)")),
    ('text_done', re.compile(
        r"### TEXT_DONE received\. response=(\d+) chars")),

    # Errors / recovery
    ('gateway_error', re.compile(
        r"### GATEWAY ERROR → fallback: (.+)")),
    ('empty_response', re.compile(
        r"### EMPTY RESPONSE in (\d+)ms")),
    ('retry', re.compile(
        r"### RETRY: re-sent message to gateway")),
    ('double_empty', re.compile(
        r"### DOUBLE EMPTY — session poisoned")),
    ('session_recovery', re.compile(
        r"### SESSION RECOVERY: switching to key \"(.+?)\"")),
    ('session_reset', re.compile(
        r"### SESSION RESET #(\d+)")),
    ('restart_flag', re.compile(
        r"### Wrote .restart-openclaw.flag")),
    ('zai_fallback_ok', re.compile(
        r"### Z\.AI direct fallback succeeded: (\d+) chars")),
    ('zai_fallback_fail', re.compile(
        r"### Z\.AI direct fallback failed: (.+)")),
    ('both_failed', re.compile(
        r"Both Gateway and Z\.AI flash failed")),

    # Tool calls (tool name + optional key=value detail)
    ('tool_start', re.compile(
        r"### TOOL START: (\S+)(?: (\w+=.+\S))?")),
    ('tool_result', re.compile(
        r"### TOOL RESULT: (\S+)(?: (\w+=.+\S))?")),

    # Fast lane
    ('fast_lane_explicit', re.compile(
        r"### FAST LANE \(explicit\): routing to (\S+)")),
    ('fast_lane_auto', re.compile(
        r'### FAST LANE \(auto\): main agent busy \((\d+)s on')),
    ('fast_lane_delivered', re.compile(
        r"### FAST LANE: response delivered")),
    ('main_in_flight_cleared', re.compile(
        r"### Main agent: in-flight flag cleared")),

    # Misc
    ('heartbeat', re.compile(
        r"### HEARTBEAT → browser \((\d+\.?\d*)s\)")),
    ('filtered_stt', re.compile(
        r'### FILTERED garbage STT: "(.+?)"')),
    ('stream_exit', re.compile(
        r"### STREAM EXIT with (\d+) unprocessed events")),
    ('auth', re.compile(
        r"Clerk auth: user_id=(\S+)")),
    ('startup', re.compile(
        r"OpenVoiceUI starting on port (\d+)")),
    ('sigterm', re.compile(
        r"SIGTERM received")),
    ('skipping_tts', re.compile(
        r"Skipping TTS — no speakable text")),
    ('stt_error', re.compile(
        r"### STT_ERROR: (\S+) — (.+)")),
]

# ── OpenClaw Log Patterns ─────────────────────────────────────────────────────
CLAW_PATTERNS = [
    ('claw_agent_response', re.compile(
        r"\[ws\] ⇄ res ✓ agent (\d+)ms")),
    ('claw_ws_closed', re.compile(
        r"\[ws\] closed before connect")),
    ('claw_listening', re.compile(
        r"\[gateway\] listening on ws://")),
    ('claw_sigterm', re.compile(
        r"\[gateway\] signal SIGTERM")),
    ('claw_compaction', re.compile(
        r"\[compaction(?:-safeguard)?\] (.+)")),
    ('claw_agent_timeout', re.compile(
        r"\[agent/embedded\] embedded run timeout.*timeoutMs=(\d+)")),
    ('claw_heartbeat', re.compile(
        r"\[heartbeat\] started")),
    ('claw_health_monitor', re.compile(
        r"\[health-monitor\] started")),
]

# ── Timestamp parser ──────────────────────────────────────────────────────────
# Docker --timestamps format: 2026-03-09T21:35:11.368Z ...
TS_RE = re.compile(r'^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})')
# Werkzeug format: [09/Mar/2026 21:42:34]
WERKZEUG_TS_RE = re.compile(r'\[(\d{2}/\w{3}/\d{4} \d{2}:\d{2}:\d{2})\]')


def parse_timestamp(line):
    """Extract timestamp from a log line."""
    m = TS_RE.match(line)
    if m:
        try:
            return datetime.fromisoformat(m.group(1).replace('Z', '+00:00'))
        except ValueError:
            pass
    return datetime.now(timezone.utc)


# ── Session State ─────────────────────────────────────────────────────────────
class Session:
    """Represents one user interaction session."""

    def __init__(self, session_id=None):
        self.session_id = session_id or f"session_{int(time.time()*1000)}"
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.events = []
        self.messages_sent = 0
        self.responses_received = 0
        self.gateway_failures = 0
        self.errors = []
        self.hangs = []
        self.total_llm_ms = 0
        self.total_tts_ms = 0
        self.last_message_ts = None    # When was the last user message
        self.awaiting_response = False  # Are we waiting for a response?

    def to_dict(self):
        duration = 0
        if self.events:
            try:
                t0 = datetime.fromisoformat(self.events[0]['ts'])
                t1 = datetime.fromisoformat(self.events[-1]['ts'])
                duration = (t1 - t0).total_seconds()
            except (ValueError, KeyError):
                pass

        return {
            'session_id': self.session_id,
            'started_at': self.started_at,
            'duration_seconds': round(duration, 1),
            'messages_sent': self.messages_sent,
            'responses_received': self.responses_received,
            'gateway_failures': self.gateway_failures,
            'errors': self.errors,
            'hangs': self.hangs,
            'avg_llm_ms': round(self.total_llm_ms / max(self.responses_received, 1)),
            'avg_tts_ms': round(self.total_tts_ms / max(self.responses_received, 1)),
            'event_count': len(self.events),
            'events': self.events[-50:],  # Keep last 50 events in summary
        }


class ClientTracker:
    """Tracks all session state for one client."""

    def __init__(self, username):
        self.username = username
        self.lock = threading.Lock()
        self.current_session = None
        self.consecutive_gw_failures = 0
        self.last_heartbeat_logged = 0  # timestamp of last logged heartbeat
        self.events_file = EVENTS_DIR / f"{username}.jsonl"
        self.session_dir = SESSIONS_DIR / username
        self.session_dir.mkdir(parents=True, exist_ok=True)

    def process_event(self, event_type, ts, source, details=None, raw_line=None):
        """Process a parsed event."""
        with self.lock:
            # Throttle heartbeat events — log first one then every 30s
            if event_type in ('heartbeat', 'claw_heartbeat'):
                now = time.time()
                if now - self.last_heartbeat_logged < 30:
                    return None  # Skip noisy heartbeats
                self.last_heartbeat_logged = now

            # Skip auth events (noisy, one per request)
            if event_type == 'auth':
                return None

            severity = self._classify_severity(event_type)
            event = {
                'ts': ts.isoformat() if isinstance(ts, datetime) else ts,
                'type': event_type,
                'source': source,
                'severity': severity,
            }
            if details:
                event['details'] = details

            # Write to JSONL event stream
            try:
                with open(self.events_file, 'a') as f:
                    f.write(json.dumps(event) + '\n')
            except OSError as e:
                print(f"[{self.username}] Failed to write event: {e}")

            # Session management
            self._update_session(event_type, event, details)

            # Anomaly detection
            self._check_anomalies(event_type, event, details)

            return event

    def _classify_severity(self, event_type):
        if event_type in ('double_empty', 'both_failed', 'gateway_error',
                          'zai_fallback_fail', 'restart_flag'):
            return 'critical'
        if event_type in ('ws_connect_failed', 'empty_response', 'session_recovery',
                          'claw_ws_closed', 'claw_sigterm', 'stream_exit', 'stt_error'):
            return 'error'
        if event_type in ('retry', 'claw_agent_timeout', 'filtered_stt',
                          'zai_fallback_ok', 'skipping_tts'):
            return 'warning'
        if event_type in ('fast_lane_explicit', 'fast_lane_auto',
                          'fast_lane_delivered', 'main_in_flight_cleared'):
            return 'info'
        return 'info'

    def _update_session(self, event_type, event, details):
        """Update session state based on event."""
        # Start new session on conversation request (or if gap too large)
        if event_type == 'conversation_request':
            msg = (details or {}).get('message', '')
            session_id = (details or {}).get('session_id')

            if msg == '__session_start__' or not self.current_session:
                self._finalize_session()
                self.current_session = Session(session_id)

            elif self.current_session and self.current_session.last_message_ts:
                try:
                    last = datetime.fromisoformat(self.current_session.last_message_ts)
                    now = datetime.fromisoformat(event['ts'])
                    if (now - last).total_seconds() > SESSION_GAP_SECONDS:
                        self._finalize_session()
                        self.current_session = Session(session_id)
                except (ValueError, TypeError):
                    pass

            if self.current_session:
                self.current_session.messages_sent += 1
                self.current_session.last_message_ts = event['ts']
                self.current_session.awaiting_response = True

        # Track response received
        if event_type in ('text_done', 'claw_agent_response'):
            if self.current_session:
                self.current_session.responses_received += 1
                self.current_session.awaiting_response = False

        # Track timing
        if event_type == 'llm_inference' and self.current_session:
            try:
                ms = int((details or {}).get('ms', 0))
                self.current_session.total_llm_ms += ms
            except (ValueError, TypeError):
                pass

        if event_type == 'tts_timing' and self.current_session:
            try:
                ms = int((details or {}).get('total_ms', 0))
                self.current_session.total_tts_ms += ms
            except (ValueError, TypeError):
                pass

        # Track failures
        if event_type == 'ws_connect_failed' and self.current_session:
            self.current_session.gateway_failures += 1

        # Track errors
        if event.get('severity') in ('error', 'critical') and self.current_session:
            self.current_session.errors.append({
                'ts': event['ts'],
                'type': event_type,
                'details': details,
            })

        # Add to session events
        if self.current_session:
            self.current_session.events.append(event)

        # Container restart = finalize session
        if event_type in ('sigterm', 'claw_sigterm'):
            self._finalize_session()

    def _finalize_session(self):
        """Save completed session to disk."""
        if not self.current_session or not self.current_session.events:
            return

        session_data = self.current_session.to_dict()
        ts_str = self.current_session.started_at.replace(':', '-').replace('+', '_')[:19]
        filename = f"{ts_str}.json"

        try:
            with open(self.session_dir / filename, 'w') as f:
                json.dump(session_data, f, indent=2)
        except OSError as e:
            print(f"[{self.username}] Failed to save session: {e}")

        self.current_session = None

    def _check_anomalies(self, event_type, event, details):
        """Detect and alert on problematic patterns."""

        # Gateway failure tracking
        if event_type == 'ws_connect_failed':
            self.consecutive_gw_failures += 1
            reason = str((details or {}).get('reason', ''))

            if 'NOT_PAIRED' in reason:
                self._raise_alert('not_paired',
                    'Device pairing lost — gateway rejecting connections',
                    details)

            if self.consecutive_gw_failures >= 3:
                self._raise_alert('gateway_down',
                    f"{self.consecutive_gw_failures} consecutive gateway failures",
                    details)

        elif event_type in ('text_done', 'claw_agent_response', 'claw_listening'):
            if self.consecutive_gw_failures > 0:
                self.consecutive_gw_failures = 0
                self._clear_alert('gateway_down')
                self._clear_alert('not_paired')

        # Double empty = critical
        if event_type == 'double_empty':
            self._raise_alert('session_poisoned',
                'Double empty response — session needs restart')

        # Slow LLM
        if event_type == 'llm_inference':
            ms = (details or {}).get('ms', 0)
            if isinstance(ms, (int, float)) and ms > 30000:
                self._raise_alert('slow_llm',
                    f"LLM inference took {ms}ms (>30s threshold)",
                    details)
            else:
                self._clear_alert('slow_llm')

        # Container restart
        if event_type in ('sigterm', 'claw_sigterm'):
            # Not really an alert to keep — just log it
            pass

    def _raise_alert(self, alert_type, message, details=None):
        alert = {
            'ts': datetime.now(timezone.utc).isoformat(),
            'client': self.username,
            'type': alert_type,
            'message': message,
        }
        if details:
            alert['details'] = details

        alert_file = ALERTS_DIR / f"{self.username}-{alert_type}.json"
        try:
            with open(alert_file, 'w') as f:
                json.dump(alert, f, indent=2)
            print(f"[ALERT] {self.username}: {alert_type} — {message}")
        except OSError:
            pass

    def _clear_alert(self, alert_type):
        alert_file = ALERTS_DIR / f"{self.username}-{alert_type}.json"
        try:
            if alert_file.exists():
                alert_file.unlink()
        except OSError:
            pass


# ── Log Tailer ─────────────────────────────────────────────────────────────────
def tail_container(container_name, username, source, tracker):
    """Tail a container's logs and feed events to tracker."""
    patterns = OVU_PATTERNS if source == 'ovu' else CLAW_PATTERNS

    # Noise filters
    noise = ('health/ready', 'SupertonicProvider', '/static/', '.css?', '.js?',
             '/api/faces', '/sw.js', 'apple-touch-icon', 'favicon',
             '/api/music', '/api/canvas/manifest', '/api/auth/check',
             'Press CTRL+C', 'Debug mode', 'Serving Flask', 'Running on',
             'werkzeug:127.0.0.1', 'bonjour')

    while True:
        try:
            cmd_str = f"docker logs --follow --since 30s --timestamps {container_name} 2>&1"
            proc = subprocess.Popen(
                DOCKER_CMD + [cmd_str],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )

            for line in proc.stdout:
                line = line.rstrip()
                if not line:
                    continue

                # Skip noise
                if any(n in line for n in noise):
                    continue

                ts = parse_timestamp(line)

                # Try each pattern
                matched = False
                for event_type, pattern in patterns:
                    m = pattern.search(line)
                    if not m:
                        continue
                    matched = True

                    details = _extract_details(event_type, m)
                    tracker.process_event(event_type, ts, source, details, line)
                    break

                # Log unmatched non-trivial lines as raw events (only for important ones)
                if not matched and source == 'ovu':
                    # Capture HTTP conversation requests that matched werkzeug but not our patterns
                    conv_match = re.search(r'"POST /api/conversation\?stream=1 HTTP/\d\.\d" (\d+)', line)
                    if conv_match:
                        status = int(conv_match.group(1))
                        if status != 200:
                            tracker.process_event('http_error', ts, source,
                                {'path': '/api/conversation', 'status': status}, line)

            proc.wait()

        except Exception as e:
            print(f"[{username}/{source}] Tail error: {e}")

        # Container might have restarted — wait and retry
        time.sleep(5)


def _extract_details(event_type, match):
    """Extract structured details from a regex match."""
    g = match.groups()
    if not g:
        return None

    if event_type in ('call_start', 'call_end'):
        return {'session_id': g[0]}

    if event_type in ('tool_start', 'tool_result'):
        detail = {'tool': g[0]}
        if len(g) > 1 and g[1]:
            # Parse key=value detail (e.g. "file_path=/some/path.py")
            eq = g[1].find('=')
            if eq > 0:
                detail[g[1][:eq]] = g[1][eq+1:]
        return detail

    if event_type == 'conversation_request':
        try:
            # It's a Python dict repr — parse carefully
            raw = g[0]
            # Extract just the message and session_id safely
            msg_match = re.search(r"'message':\s*'([^']*)'", raw)
            sid_match = re.search(r"'session_id':\s*'([^']*)'", raw)
            tts_match = re.search(r"'tts_provider':\s*'([^']*)'", raw)
            return {
                'message': msg_match.group(1) if msg_match else raw[:200],
                'session_id': sid_match.group(1) if sid_match else None,
                'tts_provider': tts_match.group(1) if tts_match else None,
            }
        except Exception:
            return {'raw': g[0][:200]}

    if event_type == 'ws_connect_attempt':
        return {'attempt': int(g[0]), 'max': int(g[1])}

    if event_type == 'ws_connect_failed':
        return {'reason': g[0]}

    if event_type == 'context_timing':
        return {'ms': int(g[0]), 'parts': int(g[1]), 'chars': int(g[2])}

    if event_type == 'llm_inference':
        d = {'ms': int(g[0]), 'tools': int(g[1])}
        if g[2] is not None:
            d['est_input_tokens'] = int(g[2])
            d['est_output_tokens'] = int(g[3])
        return d

    if event_type == 'tts_timing':
        return {'clean_ms': int(g[0]), 'generate_ms': int(g[1]),
                'total_ms': int(g[2]), 'chars': int(g[3])}

    if event_type == 'text_done':
        return {'chars': int(g[0])}

    if event_type == 'empty_response':
        return {'ms': int(g[0])}

    if event_type == 'claw_agent_response':
        return {'ms': int(g[0])}

    if event_type == 'claw_agent_timeout':
        return {'timeout_ms': int(g[0])}

    if event_type == 'heartbeat':
        return {'elapsed_s': float(g[0])}

    if event_type == 'stream_exit':
        return {'unprocessed': int(g[0])}

    if event_type == 'session_reset':
        return {'counter': int(g[0])}

    if event_type == 'session_recovery':
        return {'new_key': g[0]}

    if event_type == 'auth':
        return {'user_id': g[0]}

    if event_type == 'startup':
        return {'port': int(g[0])}

    if event_type in ('gateway_error', 'filtered_stt', 'tts_sentence',
                       'claw_compaction', 'zai_fallback_fail'):
        return {'text': g[0][:200]}

    if event_type == 'zai_fallback_ok':
        return {'chars': int(g[0])}

    return None


# ── Report Generator ───────────────────────────────────────────────────────────
def generate_report(trackers):
    """Generate a daily report across all clients."""
    today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    report = {
        'date': today,
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'clients': {},
    }

    for username, tracker in trackers.items():
        events_file = tracker.events_file
        if not events_file.exists():
            continue

        # Count today's events
        stats = defaultdict(int)
        errors = []
        messages = []
        response_times = []
        tts_times = []

        try:
            with open(events_file) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        evt = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    if not evt.get('ts', '').startswith(today):
                        continue

                    etype = evt.get('type', '')
                    stats[etype] += 1

                    if evt.get('severity') in ('error', 'critical'):
                        errors.append(evt)

                    if etype == 'conversation_request':
                        msg = (evt.get('details') or {}).get('message', '')
                        if msg and msg != '__session_start__':
                            messages.append({
                                'ts': evt['ts'],
                                'message': msg[:200],
                            })

                    if etype == 'llm_inference':
                        ms = (evt.get('details') or {}).get('ms')
                        if ms:
                            response_times.append(ms)

                    if etype == 'tts_timing':
                        ms = (evt.get('details') or {}).get('total_ms')
                        if ms:
                            tts_times.append(ms)

        except OSError:
            continue

        if not stats:
            continue

        # Completed sessions today
        session_files = list(tracker.session_dir.glob(f"{today}*.json"))

        # Collect user-submitted issue reports for today from the client's runtime dir
        issue_reports = []
        issue_reports_dir = CLIENTS_DIR / username / 'openvoiceui' / 'issue-reports'
        try:
            if issue_reports_dir.exists():
                for rfile in sorted(issue_reports_dir.glob(f'{today}_*.json')):
                    try:
                        issue_reports.append(json.loads(rfile.read_text()))
                    except Exception:
                        pass
        except PermissionError:
            pass

        client_report = {
            'total_events': sum(stats.values()),
            'messages_sent': stats.get('conversation_request', 0),
            'responses_received': stats.get('text_done', 0) + stats.get('claw_agent_response', 0),
            'gateway_failures': stats.get('ws_connect_failed', 0),
            'double_empties': stats.get('double_empty', 0),
            'session_resets': stats.get('session_reset', 0),
            'retries': stats.get('retry', 0),
            'container_restarts': stats.get('sigterm', 0) + stats.get('claw_sigterm', 0),
            'completed_sessions': len(session_files),
            'avg_llm_ms': round(sum(response_times) / max(len(response_times), 1)) if response_times else None,
            'max_llm_ms': max(response_times) if response_times else None,
            'avg_tts_ms': round(sum(tts_times) / max(len(tts_times), 1)) if tts_times else None,
            'errors': errors[-20:],
            'messages': messages[-50:],
            'issue_reports': issue_reports,
            'event_breakdown': dict(stats),
        }
        report['clients'][username] = client_report

    # Also include clients who submitted issue reports today but had no session events
    for client_dir in sorted(CLIENTS_DIR.iterdir()):
        username = client_dir.name
        if username in report['clients']:
            continue
        issue_reports_dir = client_dir / 'openvoiceui' / 'issue-reports'
        try:
            exists = issue_reports_dir.exists()
        except PermissionError:
            continue
        if not exists:
            continue
        day_reports = []
        for rfile in sorted(issue_reports_dir.glob(f'{today}_*.json')):
            try:
                day_reports.append(json.loads(rfile.read_text()))
            except Exception:
                pass
        if day_reports:
            report['clients'][username] = {
                'total_events': 0, 'messages_sent': 0, 'responses_received': 0,
                'gateway_failures': 0, 'double_empties': 0, 'session_resets': 0,
                'retries': 0, 'container_restarts': 0, 'completed_sessions': 0,
                'avg_llm_ms': None, 'max_llm_ms': None, 'avg_tts_ms': None,
                'errors': [], 'messages': [], 'issue_reports': day_reports,
                'event_breakdown': {},
            }

    # Write report
    report_file = REPORTS_DIR / f"{today}.json"
    try:
        with open(report_file, 'w') as f:
            json.dump(report, f, indent=2)
        print(f"[report] Wrote daily report: {report_file}")
    except OSError as e:
        print(f"[report] Failed to write: {e}")

    # Also write a human-readable summary
    _write_summary(report, today)

    return report


def _write_summary(report, today):
    """Write a human-readable markdown summary."""
    lines = [
        f"# JamBot Session Report — {today}",
        f"Generated: {report['generated_at']}",
        "",
    ]

    if not report['clients']:
        lines.append("No client activity today.")
    else:
        # Overview table
        lines.append("## Overview")
        lines.append("")
        lines.append("| Client | Messages | Responses | GW Fails | Errors | Avg LLM | Avg TTS | Issues |")
        lines.append("|--------|----------|-----------|----------|--------|---------|---------|--------|")

        for client, data in sorted(report['clients'].items()):
            llm = f"{data['avg_llm_ms']}ms" if data.get('avg_llm_ms') else "—"
            tts = f"{data['avg_tts_ms']}ms" if data.get('avg_tts_ms') else "—"
            err_count = len(data.get('errors', []))
            issue_count = len(data.get('issue_reports', []))
            issue_flag = f"⚠️ {issue_count}" if issue_count else "—"
            lines.append(
                f"| {client} | {data['messages_sent']} | {data['responses_received']} "
                f"| {data['gateway_failures']} | {err_count} | {llm} | {tts} | {issue_flag} |"
            )

        lines.append("")

        # Per-client details
        for client, data in sorted(report['clients'].items()):
            lines.append(f"## {client}")
            lines.append("")

            if data.get('errors'):
                lines.append("### Errors")
                for err in data['errors'][-10:]:
                    lines.append(f"- **{err['ts'][:19]}** `{err['type']}` — {json.dumps(err.get('details', {}))[:150]}")
                lines.append("")

            if data.get('issue_reports'):
                lines.append("### User Issue Reports")
                for r in data['issue_reports']:
                    ts = r.get('ts', '')[:19]
                    itype = r.get('type', 'unknown')
                    desc = r.get('description', '')[:200]
                    ctx = r.get('context', {})
                    platform = ctx.get('platform', '')
                    lines.append(f"- **{ts}** `{itype}` — {desc}")
                    if platform:
                        lines.append(f"  - Platform: {platform}")
                lines.append("")

            if data.get('messages'):
                lines.append("### User Messages (Inquiries)")
                for msg in data['messages'][-20:]:
                    lines.append(f"- **{msg['ts'][:19]}** \"{msg['message']}\"")
                lines.append("")

            # Session timeline
            lines.append(f"### Stats")
            lines.append(f"- Sessions: {data.get('completed_sessions', 0)}")
            lines.append(f"- Gateway failures: {data['gateway_failures']}")
            lines.append(f"- Retries: {data.get('retries', 0)}")
            lines.append(f"- Double empties: {data.get('double_empties', 0)}")
            lines.append(f"- Container restarts: {data.get('container_restarts', 0)}")
            if data.get('max_llm_ms'):
                lines.append(f"- Max LLM time: {data['max_llm_ms']}ms")
            lines.append("")

    summary_file = REPORTS_DIR / f"{today}-summary.md"
    try:
        with open(summary_file, 'w') as f:
            f.write('\n'.join(lines) + '\n')
        print(f"[report] Wrote summary: {summary_file}")
    except OSError as e:
        print(f"[report] Failed to write summary: {e}")


# ── Event File Rotation ───────────────────────────────────────────────────────
def rotate_events():
    """Rotate event files daily to prevent unbounded growth."""
    today = datetime.now(timezone.utc).strftime('%Y-%m-%d')

    for events_file in EVENTS_DIR.glob('*.jsonl'):
        # Skip already-archived files — their names contain a date (e.g. brad-2026-03-10.jsonl).
        # Processing them again compounded the date suffix indefinitely.
        if re.search(r'\d{4}-\d{2}-\d{2}', events_file.name):
            continue
        if not events_file.stat().st_size:
            continue

        # Read events, keep only today's
        today_events = []
        archive_events = []

        try:
            with open(events_file) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        evt = json.loads(line)
                        if evt.get('ts', '').startswith(today):
                            today_events.append(line)
                        else:
                            archive_events.append(line)
                    except json.JSONDecodeError:
                        continue
        except OSError:
            continue

        if not archive_events:
            continue

        # Archive old events
        # Strip any existing date suffix to get the base username
        # (prevents cascading names like brad-2026-03-10-2026-03-10-...)
        username = re.sub(r'-\d{4}-\d{2}-\d{2}.*$', '', events_file.stem)
        yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime('%Y-%m-%d')
        archive_file = EVENTS_DIR / f"{username}-{yesterday}.jsonl"

        try:
            with open(archive_file, 'a') as f:
                for line in archive_events:
                    f.write(line + '\n')

            # Rewrite current file with only today's events
            with open(events_file, 'w') as f:
                for line in today_events:
                    f.write(line + '\n')

            print(f"[rotate] Archived {len(archive_events)} events for {username}")
        except OSError as e:
            print(f"[rotate] Error: {e}")


# ── Hang Detector ─────────────────────────────────────────────────────────────
def check_hangs(trackers):
    """Periodically check for hung sessions (message sent, no response)."""
    while True:
        time.sleep(30)  # Check every 30 seconds
        now = datetime.now(timezone.utc)

        for username, tracker in trackers.items():
            with tracker.lock:
                s = tracker.current_session
                if not s or not s.awaiting_response or not s.last_message_ts:
                    continue

                try:
                    last_msg = datetime.fromisoformat(s.last_message_ts)
                    elapsed = (now - last_msg).total_seconds()
                except (ValueError, TypeError):
                    continue

                if elapsed > HANG_THRESHOLD_SECONDS:
                    # Only alert once per hang
                    hang_id = f"{s.session_id}_{s.messages_sent}"
                    if any(h.get('id') == hang_id for h in s.hangs):
                        continue

                    s.hangs.append({
                        'id': hang_id,
                        'ts': now.isoformat(),
                        'waited_seconds': round(elapsed, 1),
                    })

                    tracker._raise_alert('hung_session',
                        f"Waiting {round(elapsed)}s for response (message #{s.messages_sent})")
                    print(f"[HANG] {username}: {round(elapsed)}s waiting for response")


# ── Main ───────────────────────────────────────────────────────────────────────
def main():
    # Ensure dirs exist
    for d in [EVENTS_DIR, SESSIONS_DIR, REPORTS_DIR, ALERTS_DIR]:
        d.mkdir(parents=True, exist_ok=True)

    # Handle --report flag for manual report generation
    if '--report' in sys.argv:
        trackers = {}
        for client in load_clients():
            trackers[client['username']] = ClientTracker(client['username'])
        report = generate_report(trackers)
        # Print summary
        for client, data in (report.get('clients') or {}).items():
            print(f"\n{client}: {data['messages_sent']} messages, "
                  f"{data['responses_received']} responses, "
                  f"{data['gateway_failures']} gw failures")
        return

    # Load clients
    clients = load_clients()
    if not clients:
        print("[monitor] No clients in registry — exiting")
        sys.exit(1)

    trackers = {}
    threads = []

    print(f"[monitor] Starting session monitor for {len(clients)} clients")

    for client in clients:
        username = client['username']
        tracker = ClientTracker(username)
        trackers[username] = tracker

        containers = client.get('containers', {})

        # Tail OVU logs
        ovu_name = containers.get('openvoiceui', f'openvoiceui-{username}')
        t = threading.Thread(
            target=tail_container,
            args=(ovu_name, username, 'ovu', tracker),
            name=f"tail-ovu-{username}",
            daemon=True,
        )
        t.start()
        threads.append(t)

        # Tail OpenClaw logs
        claw_name = containers.get('openclaw', f'openclaw-{username}')
        t = threading.Thread(
            target=tail_container,
            args=(claw_name, username, 'claw', tracker),
            name=f"tail-claw-{username}",
            daemon=True,
        )
        t.start()
        threads.append(t)

    print(f"[monitor] Tailing {len(threads)} container logs")

    # Start hang detector
    hang_thread = threading.Thread(
        target=check_hangs,
        args=(trackers,),
        name="hang-detector",
        daemon=True,
    )
    hang_thread.start()

    # Graceful shutdown
    def shutdown(signum, frame):
        print(f"\n[monitor] Shutting down (signal {signum})...")
        # Finalize all sessions
        for tracker in trackers.values():
            tracker._finalize_session()
        # Final report
        generate_report(trackers)
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    # Periodic report + rotation loop
    last_report = time.time()
    last_rotation = time.time()

    while True:
        time.sleep(60)

        now = time.time()

        # Hourly report
        if now - last_report >= REPORT_INTERVAL_SECONDS:
            generate_report(trackers)
            last_report = now

        # Daily rotation (check once per hour)
        if now - last_rotation >= REPORT_INTERVAL_SECONDS:
            rotate_events()
            last_rotation = now


def load_clients():
    """Load client list from registry."""
    try:
        with open(REGISTRY) as f:
            reg = json.load(f)
        return reg.get('users', [])
    except (OSError, json.JSONDecodeError) as e:
        print(f"[monitor] Failed to load registry: {e}")
        return []


if __name__ == '__main__':
    main()
