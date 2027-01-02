#!/usr/bin/env bash
# Installe agentic-office et LibreOffice dans le chroot (lot V2-4).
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
  log "paquet agentic-office introuvable : $DEB"
  exit 1
fi

install -D -m 0644 "$DEB" "$ROOTFS/tmp/agentic-office.deb"
log "installation d'agentic-office, LibreOffice et polices métriques"
chroot "$ROOTFS" /bin/bash -s <<'EOS'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
apt-get install -y --no-install-recommends \
  libreoffice-gtk3 \
  libreoffice-writer \
  libreoffice-calc \
  libreoffice-impress \
  libreoffice-l10n-fr \
  libreoffice-style-colibre \
  python3-uno \
  fonts-crosextra-carlito \
  fonts-crosextra-caladea \
  fonts-liberation \
  fonts-inter \
  hunspell-fr \
  hyphen-fr \
  locales
apt-get install -y --no-install-recommends /tmp/agentic-office.deb
rm -f /tmp/agentic-office.deb
if [[ -f /etc/locale.gen ]]; then
  if grep -q '^# *fr_FR.UTF-8' /etc/locale.gen; then
    sed -i 's/^# *fr_FR.UTF-8/fr_FR.UTF-8/' /etc/locale.gen
  elif ! grep -q '^fr_FR.UTF-8' /etc/locale.gen; then
    printf 'fr_FR.UTF-8 UTF-8\n' >> /etc/locale.gen
  fi
fi
if command -v locale-gen >/dev/null 2>&1; then
  locale-gen >/dev/null 2>&1 || true
fi
EOS

if ! chroot "$ROOTFS" test -x /usr/bin/agentic-docs; then
  log "agentic-docs absent après installation"
  exit 1
fi
if ! chroot "$ROOTFS" test -x /usr/bin/soffice; then
  log "LibreOffice absent après installation"
  exit 1
fi
if [[ ! -f "$ROOTFS/usr/share/agentic-office/agentic-office.oxt" ]]; then
  log "extension agentic-office.oxt absente"
  exit 1
fi
if [[ ! -f "$ROOTFS/usr/share/applications/agentic-docs.desktop" ]]; then
  log "lanceur Agentic Docs absent"
  exit 1
fi
if [[ ! -x "$ROOTFS/usr/libexec/agentic-office/migrate-lo-profile" ]]; then
  log "migrate-lo-profile absent"
  exit 1
fi
if [[ ! -f "$ROOTFS/usr/share/agentic-office/registrymodifications.xcu" ]]; then
  log "profil Agentic Office absent de /usr/share"
  exit 1
fi
if [[ ! -f "$ROOTFS/etc/skel/.config/libreoffice/4/user/registrymodifications.xcu" ]]; then
  log "profil LibreOffice skel absent"
  exit 1
fi
if ! grep -q 'notebookbar.ui' "$ROOTFS/etc/skel/.config/libreoffice/4/user/registrymodifications.xcu"; then
  log "le ruban moderne n'est pas activé"
  exit 1
fi
if ! grep -q 'MS Word 2007 XML' "$ROOTFS/etc/skel/.config/libreoffice/4/user/registrymodifications.xcu"; then
  log "le format d'enregistrement .docx n'est pas configuré"
  exit 1
fi
if ! python3 - "$ROOTFS/etc/skel/.config/libreoffice/4/user/registrymodifications.xcu" <<'PY'
import re
import sys
from xml.etree import ElementTree as ET
try:
    ET.parse(sys.argv[1])
    raw = open(sys.argv[1], encoding="utf-8").read()
except (OSError, ET.ParseError) as exc:
    raise SystemExit(f"profil skel illisible : {exc}") from None
match = re.search(r"<oor:items\b[^>]*>", raw)
if not match or match.group(0).count("xmlns:oor=") != 1:
    raise SystemExit("xmlns:oor absent ou dupliqué dans le profil skel")
PY
then
  log "le profil LibreOffice skel n'est pas un XML valide"
  exit 1
