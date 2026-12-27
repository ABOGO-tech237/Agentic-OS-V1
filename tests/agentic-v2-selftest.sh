#!/usr/bin/env bash
# Banc global V2-1 → V2-5, sans régression emperor-ia / lot C.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

bash "$ROOT/tests/lotc-smoke-selftest.sh"
bash "$ROOT/tests/emperor-ia-selftest.sh"
bash "$ROOT/tests/agentic-core-selftest.sh"
bash "$ROOT/tests/agentic-chat-selftest.sh"
bash "$ROOT/tests/agentic-computer-selftest.sh"
bash "$ROOT/tests/agentic-office-selftest.sh"
bash "$ROOT/tests/agentic-welcome-selftest.sh"
bash "$ROOT/tests/lotv2-smoke-selftest.sh"

bash "$ROOT/tests/static-security.sh" cmdline
bash "$ROOT/tests/static-security.sh" credentials
bash "$ROOT/tests/static-security.sh" packages
bash "$ROOT/tests/static-security.sh" firewall
bash "$ROOT/tests/static-security.sh" secure-boot
if command -v shellcheck >/dev/null 2>&1; then
  bash "$ROOT/tests/static-security.sh" shellcheck
else
  echo "shellcheck absent : contrôle sauté"
fi

echo "agentic-v2-selftest ok"
