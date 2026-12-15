#!/usr/bin/env bash
# Runs inside a network namespace with no interfaces up (see ci.yml): nothing in here can
# reach any host. First prove that, then run every check.
set -euo pipefail

python - <<'PY'
import socket, sys
for host, ip in (("pypi.org", None), ("cdr.ffiec.gov", None), ("1.1.1.1", "1.1.1.1")):
    try:
        socket.create_connection((ip or host, 443), timeout=5).close()
    except OSError as exc:
        print(f"{host}: unreachable as required ({exc.__class__.__name__}: {exc})")
    else:
        sys.exit(f"{host} is reachable: networking is NOT disabled")
PY

ruff check .
ruff format --check .
mypy src
pytest
