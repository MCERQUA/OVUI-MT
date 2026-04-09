# Nginx, SSL & Networking

---

## Nginx Overview

- **Version**: 1.24.0
- **Config**: `/etc/nginx/nginx.conf`
- **Sites**: `/etc/nginx/sites-available/` → symlinked to `sites-enabled/`
- **Snippets**: `/etc/nginx/snippets/`
- **SSL Certs**: `/etc/nginx/ssl/`

---

## Global Nginx Configuration

```nginx
# /etc/nginx/nginx.conf (key settings)
user www-data;
worker_processes auto;

events {
    worker_connections 768;
}

http {
    # Rate limiting
    limit_req_zone $binary_remote_addr zone=general:10m rate=20r/s;

    # SSL (global)
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers on;

    include /etc/nginx/sites-enabled/*;
    include /etc/nginx/conf.d/*.conf;
}
```

---

## Per-Client Site Configuration

**Template**: `jambot/templates/nginx.conf`

Each client gets a site config at `/etc/nginx/sites-available/<domain>`:

```nginx
# HTTP → HTTPS redirect
server {
    listen 80;
    listen [::]:80;
    server_name <user>.jam-bot.com;
    return 301 https://$host$request_uri;
}

# HTTPS with proxy
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name <user>.jam-bot.com;

    ssl_certificate /etc/nginx/ssl/jam-bot.crt;
    ssl_certificate_key /etc/nginx/ssl/jam-bot.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;

    # Include security snippets
    include snippets/security-block-scanners.conf;
    include snippets/wakeup-fallback.conf;

    # Canvas pages — NEVER CACHE
    location /pages/ {
        proxy_pass http://127.0.0.1:<OVU_PORT>/pages/;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # Aggressive no-cache
        proxy_hide_header Cache-Control;
        proxy_hide_header CDN-Cache-Control;
        proxy_hide_header Cloudflare-CDN-Cache-Control;
        add_header Cache-Control "no-store, no-cache, must-revalidate, proxy-revalidate" always;
        add_header Pragma "no-cache" always;
        add_header Expires "0" always;
        proxy_read_timeout 300s;
    }

    # Games (Godot WASM) — requires COOP/COEP headers
    location /uploads/games/ {
        proxy_pass http://127.0.0.1:<OVU_PORT>/uploads/games/;
        add_header Cross-Origin-Opener-Policy "same-origin" always;
        add_header Cross-Origin-Embedder-Policy "require-corp" always;
    }

    # Social Dashboard API proxy
    location /social-api/ {
        proxy_pass http://127.0.0.1:6350/;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Tenant <username>;
    }

    # Main application
    location / {
        proxy_pass http://127.0.0.1:<OVU_PORT>;
        proxy_http_version 1.1;

        # WebSocket support
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";

        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_cache_bypass $http_upgrade;

        # Long timeout for streaming AI responses
        proxy_read_timeout 300s;
        proxy_send_timeout 300s;
    }

    # iframe embedding from jam-bot.com only
    add_header Content-Security-Policy "frame-ancestors https://*.jam-bot.com https://jam-bot.com" always;
    proxy_hide_header X-Frame-Options;

    # File upload limit
    client_max_body_size 100M;
}
```

---

## Dev Site Configuration

Dev sites have framework-specific HMR support:

```nginx
server {
    listen 443 ssl;
    server_name dev-<user>.jam-bot.com;

    # ... SSL config same as above ...

    # Next.js HMR
    location /_next/webpack-hmr {
        proxy_pass http://127.0.0.1:<WEBDEV_PORT>/_next/webpack-hmr;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 86400s;
    }

    # Vite HMR
    location /__vite_hmr {
        proxy_pass http://127.0.0.1:<WEBDEV_PORT>/__vite_hmr;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 86400s;
    }

    # All other traffic
    location / {
        proxy_pass http://127.0.0.1:<WEBDEV_PORT>;
        # ... standard proxy headers ...
    }
}
```

---

## SSL Setup

