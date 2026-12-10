#!/usr/bin/env bash
# Télécharge l'ISO si besoin et revérifie son SHA256 à chaque appel.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

if [[ $# -ne 2 ]]; then
  echo "usage: $0 DEST.iso source.env" >&2
  exit 1
fi

DEST=$1
ENV_FILE=$2
# shellcheck disable=SC1090
source "$ENV_FILE"

require_cmd curl sha256sum

verify_iso() {
  local path=$1
  local actual
  actual=$(sha256sum "$path" | awk '{print $1}')
  if [[ "$actual" != "$ISO_SHA256" ]]; then
    log "SHA256 incorrect pour $path"
    log "attendu : $ISO_SHA256"
    log "obtenu  : $actual"
    return 1
  fi
  log "SHA256 conforme : $actual"
}

mkdir -p "$(dirname "$DEST")"
STATUS_FILE="$(dirname "$ENV_FILE")/fetch.status"

if [[ -f "$DEST" ]]; then
  log "ISO déjà présent, revérification"
  log_df "avant revérification de l'ISO en cache"
  if verify_iso "$DEST"; then
    printf 'hit\n' >"$STATUS_FILE"
    log_df "après revérification de l'ISO en cache"
    exit 0
  fi
  log "cache inutilisable, suppression et nouveau téléchargement"
  rm -f "$DEST"
fi

log "téléchargement de $ISO_URL"
log_df "avant téléchargement de l'ISO"
tmp="${DEST}.partial"
rm -f "$tmp"
curl -fL --retry 5 --retry-delay 2 -o "$tmp" "$ISO_URL"
log_df "après téléchargement de l'ISO"
verify_iso "$tmp"
mv "$tmp" "$DEST"
printf 'miss\n' >"$STATUS_FILE"
log "ISO enregistré : $DEST"
log_df "après validation de l'ISO"
