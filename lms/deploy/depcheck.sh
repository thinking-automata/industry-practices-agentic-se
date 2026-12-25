#!/bin/sh
# 2.12.16: weekly dependency check (cron: /etc/cron.d/agentic-se, Mondays 03:15). Runs pip-audit against the requirements.lock
# of the LMS image that is live, in a throwaway container with pip-audit in its own venv (the image itself is not changed).
# Writes status/depcheck.json (shown on Admin > System) and asks the app to email the owner admin if the result changed: a new
# vulnerability, or a fixed release for an open one (or two failed checks in a row). Nothing is emailed when nothing changed.
#
# 2.12.17 (re-audit):
#   M-4  pip-audit and its dependencies are installed only from pip-audit.lock (pinned, with hashes).
#   L-6  the image audited is the one the running app container uses (by image ID, --pull=never), not a tag.
#   L-5  pip-audit's error output goes to depcheck.log; status/depcheck.json is 640, readable by the app's group only.
set -eu
DIR=/opt/agentic-se
cd "$DIR"
V=$(grep '^LMS_VERSION=' .env | head -1 | cut -d= -f2)
CID=$(docker compose ps -q app)
[ -n "$CID" ] || { echo "$(date -Is) depcheck: the app container is not running"; exit 1; }
IMG=$(docker inspect -f '{{.Image}}' "$CID")
APP_GID=$(docker compose exec -T app id -g)
TMPD=$(mktemp -d "$DIR/.depcheck.XXXXXX")
trap 'rm -rf "$TMPD"' EXIT
cp "$DIR/pip-audit.lock" "$TMPD/pip-audit.lock"
chmod 755 "$TMPD"; chmod 644 "$TMPD/pip-audit.lock"
docker run --rm --pull=never --network bridge --entrypoint sh -v "$TMPD/pip-audit.lock:/tmp/pip-audit.lock:ro" "$IMG" -c \
  'python -m venv /tmp/pa >/dev/null \
   && /tmp/pa/bin/pip install -q --disable-pip-version-check --no-deps --require-hashes -r /tmp/pip-audit.lock >&2 \
   && /tmp/pa/bin/pip-audit -r /srv/requirements.lock --require-hashes --disable-pip -f json' \
  > "$TMPD/audit.json" 2> "$TMPD/audit.err" || true
if [ -s "$TMPD/audit.err" ]; then
  echo "$(date -Is) depcheck $V: pip-audit said:"; tail -n 20 "$TMPD/audit.err" | sed 's/^/  /'
fi
python3 - "$TMPD/audit.json" "$V" "$IMG" > "$TMPD/depcheck.json" <<'PY'
import json, sys, datetime
raw, version, image = open(sys.argv[1]).read(), sys.argv[2], sys.argv[3]
out = {'checked_at': datetime.datetime.now().astimezone().isoformat(timespec='minutes'), 'version': version, 'image': image}
try:
    out['result'] = json.loads(raw)
    if not out['result'].get('dependencies'):
        raise ValueError('no dependencies in the output')
except Exception as e:
    out.pop('result', None)
    out['error'] = f'pip-audit gave no usable result ({type(e).__name__}); see depcheck.log'
print(json.dumps(out))
PY
chown "root:$APP_GID" "$TMPD/depcheck.json"
chmod 640 "$TMPD/depcheck.json"
mv -f "$TMPD/depcheck.json" "$DIR/status/depcheck.json"
docker compose exec -T app python -m app.cli depcheck-notify
echo "$(date -Is) depcheck $V ($IMG): $(python3 -c 'import json;d=json.load(open("/opt/agentic-se/status/depcheck.json"));r=d.get("result") or {};print(d.get("error") or "%d finding(s), %d skipped" % (sum(len(x.get("vulns",[])) for x in r["dependencies"]), sum(1 for x in r["dependencies"] if x.get("skip_reason"))))')"
