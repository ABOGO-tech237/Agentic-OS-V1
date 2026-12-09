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
tr -d '\r' <"$SERIAL" >"$CLEAN"
SERIAL=$CLEAN
trap 'rm -f "$CLEAN"' EXIT

if ! grep -q "AGENTIC_OS_BOOT_MARKER" "$SERIAL"; then
  note "ECHEC marqueur AGENTIC_OS_BOOT_MARKER absent"
  fail=1
else
  note "marqueur AGENTIC_OS_BOOT_MARKER présent"
fi

if ! grep -q "^AGENTIC_OS_VERSION=" "$SERIAL"; then
  note "ECHEC AGENTIC_OS_VERSION absent du journal"
  fail=1
fi
if ! grep -q "^AGENTIC_OS_GIT_SHA=" "$SERIAL"; then
  note "ECHEC AGENTIC_OS_GIT_SHA absent du journal"
  fail=1
fi

kernel=$(awk 'f {print; exit} $0=="--- KERNEL ---" {f=1}' "$SERIAL" || true)
if [[ "$kernel" =~ ^[0-9]+\.[0-9]+ ]]; then
  note "noyau : $kernel"
else
  note "ECHEC uname -r illisible (${kernel:-vide})"
  fail=1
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
    units=$(grep -v -E 'FAILED_UNITS_OBSERVABLE|^[[:space:]]*$' <<<"$section" || true)
    if [[ -n "${units// /}" ]]; then
      note "ECHEC unités systemd en échec :"
      note "$units"
      fail=1
    else
      note "aucune unité systemd en échec"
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
      note "capture PNG : $PNG ($(stat -c '%s' "$PNG") octets)"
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
