#!/usr/bin/env python3
"""
jambot-wakeup-service.py — Auto-start suspended client containers on demand.

Listens on localhost:5199. When nginx gets a 502 (containers down), it proxies
to this service which starts the containers and serves a "loading" page.

Endpoints:
  GET  /wakeup/<username>  — Start containers, return loading page (HTML)
  GET  /status/<username>  — JSON: {"running": true/false, "starting": false}
  POST /update/<username>  — Recreate containers with latest image
  GET  /health             — Service health check
"""

import json
import os
import subprocess
import threading
import time
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse

REGISTRY = "/mnt/system/base/registry.json"
STATE_DIR = "/mnt/system/monitoring/idle-suspend"
LOG_FILE = "/home/mike/MIKE-AI/logs/jambot-wakeup-service.log"
PORT = 5199

# Track in-progress wakeups/updates to prevent duplicate starts
_starting = {}  # username -> timestamp
_updating = {}  # username -> timestamp
_lock = threading.Lock()

os.makedirs(STATE_DIR, exist_ok=True)


def log(msg):
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {msg}\n"
    try:
        with open(LOG_FILE, "a") as f:
            f.write(line)
    except Exception:
        pass


def get_registry_user(username):
    """Validate username exists in registry and return user entry."""
    try:
        with open(REGISTRY) as f:
            reg = json.load(f)
        for u in reg["users"]:
            if u["username"] == username and u.get("status") != "disabled":
                return u
    except Exception:
        pass
    return None


def is_container_running(container_name):
    try:
        result = subprocess.run(
            ["sg", "docker", "-c", f"docker inspect -f '{{{{.State.Running}}}}' {container_name}"],
            capture_output=True, text=True, timeout=5
        )
        return result.stdout.strip() == "true"
    except Exception:
        return False


def start_containers(username):
    """Start a client's containers in background thread."""
    compose_file = f"/mnt/clients/{username}/compose/docker-compose.yml"
    env_file = f"/mnt/clients/{username}/compose/.env"

    if not os.path.exists(compose_file):
        log(f"WAKEUP {username} FAIL — no compose file")
        return

    log(f"WAKEUP {username} starting containers...")

    try:
        # Start openclaw + openvoiceui via compose
        result = subprocess.run(
            ["sg", "docker", "-c", f"docker compose -f {compose_file} --env-file {env_file} up -d"],
            capture_output=True, text=True, timeout=120
        )
        if result.returncode != 0:
            log(f"WAKEUP {username} compose error: {result.stderr[:200]}")
        else:
            log(f"WAKEUP {username} compose up OK")

        # Reconnect to shared network (supertonic TTS etc)
        for ct in [f"openvoiceui-{username}", f"openclaw-{username}"]:
            subprocess.run(
                ["sg", "docker", "-c", f"docker network connect jambot-shared {ct}"],
                capture_output=True, text=True, timeout=10
            )

        # Start webdev containers if any exist
        webdev_containers = subprocess.run(
            ["sg", "docker", "-c", f"docker ps -a --filter name=webdev-{username} --format '{{{{.Names}}}}'"],
            capture_output=True, text=True, timeout=5
        )
        for wd in webdev_containers.stdout.strip().split("\n"):
            if wd:
                subprocess.run(
                    ["sg", "docker", "-c", f"docker start {wd}"],
                    capture_output=True, text=True, timeout=30
                )
                log(f"WAKEUP {username} started {wd}")

        # Record wakeup time (gives grace period before next suspend)
        with open(os.path.join(STATE_DIR, f"{username}.wakeup"), "w") as f:
            f.write(str(int(time.time())))

        # Fix device scopes (prevents NOT_PAIRED after wake)
        scope_result = subprocess.run(
            ["bash", "/home/mike/MIKE-AI/scripts/jambot-fix-device-scopes.sh", username],
            capture_output=True, text=True, timeout=15
        )
        if "fixed" in scope_result.stdout:
            log(f"WAKEUP {username} fixed device scopes")

        # Remove suspended marker
        suspended_file = os.path.join(STATE_DIR, f"{username}.suspended")
        if os.path.exists(suspended_file):
            os.rename(suspended_file, suspended_file + ".old")

        log(f"WAKEUP {username} complete")

    except Exception as e:
        log(f"WAKEUP {username} exception: {e}")
    finally:
        with _lock:
            _starting.pop(username, None)


def update_containers(username):
    """Recreate a client's containers with the latest image."""
    compose_file = f"/mnt/clients/{username}/compose/docker-compose.yml"
    env_file = f"/mnt/clients/{username}/compose/.env"

    if not os.path.exists(compose_file):
        log(f"UPDATE {username} FAIL — no compose file")
        return

    log(f"UPDATE {username} recreating containers with latest image...")

    try:
        # Pull latest image tags (they're local builds, so this is a no-op
        # but ensures compose sees the latest :latest)
        # Stop and recreate with force-recreate to pick up new image
        result = subprocess.run(
            ["sg", "docker", "-c",
             f"docker compose -f {compose_file} --env-file {env_file} up -d --force-recreate"],
            capture_output=True, text=True, timeout=180
        )
        if result.returncode != 0:
            log(f"UPDATE {username} compose error: {result.stderr[:300]}")
        else:
            log(f"UPDATE {username} compose recreate OK")

        # Reconnect to shared network
        for ct in [f"openvoiceui-{username}", f"openclaw-{username}"]:
            subprocess.run(
                ["sg", "docker", "-c", f"docker network connect jambot-shared {ct}"],
                capture_output=True, text=True, timeout=10
            )

        # Start webdev containers if any exist
        webdev_containers = subprocess.run(
            ["sg", "docker", "-c", f"docker ps -a --filter name=webdev-{username} --format '{{{{.Names}}}}'"],
            capture_output=True, text=True, timeout=5
        )
        for wd in webdev_containers.stdout.strip().split("\n"):
            if wd:
                subprocess.run(
                    ["sg", "docker", "-c", f"docker start {wd}"],
                    capture_output=True, text=True, timeout=30
                )

        log(f"UPDATE {username} complete")

    except Exception as e:
        log(f"UPDATE {username} exception: {e}")
    finally:
        with _lock:
            _updating.pop(username, None)


