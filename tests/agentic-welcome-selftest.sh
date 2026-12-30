#!/usr/bin/env bash
# Contrôles du lot V2-5 : assistant, marqueur, coffre mocké, paquet.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
export AGENTICD_PROBE=mock
if command -v xvfb-run >/dev/null 2>&1; then
  xvfb-run -a python3 "$ROOT/tests/test_agentic_welcome.py"
elif [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
  python3 "$ROOT/tests/test_agentic_welcome.py"
else
  python3 "$ROOT/tests/test_agentic_welcome.py"
fi
bash "$ROOT/build/package-agentic-welcome.sh" "$ROOT/out/debs-v25-selftest"
test -f "$ROOT/out/debs-v25-selftest/agentic-welcome_2.6.13_all.deb"
listing=$(dpkg-deb -c "$ROOT/out/debs-v25-selftest/agentic-welcome_2.6.13_all.deb")
grep -q 'usr/bin/agentic-welcome$' <<<"$listing"
grep -q 'usr/share/applications/agentic-welcome.desktop$' <<<"$listing"
grep -q 'etc/xdg/autostart/agentic-welcome.desktop$' <<<"$listing"
python3 "$ROOT/packaging/agentic-welcome/tree/usr/libexec/agentic-welcome/main.py" --version | grep -q 'agentic-welcome 2.6.13'
desktop="$ROOT/packaging/agentic-welcome/tree/usr/share/applications/agentic-welcome.desktop"
grep -q 'Name=Assistant de premier démarrage' "$desktop"
grep -q 'Icon=preferences-desktop-user' "$desktop"
grep -q '/usr/libexec/agentic-welcome/autostart' "$ROOT/packaging/agentic-welcome/tree/etc/xdg/autostart/agentic-welcome.desktop"
grep -q 'hold-autostart' "$ROOT/packaging/agentic-welcome/tree/usr/libexec/agentic-welcome/autostart"
if grep -q 'sleep 75' "$ROOT/packaging/agentic-welcome/tree/usr/libexec/agentic-welcome/autostart"; then
  echo "l'autostart welcome impose encore 75 s hors CI" >&2
  exit 1
fi
grep -q 'xfce4-panel' "$ROOT/packaging/agentic-welcome/tree/usr/libexec/agentic-welcome/autostart"
grep -q 'onboarding-done' "$ROOT/packaging/agentic-welcome/tree/usr/libexec/agentic-welcome/agentic_welcome/onboarding.py"
grep -q 'onboarding-done' "$ROOT/packaging/agentic-welcome/tree/usr/libexec/agentic-welcome/autostart"
grep -q 'modal_open' "$ROOT/packaging/agentic-welcome/tree/usr/libexec/agentic-welcome/autostart"
# Marqueur présent : l'autostart sort sans lancer l'assistant.
tmp_home=$(mktemp -d)
mkdir -p "$tmp_home/.config/agentic-os"
printf 'profile=local\n' >"$tmp_home/.config/agentic-os/onboarding-done"
HOME="$tmp_home" XDG_CONFIG_HOME="$tmp_home/.config" \
  bash "$ROOT/packaging/agentic-welcome/tree/usr/libexec/agentic-welcome/autostart"
rm -rf "$tmp_home"
if grep -q 'icons/hicolor/.*/agentic-welcome\.\(svg\|png\)$' <<<"$listing"; then
  echo "l'ancienne icône agentic-welcome sur tuile est encore dans le paquet" >&2
  exit 1
fi
echo "agentic-welcome-selftest ok"
