#!/usr/bin/env bash
# Contrôle du thème Plymouth agentic-braise (arrêt live, consigne de retrait).
# usage : check-plymouth-arret.sh [ROOTFS]   (sans argument : thème du dépôt ;
#                                            avec ROOTFS : thème et casper-stop de la racine construite)
#         check-plymouth-arret.sh --self-test
# GNU GPL v3.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PY="$HERE/check-plymouth-arret.py"
THEME=usr/share/plymouth/themes/agentic-braise

if [[ "${1:-}" == "--self-test" ]]; then
  exec python3 "$PY" --self-test
fi
if [[ $# -eq 0 ]]; then
  exec python3 "$PY" "$HERE/../packaging/emperor-themes/tree/$THEME/agentic-braise.script"
fi
root=$1
args=("$root/$THEME/agentic-braise.script")
if [[ -f "$root/usr/sbin/casper-stop" ]]; then
  args+=("$root/usr/sbin/casper-stop")
else
  echo "check-plymouth-arret : pas de casper-stop dans $root, texte de casper non comparé" >&2
fi
exec python3 "$PY" "${args[@]}"
