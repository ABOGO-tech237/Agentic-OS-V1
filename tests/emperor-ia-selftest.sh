#!/usr/bin/env bash
# Contrôles de l'assistant sans modèle et sans réseau.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
python3 "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/assistant.py" self-test
bash "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/start-server" --self-test
bash "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/privileged" --self-test
bash "$ROOT/build/package-emperor-ia.sh" "$ROOT/out/debs-ia-selftest"
test -f "$ROOT/out/debs-ia-selftest/emperor-ia_0.3.8_all.deb"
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
grep -q 'TimeoutStartSec=300' \
  "$ROOT/packaging/emperor-ia/tree/usr/lib/systemd/system/emperor-ia-apparmor.service"
grep -q 'TimeoutStartSec=300' \
  "$ROOT/packaging/agentic-office/tree/usr/lib/systemd/system/agentic-office-apparmor.service"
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
statedir=$(mktemp -d)
if [[ "$(id -u)" -eq 0 ]]; then
  chown 0:0 "$statedir"
  chmod 0755 "$statedir"
else
  sudo -n chown 0:0 "$statedir"
  sudo -n chmod 0755 "$statedir"
fi
state=$statedir/apparmor.state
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
  env AGENTIC_APPARMOR_CHECK="$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" \
  sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/require-apparmor"; then
  echo "require-apparmor a refusé l'état tiré de securityfs" >&2
  exit 1
fi
chmod 0644 "$fixture"
if [[ "$(id -u)" -eq 0 ]]; then
  rm -f "$fixture" "$state"
  rmdir "$statedir"
else
  sudo -n rm -f "$fixture" "$state"
  sudo -n rmdir "$statedir"
fi
# require-apparmor ne lit que le marqueur, même sans droit sur profiles.
statedir=$(mktemp -d)
chmod 0755 "$statedir"
state=$statedir/apparmor.state
profiles=$(mktemp)
printf '%s\n' '/usr/bin/llama-server (enforce)' 'emperor-ia (enforce)' >"$state"
chmod 0644 "$state"
if [[ "$(id -u)" -eq 0 ]]; then
  chown 0:0 "$state" "$statedir"
  chmod 0755 "$statedir"
elif sudo -n true 2>/dev/null; then
  sudo -n chown 0:0 "$state" "$statedir"
  sudo -n chmod 0755 "$statedir"
else
  echo "impossible de rendre le marqueur AppArmor root pour le test" >&2
  exit 1
fi
printf '%s\n' 'secret' >"$profiles"
chmod 000 "$profiles"
if ! AGENTIC_APPARMOR_STATE="$state" AGENTIC_APPARMOR_PROFILES="$profiles" \
  AGENTIC_APPARMOR_CHECK="$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" \
  AGENTIC_APPARMOR_WAIT_SEC=2 \
  sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/require-apparmor"; then
  echo "require-apparmor a refusé un marqueur valide" >&2
  exit 1
fi
if [[ "$(id -u)" -eq 0 ]]; then
  root_check=(sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" "$state")
else
  root_check=(sudo -n sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" "$state")
fi
if ! "${root_check[@]}"; then
  echo "check-apparmor-state a refusé un marqueur valide en root" >&2
  exit 1
fi
# Le contrôle non root tourne aussi en CI. nobody ne peut pas traverser
# /home/runner : le script et la fixture sont copiés dans un dossier 0755.
if ! id nobody >/dev/null 2>&1; then
  echo "l'utilisateur nobody est absent, le test non root ne peut pas tourner" >&2
  exit 1
fi
if [[ "$(id -u)" -eq 0 && -x /usr/sbin/runuser ]]; then
  runner=(/usr/sbin/runuser -u nobody --)
elif [[ "$(id -u)" -eq 0 && -x /usr/bin/setpriv ]]; then
  runner=(/usr/bin/setpriv --reuid=nobody --regid=nogroup --clear-groups --)
elif sudo -n -u nobody true 2>/dev/null; then
  runner=(sudo -n -u nobody --)
else
  echo "ni runuser, ni setpriv, ni sudo ne permettent le test non root" >&2
  exit 1
fi
nobody_dir=$(mktemp -d)
chmod 0755 "$nobody_dir"
cp "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/require-apparmor" \
  "$nobody_dir/require-apparmor"
cp "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" \
  "$nobody_dir/check-apparmor-state"
chmod 0644 "$profiles"
cp "$profiles" "$nobody_dir/profiles"
chmod 000 "$profiles"
chmod 0755 "$nobody_dir/require-apparmor" "$nobody_dir/check-apparmor-state"
chmod 0644 "$nobody_dir/profiles"
if ! "${runner[@]}" env AGENTIC_APPARMOR_STATE="$state" \
  AGENTIC_APPARMOR_CHECK="$nobody_dir/check-apparmor-state" \
  AGENTIC_APPARMOR_PROFILES="$nobody_dir/profiles" AGENTIC_APPARMOR_WAIT_SEC=2 \
  sh "$nobody_dir/require-apparmor"; then
  echo "require-apparmor a échoué pour un utilisateur non root" >&2
  rm -rf "$nobody_dir"
  exit 1
fi
rm -rf "$nobody_dir"
# Pour un service utilisateur, systemd doit créer un userns (équivalent à PrivateUsers) pour monter le /tmp privé : c'est là que root apparaît en 65534.
# systemd.exec(5), PrivateTmp= : pour un service utilisateur, PrivateUsers= est activé implicitement.
userns_dir=$(mktemp -d)
chmod 0755 "$userns_dir"
cp "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/require-apparmor" \
  "$userns_dir/require-apparmor"
cp "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" \
  "$userns_dir/check-apparmor-state"
chmod 0755 "$userns_dir/require-apparmor" "$userns_dir/check-apparmor-state"
userns_ok=0
if command -v systemd-run >/dev/null 2>&1 \
  && systemd-run --user --quiet --wait --collect -p PrivateTmp=yes \
    --setenv=AGENTIC_APPARMOR_STATE="$state" \
    --setenv=AGENTIC_APPARMOR_CHECK="$userns_dir/check-apparmor-state" \
    --setenv=AGENTIC_APPARMOR_WAIT_SEC=2 \
    /bin/sh "$userns_dir/require-apparmor"; then
  userns_ok=1
elif command -v unshare >/dev/null 2>&1 \
  && unshare -U --map-user="$(id -u)" --map-group="$(id -g)" \
    env AGENTIC_APPARMOR_STATE="$state" \
    AGENTIC_APPARMOR_CHECK="$userns_dir/check-apparmor-state" \
    AGENTIC_APPARMOR_WAIT_SEC=2 \
    sh "$userns_dir/require-apparmor"; then
  userns_ok=1
fi
if [[ "$userns_ok" -ne 1 ]]; then
  echo "require-apparmor a échoué dans un espace de noms où root n'est pas mappé" >&2
  rm -rf "$userns_dir"
  exit 1
fi
rm -rf "$userns_dir"
chmod 0644 "$profiles"
if [[ "$(id -u)" -eq 0 ]]; then
  rm -f "$state" "$profiles"
else
  sudo -n rm -f "$state"
  sudo -n rmdir "$statedir"
  rm -f "$profiles"
fi
if AGENTIC_APPARMOR_STATE=/tmp/emperor-ia-apparmor-absent \
  AGENTIC_APPARMOR_CHECK="$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" \
  AGENTIC_APPARMOR_WAIT_SEC=1 \
  sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/require-apparmor"; then
  echo "require-apparmor a accepté un marqueur absent" >&2
  exit 1
fi
echo "emperor-ia-selftest ok"
