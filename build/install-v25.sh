#!/usr/bin/env bash
# Installe agentic-welcome dans le chroot (lot V2-5).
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
  log "paquet agentic-welcome introuvable : $DEB"
  exit 1
fi

install -D -m 0644 "$DEB" "$ROOTFS/tmp/agentic-welcome.deb"
log "installation d'agentic-welcome"
chroot "$ROOTFS" /bin/bash -s <<'EOS'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
apt-get install -y --no-install-recommends /tmp/agentic-welcome.deb
rm -f /tmp/agentic-welcome.deb
EOS

if ! chroot "$ROOTFS" test -x /usr/bin/agentic-welcome; then
  log "agentic-welcome absent après installation"
  exit 1
fi
ver_out=$(chroot "$ROOTFS" /usr/bin/agentic-welcome --version)
printf '%s\n' "$ver_out"
if [[ "$ver_out" != "agentic-welcome 2.6.10" ]]; then
  log "version agentic-welcome inattendue : $ver_out"
  exit 1
fi
if [[ ! -f "$ROOTFS/usr/share/applications/agentic-welcome.desktop" ]]; then
  log "lanceur desktop absent"
  exit 1
fi
if [[ ! -f "$ROOTFS/etc/xdg/autostart/agentic-welcome.desktop" ]]; then
  log "autostart agentic-welcome absent"
  exit 1
fi
if ! grep -q '/usr/libexec/agentic-welcome/autostart' "$ROOTFS/etc/xdg/autostart/agentic-welcome.desktop"; then
  log "l'autostart n'appelle pas le lanceur retardé agentic-welcome"
  exit 1
fi
if [[ ! -x "$ROOTFS/usr/libexec/agentic-welcome/autostart" ]]; then
  log "script d'autostart agentic-welcome absent"
  exit 1
fi
if ! grep -q 'hold-autostart' "$ROOTFS/usr/libexec/agentic-welcome/autostart"; then
  log "l'autostart welcome n'attend pas la capture CI du bureau"
  exit 1
fi
if grep -q 'sleep 75' "$ROOTFS/usr/libexec/agentic-welcome/autostart"; then
  log "l'autostart welcome impose encore 75 s hors CI"
  exit 1
fi
if ! grep -qx 'Icon=preferences-desktop-user' "$ROOTFS/usr/share/applications/agentic-welcome.desktop"; then
  log "icône Agentic Welcome (preferences-desktop-user) absente du lanceur"
  exit 1
fi
log "assistant V2-5 installé"