fi
if [[ ! -f "$ROOTFS/etc/apparmor.d/local/libreoffice-soffice" ]]; then
  log "règle AppArmor locale libreoffice-soffice absente"
  exit 1
fi
# BEGIN apparmor-profile-check
# libreoffice-common installe le profil TEXTE /etc/apparmor.d/libreoffice-soffice.bin.
# On ne compile que le fichier source qui existe réellement.
apparmor_profile=""
for name in \
  libreoffice-soffice.bin \
  libreoffice-soffice \
  usr.lib.libreoffice.program.soffice.bin
do
  if [[ -f "$ROOTFS/etc/apparmor.d/$name" ]]; then
    apparmor_profile=$name
    break
  fi
done
if [[ -z "$apparmor_profile" ]]; then
  log "profil AppArmor LibreOffice absent : attendu /etc/apparmor.d/libreoffice-soffice.bin ; chemins cherchés : libreoffice-soffice.bin, libreoffice-soffice, usr.lib.libreoffice.program.soffice.bin"
  exit 1
elif [[ -e "$ROOTFS/etc/apparmor.d/disable/$apparmor_profile" || -L "$ROOTFS/etc/apparmor.d/disable/$apparmor_profile" ]]; then
  log "avertissement : profil AppArmor $apparmor_profile désactivé, chargement ignoré"
elif command -v apparmor_parser >/dev/null 2>&1 || [[ -x "$ROOTFS/usr/sbin/apparmor_parser" ]] || [[ -x "$ROOTFS/sbin/apparmor_parser" ]]; then
  if ! chroot "$ROOTFS" apparmor_parser -Q "/etc/apparmor.d/$apparmor_profile"; then
    log "le profil AppArmor $apparmor_profile existe mais ne compile pas"
    exit 1
  fi
  # Cache best-effort. Le chroot ne monte pas securityfs, et un cache
  # qui ne correspond pas au noyau cible serait rejeté au boot.
  features=""
  for candidate in \
    etc/apparmor.d/abi/4.0 \
    etc/apparmor/features \
    etc/apparmor.d/features \
    var/lib/apparmor/features
  do
    if [[ -f "$ROOTFS/$candidate" ]]; then
      features="/$candidate"
      break
    fi
  done
  if [[ -z "$features" ]]; then
    log "avertissement : fichier de fonctionnalités AppArmor du noyau cible absent, cache non précompilé"
  else
    mkdir -p "$ROOTFS/var/cache/apparmor"
    if ! chroot "$ROOTFS" apparmor_parser -Q -W -M "$features" --cache-loc /var/cache/apparmor \
      "/etc/apparmor.d/$apparmor_profile"; then
      log "avertissement : précompilation AppArmor refusée pour $apparmor_profile"
    elif ! find "$ROOTFS/var/cache/apparmor" -type f -print -quit | grep -q .; then
      log "avertissement : le cache AppArmor de $apparmor_profile n'a pas été écrit"
      log "chemins regardés : $ROOTFS/var/cache/apparmor et ses sous-dossiers de fonctionnalités"
    else
      # AppArmor range le binaire sous un sous-dossier nommé d'après le
      # hash des fonctionnalités, pas directement dans /var/cache/apparmor.
      find "$ROOTFS/var/cache/apparmor" -type f -print | while IFS= read -r cached; do
        log "cache AppArmor : ${cached#"$ROOTFS"}"
      done
      log "cache AppArmor écrit pour $apparmor_profile"
    fi
  fi
else
  log "avertissement : apparmor_parser absent, compilation de $apparmor_profile ignorée"
fi
# END apparmor-profile-check
if [[ ! -f "$ROOTFS/etc/fonts/conf.d/56-agentic-office-metric.conf" ]]; then
  log "règles fontconfig Agentic Office absentes"
  exit 1
fi
if [[ ! -f "$ROOTFS/usr/lib/libreoffice/share/template/common/agentic/rapport-structure.ott" ]]; then
  log "modèle de rapport absent"
  exit 1
fi
log "suite V2-4 installée"
