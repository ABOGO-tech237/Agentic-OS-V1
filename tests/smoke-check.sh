#!/usr/bin/env bash
# Lit le journal série et écrit le compte-rendu de fumée.
set -euo pipefail

if [[ $# -lt 2 || $# -gt 4 ]]; then
  echo "usage: $0 SERIAL.log SMOKE.txt [marker.env] [capture.png]" >&2
  exit 1
fi

SERIAL=$1
SMOKE=$2
MARKER_ENV=${3:-}
PNG=${4:-}
fail=0
notes=()

note() { notes+=("$1"); }

if [[ ! -f "$SERIAL" ]]; then
  echo "journal série absent : $SERIAL" | tee "$SMOKE"
  exit 1
fi

CLEAN=$(mktemp)
python3 - "$SERIAL" "$CLEAN" <<'PY'
import re
import sys

text = open(sys.argv[1], "rb").read().decode("utf-8", "replace").replace("\r", "")
text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
text = re.sub(r"\x1b\][^\x1b]*(?:\x07|\x1b\\)", "", text)
text = re.sub(r"\x1bP.*?\x1b\\", "", text, flags=re.S)
text = re.sub(r"\x1b.", "", text)
open(sys.argv[2], "w", encoding="utf-8").write(text)
PY
SERIAL=$CLEAN
trap 'rm -f "$CLEAN"' EXIT

# Échec bloquant. lightdm.service est le gestionnaire d'affichage de Xubuntu
# (cible de l'alias display-manager). Le reste est une exception : listé,
# non bloquant. Voir docs/lots.md.
CRITICAL_UNITS=(
  display-manager.service
  lightdm.service
  systemd-journald.service
)

if ! grep -q "AGENTIC_OS_BOOT_MARKER" "$SERIAL"; then
  note "ECHEC marqueur AGENTIC_OS_BOOT_MARKER absent"
  fail=1
else
  note "marqueur AGENTIC_OS_BOOT_MARKER présent"
fi
if ! grep -q "AGENTIC_OS_SESSION_MARKER" "$SERIAL"; then
  note "ECHEC marqueur de session graphique absent"
  fail=1
else
  note "marqueur de session graphique présent"
fi

if ! grep -q "^AGENTIC_OS_VERSION=" "$SERIAL"; then
  note "ECHEC AGENTIC_OS_VERSION absent du journal"
  fail=1
fi
if ! grep -q "^AGENTIC_OS_GIT_SHA=" "$SERIAL"; then
  note "ECHEC AGENTIC_OS_GIT_SHA absent du journal"
  fail=1
fi

# La console série entrelace les lignes d'état systemd avec la sortie du
# marqueur : uname -r n'est pas forcément la ligne qui suit la balise.
kernel=$(awk '
  $0 == "--- KERNEL ---" {p=1; next}
  $0 == "--- FAILED_UNITS_BEGIN ---" {exit}
  p && $0 ~ /^[0-9]+\.[0-9]+/ {print; exit}
' "$SERIAL" || true)
expected_kernel=${AGENTIC_EXPECT_KERNEL:-7.0.0-30-generic}
if [[ "$kernel" == "$expected_kernel" ]]; then
  note "noyau : $kernel"
else
  note "ECHEC noyau ${kernel:-vide} (attendu ${expected_kernel})"
  fail=1
fi
if ! grep -q "^AGENTIC_OS_LIGHTDM=active" "$SERIAL"; then
  note "ECHEC LightDM non actif au marqueur de session"
  fail=1
else
  note "LightDM actif"
fi
if [[ "${AGENTIC_REQUIRE_SECURE_BOOT:-0}" == "1" ]]; then
  if grep -q "^AGENTIC_OS_SECURE_BOOT=enabled" "$SERIAL"; then
    note "Secure Boot activé (efivar)"
  else
    note "ECHEC Secure Boot non activé dans /sys/firmware/efi"
    fail=1
  fi
  if grep -qx "AGENTIC_OS_SECURE_BOOT_EFIVAR=1" "$SERIAL"; then
    note "efivar brut : AGENTIC_OS_SECURE_BOOT_EFIVAR=1"
  else
    note "ECHEC ligne brute AGENTIC_OS_SECURE_BOOT_EFIVAR=1 absente"
    fail=1
  fi
fi

case "${AGENTIC_EXPECT_EFI:-}" in
  present|absent)
    if grep -qx "AGENTIC_OS_EFI=${AGENTIC_EXPECT_EFI}" "$SERIAL"; then
      note "EFI : ${AGENTIC_EXPECT_EFI}"
    else
      note "ECHEC EFI attendu ${AGENTIC_EXPECT_EFI}"
      fail=1
    fi
    other=present
    if [[ "${AGENTIC_EXPECT_EFI}" == "present" ]]; then
      other=absent
    fi
    if grep -qx "AGENTIC_OS_EFI=${other}" "$SERIAL"; then
      note "ECHEC EFI ${other} alors que ${AGENTIC_EXPECT_EFI} est exigé"
      fail=1
    fi
    ;;
  *)
    note "ECHEC AGENTIC_EXPECT_EFI invalide (${AGENTIC_EXPECT_EFI:-vide})"
    fail=1
    ;;
esac

cmdline_line=""
if grep -q '^AGENTIC_OS_CMDLINE=' "$SERIAL"; then
  cmdline_line=$(grep -m1 '^AGENTIC_OS_CMDLINE=' "$SERIAL")
fi
cmdline_value=${cmdline_line#AGENTIC_OS_CMDLINE=}
if [[ -z "$cmdline_line" || -z "$cmdline_value" ]]; then
  note "ECHEC /proc/cmdline absent du journal invité"
  fail=1
else
  note "cmdline invité : ${cmdline_value}"
  if printf '%s\n' "$cmdline_value" | grep -qE '(^|[[:space:]])(mitigations=off|fsck\.mode=skip)([[:space:]]|$)'; then
    note "ECHEC cmdline invité : (mitigations=off|fsck.mode=skip)"
    fail=1
  fi
fi

section=$(awk '
  $0=="--- FAILED_UNITS_BEGIN ---" {p=1; next}
  $0=="--- FAILED_UNITS_END ---" {p=0}
  p {print}
' "$SERIAL" || true)
if [[ -z "$section" ]]; then
  note "unités systemd : section absente, contrôle non observable"
else
  if grep -q "FAILED_UNITS_UNOBSERVABLE" <<<"$section"; then
    note "unités systemd : non observables"
  elif grep -q "FAILED_UNITS_OBSERVABLE" <<<"$section"; then
    mapfile -t failed_units < <(
      awk '
        $1 ~ /\.(service|socket|mount|target|timer|path|slice)$/ {print $1}
      ' <<<"$section" | sort -u
    )
    if [[ "${#failed_units[@]}" -eq 0 ]]; then
      note "aucune unité systemd en échec"
    else
      note "unités systemd en échec (liste, hors liste critique = exception) :"
      local_fail=0
      for unit in "${failed_units[@]}"; do
        critical=0
        for watched in "${CRITICAL_UNITS[@]}"; do
          if [[ "$unit" == "$watched" ]]; then
            critical=1
          fi
        done
        if [[ "$critical" -eq 1 ]]; then
          note "  CRITIQUE $unit"
          local_fail=1
        else
          note "  exception $unit"
        fi
      done
      if [[ "$local_fail" -eq 1 ]]; then
        note "ECHEC une unité critique est en échec"
        fail=1
      fi
    fi
  else
    note "ECHEC section systemd sans indicateur observable"
    fail=1
  fi
fi

free_block=$(awk '
  $0=="--- FREE_BEGIN ---" {p=1; next}
  $0=="--- FREE_END ---" {p=0}
  p {print}
' "$SERIAL" || true)
mem_line=$(grep -E '^Mem:' <<<"$free_block" | head -n 1 || true)
if [[ -n "$mem_line" ]]; then
  note "free -m : $mem_line"
else
  note "ECHEC free -m absent"
  fail=1
fi

if [[ -n "$MARKER_ENV" && -f "$MARKER_ENV" ]]; then
  while IFS= read -r line; do
    [[ -z "$line" || "$line" =~ ^# ]] && continue
    if ! grep -qxF "$line" "$SERIAL"; then
      note "ECHEC ligne du marqueur absente du série : $line"
      fail=1
    fi
  done <"$MARKER_ENV"
  note "marqueur comparé à $MARKER_ENV"
fi

probe_mode=${AGENTIC_EXPECT_CI_PROBE:-ran}
if [[ "$probe_mode" == skipped ]]; then
  if grep -q 'AGENTIC_OS_CI_PROBE=skipped' "$SERIAL"; then
    note "AGENTIC_OS_CI_PROBE=skipped"
  else
    note "ECHEC AGENTIC_OS_CI_PROBE=skipped absent"
    fail=1
  fi
  if grep -qx 'AGENTIC_OS_EMPEROR_IA_AUTOSTART=active' "$SERIAL"; then
    note "AGENTIC_OS_EMPEROR_IA_AUTOSTART=active"
  else
    got=$(grep -m1 '^AGENTIC_OS_EMPEROR_IA_AUTOSTART=' "$SERIAL" || true)
    note "ECHEC AGENTIC_OS_EMPEROR_IA_AUTOSTART attendu active (${got:-ligne absente})"
    fail=1
  fi
  if grep -qx 'AGENTIC_OS_EMPEROR_IA_AUTOSTART_T60=active' "$SERIAL"; then
    note "AGENTIC_OS_EMPEROR_IA_AUTOSTART_T60=active"
  else
    got=$(grep -m1 '^AGENTIC_OS_EMPEROR_IA_AUTOSTART_T60=' "$SERIAL" || true)
    note "ECHEC AGENTIC_OS_EMPEROR_IA_AUTOSTART_T60 attendu active (${got:-ligne absente})"
    fail=1
  fi
  if grep -qx 'AGENTIC_OS_EMPEROR_IA_HEALTH_T60=200' "$SERIAL"; then
    note "AGENTIC_OS_EMPEROR_IA_HEALTH_T60=200"
  else
    got=$(grep -m1 '^AGENTIC_OS_EMPEROR_IA_HEALTH_T60=' "$SERIAL" || true)
    note "ECHEC AGENTIC_OS_EMPEROR_IA_HEALTH_T60 attendu 200 (${got:-ligne absente})"
    fail=1
  fi
  if grep -qF -- '--- LOTB_BEGIN ---' "$SERIAL" || grep -qF -- '--- LOTC_BEGIN ---' "$SERIAL" || grep -qF -- '--- LOTV2_BEGIN ---' "$SERIAL"; then
    note "ECHEC la sonde CI a tourné sans credential"
    fail=1
  else
    note "sonde CI absente"
  fi
else

lotb=$(awk '
  BEGIN {block=""}
  $0=="--- LOTB_BEGIN ---" {buf=""; p=1; next}
  $0=="--- LOTB_END ---" {p=0; block=buf; next}
  p {buf=buf $0 "\n"}
  END {printf "%s", block}
' "$SERIAL" || true)
expect_lotb() {
  local key=$1 val=$2 got
  if grep -qx "${key}=${val}" <<<"$lotb"; then
    note "$key=$val"
  else
    got=$(grep -m1 "^${key}=" <<<"$lotb" || true)
    note "ECHEC ${key} attendu ${val} (${got:-ligne absente})"
    fail=1
  fi
}
if [[ -z "$lotb" ]]; then
  note "ECHEC section lot B absente"
  fail=1
else
  expect_lotb AGENTIC_OS_SNAPD absent
  expect_lotb AGENTIC_OS_FLATPAK absent
  expect_lotb AGENTIC_OS_UFW active
  expect_lotb AGENTIC_OS_UFW_INCOMING deny
  expect_lotb AGENTIC_OS_APPARMOR active
  expect_lotb AGENTIC_OS_SSHD absent
  expect_lotb AGENTIC_OS_VNC absent
  expect_lotb AGENTIC_OS_RDP absent
  expect_lotb AGENTIC_OS_EMPEROR_MENU installed
  expect_lotb AGENTIC_OS_EMPEROR_THEMES installed
  expect_lotb AGENTIC_OS_EMPEROR_CONFIG installed
  expect_lotb AGENTIC_OS_EMPEROR_UPDATER installed
  expect_lotb AGENTIC_OS_CURSOR_UNIT present
  expect_lotb AGENTIC_OS_CURSOR_TIMER enabled
  expect_lotb AGENTIC_OS_CURSOR_LIVE skipped
  expect_lotb AGENTIC_OS_CURSOR_CONDITION no
  expect_lotb AGENTIC_OS_XFCE4_TERMINAL installed
  expect_lotb AGENTIC_OS_DOCKER installed
  expect_lotb AGENTIC_OS_VLC installed
  expect_lotb AGENTIC_OS_CALAMARES installed
  expect_lotb AGENTIC_OS_XFCE_PANEL present
  expect_lotb AGENTIC_OS_XFDESKTOP present
  expect_lotb AGENTIC_OS_FIXED_PASSWORD absent
  expect_lotb AGENTIC_OS_CMDLINE_CLEAN yes
  expect_lotb AGENTIC_OS_HOLDS none
fi

lotc=$(awk '
  BEGIN {block=""}
  $0=="--- LOTC_BEGIN ---" {buf=""; p=1; next}
  $0=="--- LOTC_END ---" {p=0; block=buf; next}
  p {buf=buf $0 "\n"}
  END {printf "%s", block}
' "$SERIAL" || true)
expect_lotc() {
  local key=$1 val=$2 got
  if grep -qx "${key}=${val}" <<<"$lotc"; then
    note "$key=$val"
  else
    got=$(grep -m1 "^${key}=" <<<"$lotc" || true)
    note "ECHEC ${key} attendu ${val} (${got:-ligne absente})"
    fail=1
  fi
}
if [[ -z "$lotc" ]]; then
  note "ECHEC section lot C absente"
  fail=1
else
  expect_lotc AGENTIC_OS_LLAMA_SERVER present
  expect_lotc AGENTIC_OS_EMPEROR_IA installed
  expect_lotc AGENTIC_OS_EMPEROR_IA_VERSION 0.3.10
  expect_lotc AGENTIC_OS_EMPEROR_IA_UNIT installed
  expect_lotc AGENTIC_OS_EMPEROR_IA_ENABLED yes
  expect_lotc AGENTIC_OS_EMPEROR_IA_ACTIVE active
  expect_lotc AGENTIC_OS_EMPEROR_IA_MODEL present
  expect_lotc AGENTIC_OS_EMPEROR_IA_SHA ok
  expect_lotc AGENTIC_OS_EMPEROR_IA_REPLY 200
  expect_lotc AGENTIC_OS_EMPEROR_IA_DESKTOP present
  expect_lotc AGENTIC_OS_APPARMOR_LLAMA_KERNEL "/usr/bin/llama-server (enforce)"
  expect_lotc AGENTIC_OS_APPARMOR_IA_KERNEL "emperor-ia (enforce)"
  expect_lotc AGENTIC_OS_APPARMOR_LLAMA enforce
  expect_lotc AGENTIC_OS_APPARMOR_IA enforce
  expect_lotc AGENTIC_OS_EMPEROR_IA_API_FLAGS present
  expect_lotc AGENTIC_OS_EMPEROR_IA_CMDLINE_KEY absent
  guest_mem=$(grep -m1 '^AGENTIC_OS_EMPEROR_IA_GUEST_MEM=' <<<"$lotc" || true)
  if printf '%s\n' "$guest_mem" | grep -Eq '^AGENTIC_OS_EMPEROR_IA_GUEST_MEM=MemAvailable_KiB=[0-9]+ rss_kio=[0-9]+$'; then
    note "$guest_mem"
  else
    note "ECHEC AGENTIC_OS_EMPEROR_IA_GUEST_MEM attendu MemAvailable_KiB et rss_kio (${guest_mem:-ligne absente})"
    fail=1
  fi
  slots=$(grep -m1 '^AGENTIC_OS_EMPEROR_IA_SLOTS=' <<<"$lotc" || true)
  slots_code=${slots#AGENTIC_OS_EMPEROR_IA_SLOTS=}
  if printf '%s' "$slots_code" | grep -Eq '^[0-9]+$' && [[ "$slots_code" != "200" ]]; then
    note "AGENTIC_OS_EMPEROR_IA_SLOTS=$slots_code"
  else
    note "ECHEC AGENTIC_OS_EMPEROR_IA_SLOTS attendu un échec HTTP (${slots:-ligne absente})"
    fail=1
  fi
  slots_auth=$(grep -m1 '^AGENTIC_OS_EMPEROR_IA_SLOTS_AUTH=' <<<"$lotc" || true)
  slots_auth_code=${slots_auth#AGENTIC_OS_EMPEROR_IA_SLOTS_AUTH=}
  if printf '%s' "$slots_auth_code" | grep -Eq '^[0-9]+$' && [[ "$slots_auth_code" != "200" ]]; then
    note "AGENTIC_OS_EMPEROR_IA_SLOTS_AUTH=$slots_auth_code"
  else
    note "ECHEC AGENTIC_OS_EMPEROR_IA_SLOTS_AUTH attendu un échec HTTP avec la clé (${slots_auth:-ligne absente})"
    fail=1
  fi
  expect_lotc AGENTIC_OS_EMPEROR_IA_CURL_ARGV clean
  expect_lotc AGENTIC_OS_EMPEROR_IA_BIND loopback
  expect_lotc AGENTIC_OS_WHISPER absent
  expect_lotc AGENTIC_OS_PIPER absent
fi

lotv2=$(awk '
  BEGIN {block=""}
  $0=="--- LOTV2_BEGIN ---" {buf=""; p=1; next}
  $0=="--- LOTV2_END ---" {p=0; block=buf; next}
  p {buf=buf $0 "\n"}
  END {printf "%s", block}
' "$SERIAL" || true)
expect_lotv2() {
  local key=$1 val=$2 got
  if grep -qx "${key}=${val}" <<<"$lotv2"; then
    note "$key=$val"
  else
    got=$(grep -m1 "^${key}=" <<<"$lotv2" || true)
    note "ECHEC ${key} attendu ${val} (${got:-ligne absente})"
    fail=1
  fi
}
if [[ -z "$lotv2" ]]; then
  note "ECHEC section lot V2 absente"
  fail=1
else
  expect_lotv2 AGENTIC_OS_AGENTIC_CORE installed
  expect_lotv2 AGENTIC_OS_AGENTIC_CHAT installed
  expect_lotv2 AGENTIC_OS_AGENTIC_OFFICE installed
  expect_lotv2 AGENTIC_OS_AGENTIC_WELCOME installed
  expect_lotv2 AGENTIC_OS_ZRAM_PKG installed
  expect_lotv2 AGENTIC_OS_AGENTICD present
  expect_lotv2 AGENTIC_OS_AGENTIC_CHAT_BIN present
  expect_lotv2 AGENTIC_OS_AGENTIC_WELCOME_BIN present
  expect_lotv2 AGENTIC_OS_AGENTIC_DOCS present
  expect_lotv2 AGENTIC_OS_CU_STOP present
  expect_lotv2 AGENTIC_OS_AGENTICD_UNIT present
  expect_lotv2 AGENTIC_OS_AGENTS_SLICE present
  expect_lotv2 AGENTIC_OS_ZRAM_CONF present
  expect_lotv2 AGENTIC_OS_CHAT_DESKTOP present
  expect_lotv2 AGENTIC_OS_OFFICE_DESKTOP present
  expect_lotv2 AGENTIC_OS_WELCOME_DESKTOP present
  expect_lotv2 AGENTIC_OS_WELCOME_AUTOSTART present
  expect_lotv2 AGENTIC_OS_ZRAM_ZSTD yes
  expect_lotv2 AGENTIC_OS_ZRAM_HALF yes
  expect_lotv2 AGENTIC_OS_SHORTCUT_CHAT yes
  expect_lotv2 AGENTIC_OS_SHORTCUT_CU yes
  expect_lotv2 AGENTIC_OS_AGENTICD_ENABLED enabled
  expect_lotv2 AGENTIC_OS_LO_APPARMOR loaded
  expect_lotv2 AGENTIC_OS_LO_APPARMOR_UNIT active/exited
fi

if ! grep -qx 'AGENTIC_OS_EMPEROR_IA_RESTARTED=active' "$SERIAL"; then
  got=$(grep -m1 '^AGENTIC_OS_EMPEROR_IA_RESTARTED=' "$SERIAL" || true)
  note "ECHEC AGENTIC_OS_EMPEROR_IA_RESTARTED attendu active (${got:-ligne absente})"
  fail=1
else
  note "AGENTIC_OS_EMPEROR_IA_RESTARTED=active"
fi
if ! grep -qx 'AGENTIC_OS_JOURNAL_UNIT=inactive' "$SERIAL"; then
  got=$(grep -m1 '^AGENTIC_OS_JOURNAL_UNIT=' "$SERIAL" || true)
  note "ECHEC AGENTIC_OS_JOURNAL_UNIT attendu inactive (${got:-ligne absente})"
  fail=1
else
  note "AGENTIC_OS_JOURNAL_UNIT=inactive"
fi
fi

if [[ -n "$PNG" ]]; then
  if [[ ! -s "$PNG" ]]; then
    note "ECHEC capture absente : $PNG"
    fail=1
  else
    magic=$(od -An -tx1 -N8 "$PNG" | tr -d ' \n')
    if [[ "$magic" != "89504e470d0a1a0a" ]]; then
      note "ECHEC capture qui n'est pas un PNG ($magic)"
      fail=1
    else
      stats=$(python3 - "$PNG" <<'PY'
import sys
from PIL import Image, ImageStat

path = sys.argv[1]
image = Image.open(path).convert("RGB")
width, height = image.size
stat = ImageStat.Stat(image)
stddev = sum(stat.stddev) / 3
colors = image.getcolors(maxcolors=65536)
ncolors = -1 if colors is None else len(colors)
print(f"{width} {height} {stddev:.2f} {ncolors}")
PY
)
      read -r img_w img_h img_std img_colors <<<"$stats"
      note "capture PNG : $PNG ($(stat -c '%s' "$PNG") octets, ${img_w}x${img_h}, écart-type ${img_std}, couleurs ${img_colors})"
      # Écran noir ou quasi uniforme : le run 48429564704 faisait 3069 octets.
      if awk -v s="$img_std" 'BEGIN { exit !(s < 12) }'; then
        note "ECHEC capture quasi uniforme (écart-type ${img_std} < 12)"
        fail=1
      fi
      if [[ "$img_colors" != "-1" && "$img_colors" -lt 40 ]]; then
        note "ECHEC capture quasi uniforme (${img_colors} couleurs distinctes < 40)"
        fail=1
      fi
    fi
  fi
fi

{
  echo "resultat=$([[ $fail -eq 0 ]] && echo PASS || echo FAIL)"
  printf '%s\n' "${notes[@]}"
  echo "--- extrait free -m ---"
  printf '%s\n' "$free_block"
  echo "--- extrait marqueur ---"
  awk '$0=="--- MARKER ---"{p=1; next} $0=="--- KERNEL ---"{exit} p {print}' "$SERIAL" || true
} | tee "$SMOKE"

exit "$fail"
