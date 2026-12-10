#!/usr/bin/env bash
# Télécharge les GGUF épinglés une fois, pour le cache de construction.
# emperor-ia setup ne le fait plus tout seul.
set -euo pipefail

DIR=${1:-cache/models}
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PIN=$ROOT/packaging/emperor-ia/tree/usr/share/emperor-ia/models.pin
mkdir -p "$DIR"

tab=$(printf '\t')
while IFS="$tab" read -r ident url digest size filename; do
  case "$ident" in
    ""|\#*) continue ;;
  esac
  dest=$DIR/$filename
  if [[ -f "$dest" ]]; then
    got=$(sha256sum -- "$dest" | awk '{print $1}')
    actual=$(wc -c <"$dest" | tr -d ' ')
    if [[ "$got" == "$digest" && "$actual" == "$size" ]]; then
      echo "déjà vérifié : $filename"
      continue
    fi
    echo "fichier incorrect, nouveau téléchargement : $filename" >&2
    rm -f "$dest"
  fi
  echo "téléchargement=$url"
  tmp=$dest.partial
  if ! curl -fL --retry 8 --retry-delay 5 --retry-all-errors \
    --connect-timeout 30 --proto '=https' --proto-redir '=https' \
    -C - -A 'agentic-os-fetch-models' -o "$tmp" "$url"; then
    echo "téléchargement en échec : $filename" >&2
    exit 1
  fi
  got=$(sha256sum -- "$tmp" | awk '{print $1}')
  actual=$(wc -c <"$tmp" | tr -d ' ')
  if [[ "$got" != "$digest" || "$actual" != "$size" ]]; then
    rm -f "$tmp"
    echo "SHA256 ou taille refusé pour $filename" >&2
    echo "obtenu $got $actual" >&2
    echo "attendu $digest $size" >&2
    exit 1
  fi
  mv "$tmp" "$dest"
  chmod 644 "$dest"
  echo "sha256=$got résultat=OK fichier=$filename"
done <"$PIN"

echo "GGUF prêts dans $DIR"
