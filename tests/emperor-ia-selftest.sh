#!/usr/bin/env bash
# Contrôles de l'assistant sans modèle et sans réseau.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
python3 "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/assistant.py" self-test
bash "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/start-server" --self-test
bash "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/privileged" --self-test
bash "$ROOT/build/package-emperor-ia.sh" "$ROOT/out/debs-ia-selftest"
test -f "$ROOT/out/debs-ia-selftest/emperor-ia_0.3.10_all.deb"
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
# PrivateTmp masque /tmp et /var/tmp dans l'unité systemd-run.
selftest_tmp="${RUNNER_TEMP:-$HOME}"
mkdir -p "$selftest_tmp"
# $HOME est souvent en 0750. Le test nobody doit pouvoir traverser ce parent.
if [[ "$selftest_tmp" == "$HOME" ]] && sudo -n -u nobody true 2>/dev/null \
  && ! sudo -n -u nobody test -x "$HOME"; then
  selftest_home_mode=$(stat -c '%a' "$HOME")
  chmod o+x "$HOME"
  trap 'chmod "$selftest_home_mode" "$HOME"' EXIT
fi
statedir=$(mktemp -d "$selftest_tmp/emperor-ia-selftest.XXXXXX")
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
cp "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/marker-owner" \
  "$nobody_dir/marker-owner"
chmod 0644 "$nobody_dir/marker-owner"
chmod 0644 "$profiles"
cp "$profiles" "$nobody_dir/profiles"
chmod 000 "$profiles"
chmod 0755 "$nobody_dir/require-apparmor" "$nobody_dir/check-apparmor-state"
chmod 0644 "$nobody_dir/profiles"
# Le marqueur du test systemd est sous RUNNER_TEMP, dans /home/runner.
# nobody ne traverse pas ce répertoire. La copie lisible reste sous /tmp.
nobody_statedir=$(mktemp -d)
chmod 0755 "$nobody_statedir"
cp "$state" "$nobody_statedir/apparmor.state"
chmod 0644 "$nobody_statedir/apparmor.state"
if [[ "$(id -u)" -eq 0 ]]; then
  chown 0:0 "$nobody_statedir" "$nobody_statedir/apparmor.state"
  chmod 0755 "$nobody_statedir"
else
  sudo -n chown 0:0 "$nobody_statedir" "$nobody_statedir/apparmor.state"
  sudo -n chmod 0755 "$nobody_statedir"
fi
if ! "${runner[@]}" env AGENTIC_APPARMOR_STATE="$nobody_statedir/apparmor.state" \
  AGENTIC_APPARMOR_CHECK="$nobody_dir/check-apparmor-state" \
  AGENTIC_APPARMOR_PROFILES="$nobody_dir/profiles" AGENTIC_APPARMOR_WAIT_SEC=2 \
  sh "$nobody_dir/require-apparmor"; then
  echo "require-apparmor a échoué pour un utilisateur non root" >&2
  rm -rf "$nobody_dir"
  sudo -n rm -rf "$nobody_statedir"
  exit 1
fi
rm -rf "$nobody_dir"
sudo -n rm -rf "$nobody_statedir"
# Pour un service utilisateur, systemd doit créer un userns (équivalent à PrivateUsers) pour monter le /tmp privé : c'est là que root apparaît en 65534.
# systemd.exec(5), PrivateTmp= : pour un service utilisateur, PrivateUsers= est activé implicitement.
userns_dir=$(mktemp -d "$selftest_tmp/emperor-ia-selftest.XXXXXX")
chmod 0755 "$userns_dir"
cp "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/require-apparmor" \
  "$userns_dir/require-apparmor"
cp "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" \
  "$userns_dir/check-apparmor-state"
cp "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/marker-owner" \
  "$userns_dir/marker-owner"
