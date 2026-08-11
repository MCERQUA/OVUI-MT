# Infrastructure Setup

This document covers the bare-metal foundation: Hetzner VPS provisioning, volume setup, Docker installation, and initial directory structure.

---

## Server Requirements

| Resource | Minimum | Recommended | Current (CX42) |
|----------|---------|-------------|-----------------|
| vCPUs | 4 | 8 | 8 |
| RAM | 8 GB | 16 GB | 16 GB |
| Root Disk | 40 GB | 80 GB | 80 GB |
| Block Storage | 50 GB (system) + 50 GB (clients) | 100 GB each | 50 GB each |
| Swap | 4 GB | 16 GB | 16 GB (on system volume) |
| OS | Ubuntu 22.04+ | Ubuntu 24.04 LTS | Ubuntu 24.04 LTS |
| Location | Any | Close to clients | Ashburn, VA |

**Capacity planning**: Each client consumes ~3.5GB RAM (openclaw 2GB + openvoiceui 1GB + overhead). With idle suspension, a 16GB server comfortably handles 15+ clients.

---

## Step 1: Hetzner Volume Setup

### Create Volumes (Hetzner Console)

Create two block storage volumes attached to your server:
1. **System Volume** (50GB) — Docker data, source code, templates, shared skills
2. **Clients Volume** (50GB) — Per-user isolated data

Note the SCSI IDs after creation (format: `scsi-0HC_Volume_XXXXXXXXX`).

### Mount Volumes

**Script**: `scripts/jambot-volume-setup.sh`
**Run as**: `sudo bash scripts/jambot-volume-setup.sh`

The script:
1. Creates mount points: `/mnt/system` and `/mnt/clients`
2. Unmounts from Hetzner's auto-mount paths (`/mnt/HC_Volume_*`)
3. Updates `/etc/fstab` for persistent mounts
4. Mounts volumes to clean paths
5. Creates initial directory structure

**Hardcoded SCSI IDs** (update for your volumes):
```bash
SYSTEM_VOL_ID="scsi-0HC_Volume_104886781"
CLIENTS_VOL_ID="scsi-0HC_Volume_104886787"
```

### Resulting Directory Structure

```
/mnt/system/
├── base/
│   ├── OpenVoiceUI/        # App source (git clone)
│   ├── openclaw/           # OpenClaw Dockerfile + binary
│   ├── skills/             # Shared skills (74 directories)
│   ├── templates/          # Config templates
│   ├── .platform-keys.env  # Shared API keys (root:600)
│   ├── .openclaw-keys.env  # OpenClaw-specific keys
│   └── registry.json       # User registry
├── docker/                 # Docker daemon data root
├── monitoring/             # Session events, reports, alerts
└── swapfile               # 16GB swap

/mnt/clients/
└── <username>/
    ├── compose/            # docker-compose.yml + .env
    ├── openclaw/           # Agent workspace, config
    ├── openvoiceui/        # Canvas pages, uploads, music
    └── home/               # Dev SSH home (optional)
```

### Verify Mounts
```bash
df -h /mnt/system /mnt/clients
# Both should show mounted volumes with correct sizes
```

---

## Step 2: Docker Installation

**Script**: `scripts/jambot-docker-install.sh`
**Run as**: `sudo bash scripts/jambot-docker-install.sh`

The script:
1. Removes conflicting packages (docker.io, podman, containerd)
2. Adds Docker's official GPG key and apt repository
3. Installs: `docker-ce`, `docker-ce-cli`, `containerd.io`, `docker-buildx-plugin`, `docker-compose-plugin`
4. Configures `/etc/docker/daemon.json`:
   ```json
   {
     "data-root": "/mnt/system/docker",
     "log-driver": "json-file",
     "log-opts": {
       "max-size": "10m",
       "max-file": "3"
     }
   }
   ```
5. Enables and starts Docker
6. Adds your user to the `docker` group

### Why Custom Data Root?

The root filesystem is limited (80GB). Docker images and container layers consume significant space. Pointing data-root to the system volume keeps root clean.

### Verify Installation
```bash
docker info | grep "Docker Root Dir"
# Should show: /mnt/system/docker

docker compose version
# Should show: Docker Compose version v2.x.x
```

---

## Step 3: System Group

Create the `openvoiceui` group for shared volume access:
```bash
sudo groupadd -g 1002 openvoiceui
sudo usermod -aG openvoiceui mike
sudo usermod -aG docker mike
```

---

## Step 4: Swap Setup

For memory-constrained servers, expand swap to the system volume:

**Script**: `scripts/expand-swap.sh`
**Run as**: `sudo bash scripts/expand-swap.sh`

Creates a 16GB swapfile at `/mnt/system/swapfile`:
```bash
sudo fallocate -l 16G /mnt/system/swapfile
sudo chmod 600 /mnt/system/swapfile
sudo mkswap /mnt/system/swapfile
sudo swapon /mnt/system/swapfile
echo '/mnt/system/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

---

## Step 5: Clone Source Code

```bash
# Clone OpenVoiceUI
cd /mnt/system/base
git clone https://github.com/MCERQUA/OpenVoiceUI.git
cd OpenVoiceUI
git checkout dev  # or your working branch

