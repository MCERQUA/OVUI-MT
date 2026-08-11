#!/usr/bin/env python3
"""
jambot-usage-costs.py — Aggregate usage & cost data from openclaw session JSONL files.
Writes usage-costs.json to /mnt/system/monitoring/usage-costs.json
Can be run on-demand or via cron.
"""

import json
import glob
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path

CLIENTS_DIR = "/mnt/clients"
OUTPUT_PATH = "/mnt/system/monitoring/usage-costs.json"
REGISTRY_PATH = "/mnt/system/base/registry.json"

def load_registry():
    try:
        with open(REGISTRY_PATH) as f:
            return {u["username"]: u for u in json.load(f).get("users", [])}
    except:
        return {}

def aggregate_client(user):
    sessions_dir = f"{CLIENTS_DIR}/{user}/openclaw/agents/openvoiceui/sessions/"
    result = {
        "total_cost": 0, "total_input_tokens": 0, "total_output_tokens": 0,
        "total_cache_tokens": 0, "total_tokens": 0, "message_count": 0,
        "daily": {}, "providers": {}, "sessions_active": 0, "sessions_total": 0,
    }
    
    session_files = glob.glob(f"{sessions_dir}*.jsonl")
    active_sessions = [f for f in session_files if ".deleted." not in f and ".reset." not in f]
    result["sessions_active"] = len(active_sessions)
    result["sessions_total"] = len(session_files)
    
    for f in active_sessions:
        try:
            with open(f) as fh:
                for line in fh:
                    line = line.strip()
                    if not line or '"cost"' not in line:
                        continue
                    try:
                        d = json.loads(line)
                        msg = d.get("message", {})
                        usage = msg.get("usage", {})
                        cost = usage.get("cost", {})
                        if not cost or cost.get("total", 0) <= 0:
                            continue
                        
                        c = cost["total"]
                        inp = usage.get("input", 0)
                        out = usage.get("output", 0)
                        cache = usage.get("cacheRead", 0)
                        tokens = usage.get("totalTokens", 0)
                        provider = msg.get("provider", "unknown")
                        model = msg.get("model", "unknown")
                        
                        result["total_cost"] += c
                        result["total_input_tokens"] += inp
                        result["total_output_tokens"] += out
                        result["total_cache_tokens"] += cache
                        result["total_tokens"] += tokens
                        result["message_count"] += 1
                        
                        # Daily
                        ts = d.get("timestamp", "")[:10]
                        if ts:
                            if ts not in result["daily"]:
                                result["daily"][ts] = {"cost": 0, "tokens": 0, "messages": 0}
                            result["daily"][ts]["cost"] += c
                            result["daily"][ts]["tokens"] += tokens
                            result["daily"][ts]["messages"] += 1
                        
                        # Provider
                        pkey = f"{provider}/{model}"
                        if pkey not in result["providers"]:
                            result["providers"][pkey] = {"cost": 0, "tokens": 0, "messages": 0}
                        result["providers"][pkey]["cost"] += c
                        result["providers"][pkey]["tokens"] += tokens
                        result["providers"][pkey]["messages"] += 1
                        
                    except (json.JSONDecodeError, KeyError):
                        pass
        except Exception:
            pass
    
    # Suno songs
    suno_meta = f"{CLIENTS_DIR}/{user}/openvoiceui/generated_music/generated_metadata.json"
    suno_count = 0
    try:
        with open(suno_meta) as f:
            suno_count = len(json.load(f))
    except:
        pass
    result["suno_songs"] = suno_count
    result["suno_cost"] = round(suno_count * 0.06, 2)
    
    # Cache efficiency
    if result["total_tokens"] > 0:
        result["cache_hit_rate"] = round(result["total_cache_tokens"] / result["total_tokens"] * 100, 1)
    else:
        result["cache_hit_rate"] = 0
    
    return result

def main():
    registry = load_registry()
    now = datetime.now(timezone.utc)
    
    clients = {}
    platform_daily = {}
    platform_total = 0
    platform_tokens = 0
    platform_messages = 0
    platform_suno = 0
    platform_suno_cost = 0
    
    client_dirs = sorted(glob.glob(f"{CLIENTS_DIR}/*/openclaw/agents/openvoiceui/sessions/"))
    
    for cdir in client_dirs:
        user = cdir.split("/")[3]
        data = aggregate_client(user)
        
        # Add registry info
        reg = registry.get(user, {})
        data["domain"] = reg.get("domain", f"{user}.jam-bot.com")
        data["port"] = reg.get("port", 0)
        
        clients[user] = data
        platform_total += data["total_cost"]
        platform_tokens += data["total_tokens"]
        platform_messages += data["message_count"]
        platform_suno += data["suno_songs"]
        platform_suno_cost += data["suno_cost"]
        
        # Merge daily
        for day, ddata in data["daily"].items():
            if day not in platform_daily:
                platform_daily[day] = {"cost": 0, "tokens": 0, "messages": 0}
            platform_daily[day]["cost"] += ddata["cost"]
            platform_daily[day]["tokens"] += ddata["tokens"]
            platform_daily[day]["messages"] += ddata["messages"]
    
    # Infrastructure costs (monthly fixed)
    infra = {
        "hetzner_vps": {"name": "Mike-AI VPS (CX42)", "monthly": 29.00},
        "hetzner_volumes": {"name": "Volumes (2x50GB)", "monthly": 8.80},
        "zai_subscription": {"name": "Z.AI Subscription", "monthly": 49.00},
        "cloudflare": {"name": "Cloudflare (Free)", "monthly": 0},
        "clerk": {"name": "Clerk Auth (Free tier)", "monthly": 0},
        "neon_db": {"name": "Neon PostgreSQL (Free tier)", "monthly": 0},
    }
    infra_monthly = sum(v["monthly"] for v in infra.values())
    
    output = {
        "generated_at": now.isoformat(),
        "platform": {
            "total_llm_cost": round(platform_total, 4),
            "total_suno_songs": platform_suno,
            "total_suno_cost": round(platform_suno_cost, 2),
            "total_tokens": platform_tokens,
            "total_messages": platform_messages,
            "total_clients": len(clients),
            "infrastructure_monthly": round(infra_monthly, 2),
            "daily": {k: {kk: round(vv, 4) if isinstance(vv, float) else vv for kk, vv in v.items()} for k, v in sorted(platform_daily.items())},
        },
        "infrastructure": infra,
        "clients": {k: {
            kk: round(vv, 4) if isinstance(vv, float) and kk.endswith("cost") else vv
            for kk, vv in v.items()
        } for k, v in clients.items()},
    }
    
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, "w") as f:
        json.dump(output, f, indent=2, default=str)
    
    print(f"Written to {OUTPUT_PATH}")
    print(f"Platform LLM: ${platform_total:.4f} | Suno: ${platform_suno_cost:.2f} | Clients: {len(clients)} | Messages: {platform_messages}")

if __name__ == "__main__":
    main()