chmod 0755 "$userns_dir/require-apparmor" "$userns_dir/check-apparmor-state"
chmod 0644 "$userns_dir/marker-owner"
userns_ok=0
userns_map=""
userns_ready=0
userns_err=""
# Ne saute que sur un refus identifié. Toute autre erreur fait échouer le test.
userns_refusal() {
  local clone maxns restrict err
  clone=$(cat /proc/sys/kernel/unprivileged_userns_clone 2>/dev/null || true)
  maxns=$(cat /proc/sys/user/max_user_namespaces 2>/dev/null || true)
  restrict=$(cat /proc/sys/kernel/apparmor_restrict_unprivileged_userns 2>/dev/null || true)
  if [[ "$clone" == "0" ]]; then
    printf '%s\n' "kernel.unprivileged_userns_clone=0"
    return 0
  fi
  if [[ "$maxns" == "0" ]]; then
    printf '%s\n' "user.max_user_namespaces=0"
    return 0
  fi
  if [[ "$restrict" == "1" ]]; then
    if [[ "${AGENTIC_EXPECT_USERNS:-}" == "1" ]]; then
      echo "apparmor_restrict_unprivileged_userns=1 alors que AGENTIC_EXPECT_USERNS=1" >&2
      return 1
    fi
    printf '%s\n' "apparmor_restrict_unprivileged_userns=1"
    return 0
  fi
  err=${1:-}
  if printf '%s\n' "$err" | grep -Eqi 'operation not permitted|permission denied|eperm|eacces'; then
    printf '%s\n' "refus EPERM/EACCES"
    return 0
  fi
  return 1
}
skip_userns() {
  local reason=$1
  echo "SKIP $reason"
  if [[ "${AGENTIC_EXPECT_USERNS:-}" == "1" ]]; then
    echo "AGENTIC_EXPECT_USERNS=1 : l'espace de noms utilisateur devait être disponible ($reason)" >&2
    exit 1
  fi
}
echo "AGENTIC_EXPECT_USERNS=${AGENTIC_EXPECT_USERNS:-}"
# Vérifier d'abord que l'espace de noms utilisateur fonctionne.
if command -v systemd-run >/dev/null 2>&1; then
  set +e
  probe_map=$(systemd-run --user --wait --collect --pipe -p PrivateTmp=yes cat /proc/self/uid_map 2>"$userns_dir/probe.err")
  probe_rc=$?
  set -e
  userns_err=$(cat "$userns_dir/probe.err" 2>/dev/null || true)
  if [[ "$probe_rc" -eq 0 && -n "${probe_map:-}" ]] && ! printf '%s\n' "$probe_map" | awk '$1 == 0 && $2 == 0 { found = 1 } END { exit found ? 0 : 1 }'; then
    userns_ready=1
    userns_map=$probe_map
  fi
fi
if [[ "$userns_ready" -eq 0 ]] && command -v unshare >/dev/null 2>&1; then
  set +e
  probe_map=$(unshare -U --map-user="$(id -u)" --map-group="$(id -g)" cat /proc/self/uid_map 2>"$userns_dir/probe.err")
  probe_rc=$?
  set -e
  userns_err=$(cat "$userns_dir/probe.err" 2>/dev/null || true)
  if [[ "$probe_rc" -eq 0 && -n "${probe_map:-}" ]] && ! printf '%s\n' "$probe_map" | awk '$1 == 0 && $2 == 0 { found = 1 } END { exit found ? 0 : 1 }'; then
    userns_ready=1
    userns_map=$probe_map
  fi
fi
if [[ "$userns_ready" -eq 0 ]]; then
  if reason=$(userns_refusal "$userns_err"); then
    skip_userns "$reason"
    rm -rf "$userns_dir"
  else
    echo "l'espace de noms utilisateur a échoué sans refus identifié : ${userns_err:-sans message}" >&2
    rm -rf "$userns_dir"
    exit 1
  fi
else
echo "uid_map lu : $userns_map"
if command -v systemd-run >/dev/null 2>&1 && systemd-run --user --wait --collect --pipe -p PrivateTmp=yes cat /proc/self/uid_map >/dev/null 2>&1; then
  # Même unité que require-apparmor. --pipe, et fichiers hors de /tmp
  # et de /var/tmp, que PrivateTmp masque.
  userns_mapfile=$(mktemp "$selftest_tmp/emperor-ia-selftest.XXXXXX")
  chmod 0644 "$userns_mapfile"
  set +e
  systemd-run --user --wait --collect --pipe -p PrivateTmp=yes \
    --setenv=AGENTIC_APPARMOR_STATE="$state" \
    --setenv=AGENTIC_APPARMOR_CHECK="$userns_dir/check-apparmor-state" \
    --setenv=AGENTIC_APPARMOR_WAIT_SEC=2 \
    /bin/sh -c 'test -x "$1" || { echo "require-apparmor invisible dans l unité : $1" >&2; exit 1; }; /bin/sh "$1"; rc=$?; cat /proc/self/uid_map > "$2"; exit "$rc"' \
    sh "$userns_dir/require-apparmor" "$userns_mapfile"
  userns_rc=$?
  set -e
  userns_map=$(cat "$userns_mapfile")
  echo "uid_map lu : $userns_map"
  rm -f "$userns_mapfile"
  if [[ "$userns_rc" -eq 0 ]]; then
    userns_ok=1
  fi
