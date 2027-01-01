#!/usr/bin/env bash
# Installe agentic-core et ses dépendances dans le chroot (lot V2-1).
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
  log "paquet agentic-core introuvable : $DEB"
  exit 1
fi

install -D -m 0644 "$DEB" "$ROOTFS/tmp/agentic-core.deb"
log "installation d'agentic-core, libsecret et zram"
chroot "$ROOTFS" /bin/bash -s <<'EOS'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
apt-get install -y --no-install-recommends \
  python3-secretstorage \
  libsecret-1-0 \
  systemd-zram-generator \
  gnome-keyring \
  libpam-gnome-keyring \
  python3-pil \
  python3-gi \
  gir1.2-atspi-2.0 \
  at-spi2-core \
  xdotool \
  wmctrl \
  xclip \
  scrot \
  imagemagick \
  xfconf
apt-get install -y --no-install-recommends /tmp/agentic-core.deb
rm -f /tmp/agentic-core.deb
# Connexion avec mot de passe seulement. L'ouverture de session automatique
# n'a pas de mot de passe pour déverrouiller le trousseau : seul ce fichier PAM est complété.
pam=/etc/pam.d/lightdm
if [ -f "$pam" ] && ! grep -q 'pam_gnome_keyring.so' "$pam"; then
  printf '%s\n' '-auth optional pam_gnome_keyring.so' '-session optional pam_gnome_keyring.so auto_start' >> "$pam"
fi
EOS

if ! chroot "$ROOTFS" test -x /usr/bin/agenticd; then
  log "agenticd absent après installation"
  exit 1
fi
ver_out=$(chroot "$ROOTFS" /usr/bin/agenticd --version)
printf '%s\n' "$ver_out"
if [[ "$ver_out" != "agenticd 2.3.22" ]]; then
  log "version agenticd inattendue : $ver_out"
  exit 1
fi
if [[ ! -f "$ROOTFS/usr/lib/systemd/user/agenticd.service" ]]; then
  log "unité agenticd absente"
  exit 1
fi
if [[ ! -L "$ROOTFS/usr/lib/systemd/user/default.target.wants/agenticd.service" ]]; then
  log "agenticd n'est pas activé"
  exit 1
fi
if [[ ! -f "$ROOTFS/usr/lib/systemd/user/agentic-agents.slice" ]]; then
  log "tranche agentic-agents absente"
  exit 1
fi
if ! grep -q 'compression-algorithm = zstd' "$ROOTFS/etc/systemd/zram-generator.conf"; then
  log "zram zstd absent"
  exit 1
fi
if ! grep -q 'zram-size = ram / 2' "$ROOTFS/etc/systemd/zram-generator.conf"; then
  log "zram n'est pas à 50 % de la RAM"
  exit 1
fi
if grep -R --exclude='*.pyc' -E 'api_key[[:space:]]*=' "$ROOTFS/etc/agenticd" >/dev/null 2>&1; then
  log "une clé API est écrite dans la configuration"
  exit 1
fi
enabled=$(systemctl --root="$ROOTFS" --global is-enabled agenticd.service 2>/dev/null || true)
if [[ "$enabled" != enabled ]]; then
  log "systemctl is-enabled agenticd : ${enabled:-vide}"
  exit 1
fi
# emperor-ia-server reste activé : le profil par défaut est local.
ia_enabled=$(systemctl --root="$ROOTFS" --global is-enabled emperor-ia-server.service 2>/dev/null || true)
if [[ "$ia_enabled" != enabled ]]; then
  log "emperor-ia-server n'est plus activé : ${ia_enabled:-vide}"
  exit 1
fi
if ! chroot "$ROOTFS" test -x /usr/bin/agentic-cu-stop; then
  log "agentic-cu-stop absent après installation"
  exit 1
fi
if ! chroot "$ROOTFS" test -x /usr/bin/xdotool; then
  log "xdotool absent après installation"
  exit 1
fi
log "socle V2-1/V2-3 installé"
