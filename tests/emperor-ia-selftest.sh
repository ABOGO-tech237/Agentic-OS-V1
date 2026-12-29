#!/usr/bin/env bash
# Contrôles de l'assistant sans modèle et sans réseau.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
python3 "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/assistant.py" self-test
bash "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/start-server" --self-test
bash "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/privileged" --self-test
bash "$ROOT/build/package-emperor-ia.sh" "$ROOT/out/debs-ia-selftest"
test -f "$ROOT/out/debs-ia-selftest/emperor-ia_0.3.3_all.deb"
grep -q 'Before=systemd-user-sessions.service' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/system/emperor-ia-apparmor.service"
grep -q 'After=apparmor.service sysinit.target' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/system/emperor-ia-apparmor.service"
if grep -q 'display-manager.service' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/system/emperor-ia-apparmor.service"; then
  echo "emperor-ia-apparmor précède encore display-manager" >&2
  exit 1
fi
grep -q 'ExecCondition=/usr/libexec/emperor-ia/require-apparmor' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/user/emperor-ia-server.service"
echo "emperor-ia-selftest ok"