elif command -v unshare >/dev/null 2>&1; then
  userns_map=$(unshare -U --map-user="$(id -u)" --map-group="$(id -g)" cat /proc/self/uid_map 2>/dev/null || true)
  echo "uid_map lu : ${userns_map:-vide}"
  if [[ -n "${userns_map:-}" ]] && unshare -U --map-user="$(id -u)" --map-group="$(id -g)" \
    env AGENTIC_APPARMOR_STATE="$state" \
    AGENTIC_APPARMOR_CHECK="$userns_dir/check-apparmor-state" \
    AGENTIC_APPARMOR_WAIT_SEC=2 \
    sh "$userns_dir/require-apparmor"; then
    userns_ok=1
  fi
fi
if [[ -z "${userns_map:-}" ]]; then
  echo "le test userns n'a pas lu /proc/self/uid_map" >&2
  rm -rf "$userns_dir"
  exit 1
fi
if printf '%s\n' "$userns_map" | awk '$1 == 0 && $2 == 0 { found = 1 } END { exit found ? 0 : 1 }'; then
  echo "uid_map de l'espace de noms mappe encore root vers root : $userns_map" >&2
  rm -rf "$userns_dir"
  exit 1
fi
if [[ "$userns_ok" -eq 1 && -n "${userns_map:-}" ]] \
  && ! printf '%s\n' "$userns_map" | awk -v me="$(id -u)" '
    $1 == me && $2 == me { found = 1 }
    $1 == 0 && $2 != 0 { found = 1 }
    END { exit found ? 0 : 1 }
  '; then
  echo "mappage userns inattendu : $userns_map" >&2
  rm -rf "$userns_dir"
  exit 1
fi
if [[ "$userns_ok" -ne 1 ]]; then
  echo "require-apparmor a échoué dans un espace de noms où root n'est pas mappé" >&2
  echo "uid_map=$userns_map" >&2
  rm -rf "$userns_dir"
  exit 1
fi
rm -rf "$userns_dir"
fi
# Marqueur appartenant à nobody, hors de tout userns : refus.
if [[ "$(id -u)" -ne 0 ]] && ! sudo -n true; then
  echo "sudo -n est requis pour le test nobody hors userns" >&2
  exit 1
fi
nobody_owned=$(mktemp -d)
chmod 0755 "$nobody_owned"
printf '%s\n' '/usr/bin/llama-server (enforce)' 'emperor-ia (enforce)' >"$nobody_owned/apparmor.state"
chmod 0644 "$nobody_owned/apparmor.state"
if [[ "$(id -u)" -eq 0 ]]; then
  chown 0:0 "$nobody_owned"
  chown nobody:nogroup "$nobody_owned/apparmor.state"
else
  sudo -n chown 0:0 "$nobody_owned"
  sudo -n chmod 0755 "$nobody_owned"
  sudo -n chown nobody:nogroup "$nobody_owned/apparmor.state"
fi
if sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" "$nobody_owned/apparmor.state"; then
  echo "check-apparmor-state a accepté un marqueur appartenant à nobody hors userns" >&2
  sudo -n rm -rf "$nobody_owned"
  exit 1
fi
nobody_rc=0
sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" "$nobody_owned/apparmor.state" || nobody_rc=$?
if [[ "$nobody_rc" -ne 1 ]]; then
  echo "le refus du marqueur nobody doit rendre 1, pas $nobody_rc" >&2
  sudo -n rm -rf "$nobody_owned"
  exit 1
fi
sudo -n rm -rf "$nobody_owned"
echo "ok marqueur nobody refusé hors userns"
# uid 0 n'est accepté que si uid_map vaut « 0 0 ».
host_map=$(awk 'NR == 1 { print $1, $2 }' /proc/self/uid_map)
if [[ "$host_map" != "0 0" ]]; then
  echo "la carte uid de l'hôte ne commence pas par 0 0 : $host_map" >&2
  exit 1
