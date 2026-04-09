# Shared Skills System

---

## Overview

Skills are AI agent capabilities deployed to all clients from a central repository. Each skill is a directory containing a `SKILL.md` file with instructions, prompts, and tool definitions the agent uses.

---

## Architecture

```
/mnt/system/base/skills/           # Master skills directory (host)
├── social-dashboard/SKILL.md
├── canvas-pages/SKILL.md
├── website-builder/SKILL.md
├── crm/SKILL.md
├── dataforseo/SKILL.md
├── browser-automation/SKILL.md
├── suno-music/SKILL.md
├── ... (74 total skills)
```

### How Skills Are Mounted

In `docker-compose.yml`:
```yaml
openclaw:
  volumes:
    # Mounted read-only for OpenClaw's extraDirs mechanism
    - /mnt/system/base/skills:/mnt/shared-skills:ro
    # Also mounted for Claude Code CLI tools (z-code, maxcode)
    - /mnt/system/base/skills:/home/node/.claude/skills:ro
```

In `openclaw.json`:
```json
{
  "skills": {
    "load": {
      "extraDirs": ["/mnt/shared-skills"]
    }
  }
}
```

OpenClaw auto-loads skills from `extraDirs` with `watch: true` for hot-reload.

---

## Skill Categories (74 Total)

### Business Operations
| Skill | Purpose |
|-------|---------|
| `business-briefing` | Daily business briefing |
| `customer-comms` | Customer communication templates |
| `customer-followup` | Follow-up automation |
| `estimate-tracker` | Estimate tracking |
| `customer-satisfaction` | Satisfaction surveys |

### Content & Social
| Skill | Purpose |
|-------|---------|
| `social-dashboard` | Blog research, social scheduling, SEO |
| `social-research` | Social media research |
| `suno-music` | AI music generation via Suno API |
| `canvas-design` | Visual design on canvas pages |
| `canvas-pages` | Canvas page creation/management |
| `canvas-web-design` | Web design via canvas |
| `theme-factory` | Theme/styling toolkit |

### Web & Development
| Skill | Purpose |
|-------|---------|
| `website-builder` | 13-phase website creation workflow |
| `website-setup` | Website project setup |
| `browser-automation` | Headless browser tasks |
| `browser-companion` | Browser extension integration |
| `browser-data-processor` | Process browser-collected data |
| `coding-delegation` | Delegate coding to sub-agents |

### SEO & Analytics
| Skill | Purpose |
|-------|---------|
| `dataforseo` | DataForSEO API integration |
| `google-analytics` | GA4 analytics |
| `google-search-console` | Search performance |
| `seo-platform` | SEO dashboard data |

### Communication
| Skill | Purpose |
|-------|---------|
| `agentmail` | Email via AgentMail API |
| `slack-voice-reply` | Slack voice responses |
| `slack-notifications` | Slack alerts |
| `slack-content-handler` | Slack content processing |
| `twilio` | SMS/voice via Twilio |
| `x-bookmarks` | Twitter bookmark research |

### CRM & Sales
| Skill | Purpose |
|-------|---------|
| `crm` | Twenty CRM integration |
| `twenty-crm` | Extended CRM operations |

### Media & Creative
| Skill | Purpose |
|-------|---------|
| `gemini-image` | Image generation via Gemini |
| `icon-generation` | Icon creation |
| `elevenlabs-tts-integration` | ElevenLabs voice |
| `vibevoice-integration` | VibeVoice TTS |
| `remotion-render-service` | Video rendering |
| `threejs-*` (7 skills) | 3D animation, shaders, textures |
| `video-gen` | Video generation |

### Data Processing
| Skill | Purpose |
|-------|---------|
| `csv-data-summarizer` | CSV analysis |
| `xlsx` | Excel processing |
| `docx` | Word document processing |
| `file-processing` | General file handling |

### Specialized
| Skill | Purpose |
|-------|---------|
| `game-studio` | Game development pipeline |
| `huggingface` | HuggingFace model integration |
| `hyperfy` | 3D world creation |
| `stitch` | UI design generation |
| `mission-control-canvas-plugin` | Admin dashboard |
| `byterover` | Long-term memory (installed via ClawHub) |

---

## Adding a New Skill

1. Create skill directory:
```bash
mkdir -p /mnt/system/base/skills/my-new-skill
```

2. Create `SKILL.md`:
```markdown
# My New Skill

## Description
What this skill does.

## When to Use
Trigger conditions.

## Instructions
Step-by-step for the agent.

## API Endpoints (if applicable)
- `POST /api/endpoint` — description

## Examples
Show the agent how to use it.
```

3. Skills are auto-loaded via `extraDirs` + `watch: true`. Restart openclaw if not detected:
```bash
sg docker -c "docker restart openclaw-<user>"
```

---

## Updating Skills

**Script**: `scripts/jambot-update-skills.sh`
```bash
bash scripts/jambot-update-skills.sh              # Verify all clients
bash scripts/jambot-update-skills.sh --clean       # Remove old symlinks
bash scripts/jambot-update-skills.sh <username>    # Check specific user
```

### What It Checks
1. Shared skills directory exists with subdirectories
2. Each client's openclaw.json has `extraDirs` configured
3. Identifies stale symlinks from old approach (pre-extraDirs)
4. Reports custom (per-client) skills count

---

## Per-Client Custom Skills

Clients can have their own skills alongside shared ones:
```
/mnt/clients/<user>/openclaw/workspace/skills/
├── my-custom-skill/SKILL.md    # Client-specific
```

These coexist with shared skills — no conflicts.

---

## Skills Git Repo

The master skills directory has its own git repo:
```bash
cd /mnt/system/base/skills
git log --oneline -5
```

Tracked in daily agent snapshots (`jambot-init-agent-repos.sh`).

---

## Important Rules

1. **Skills are read-only in containers** — `ro` mount flag prevents agent modification
2. **Never put non-skill files in the skills directory** — they pollute all agents
3. **Skill files loaded into EVERY conversation** — keep SKILL.md focused and concise
4. **Each skill = one SKILL.md** — OpenClaw loads the file automatically by convention
5. **Skills with `watch: true`** are picked up without restart (most of the time)
