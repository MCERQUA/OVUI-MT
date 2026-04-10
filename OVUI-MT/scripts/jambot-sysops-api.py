#!/usr/bin/env python3
"""
jambot-sysops-api.py — System Operations API for the dashboard.
Provides job triggers, log access, container management, and cron toggle.
Port 5198, binds 127.0.0.1 only (proxied via nginx /sysops/).
"""

import http.server
import json
import subprocess
import threading
import os
import re
import time
from urllib.parse import urlparse, parse_qs

PORT = 5198
BIND = '127.0.0.1'
HEARTBEAT_DIR = '/mnt/system/monitoring/heartbeat'
LOG_DIR = '/home/mike/MIKE-AI/logs'
STATUS_SCRIPT = '/home/mike/MIKE-AI/scripts/jambot-system-ops-status.sh'

JOBS = {
    'nightly-report': {
        'name': 'Session Report',
        'cmd': '/usr/bin/python3 /home/mike/MIKE-AI/scripts/jambot-session-monitor.py --report',
        'log': f'{LOG_DIR}/jambot-nightly-report.log',
        'cron_match': r'jambot-session-monitor\.py.*--report',
    },
    'backup': {
        'name': 'Backup',
        'cmd': '/home/mike/MIKE-AI/scripts/jambot-backup.sh',
        'log': f'{LOG_DIR}/jambot-backup.log',
        'cron_match': r'jambot-backup\.sh',
    },
    'agent-snapshots': {
        'name': 'Agent Snapshots',
        'cmd': '/usr/bin/bash /home/mike/MIKE-AI/scripts/jambot-init-agent-repos.sh',
        'log': f'{LOG_DIR}/jambot-agent-snapshots.log',
        'cron_match': r'jambot-init-agent-repos\.sh',
    },
    'container-status': {
        'name': 'Container Status',
        'cmd': '/home/mike/MIKE-AI/scripts/jambot-update-container-status.sh',
        'log': '/home/mike/monitoring/events/containers.json',
        'cron_match': r'jambot-update-container-status\.sh',
    },
    'watchdog': {
        'name': 'Watchdog',
        'cmd': 'bash /home/mike/MIKE-AI/scripts/jambot-watchdog.sh',
        'log': f'{LOG_DIR}/jambot-watchdog.log',
        'cron_match': r'jambot-watchdog\.sh',
    },
    'health-monitor': {
        'name': 'Health Monitor',
        'cmd': '/usr/bin/bash /home/mike/MIKE-AI/scripts/jambot-health-monitor.sh',
        'log': f'{LOG_DIR}/jambot-health-monitor.log',
        'cron_match': r'jambot-health-monitor\.sh',
    },
    'game-catalog': {
        'name': 'Game Catalog',
        'cmd': '/bin/bash /home/mike/MIKE-AI/scripts/sync-game-catalog.sh',
        'log': f'{LOG_DIR}/sync-game-catalog.log',
        'cron_match': r'sync-game-catalog\.sh',
    },
    'idle-suspend': {
        'name': 'Idle Suspend',
        'cmd': '/bin/bash /home/mike/MIKE-AI/scripts/jambot-idle-suspend.sh',
        'log': f'{LOG_DIR}/jambot-idle-suspend.log',
        'cron_match': r'jambot-idle-suspend\.sh',
    },
    'usage-costs': {
        'name': 'Usage Costs',
        'cmd': '/usr/bin/python3 /home/mike/MIKE-AI/scripts/jambot-usage-costs.py',
        'log': None,
        'cron_match': r'jambot-usage-costs\.py',
    },
    'src-call-processor': {
        'name': 'SRC Calls',
        'cmd': '/home/mike/MIKE-AI/tools/pyenv/bin/python3 /home/mike/MIKE-AI/scripts/jambot-src-call-processor.py',
        'log': f'{LOG_DIR}/src-call-processor.log',
        'cron_match': r'jambot-src-call-processor\.py',
    },
}

