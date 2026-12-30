#!/usr/bin/env bash
# Contrôles de l'assistant sans modèle et sans réseau.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
python3 "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/assistant.py" self-test
bash "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/start-server" --self-test
bash "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/privileged" --self-test
bash "$ROOT/build/package-emperor-ia.sh" "$ROOT/out/debs-ia-selftest"
test -f "$ROOT/out/debs-ia-selftest/emperor-ia_0.3.6_all.deb"
if grep -q 'Before=systemd-user-sessions.service' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/system/emperor-ia-apparmor.service"; then
  echo "emperor-ia-apparmor retarde encore la connexion" >&2
  exit 1
fi
grep -q 'After=apparmor.service' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/system/emperor-ia-apparmor.service"
if grep -q 'display-manager.service' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/system/emperor-ia-apparmor.service"; then
  echo "emperor-ia-apparmor précède encore display-manager" >&2
  exit 1
fi
grep -q 'ExecStartPre=/usr/libexec/emperor-ia/require-apparmor' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/user/emperor-ia-server.service"
grep -q 'TimeoutStartSec=120' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/system/emperor-ia-apparmor.service"
grep -q 'StartLimitIntervalSec=0' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/user/emperor-ia-server.service"
grep -q '^\[Unit\]' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/user/emperor-ia-server.service"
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
load_cmd=(sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/load-apparmor")
if [[ "$(id -u)" -ne 0 ]]; then
  load_cmd=(sudo -n env AGENTIC_APPARMOR_SKIP_PARSER=1 AGENTIC_APPARMOR_PROFILES="$fixture" AGENTIC_APPARMOR_STATE="$state" sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/load-apparmor")
fi
if ! AGENTIC_APPARMOR_SKIP_PARSER=1 \
  AGENTIC_APPARMOR_PROFILES="$fixture" \
  AGENTIC_APPARMOR_STATE="$state" \
  "${load_cmd[@]}"; then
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
if [[ "$(id -u)" -eq 0 ]]; then
  rm -f "$fixture" "$state"
else
  sudo -n rm -f "$fixture" "$state"
fi
# require-apparmor ne lit que le marqueur, même sans droit sur profiles.
state=$(mktemp)
profiles=$(mktemp)
printf '%s\n' '/usr/bin/llama-server (enforce)' 'emperor-ia (enforce)' >"$state"
chmod 0644 "$state"
if [[ "$(id -u)" -eq 0 ]]; then
  chown 0:0 "$state"
elif sudo -n true 2>/dev/null; then
  sudo -n chown 0:0 "$state"
else
  echo "impossible de rendre le marqueur AppArmor root pour le test" >&2
  exit 1
fi
printf '%s\n' 'secret' >"$profiles"
chmod 000 "$profiles"
if ! AGENTIC_APPARMOR_STATE="$state" AGENTIC_APPARMOR_PROFILES="$profiles" \
  AGENTIC_APPARMOR_WAIT_SEC=2 \
  sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/require-apparmor"; then
  echo "require-apparmor a refusé un marqueur valide" >&2
  exit 1
fi
# Le contrôle non root tourne aussi en CI, où le test n'est pas root.
if id nobody >/dev/null 2>&1; then
  if [[ "$(id -u)" -eq 0 ]]; then
    runner=(runuser -u nobody --)
  elif sudo -n true 2>/dev/null; then
    runner=(sudo -n -u nobody --)
  else
    runner=()
  fi
  if [[ "${#runner[@]}" -eq 0 ]]; then
    if [[ "$(id -u)" -eq 0 ]]; then
      echo "require-apparmor non root n'a pas pu être lancé" >&2
      exit 1
    fi
  elif ! "${runner[@]}" env AGENTIC_APPARMOR_STATE="$state" \
    AGENTIC_APPARMOR_PROFILES="$profiles" AGENTIC_APPARMOR_WAIT_SEC=2 \
    sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/require-apparmor"; then
    echo "require-apparmor a échoué pour un utilisateur non root" >&2
    exit 1
  fi
fi
if [[ -n "${CI:-}" && "$(id -u)" -ne 0 ]] && ! sudo -n -u nobody true 2>/dev/null; then
  echo "le test non root doit tourner en CI" >&2
  exit 1
fi
chmod 0644 "$profiles"
if [[ "$(id -u)" -eq 0 ]]; then
  rm -f "$state" "$profiles"
else
  sudo -n rm -f "$state"
  rm -f "$profiles"
fi
if AGENTIC_APPARMOR_STATE=/tmp/emperor-ia-apparmor-absent \
  AGENTIC_APPARMOR_WAIT_SEC=1 \
  sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/require-apparmor"; then
  echo "require-apparmor a accepté un marqueur absent" >&2
  exit 1
fi
echo "emperor-ia-selftest ok"
