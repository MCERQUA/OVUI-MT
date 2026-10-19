# Website Dev Servers

Each client can have multiple website projects, served via hot-reload dev servers embedded in the canvas UI.

---

## Architecture

```
Per-Client:
  ONE webdev container → multiple websites in workspace/Websites/
  .active-project file → controls which site is served
  Watcher service → auto-restarts container on project switch

Access:
  dev-<user>.jam-bot.com → nginx → webdev-<user> container
  Canvas iframe → embeds dev site via CANVAS_URL
```

---

## Adding a Website

**Script**: `scripts/jambot-add-website.sh`
**Run as**: `sudo bash scripts/jambot-add-website.sh <username> <source> [options]`

### Source Types
```bash
# From Git URL
sudo bash scripts/jambot-add-website.sh josh https://github.com/user/repo.git

# From local path
sudo bash scripts/jambot-add-website.sh josh /path/to/project

# Existing in workspace
sudo bash scripts/jambot-add-website.sh josh existing --name my-project
```

### Options
| Flag | Purpose |
|------|---------|
| `--name <name>` | Override project name |
| `--port <port>` | Manual port assignment |
| `--branch <branch>` | Git branch to checkout |
| `--no-db` | Skip PostgreSQL setup |
| `--no-start` | Don't start containers |
| `--env-file <path>` | Additional env file |

### What It Does
1. Clones/copies source into `workspace/Websites/<name>/`
2. Auto-detects framework (Next.js, Vite, Astro, Nuxt, etc.)
3. Assigns webdev port (auto from 4001+ or manual)
4. Creates webdev directory with `.env.local` template
5. Adds postgres + webdev services to `docker-compose.yml`
6. Creates nginx config for `dev-<user>.jam-bot.com`
7. Updates `registry.json` with website metadata
8. Updates `TOOLS.md` with dev server instructions
9. Fixes permissions + starts containers

---

## Switching Active Project

### Agent Self-Service (from inside openclaw)
```bash
echo "project-name" > ~/Websites/.active-project
# Watcher auto-restarts container within ~5 seconds
```

### Host-Side
```bash
bash scripts/jambot-switch-devsite.sh <user> <project-name>
```

### Legacy (static builds + port switching)
```bash
sudo bash scripts/jambot-switch-website.sh <user> <project> [--park] [--build-static] [--park-others]
```

---

## Watcher Service

**Service**: `jambot-devsite-watcher` (systemd)
**Script**: `scripts/jambot-devsite-watcher.sh`
**Poll interval**: 3 seconds

Watches `.active-project` files for all clients. When a change is detected:
1. Reads new project name
2. Restarts the webdev container with correct project
3. Logs the switch

### Management
```bash
bash scripts/jambot-devsite-watcher.sh status    # Show service status
bash scripts/jambot-devsite-watcher.sh install    # Install systemd service
bash scripts/jambot-devsite-watcher.sh remove     # Remove service
```

**State**: `/mnt/system/monitoring/devsite-watcher/`
**Logs**: `logs/jambot-devsite-watcher.log`

---

## Framework Detection

The system auto-detects the project framework:

| Framework | Detection | Dev Command |
|-----------|-----------|-------------|
| Next.js | `next` in package.json | `npx next dev --port <port>` |
| Vite | `vite` in package.json | `npx vite --port <port> --host` |
| Astro | `astro` in package.json | `npx astro dev --port <port>` |
| Nuxt | `nuxt` in package.json | `npx nuxt dev --port <port>` |
| Gatsby | `gatsby` in package.json | `npx gatsby develop -p <port>` |
| SvelteKit | `@sveltejs/kit` in package.json | `npx vite dev --port <port>` |
| Static | No package.json | Python HTTP server |

---

## Nginx for Dev Sites

```nginx
server {
    listen 443 ssl;
    server_name dev-<user>.jam-bot.com;

    # Next.js HMR (hot module replacement)
    location /_next/webpack-hmr {
        proxy_pass http://127.0.0.1:<WEBDEV_PORT>/_next/webpack-hmr;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 86400s;  # 24h keep-alive
    }

    # Vite HMR
    location /__vite_hmr {
        proxy_pass http://127.0.0.1:<WEBDEV_PORT>/__vite_hmr;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 86400s;
    }

    location / {
        proxy_pass http://127.0.0.1:<WEBDEV_PORT>;
        # standard proxy headers...
    }

    # iframe embedding
    add_header Content-Security-Policy "frame-ancestors https://*.jam-bot.com" always;
}
```

---

## Canvas Integration

Dev sites are embedded in the canvas via iframe:
```
[CANVAS_URL:https://dev-<user>.jam-bot.com]
```

The agent uses this to show the live website to the client within their JamBot session.

### DEVSITE_MAP
Environment variable in `.env` that maps dev subdomains to same-domain proxy paths:
```json
{"dev-nick.jam-bot.com":"https://nick.jam-bot.com/devsite-printguys-web/"}
```

This allows frameworks that don't work well cross-origin (like Next.js with `/_next/` assets) to be served through the main domain.

---

## Database (Optional)

Websites with Prisma get a PostgreSQL database:
```yaml
postgres-<user>:
  image: postgres:16
  mem_limit: 512m
  cpus: 0.25
  volumes:
    - /mnt/clients/<user>/webdev/<project>/pgdata:/var/lib/postgresql/data
  environment:
    POSTGRES_USER: webdev
    POSTGRES_PASSWORD: [REDACTED:POSTGRES_PASSWORD fp 7e9372]
    POSTGRES_DB: webdev
```

---

## Port Allocation

| Range | Purpose |
|-------|---------|
| 4001-4099 | Website dev servers |

Ports auto-assigned from 4001. Check registry.json and `ss -tlnp` before assigning.

---

## Known Issues & Fixes

| Issue | Cause | Fix |
|-------|-------|-----|
| TOOLS.md symlink overwrite | jambot-add-website overwrites symlink | Break symlink before writing |
| Devsite proxy blank page | `/_next/` assets from wrong container | nginx `sub_filter` rewrites paths |
| DEVSITE_MAP routes broken | Framework-specific issues | Use direct dev subdomain instead |
| First load white screen | Next.js JIT compilation | Pre-warm site after restart |
| WebSocket HMR disconnect | Nginx timeout | 86400s timeout on HMR endpoints |

---

## Webdev Image

**Build**: `bash scripts/jambot-build-webdev.sh`

Node.js 22 with native build tools. One image shared by all clients. The entrypoint script (`webdev-entrypoint.sh`) reads `.active-project`, finds the project, detects the framework, and runs the appropriate dev server.
