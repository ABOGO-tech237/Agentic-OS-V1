#!/usr/bin/env bash
# Contrôles de l'assistant sans modèle et sans réseau.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
python3 "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/assistant.py" self-test
bash "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/start-server" --self-test
bash "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/privileged" --self-test
bash "$ROOT/build/package-emperor-ia.sh" "$ROOT/out/debs-ia-selftest"
test -f "$ROOT/out/debs-ia-selftest/emperor-ia_0.3.5_all.deb"
grep -q 'Before=systemd-user-sessions.service' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/system/emperor-ia-apparmor.service"
grep -q 'After=apparmor.service sysinit.target' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/system/emperor-ia-apparmor.service"
if grep -q 'display-manager.service' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/system/emperor-ia-apparmor.service"; then
  echo "emperor-ia-apparmor précède encore display-manager" >&2
  exit 1
fi
grep -q 'ExecStartPre=/usr/libexec/emperor-ia/require-apparmor' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/user/emperor-ia-server.service"
grep -q 'TimeoutStartSec=30s' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/system/emperor-ia-apparmor.service"
grep -q 'Restart=on-failure' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/user/emperor-ia-server.service"
if grep -q 'ExecCondition=' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/user/emperor-ia-server.service"; then
  echo "emperor-ia-server utilise encore ExecCondition" >&2
  exit 1
fi
# Fixture : sortie securityfs réelle. load-apparmor n'en retient que les
# deux lignes exactes, puis require-apparmor les lit sans droit sur profiles.
fixture=$(mktemp)
state=$(mktemp)
cat >"$fixture" <<'EOF'
/usr/sbin/cups-browsed (enforce)
/usr/bin/llama-server (enforce)
emperor-ia (enforce)
libreoffice-soffice (complain)
EOF
chmod 0644 "$fixture"
if ! AGENTIC_APPARMOR_SKIP_PARSER=1 \
  AGENTIC_APPARMOR_PROFILES="$fixture" \
  AGENTIC_APPARMOR_STATE="$state" \
  sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/load-apparmor"; then
  echo "load-apparmor a refusé la fixture securityfs" >&2
  exit 1
fi
if ! grep -qx '/usr/bin/llama-server (enforce)' "$state" \
  || ! grep -qx 'emperor-ia (enforce)' "$state"; then
  echo "l'état AppArmor ne contient pas les lignes securityfs exactes" >&2
  cat "$state" >&2
  exit 1
fi
chmod 000 "$fixture"
if ! AGENTIC_APPARMOR_STATE="$state" AGENTIC_APPARMOR_PROFILES="$fixture" \
  AGENTIC_APPARMOR_WAIT_SEC=2 \
  sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/require-apparmor"; then
  echo "require-apparmor a refusé l'état tiré de securityfs" >&2
  exit 1
fi
chmod 0644 "$fixture"
rm -f "$fixture" "$state"
# require-apparmor ne lit que le marqueur, même sans droit sur profiles.
state=$(mktemp)
profiles=$(mktemp)
printf '%s\n' '/usr/bin/llama-server (enforce)' 'emperor-ia (enforce)' >"$state"
chmod 0644 "$state"
printf '%s\n' 'secret' >"$profiles"
chmod 000 "$profiles"
if ! AGENTIC_APPARMOR_STATE="$state" AGENTIC_APPARMOR_PROFILES="$profiles" \
  AGENTIC_APPARMOR_WAIT_SEC=2 \
  sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/require-apparmor"; then
  echo "require-apparmor a refusé un marqueur valide" >&2
  exit 1
fi
# Le même contrôle, en utilisateur non root si le test tourne en root.
if [[ "$(id -u)" -eq 0 ]] && id nobody >/dev/null 2>&1; then
  chmod 0644 "$state"
  if ! runuser -u nobody -- env AGENTIC_APPARMOR_STATE="$state" \
    AGENTIC_APPARMOR_PROFILES="$profiles" AGENTIC_APPARMOR_WAIT_SEC=2 \
    sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/require-apparmor"; then
    echo "require-apparmor a échoué pour un utilisateur non root" >&2
    exit 1
  fi
fi
chmod 0644 "$profiles"
rm -f "$state" "$profiles"
if AGENTIC_APPARMOR_STATE=/tmp/emperor-ia-apparmor-absent \
  AGENTIC_APPARMOR_WAIT_SEC=1 \
  sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/require-apparmor"; then
  echo "require-apparmor a accepté un marqueur absent" >&2
  exit 1
fi
echo "emperor-ia-selftest ok"
