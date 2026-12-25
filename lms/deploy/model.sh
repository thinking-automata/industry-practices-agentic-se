#!/bin/sh
# Switches the AI marker model when an admin asked for it on Admin > AI (cron: every minute, /etc/cron.d/agentic-se).
# The app writes backups/.model-requested ({"file": ..., "alias": ...}); this script checks the file exists in models/,
# writes LLM_MODEL_FILE and LLM_MODEL_ALIAS into .env and recreates only the llm container of this project.
set -eu
DIR=/opt/agentic-se
REQ=$DIR/backups/.model-requested
[ -e "$REQ" ] || exit 0
cd "$DIR"
# 2.12.14 (S20): never follow a link the app planted, and check each value WHOLE (grep checks line by line, so a value with a
# line break could have added a line to .env). Only values that pass are printed; nothing from the request is logged.
if [ -L "$REQ" ] || [ ! -f "$REQ" ]; then rm -f "$REQ"; echo "$(date -Is) model switch refused: not a plain file" >> "$DIR/model.log"; exit 0; fi
VALS=$(python3 -c '
import json, re, sys
try:
    d = json.load(open(sys.argv[1]))
    f, a = d["file"], d["alias"]
except Exception:
    sys.exit(1)
if isinstance(f, str) and isinstance(a, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.gguf", f) and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,59}", a):
    print(f, a)
else:
    sys.exit(1)' "$REQ" 2>/dev/null || true)
rm -f "$REQ"
FILE=${VALS% *}
ALIAS=${VALS#* }
if [ -z "$VALS" ] || [ ! -f "models/$FILE" ] || [ -L "models/$FILE" ]; then
  echo "$(date -Is) model switch refused" >> "$DIR/model.log"
  exit 0
fi
grep -v '^LLM_MODEL_FILE=\|^LLM_MODEL_ALIAS=' .env > .env.tmp
printf 'LLM_MODEL_FILE=%s\nLLM_MODEL_ALIAS=%s\n' "$FILE" "$ALIAS" >> .env.tmp
chmod 600 .env.tmp
mv .env.tmp .env
docker compose up -d llm >> "$DIR/model.log" 2>&1
echo "$(date -Is) marker model is now $FILE ($ALIAS)" >> "$DIR/model.log"
