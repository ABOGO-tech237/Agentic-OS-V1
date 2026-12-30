#!/usr/bin/env bash
# Installe llama.cpp (paquet Ubuntu) et emperor-ia dans le chroot, sans modèle.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

if [[ $# -ne 2 ]]; then
  echo "usage: $0 ROOTFS DEB" >&2
  exit 1
fi

ROOTFS=$1
DEB=$2
require_root
require_cmd chroot apt-get dpkg-query

if [[ ! -f "$DEB" ]]; then
  log "paquet emperor-ia introuvable : $DEB"
  exit 1
fi

install -D -m 0644 "$DEB" "$ROOTFS/tmp/emperor-ia.deb"
log "installation d'emperor-ia et de llama.cpp-tools"
chroot "$ROOTFS" /bin/bash -s <<'EOS'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
apt-cache policy llama.cpp-tools || true
apt-get install -y --no-install-recommends /tmp/emperor-ia.deb
rm -f /tmp/emperor-ia.deb
EOS

llama_ok() {
  local ver upstream num
  ver=$(chroot "$ROOTFS" dpkg-query -W -f='${Version}' llama.cpp-tools 2>/dev/null || true)
  if [[ -z "$ver" ]]; then
    return 1
  fi
  upstream=${ver##*:}
  if [[ "$upstream" == [0-9]*.[0-9]* ]]; then
    log "llama.cpp-tools schéma récent : $ver"
    return 0
  fi
  num=${upstream%%[^0-9]*}
  if [[ "$num" =~ ^[0-9]+$ ]] && [[ "$num" -ge 8681 ]]; then
    log "llama.cpp-tools $ver (build $num)"
    return 0
  fi
  log "llama.cpp-tools trop ancien : ${ver:-absent}"
  return 1
}

if ! llama_ok; then
  exit 1
fi
if ! chroot "$ROOTFS" test -x /usr/bin/llama-server; then
  log "llama-server absent après installation"
  exit 1
fi
ver_out=$(chroot "$ROOTFS" /usr/bin/emperor-ia --version)
printf '%s\n' "$ver_out"
if [[ "$ver_out" != "emperor-ia 0.3.10" ]]; then
  log "version emperor-ia inattendue : $ver_out"
  exit 1
fi
if [[ ! -f "$ROOTFS/usr/lib/systemd/user/emperor-ia-server.service" ]]; then
  log "unité utilisateur absente"
  exit 1
fi
if [[ ! -L "$ROOTFS/usr/lib/systemd/user/default.target.wants/emperor-ia-server.service" ]]; then
  log "le service utilisateur n'est pas activé"
  exit 1
fi
enabled=$(systemctl --root="$ROOTFS" --global is-enabled emperor-ia-server.service 2>/dev/null || true)
if [[ "$enabled" != enabled ]]; then
  log "systemctl is-enabled emperor-ia-server : ${enabled:-vide}"
  exit 1
fi
masked=$(systemctl --root="$ROOTFS" is-enabled llama-server.service 2>/dev/null || true)
if [[ "$masked" != masked ]]; then
  log "llama-server.service n'est pas masqué : ${masked:-vide}"
  exit 1
fi
if [[ ! -L "$ROOTFS/usr/lib/systemd/system/multi-user.target.wants/emperor-ia-apparmor.service" ]]; then
  log "le chargement AppArmor n'est pas activé"
  exit 1
fi
if [[ ! -f "$ROOTFS/usr/share/applications/emperor-ia.desktop" ]]; then
  log "entrée de menu absente"
  exit 1
fi
if ! grep -Eq '^Name=(Assistant Emperor|Assistant Agentic)$' "$ROOTFS/usr/share/applications/emperor-ia.desktop"; then
  log "l'entrée de menu ne s'appelle pas Assistant Agentic"
  exit 1
fi
for profile in \
  "$ROOTFS/etc/apparmor.d/usr.bin.llama-server" \
  "$ROOTFS/etc/apparmor.d/emperor-ia"
do
  if [[ ! -f "$profile" ]]; then
    log "profil AppArmor absent : $profile"
    exit 1
  fi
  if grep -q 'flags=(complain)' "$profile"; then
    log "profil en complain alors que enforce est demandé : $profile"
    exit 1
  fi
done
if ! chroot "$ROOTFS" apparmor_parser -QTK /etc/apparmor.d/usr.bin.llama-server; then
  log "profil llama-server refusé par apparmor_parser"
  exit 1
fi
if ! chroot "$ROOTFS" apparmor_parser -QTK /etc/apparmor.d/emperor-ia; then
  log "profil emperor-ia refusé par apparmor_parser"
  exit 1
fi
for absent in whisper openai-whisper piper piper-tts; do
  status=$(chroot "$ROOTFS" dpkg-query -W -f='${Status}' "$absent" 2>/dev/null || true)
  if [[ "$status" == "install ok installed" ]]; then
    log "paquet voix installé : $absent"
    exit 1
  fi
done
log "couche IA installée, sans modèle"