# Set up openclaw directory
mkdir -p /mnt/system/base/openclaw
# Copy the openclaw Dockerfile (see 09-OPENCLAW-CONFIGURATION.md)
# Copy the claude binary (235MB) — required for build
```

---

## Step 6: Platform Keys

Create the shared API keys file:
```bash
sudo touch /mnt/system/base/.platform-keys.env
sudo chmod 600 /mnt/system/base/.platform-keys.env
sudo chown root:root /mnt/system/base/.platform-keys.env
```

Populate with your API keys:
```env
# AI / LLM
ZAI_API_KEY=your_zai_key
MINIMAX_API_KEY=your_minimax_key
GEMINI_API_KEY=your_gemini_key
GROQ_API_KEY=your_groq_key
HF_TOKEN=your_huggingface_token
KIMI_API_KEY=your_kimi_key

# Audio
DEEPGRAM_API_KEY=your_deepgram_key
SUNO_API_KEY=your_suno_key
SUNO_COOKIE=your_suno_cookie

# Auth
CLERK_PUBLISHABLE_KEY=pk_live_xxx
CLERK_SECRET_KEY=sk_live_xxx

# Data / Search
DATAFORSEO_LOGIN=your_login
DATAFORSEO_PASSWORD=your_password

# Services
FAL_KEY=your_fal_key
DATABASE_URL=postgresql://user:pass@host/db

# Alerts
TWILIO_ACCOUNT_SID=your_sid
TWILIO_AUTH_TOKEN=your_token
TWILIO_FROM_NUMBER=+1234567890

# Other (as needed)
GOOGLE_MAPS_API_KEY=your_key
NETLIFY_TOKEN=your_token
```

Also create the openclaw-specific keys:
```bash
sudo touch /mnt/system/base/.openclaw-keys.env
sudo chmod 600 /mnt/system/base/.openclaw-keys.env
```

```env
ZAI_API_KEY=your_zai_key
GLM_API_KEY=your_glm_fallback_key
MINIMAX_API_KEY=your_minimax_key
GROQ_API_KEY=your_groq_key
```

---

## Step 7: Templates Directory

```bash
mkdir -p /mnt/system/base/templates
# Copy template files:
# - docker-compose.yml
# - .env
# - nginx.conf
# - openclaw.json
# See 09-OPENCLAW-CONFIGURATION.md for openclaw.json details
```

---

## Step 8: Initialize Registry

```bash
echo '[]' > /mnt/system/base/registry.json
chmod 644 /mnt/system/base/registry.json
```

---

## Step 9: Nginx Installation

```bash
sudo apt install -y nginx
sudo systemctl enable nginx
sudo systemctl start nginx
```

### SSL Certificate (Self-Signed Wildcard)
```bash
sudo mkdir -p /etc/nginx/ssl
sudo openssl req -x509 -nodes -days 3650 \
  -newkey rsa:2048 \
  -keyout /etc/nginx/ssl/jam-bot.key \
  -out /etc/nginx/ssl/jam-bot.crt \
  -subj "/CN=*.jam-bot.com/O=JamBot/C=US"
sudo chmod 600 /etc/nginx/ssl/jam-bot.key
```

**Note**: Cloudflare handles the public-facing TLS certificate. The self-signed cert is only for Cloudflare → origin encryption (Full SSL mode).

### Security Snippets

Create `/etc/nginx/snippets/security-block-scanners.conf`:
```nginx
# Block dotfiles (except .well-known)
location ~ /\.(?!well-known) {
    return 403;
}

# Block PHP probes
location ~ \.php$ {
    return 403;
}

# Block common scanner targets
location ~* ^/(docker-compose|terraform|swagger|phpinfo|adminer|phpmyadmin|
               wp-admin|wp-login|wp-content|wp-includes|xmlrpc|cgi-bin|
               actuator|debug|trace|console|manager) {
    return 403;
}

# Block backup/archive files
location ~* \.(bak|sql|tar\.gz|zip|rar|log|old|orig|swp)$ {
    return 403;
}
```

---

## Step 10: Cloudflare DNS

For each client subdomain:
1. Add A record: `<username>.jam-bot.com` → VPS Public IP
2. Enable Cloudflare proxy (orange cloud)
3. SSL mode: Full (not Full Strict since self-signed)

For dev sites:
1. Add A record: `dev-<username>.jam-bot.com` → VPS Public IP

---

## Build Order Summary

```
1. jambot-volume-setup.sh    → Mount volumes, create dirs
2. jambot-docker-install.sh  → Install Docker CE
3. expand-swap.sh            → 16GB swap on volume
4. Clone source code         → OpenVoiceUI + OpenClaw
5. Create .platform-keys.env → API keys
6. Create templates/         → Config templates
7. Initialize registry.json  → Empty array
8. Install nginx + SSL       → Self-signed wildcard
9. Cloudflare DNS            → A records for subdomains
10. jambot-build-images.sh   → Build Docker images
11. jambot-supertonic.sh     → Start shared TTS
12. jambot-create-user.sh    → Provision first user
```
