#!/usr/bin/env bash
# Retire du pool de l'ISO les paquets propriétaires cités par ADR-004.
# Tout le reste du pool est listé et conservé.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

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

forbidden_remains() {
  local pool=$1 deb base
  local found=1
  [[ -d "$pool" ]] || return 1
  while IFS= read -r -d '' deb; do
    base=$(basename "$deb")
    if is_proprietary "$base" || is_forbidden_deb "$base"; then
      log "paquet interdit encore dans le pool : ${deb#"$pool"/}"
      found=0
    fi
  done < <(find "$pool" -type f -name '*.deb' -print0)
  return "$found"
}

self_test_prune() {
  local tmp pool
  tmp=$(mktemp -d)
  pool=$tmp/pool/main
  mkdir -p "$pool"
  : >"$pool/hello_1.0_amd64.deb"
  : >"$pool/nvidia-driver-550_1_amd64.deb"
  # agentic-forbidden-exception: fichier d'autotest, jamais installé
  : >"$pool/teamviewer_1.0_amd64.deb"
  bash "$0" "$tmp/pool" "$tmp/removed.txt" "$tmp/kept.txt"
  # agentic-forbidden-exception: constat d'autotest
  grep -q 'teamviewer_1.0_amd64.deb' "$tmp/removed.txt"
  grep -q 'nvidia-driver-550_1_amd64.deb' "$tmp/removed.txt"
  grep -q 'hello_1.0_amd64.deb' "$tmp/kept.txt"
  # agentic-forbidden-exception: constat d'autotest
  if [[ -e "$pool/teamviewer_1.0_amd64.deb" || -e "$pool/nvidia-driver-550_1_amd64.deb" ]]; then
    echo "un deb interdit est resté après le prune" >&2
    rm -rf "$tmp"
    exit 1
  fi
  # agentic-forbidden-exception: fichier d'autotest, jamais installé
  : >"$pool/teamviewer_1.0_amd64.deb"
  if bash "$0" --check "$tmp/pool"; then
    echo "le contrôle du pool aurait dû échouer" >&2
    rm -rf "$tmp"
    exit 1
  fi
  rm -rf "$tmp"
  echo "prune-proprietary-pool autotest ok"
}

if [[ "${1:-}" == "--self-test" ]]; then
  self_test_prune
  exit 0
fi

if [[ "${1:-}" == "--check" ]]; then
  if [[ $# -ne 2 ]]; then
    echo "usage: $0 --check POOL/" >&2
    exit 1
  fi
  if forbidden_remains "$2"; then
    exit 1
  fi
  exit 0
fi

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
if forbidden_remains "$POOL"; then
  log "le pool contient encore un paquet interdit"
  exit 1
fi