_running = {}


def sanitize(s):
    return re.sub(r'[^a-zA-Z0-9_-]', '', s)


def jb(data, code=200):
    return json.dumps(data, default=str).encode(), code


def trigger_job(job_id):
    job_id = sanitize(job_id)
    if job_id not in JOBS:
        return jb({'error': f'Unknown job: {job_id}'}, 404)
    if _running.get(job_id):
        return jb({'error': f'{job_id} already running'}, 409)

    job = JOBS[job_id]
    _running[job_id] = True

    def run():
        try:
            subprocess.run(
                job['cmd'], shell=True, timeout=600,
                stdout=open(job['log'], 'a') if job['log'] else subprocess.DEVNULL,
                stderr=subprocess.STDOUT
            )
        except Exception:
            pass
        finally:
            os.makedirs(HEARTBEAT_DIR, exist_ok=True)
            with open(os.path.join(HEARTBEAT_DIR, job_id), 'w') as f:
                f.write(str(int(time.time())))
            _running[job_id] = False
            # Regenerate the dashboard JSON so the UI updates immediately
            try:
                subprocess.run(['bash', STATUS_SCRIPT], timeout=30,
                               capture_output=True)
            except Exception:
                pass

    threading.Thread(target=run, daemon=True).start()
    return jb({'ok': True, 'job': job_id})


def toggle_job(job_id):
    job_id = sanitize(job_id)
    if job_id not in JOBS:
        return jb({'error': f'Unknown job: {job_id}'}, 404)

    pattern = JOBS[job_id].get('cron_match')
    if not pattern:
        return jb({'error': 'No cron pattern'}, 400)

    result = subprocess.run(['crontab', '-l'], capture_output=True, text=True)
    if result.returncode != 0:
        return jb({'error': 'Failed to read crontab'}, 500)

    lines = result.stdout.split('\n')
    new_lines, toggled, enabled = [], False, None

    for line in lines:
        if re.search(pattern, line):
            if line.startswith('#DISABLED# '):
                new_lines.append(line[11:])
                enabled = True
            elif not line.startswith('#'):
                new_lines.append('#DISABLED# ' + line)
                enabled = False
            else:
                new_lines.append(line)
            toggled = True
        else:
            new_lines.append(line)

    if not toggled:
        return jb({'error': 'Cron entry not found'}, 404)

    proc = subprocess.run(['crontab', '-'], input='\n'.join(new_lines),
                          text=True, capture_output=True)
    if proc.returncode != 0:
        return jb({'error': 'Failed to write crontab'}, 500)

    return jb({'ok': True, 'job': job_id, 'enabled': enabled})


def get_log(job_id, lines=50):
    job_id = sanitize(job_id)
    if job_id not in JOBS:
        return jb({'error': 'Unknown job'}, 404)
    log_path = JOBS[job_id].get('log')
    if not log_path or not os.path.exists(log_path):
        return jb({'error': 'No log file'}, 404)
    result = subprocess.run(
        ['tail', '-n', str(min(int(lines), 200)), log_path],
        capture_output=True, text=True, timeout=5
    )
    return jb({'job': job_id, 'lines': result.stdout.split('\n')})


