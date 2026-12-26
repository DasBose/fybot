#!/bin/bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
if (( EUID == 0 )); then
    echo "Run as the regular account that will use fybot." >&2
    exit 1
fi
if [[ ! -x .venv/bin/python ]]; then
    python3 -m venv .venv
fi
.venv/bin/python -m pip install -r requirements.txt
unit=$(mktemp)
trap 'unlink "$unit"' EXIT
.venv/bin/python - <<'PY' >"$unit"
from pathlib import Path
import pwd, os
root = str(Path.cwd())
if any(c in root for c in '\n\r"\\%$'):
    raise SystemExit("Unsupported characters in installation path")
print(Path("fybot.service").read_text().replace("@USER@", pwd.getpwuid(os.getuid()).pw_name).replace("@ROOT@", root))
PY
sudo install -m 0644 "$unit" /etc/systemd/system/fybot.service
sudo systemctl daemon-reload
sudo systemctl enable --now fybot.service
