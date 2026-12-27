#!/usr/bin/env bash
# Contrôles du lot V2-2 sans modèle distant et sans afficher de clé.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
python3 "$ROOT/tests/test_agentic_core.py"
if command -v xvfb-run >/dev/null 2>&1; then
  xvfb-run -a python3 "$ROOT/tests/test_agentic_chat.py"
elif [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
  python3 "$ROOT/tests/test_agentic_chat.py"
else
  python3 "$ROOT/tests/test_agentic_chat.py"
fi
bash "$ROOT/build/package-agentic-chat.sh" "$ROOT/out/debs-v22-selftest"
test -f "$ROOT/out/debs-v22-selftest/agentic-chat_2.3.0_all.deb"
python3 "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/main.py" --version
desktop="$ROOT/packaging/agentic-chat/tree/usr/share/applications/agentic-chat.desktop"
grep -q 'Name=Agentic Chat' "$desktop"
grep -q 'Assistant Agentic OS' "$desktop"
grep -q 'Icon=agentic-chat' "$desktop"
grep -q 'Super>space' "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
grep -q 'Primary><Alt>Escape' "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
grep -q -- '--autostart' "$ROOT/packaging/agentic-chat/tree/etc/xdg/autostart/agentic-chat-integrate.desktop"
grep -q 'hold-autostart' "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
grep -q 'panel-2' "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
grep -q 'append_plugin_id' "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
grep -q 'agentic-chat.desktop' "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
if grep -q 'plugin-ids" -t int -a -s "$next_id"' "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"; then
  echo "integrate-desktop Chat remplace encore la liste du dock" >&2
  exit 1
fi
if grep -q 'sleep 75' "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"; then
  echo "l'intégration Chat impose encore 75 s hors CI" >&2
  exit 1
fi
echo "agentic-chat-selftest ok"