fi
if [[ "$(id -u)" -eq 0 ]]; then
  root_map_check=(sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" "$state")
else
  root_map_check=(sudo -n sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" "$state")
fi
if ! "${root_map_check[@]}"; then
  echo "check-apparmor-state a refusé uid 0 alors que uid_map vaut 0 0" >&2
  exit 1
fi
# unshare -Ur donne uid 0, mais la carte ne commence pas par « 0 0 ».
# Un marqueur forgé dans cet espace doit être refusé.
# Un refus identifié s'affiche SKIP. Il ne saute plus en silence.
forged_err=""
forged_map=""
if ! command -v unshare >/dev/null 2>&1; then
  echo "unshare est absent : le contrôle du marqueur forgé ne peut pas tourner" >&2
  exit 1
fi
set +e
forged_map=$(unshare -Ur cat /proc/self/uid_map 2>/tmp/agentic-unshare-ur.err)
forged_rc=$?
set -e
forged_err=$(cat /tmp/agentic-unshare-ur.err 2>/dev/null || true)
rm -f /tmp/agentic-unshare-ur.err
if [[ "$forged_rc" -ne 0 || -z "${forged_map:-}" ]]; then
  if reason=$(userns_refusal "$forged_err"); then
    skip_userns "$reason"
  else
    echo "unshare -Ur a échoué sans refus identifié : ${forged_err:-sans message}" >&2
    exit 1
  fi
else
  echo "uid_map lu : $forged_map"
  forged=$(mktemp -d)
  chmod 0755 "$forged"
  printf '%s\n' '/usr/bin/llama-server (enforce)' 'emperor-ia (enforce)' >"$forged/apparmor.state"
  chmod 0644 "$forged/apparmor.state"
  forged_head=$(printf '%s\n' "$forged_map" | awk 'NR == 1 { print $1, $2 }')
  if [[ "$forged_head" == "0 0" ]]; then
    echo "unshare -Ur a produit une carte 0 0 : $forged_map" >&2
    rm -rf "$forged"
    exit 1
  fi
  if [[ "$forged_head" != "0 $(id -u)" ]]; then
    echo "mappage unshare -Ur inattendu : $forged_map" >&2
    rm -rf "$forged"
    exit 1
  fi
  if unshare -Ur sh "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" "$forged/apparmor.state"; then
    echo "check-apparmor-state a accepté un marqueur forgé dans unshare -Ur" >&2
    rm -rf "$forged"
    exit 1
  fi
  rm -rf "$forged"
fi
# uid_map illisible, ou awk en échec : le contrôle refuse.
hard_dir=$(mktemp -d)
chmod 0755 "$hard_dir"
marker_dir=$hard_dir/marker
mkdir "$marker_dir"
printf '%s\n' '/usr/bin/llama-server (enforce)' 'emperor-ia (enforce)' >"$marker_dir/apparmor.state"
chmod 0644 "$marker_dir/apparmor.state"
if [[ "$(id -u)" -eq 0 ]]; then
  chown 0:0 "$marker_dir" "$marker_dir/apparmor.state"
  chmod 0755 "$marker_dir"
else
  sudo -n chown 0:0 "$marker_dir" "$marker_dir/apparmor.state"
  sudo -n chmod 0755 "$marker_dir"
fi
unread_map=$hard_dir/uid_map-absent
cp "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/marker-owner" "$hard_dir/marker-owner"
sed "s|/proc/self/uid_map|$unread_map|g" \
  "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" >"$hard_dir/check-unreadable"
sed "s|/proc/self/uid_map|$unread_map|g" \
  "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/marker-owner" >"$hard_dir/marker-owner"
chmod 0755 "$hard_dir/check-unreadable"
chmod 0644 "$hard_dir/marker-owner"
if [[ "$(id -u)" -eq 0 ]]; then
  unread_cmd=(sh "$hard_dir/check-unreadable" "$marker_dir/apparmor.state")
else
  unread_cmd=(sudo -n sh "$hard_dir/check-unreadable" "$marker_dir/apparmor.state")
fi
if "${unread_cmd[@]}"; then
  echo "check-apparmor-state a accepté un uid_map illisible" >&2
  sudo -n rm -rf "$hard_dir"
  exit 1
fi
fail_awk=$hard_dir/awk-fail
printf '%s\n' '#!/bin/sh' 'exit 1' >"$fail_awk"
chmod 0755 "$fail_awk"
sed "s|/usr/bin/awk|$fail_awk|g" \
  "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state" >"$hard_dir/check-awk"
sed "s|/usr/bin/awk|$fail_awk|g" \
  "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/marker-owner" >"$hard_dir/marker-owner"
chmod 0755 "$hard_dir/check-awk"
chmod 0644 "$hard_dir/marker-owner"
if [[ "$(id -u)" -eq 0 ]]; then
  awk_cmd=(sh "$hard_dir/check-awk" "$marker_dir/apparmor.state")
else
  awk_cmd=(sudo -n sh "$hard_dir/check-awk" "$marker_dir/apparmor.state")
fi
if "${awk_cmd[@]}"; then
  echo "check-apparmor-state a accepté un marqueur alors que awk échoue" >&2
  sudo -n rm -rf "$hard_dir"
  exit 1
fi
sudo -n rm -rf "$hard_dir"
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
