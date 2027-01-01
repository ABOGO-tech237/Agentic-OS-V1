#!/usr/bin/env bash
# Installe agentic-chat et GTK4/Libadwaita dans le chroot (lot V2-2).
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
  log "paquet agentic-chat introuvable : $DEB"
  exit 1
fi

install -D -m 0644 "$DEB" "$ROOTFS/tmp/agentic-chat.deb"
log "installation d'agentic-chat, GTK4 et Libadwaita"
chroot "$ROOTFS" /bin/bash -s <<'EOS'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
apt-get install -y --no-install-recommends \
  python3-gi \
  gir1.2-gtk-4.0 \
  gir1.2-adw-1 \
  xfconf
apt-get install -y --no-install-recommends /tmp/agentic-chat.deb
rm -f /tmp/agentic-chat.deb
EOS

if ! chroot "$ROOTFS" test -x /usr/bin/agentic-chat; then
  log "agentic-chat absent après installation"
  exit 1
fi
ver_out=$(chroot "$ROOTFS" /usr/bin/agentic-chat --version)
printf '%s\n' "$ver_out"
if [[ "$ver_out" != "agentic-chat 2.4.22" ]]; then
  log "version agentic-chat inattendue : $ver_out"
  exit 1
fi
if [[ ! -f "$ROOTFS/usr/share/applications/agentic-chat.desktop" ]]; then
  log "lanceur desktop absent"
  exit 1
fi
if ! grep -qx 'Icon=agentic-os' "$ROOTFS/usr/share/applications/agentic-chat.desktop"; then
  log "icône Agentic Chat (logo officiel agentic-os) absente du lanceur"
  exit 1
fi
if [[ ! -x "$ROOTFS/usr/libexec/agentic-chat/integrate-desktop" ]]; then
  log "script d'intégration XFCE absent"
  exit 1
fi
if ! grep -q 'Super' "$ROOTFS/usr/libexec/agentic-chat/integrate-desktop"; then
  log "le raccourci Super+Espace n'est pas configuré"
  exit 1
fi
if ! grep -q 'Primary><Alt>Escape' "$ROOTFS/usr/libexec/agentic-chat/integrate-desktop"; then
  log "le raccourci Ctrl+Alt+Esc n'est pas configuré"
  exit 1
fi
log "application V2-2/V2-3 installée"
