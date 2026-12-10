#!/usr/bin/env bash
# Revérifie les GGUF déjà téléchargés contre models.pin.
set -euo pipefail

DIR=${1:-cache/models}
PIN=${2:-/usr/share/emperor-ia/models.pin}
if [[ ! -f "$PIN" ]]; then
  ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
  PIN="$ROOT/packaging/emperor-ia/tree/usr/share/emperor-ia/models.pin"
fi

sums=$(mktemp)
trap 'rm -f "$sums"' EXIT
while IFS=$'\t' read -r ident url digest size filename; do
  case "$ident" in
    ""|\#*) continue ;;
  esac
  if [[ ! -f "$DIR/$filename" ]]; then
    echo "modèle absent : $DIR/$filename" >&2
    exit 1
  fi
  printf '%s  %s\n' "$digest" "$DIR/$filename" >>"$sums"
  actual=$(wc -c <"$DIR/$filename" | tr -d ' ')
  if [[ "$actual" != "$size" ]]; then
    echo "taille inattendue pour $filename : $actual (attendu $size)" >&2
    exit 1
  fi
  echo "modèle=$ident fichier=$filename sha256=$digest octets=$size url=$url"
done <"$PIN"
sha256sum -c "$sums"
echo "SHA256 des modèles : OK"