LOADING_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Starting Up...</title>
<style>
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    background: #0b0d13;
    color: #e4e6eb;
    display: flex;
    justify-content: center;
    align-items: center;
    min-height: 100vh;
    flex-direction: column;
    gap: 20px;
    padding: 24px;
    text-align: center;
}
.spinner {
    width: 48px; height: 48px;
    border: 4px solid #1e2230;
    border-top: 4px solid #4f8ff7;
    border-radius: 50%;
    animation: spin 1s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }
h1 { font-size: 1.5rem; font-weight: 500; }
p { color: #8b8fa3; font-size: 0.95rem; max-width: 480px; line-height: 1.5; }
.nudge {
    background: rgba(79, 143, 247, 0.08);
    border: 1px solid rgba(79, 143, 247, 0.2);
    border-radius: 12px;
    padding: 16px 24px;
    max-width: 480px;
    margin-top: 8px;
}
.nudge strong { color: #4f8ff7; }
.nudge p { color: #a0a4b8; font-size: 0.85rem; margin-top: 6px; }
.status { color: #4f8ff7; font-size: 0.85rem; margin-top: 8px; }
</style>
</head>
<body>
<div class="spinner"></div>
<h1>Waking Up Your AI</h1>
<p>Your AI agent went idle and was put to sleep. Starting it back up now...</p>
<div class="nudge">
    <strong>Your agent shouldn't be sleeping &mdash; it should be working.</strong>
    <p>When your business workflows are automated, your AI stays busy around the clock &mdash; handling leads, updating your website, posting content, and following up with customers. If it's sleeping, there's untapped potential. Ask your agent what it can automate for you.</p>
</div>
<div class="status" id="status">Connecting...</div>
<script>
const statusEl = document.getElementById('status');
let checks = 0;
const maxChecks = 30;
const username = window.location.hostname.split('.')[0];

function checkReady() {
    checks++;
    if (checks > maxChecks) {
        statusEl.textContent = 'Taking longer than expected. Please refresh in a moment.';
        return;
    }
    statusEl.textContent = `Starting up... (${checks * 3}s)`;
    fetch(window.location.href, { redirect: 'follow' })
        .then(r => {
            if (r.ok && r.headers.get('content-type')?.includes('text/html')) {
                return r.text().then(html => {
                    if (!html.includes('Starting Up...')) {
                        window.location.reload();
                    } else {
                        setTimeout(checkReady, 3000);
                    }
                });
            }
            setTimeout(checkReady, 3000);
        })
        .catch(() => setTimeout(checkReady, 3000));
}

setTimeout(checkReady, 5000);
</script>
</body>
</html>"""


class WakeupHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # suppress default access logs

    def do_GET(self):
        path = urlparse(self.path).path.strip("/")

        if path == "health":
            self._json(200, {"ok": True, "starting": dict(_starting)})
            return

        parts = path.split("/")
        if len(parts) != 2 or parts[0] not in ("wakeup", "status"):
            self._json(404, {"error": "not found"})
            return

        action, username = parts

        # Validate username
        user = get_registry_user(username)
        if not user:
            self._json(404, {"error": f"unknown user: {username}"})
            return

        oc_up = is_container_running(f"openclaw-{username}")
        ov_up = is_container_running(f"openvoiceui-{username}")

        if action == "status":
            with _lock:
                starting = username in _starting
            self._json(200, {
                "username": username,
                "running": oc_up and ov_up,
                "openclaw": oc_up,
                "openvoiceui": ov_up,
                "starting": starting,
            })
            return

        # action == "wakeup"
        if oc_up and ov_up:
            # Already running — redirect back to main site
            self.send_response(302)
            self.send_header("Location", f"https://{username}.jam-bot.com/")
            self.end_headers()
            return

        # Start containers if not already starting
        with _lock:
            if username not in _starting:
                _starting[username] = time.time()
                t = threading.Thread(target=start_containers, args=(username,), daemon=True)
                t.start()
                log(f"WAKEUP {username} triggered by HTTP request")

        # Return loading page
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.end_headers()
        self.wfile.write(LOADING_PAGE.encode())

    def do_POST(self):
        path = urlparse(self.path).path.strip("/")
        parts = path.split("/")

        if len(parts) != 2 or parts[0] != "update":
            self._json(404, {"error": "not found"})
            return

        username = parts[1]

        # Validate username
        user = get_registry_user(username)
        if not user:
            self._json(404, {"error": f"unknown user: {username}"})
            return

        # Check if already updating
        with _lock:
            if username in _updating:
                self._json(200, {"status": "already_updating"})
                return
            _updating[username] = time.time()

        # Run update in background thread
        t = threading.Thread(target=update_containers, args=(username,), daemon=True)
        t.start()
        log(f"UPDATE {username} triggered by HTTP request")

        self._json(200, {"status": "updating", "username": username})

    def _json(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    log(f"Wakeup service starting on port {PORT}")
    server = HTTPServer(("127.0.0.1", PORT), WakeupHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("Wakeup service stopped")
