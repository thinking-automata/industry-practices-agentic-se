#!/bin/sh
# serve: migrate the database, import quiz content, start the web server.  test: run the test suite.
set -e
case "${1:-serve}" in
  serve)
    alembic upgrade head
    python -m app.cli sync || echo "content sync reported problems (see above); continuing"
    # 2.12.14 (S3): trust X-Forwarded-For only from the Docker gateway (nginx on the host reaches the app through it), never
    # from anyone: otherwise a client could choose its own address and slip past the per-address limits.
    GW=$(python -c "import socket,struct;print(next((socket.inet_ntoa(struct.pack('<L',int(l.split()[2],16))) for l in open('/proc/net/route') if l.split()[1]=='00000000'),'127.0.0.1'))" 2>/dev/null || echo 127.0.0.1)
    exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-$GW}" --workers 1 --no-server-header
    ;;
  worker)
    exec python -m app.worker
    ;;
  test)
    exec python -m pytest -q -p no:cacheprovider tests
    ;;
  *)
    exec "$@"
    ;;
esac
