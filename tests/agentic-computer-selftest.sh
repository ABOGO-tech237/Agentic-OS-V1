#!/usr/bin/env bash
# Contrôles du lot V2-3 : Computer Use, masquage, autonomie, arrêt d'urgence.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
export AGENTICD_COMPUTER=mock
export AGENTICD_INDICATOR=0
python3 "$ROOT/tests/test_agentic_core.py"
python3 "$ROOT/tests/test_agentic_computer.py"
unset AGENTICD_COMPUTER
if command -v xvfb-run >/dev/null 2>&1; then
  xvfb-run -a python3 "$ROOT/tests/test_agentic_computer.py"
  xvfb-run -a python3 "$ROOT/tests/test_agentic_chat.py"
elif [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
  python3 "$ROOT/tests/test_agentic_chat.py"
else
  python3 "$ROOT/tests/test_agentic_chat.py"
fi
export AGENTICD_COMPUTER=mock
bash "$ROOT/build/package-agentic-core.sh" "$ROOT/out/debs-v23-selftest"
bash "$ROOT/build/package-agentic-chat.sh" "$ROOT/out/debs-v23-selftest"
test -f "$ROOT/out/debs-v23-selftest/agentic-core_2.3.0_all.deb"
test -f "$ROOT/out/debs-v23-selftest/agentic-chat_2.3.0_all.deb"
python3 "$ROOT/packaging/agentic-core/tree/usr/libexec/agenticd/main.py" --version | grep -q 'agenticd 2.3.0'
grep -q 'Primary><Alt>Escape' "$ROOT/packaging/agentic-core/tree/usr/libexec/agenticd/install-cu-shortcut"
grep -q -- '--autostart' "$ROOT/packaging/agentic-core/tree/etc/xdg/autostart/agentic-cu-shortcut.desktop"
grep -q 'sleep 75' "$ROOT/packaging/agentic-core/tree/usr/libexec/agenticd/install-cu-shortcut"
grep -q 'computer-stop' "$ROOT/packaging/agentic-core/tree/usr/bin/agentic-cu-stop"
echo "agentic-computer-selftest ok"
