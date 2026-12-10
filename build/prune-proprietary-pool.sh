#!/usr/bin/env bash
# Retire du pool de l'ISO les paquets propriétaires cités par ADR-004.
# Tout le reste du pool est listé et conservé.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

if [[ $# -ne 3 ]]; then
  echo "usage: $0 POOL/ REMOVED.txt KEPT.txt" >&2
  exit 1
fi

POOL=$1
REMOVED=$2
KEPT=$3
: >"$REMOVED"
: >"$KEPT"

if [[ ! -d "$POOL" ]]; then
  log "pool absent : $POOL"
  exit 0
fi

is_proprietary() {
  case "$1" in
    broadcom-sta_*|broadcom-sta-dkms_*|broadcom-sta-common_*|broadcom-sta-source_*|\
    ubuntu-restricted-extras_*|ubuntu-restricted-addons_*|\
    ttf-mscorefonts-installer_*|steam_*|steam-installer_*|steam-devices_*|\
    nvidia-driver-*|nvidia-dkms-*|nvidia-kernel-source-*|nvidia-compute-utils-*)
      return 0
      ;;
  esac
  return 1
}

is_forbidden_deb() {
  local base=$1 motif classe
  while read -r motif classe _; do
    [[ -z "$motif" || "$motif" == \#* ]] && continue
    [[ "$classe" == deb ]] || continue
    # shellcheck disable=SC2254
    case "$base" in
      $motif) return 0 ;;
    esac
  done <"$SCRIPT_DIR/forbidden.list"
  return 1
}

while IFS= read -r -d '' deb; do
  base=$(basename "$deb")
  rel=${deb#"$POOL"/}
  if is_proprietary "$base" || is_forbidden_deb "$base"; then
    rm -f -- "$deb"
    printf '%s\n' "$rel" >>"$REMOVED"
    log "pool propriétaire retiré : $rel"
  else
    printf '%s\n' "$rel" >>"$KEPT"
  fi
done < <(find "$POOL" -type f -name '*.deb' -print0)

if [[ ! -s "$REMOVED" ]]; then
  printf '%s\n' "(aucun paquet de la liste ADR-004 dans le pool)" >"$REMOVED"
fi
log "paquets propriétaires retirés du pool : $(grep -cve '^(aucun )' "$REMOVED" || true)"
log "paquets du pool conservés : $(wc -l <"$KEPT" | tr -d ' ')"
