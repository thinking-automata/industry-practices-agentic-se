#!/bin/sh
# 2.12.16: weekly dependency check (cron: /etc/cron.d/agentic-se, Mondays 03:15). Runs pip-audit against the requirements.lock
# of the LMS image that is live (from .env), in a throwaway container with pip-audit in its own venv (the image itself is not
# changed). Writes status/depcheck.json (shown on Admin > System) and asks the app to email the owner admin if the result
# changed: a new vulnerability, or a fixed release for an open one. Nothing is emailed when nothing changed.
set -eu
DIR=/opt/agentic-se
cd "$DIR"
V=$(grep '^LMS_VERSION=' .env | head -1 | cut -d= -f2)
TMPD=$(mktemp -d "$DIR/.depcheck.XXXXXX")
trap 'rm -rf "$TMPD"' EXIT
docker run --rm --entrypoint sh "jahidularafat/agentic-se-lms:$V" -c \
  'python -m venv /tmp/pa >/dev/null 2>&1 && /tmp/pa/bin/pip install -q --disable-pip-version-check pip-audit >/dev/null 2>&1 && /tmp/pa/bin/pip-audit -r /srv/requirements.lock --require-hashes --disable-pip -f json 2>/dev/null; true' \
  > "$TMPD/audit.json" || true
python3 - "$TMPD/audit.json" "$V" > "$TMPD/depcheck.json" <<'PY'
import json, sys, datetime
raw, version = open(sys.argv[1]).read(), sys.argv[2]
out = {'checked_at': datetime.datetime.now().astimezone().isoformat(timespec='minutes'), 'version': version}
try:
    out['result'] = json.loads(raw)
    if 'dependencies' not in out['result']:
        raise ValueError('no dependencies in the output')
except Exception as e:
    out['error'] = f'pip-audit gave no usable result ({type(e).__name__})'
print(json.dumps(out))
PY
chmod 644 "$TMPD/depcheck.json"
mv -f "$TMPD/depcheck.json" "$DIR/status/depcheck.json"
docker compose exec -T app python -m app.cli depcheck-notify
echo "$(date -Is) depcheck $V: $(python3 -c 'import json;d=json.load(open("/opt/agentic-se/status/depcheck.json"));print(d.get("error") or sum(len(x.get("vulns",[])) for x in d["result"]["dependencies"]), "finding(s)")')"
