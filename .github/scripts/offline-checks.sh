#!/usr/bin/env bash
# Runs inside a network namespace whose only interface is loopback (see ci.yml): nothing in
# here can reach any other host. First prove that, then run every check.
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
import subprocess
routes = subprocess.run(["ip", "-o", "link"], capture_output=True, text=True).stdout
up = [ln.split(":")[1].strip() for ln in routes.splitlines() if "state UP" in ln or "UP," in ln]
if set(up) - {"lo"}:
    sys.exit(f"interfaces other than loopback are up: {up}")
print(f"interfaces up: {up or ['none']} (loopback only, as required)")
PY

ruff check .
ruff format --check .
mypy src
pytest