def get_container(name):
    name = sanitize(name)
    try:
        out = subprocess.run(
            ['sg', 'docker', '-c', f'docker inspect {name}'],
            capture_output=True, text=True, timeout=10
        )
        if out.returncode != 0:
            return jb({'error': 'Container not found'}, 404)
        info = json.loads(out.stdout)[0]

        stats = {}
        try:
            sr = subprocess.run(
                ['sg', 'docker', '-c',
                 f'docker stats {name} --no-stream --format "{{{{.MemUsage}}}}|{{{{.CPUPerc}}}}|{{{{.PIDs}}}}"'],
                capture_output=True, text=True, timeout=10
            )
            if sr.returncode == 0:
                p = sr.stdout.strip().split('|')
                stats = {'memory': p[0].strip(), 'cpu': p[1].strip(),
                         'pids': p[2].strip() if len(p) > 2 else '?'}
        except Exception:
            pass

        return jb({
            'name': name,
            'status': info['State']['Status'],
            'started': info['State']['StartedAt'],
            'finished': info['State'].get('FinishedAt', ''),
            'image': info['Config']['Image'],
            'memory_limit': info.get('HostConfig', {}).get('Memory', 0),
            'cpu_limit': info.get('HostConfig', {}).get('NanoCpus', 0),
            'restart_count': info.get('RestartCount', 0),
            'networks': list(info.get('NetworkSettings', {}).get('Networks', {}).keys()),
            'env_count': len(info.get('Config', {}).get('Env', [])),
            'stats': stats,
        })
    except Exception as e:
        return jb({'error': str(e)}, 500)


def get_container_logs(name, lines=30):
    name = sanitize(name)
    try:
        r = subprocess.run(
            ['sg', 'docker', '-c', f'docker logs --tail {min(int(lines), 100)} --timestamps {name}'],
            capture_output=True, text=True, timeout=10
        )
        combined = (r.stdout + r.stderr)[-5000:]
        return jb({'name': name, 'logs': combined.split('\n')})
    except Exception as e:
        return jb({'error': str(e)}, 500)


def restart_container(name):
    name = sanitize(name)

    def do_it():
        subprocess.run(
            ['sg', 'docker', '-c', f'docker restart {name}'],
            timeout=90, capture_output=True
        )

    threading.Thread(target=do_it, daemon=True).start()
    return jb({'ok': True, 'name': name})


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        import sys
        sys.stderr.write(f"[sysops] {self.client_address[0]} {fmt % args}\n")

    def send_json(self, payload, code=200):
        if isinstance(payload, tuple):
            payload, code = payload
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET,POST,OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()
        self.wfile.write(payload if isinstance(payload, bytes) else json.dumps(payload).encode())

    def do_OPTIONS(self):
        self.send_json(b'{}')

    def do_GET(self):
        parsed = urlparse(self.path)
        parts = [p for p in parsed.path.strip('/').split('/') if p]
        qs = parse_qs(parsed.query)

        if parts == ['health']:
            self.send_json(jb({'ok': True, 'ts': int(time.time())}))
        elif parts == ['jobs']:
            self.send_json(jb({k: {'name': v['name'], 'has_log': bool(v.get('log')),
                                    'running': _running.get(k, False)} for k, v in JOBS.items()}))
        elif len(parts) == 2 and parts[0] == 'log':
            self.send_json(get_log(parts[1], int(qs.get('lines', ['50'])[0])))
        elif len(parts) == 2 and parts[0] == 'container':
            self.send_json(get_container(parts[1]))
        elif len(parts) == 3 and parts[0] == 'container' and parts[2] == 'logs':
            self.send_json(get_container_logs(parts[1], int(qs.get('lines', ['30'])[0])))
        else:
            self.send_json(jb({'error': 'Not found'}, 404))

    def do_POST(self):
        parts = [p for p in urlparse(self.path).path.strip('/').split('/') if p]

        if len(parts) == 2 and parts[0] == 'trigger':
            self.send_json(trigger_job(parts[1]))
        elif len(parts) == 2 and parts[0] == 'toggle':
            self.send_json(toggle_job(parts[1]))
        elif len(parts) == 3 and parts[0] == 'container' and parts[2] == 'restart':
            self.send_json(restart_container(parts[1]))
        else:
            self.send_json(jb({'error': 'Not found'}, 404))


if __name__ == '__main__':
    os.makedirs(HEARTBEAT_DIR, exist_ok=True)
    server = http.server.HTTPServer((BIND, PORT), Handler)
    print(f'SysOps API listening on {BIND}:{PORT}')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
