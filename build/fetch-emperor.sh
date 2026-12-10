#!/usr/bin/env bash
# Télécharge l'archive Emperor officielle et vérifie le SHA256 épinglé.
# Si le téléchargement échoue et qu'un fichier local a le bon condensat,
# ce cache est conservé. L'archive n'est jamais extraite ici.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

if [[ $# -ne 1 ]]; then
  echo "usage: $0 DEST.zip" >&2
  exit 1
fi

DEST=$1
PIN_FILE="$SCRIPT_DIR/emperor-source.sha256"
URL_FILE="$SCRIPT_DIR/emperor-source.url"
PIN=$(tr -d '[:space:]' <"$PIN_FILE")
URL=$(tr -d '[:space:]' <"$URL_FILE")

if [[ ! "$PIN" =~ ^[0-9a-f]{64}$ ]]; then
  log "SHA256 Emperor invalide dans $PIN_FILE"
  exit 1
fi
case "$URL" in
  https://*) ;;
  *)
    log "URL Emperor refusée : $URL"
    exit 1
    ;;
esac

require_cmd curl sha256sum

verify() {
  local path=$1 actual
  [[ -f "$path" ]] || return 1
  actual=$(sha256sum "$path" | awk '{print $1}')
  [[ "$actual" == "$PIN" ]]
}

mkdir -p "$(dirname "$DEST")"
META_DIR=$(dirname "$DEST")
if [[ "$(basename "$META_DIR")" == "cache" ]]; then
  STATUS_DIR=$(cd "$META_DIR/.." && pwd)/source-meta
else
  STATUS_DIR=$(cd "$META_DIR" && pwd)
fi
mkdir -p "$STATUS_DIR"
STATUS_FILE="$STATUS_DIR/emperor.status"

cached=0
if verify "$DEST"; then
  cached=1
  log "cache Emperor déjà conforme : $PIN"
fi

tmp="${DEST}.partial"
rm -f "$tmp"
log "téléchargement de la source Emperor"
log_df "avant téléchargement Emperor"
set +e
curl --proto '=https' --tlsv1.2 -fL --retry 5 --retry-delay 2 --max-time 180 \
  -o "$tmp" "$URL"
curl_status=$?
set -e
log_df "après téléchargement Emperor"

if [[ "$curl_status" -eq 0 ]] && verify "$tmp"; then
  mv "$tmp" "$DEST"
  if [[ "$cached" -eq 1 ]]; then
    printf 'hit\n' >"$STATUS_FILE"
    log "source Emperor revérifiée (téléchargement conforme)"
  else
    printf 'miss\n' >"$STATUS_FILE"
    log "source Emperor téléchargée"
  fi
elif [[ "$curl_status" -eq 0 ]]; then
  got=$(sha256sum "$tmp" | awk '{print $1}')
  rm -f "$tmp"
  log "SHA256 Emperor inattendu après téléchargement : $got"
  log "attendu : $PIN"
  log "l'inventaire docs/licences-emperor.md ne correspond plus à l'archive"
  exit 1
else
  rm -f "$tmp"
  log "téléchargement Emperor échoué (curl=$curl_status)"
  if [[ "$cached" -eq 1 ]]; then
    printf 'cache-fallback\n' >"$STATUS_FILE"
    log "secours : cache local conforme ($PIN)"
  else
    log "ni le téléchargement ni un cache conforme ne sont disponibles"
    log "alternative : déposer l'archive officielle dans $DEST"
    log "SHA256 attendu : $PIN"
    log "URL : $URL"
    printf 'fail\n' >"$STATUS_FILE"
    exit 1
  fi
fi

sha256sum "$DEST" | tee "$STATUS_DIR/emperor-sha256.txt"
log "source Emperor prête : $DEST"