### Self-Signed Wildcard Certificate
```bash
sudo openssl req -x509 -nodes -days 3650 \
  -newkey rsa:2048 \
  -keyout /etc/nginx/ssl/jam-bot.key \
  -out /etc/nginx/ssl/jam-bot.crt \
  -subj "/CN=*.jam-bot.com/O=JamBot/C=US"
sudo chmod 600 /etc/nginx/ssl/jam-bot.key
```

### Cloudflare Integration
- **SSL Mode**: Full (not Full Strict — self-signed won't pass strict validation)
- Cloudflare handles the public TLS certificate shown to browsers
- Origin connection: Cloudflare → nginx uses self-signed cert
- All DNS records should be proxied (orange cloud)

### Twenty CRM SSL (Let's Encrypt)
The CRM uses a real Let's Encrypt wildcard cert for `*.crm.jam-bot.com`:
```
/etc/letsencrypt/live/crm.jam-bot.com/fullchain.pem
/etc/letsencrypt/live/crm.jam-bot.com/privkey.pem
```
Obtained via DNS-01 challenge with Cloudflare DNS API (requires gray cloud / DNS-only for CRM subdomain).

---

## Security Snippets

### Scanner Blocking (`security-block-scanners.conf`)
```nginx
# Block dotfiles (except .well-known for ACME)
location ~ /\.(?!well-known) { return 403; }

# Block PHP probes
location ~ \.php$ { return 403; }

# Block common scanner targets
location ~* ^/(docker-compose|terraform|swagger|phpinfo|adminer|phpmyadmin|
               wp-admin|wp-login|wp-content|wp-includes|xmlrpc|cgi-bin|
               actuator|debug|trace|console|manager) { return 403; }

# Block backup/archive files
location ~* \.(bak|sql|tar\.gz|zip|rar|log|old|orig|swp)$ { return 403; }
```

### Wakeup Fallback (`wakeup-fallback.conf`)
```nginx
# Intercept errors from suspended containers
error_page 502 503 504 @wakeup;

location @wakeup {
    # Extract username from subdomain
    set $wakeup_user "";
    if ($host ~* ^([a-z0-9-]+)\.jam-bot\.com$) {
        set $wakeup_user $1;
    }
    proxy_pass http://127.0.0.1:5199/wakeup/$wakeup_user;
    proxy_read_timeout 10s;
}
```

When a container is suspended and returns 502, nginx routes to the wakeup service which:
1. Starts the containers
2. Returns a loading page with auto-refresh JavaScript
3. Once containers are healthy, the next refresh hits the real app

---

## Adding a New Site

```bash
# 1. Create site config from template
sudo cp /mnt/system/base/templates/nginx.conf /etc/nginx/sites-available/<domain>

# 2. Replace placeholders
sudo sed -i "s/\${DOMAIN}/<domain>/g" /etc/nginx/sites-available/<domain>
sudo sed -i "s/\${OVU_PORT}/<port>/g" /etc/nginx/sites-available/<domain>

# 3. Enable site
sudo ln -sf /etc/nginx/sites-available/<domain> /etc/nginx/sites-enabled/<domain>

# 4. Test config
sudo nginx -t

# 5. Reload
sudo systemctl reload nginx
```

---

## Key Timeouts

| Location | Timeout | Purpose |
|----------|---------|---------|
| `/pages/` | 300s read | Live dashboards, complex AI responses |
| `/` | 300s read + write | Streaming AI voice responses |
| HMR endpoints | 86400s | Hot module replacement (24h keep-alive) |
| Wakeup | 10s | Container startup redirect |
| Default | 60s | Standard nginx proxy timeout |

---

## Upload Limits

- `client_max_body_size 100M` — covers music uploads, image generation, voice clones
- Configured per-site in the server block

---

## Nginx Management

```bash
# Test configuration
sudo nginx -t

# Reload (graceful, no downtime)
sudo systemctl reload nginx

# Restart (brief downtime)
sudo systemctl restart nginx

# View error log
sudo tail -f /var/log/nginx/error.log

# List active sites
ls -la /etc/nginx/sites-enabled/
```
