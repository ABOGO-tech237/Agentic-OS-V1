#!/usr/bin/env bash
# Vérifie les GGUF réellement présents sous ROOT/usr/share/emperor-ia.
# Succès : lignes de preuve sur stdout (rien n'est figé).
# Échec : motif sur stderr, code 1.
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "usage: $0 RACINE" >&2
  exit 1
fi

root=$1
pin=$root/usr/share/emperor-ia/models.pin
model_dir=$root/usr/share/emperor-ia/models
link=$root/etc/systemd/user/default.target.wants/emperor-ia-server.service

if [[ ! -f "$pin" ]]; then
  echo "modele=absent" >&2
  exit 1
fi

seen=0
report=""
tab=$(printf '\t')
while IFS="$tab" read -r model_id _url digest size filename; do
  case "$model_id" in
    ""|\#*) continue ;;
  esac
  seen=$((seen + 1))
  if [[ ! -f "$model_dir/$filename" ]]; then
    echo "modele=absent fichier=$filename" >&2
    exit 1
  fi
  got=$(sha256sum -- "$model_dir/$filename" | awk '{print $1}')
  actual=$(wc -c <"$model_dir/$filename" | tr -d ' ')
  if [[ "$got" != "$digest" || "$actual" != "$size" ]]; then
    echo "sha=bad fichier=$filename" >&2
    exit 1
  fi
  printf 'vérification : %s SHA256 OK\n' "$filename" >&2
  report+="fichier=${filename} sha256=${got} octets=${actual}"$'\n'
done <"$pin"

if [[ "$seen" -ne 2 ]]; then
  echo "modele=absent compte=$seen" >&2
  exit 1
fi

if [[ ! -L "$link" ]]; then
  echo "service=inactive" >&2
  exit 1
fi
if ! command -v systemctl >/dev/null 2>&1; then
  echo "systemctl absent" >&2
  exit 1
fi
enabled=$(systemctl --root="$root" --global is-enabled emperor-ia-server.service 2>/dev/null || true)
if [[ "$enabled" != enabled ]]; then
  echo "service=${enabled:-inactive}" >&2
  exit 1
fi

printf '%s\n' "modele=present" "sha=ok" "service=enabled" "modeles=$seen"
printf '%s' "$report"
