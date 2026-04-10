#!/usr/bin/env bash
# jambot-update-container-status.sh
# Writes Docker container status to containers.json for the live monitor dashboard.
# Called by cron every minute (runs twice with 30s sleep between).

OUT="/home/mike/monitoring/events/containers.json"

write_status() {
    sg docker -c "docker ps -a --format '{{.Names}}\t{{.Status}}\t{{.State}}' \
        --filter name=openclaw --filter name=openvoiceui \
        --filter name=webdev --filter name=supertonic \
        --filter name=postgres" 2>/dev/null | python3 -c "
import sys, json, datetime, re
containers = []
for line in sys.stdin:
    parts = line.strip().split('\t')
    if len(parts) < 3: continue
    name, status, state = parts
    client = None
    m = re.match(r'(?:openclaw|openvoiceui|webdev|postgres)-(.*)', name)
    if m:
        client = m.group(1)
        if name.startswith('webdev-'): client = client.split('-')[0]
    ctype = 'openclaw' if name.startswith('openclaw') else 'openvoiceui' if name.startswith('openvoiceui') else 'webdev' if name.startswith('webdev') else 'postgres' if name.startswith('postgres') else 'supertonic' if name.startswith('supertonic') else 'other'
    containers.append({'name':name,'client':client,'type':ctype,'state':state,'status':status})
data = {'containers':containers,'total':len(containers),'running':sum(1 for c in containers if c['state']=='running'),'timestamp':datetime.datetime.now(datetime.timezone.utc).isoformat()}
json.dump(data, open('$OUT','w'))
" 2>/dev/null
}

write_status
sleep 30
write_status
