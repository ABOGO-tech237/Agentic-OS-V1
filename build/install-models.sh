#!/usr/bin/env bash
# Copie les GGUF déjà vérifiés dans le système (live et installé).
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

if [[ $# -ne 2 ]]; then
  echo "usage: $0 ROOTFS MODELS_DIR" >&2
  exit 1
fi

ROOTFS=$1
SRC=$2
require_root
PIN=$ROOTFS/usr/share/emperor-ia/models.pin
DEST=$ROOTFS/usr/share/emperor-ia/models
if [[ ! -f "$PIN" ]]; then
  log "models.pin absent du système"
  exit 1
fi
mkdir -p "$DEST"
seen=0
tab=$(printf '\t')
while IFS="$tab" read -r ident _url digest size filename; do
  case "$ident" in
    ""|\#*) continue ;;
  esac
  seen=$((seen + 1))
  if [[ ! -f "$SRC/$filename" ]]; then
    log "GGUF source absent : $SRC/$filename"
    exit 1
  fi
  got=$(sha256sum -- "$SRC/$filename" | awk '{print $1}')
  actual=$(wc -c <"$SRC/$filename" | tr -d ' ')
  if [[ "$got" != "$digest" || "$actual" != "$size" ]]; then
    log "SHA256 refusé avant copie : $filename"
    log "obtenu $got $actual"
    log "attendu $digest $size"
    exit 1
  fi
  install -o root -g root -m 0644 "$SRC/$filename" "$DEST/$filename"
  log "modèle installé : $filename ($actual octets)"
done <"$PIN"
if [[ "$seen" -ne 2 ]]; then
  log "deux GGUF attendus, $seen lignes dans models.pin"
  exit 1
fi
if [[ "${AGENTIC_RELEASE_MODEL_CACHE:-0}" == "1" ]]; then
  log "libération des GGUF sources après copie"
  find "$SRC" -maxdepth 1 -type f -name '*.gguf' -delete
fi
log "deux GGUF dans $DEST"
