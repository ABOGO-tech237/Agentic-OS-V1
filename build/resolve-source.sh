#!/usr/bin/env bash
# Télécharge SHA256SUMS + SHA256SUMS.gpg, vérifie la signature,
# et écrit source.env (ISO_NAME, ISO_SHA256, ISO_URL).
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

if [[ $# -ne 1 ]]; then
  echo "usage: $0 CHEMIN/source.env" >&2
  exit 1
fi

DEST_ENV=$1
mkdir -p "$(dirname "$DEST_ENV")"
META=$(cd "$(dirname "$DEST_ENV")" && pwd)
DEST_ENV="$META/$(basename "$DEST_ENV")"

require_cmd curl gpgv awk sort

log_df "avant téléchargement SHA256SUMS"
log "téléchargement de SHA256SUMS depuis $UBUNTU_CDIMAGE_URL"
curl -fL --retry 5 --retry-delay 2 -o "$META/SHA256SUMS" "${UBUNTU_CDIMAGE_URL}SHA256SUMS"
curl -fL --retry 5 --retry-delay 2 -o "$META/SHA256SUMS.gpg" "${UBUNTU_CDIMAGE_URL}SHA256SUMS.gpg"
log_df "après téléchargement SHA256SUMS"

verify_sha256sums_gpg "$META/SHA256SUMS" "$META/SHA256SUMS.gpg"

read -r ISO_SHA256 ISO_NAME < <(select_minimal_iso "$META/SHA256SUMS")
ISO_URL="${UBUNTU_CDIMAGE_URL}${ISO_NAME}"

if [[ ! "$ISO_SHA256" =~ ^[0-9a-f]{64}$ ]]; then
  log "SHA256 inattendu : $ISO_SHA256"
  exit 1
fi
if [[ ! "$ISO_NAME" =~ ^[A-Za-z0-9._-]+$ ]]; then
  log "nom d'ISO inattendu : $ISO_NAME"
  exit 1
fi

cat >"$DEST_ENV" <<EOF
ISO_NAME=$ISO_NAME
ISO_SHA256=$ISO_SHA256
ISO_URL=$ISO_URL
SUMS_FILE=$META/SHA256SUMS
SUMS_SIG=$META/SHA256SUMS.gpg
EOF

log "source retenue : $ISO_NAME"
log "SHA256 attendu : $ISO_SHA256"
log_df "après résolution de la source"
