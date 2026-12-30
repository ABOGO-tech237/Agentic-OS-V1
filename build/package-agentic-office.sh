#!/usr/bin/env bash
# Construit le paquet agentic-office (lot V2-4).
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

DEST=${1:-"$REPO_ROOT/out/debs-v24"}
mkdir -p "$DEST"
DEST=$(cd "$DEST" && pwd)

require_cmd dpkg-deb find md5sum awk python3

src="$REPO_ROOT/packaging/agentic-office"
name=agentic-office
version=$(awk -F': ' '/^Version: / {print $2; exit}' "$src/debian/control")
if [[ "$version" != "2.5.19" ]]; then
  log "version inattendue pour agentic-office : $version"
  exit 1
fi

stage=$(mktemp -d)
pkgroot="$stage/root"
extstage="$stage/extension"
mkdir -p "$pkgroot/DEBIAN" "$pkgroot/usr/share/doc/$name"
cp -a "$src/tree/." "$pkgroot/"
cp -a "$src/extension" "$extstage"
python3 "$SCRIPT_DIR/generate-office-assets.py" \
  "$pkgroot/usr/share/icons/hicolor" \
  "$pkgroot/usr/lib/libreoffice/share/template/common/agentic" \
  "$extstage" \
  "$pkgroot/usr/share/agentic-office/agentic-office.oxt"
mkdir -p "$pkgroot/usr/lib/libreoffice/share/extensions/agentic-office"
cp -a "$extstage/." "$pkgroot/usr/lib/libreoffice/share/extensions/agentic-office/"
mkdir -p "$pkgroot/usr/libexec/agentic-office"
cp -a "$extstage/pythonpath/agentic_office" "$pkgroot/usr/libexec/agentic-office/"
cp "$src/debian/control" "$pkgroot/DEBIAN/control"
chmod 644 "$pkgroot/DEBIAN/control"
cp "$src/debian/postinst" "$pkgroot/DEBIAN/postinst"
chmod 755 "$pkgroot/DEBIAN/postinst"
if [[ -f "$src/debian/prerm" ]]; then
  cp "$src/debian/prerm" "$pkgroot/DEBIAN/prerm"
  chmod 755 "$pkgroot/DEBIAN/prerm"
fi
cp "$src/debian/conffiles" "$pkgroot/DEBIAN/conffiles"
chmod 644 "$pkgroot/DEBIAN/conffiles"
while IFS= read -r path; do
  [[ -z "$path" || "$path" =~ ^# ]] && continue
  if [[ ! -f "$pkgroot$path" ]]; then
    log "conffile absent du paquet agentic-office : $path"
    exit 1
  fi
done <"$src/debian/conffiles"
cp "$src/debian/copyright" "$pkgroot/usr/share/doc/$name/copyright"
cp "$src/debian/changelog" "$pkgroot/usr/share/doc/$name/changelog.Debian"
chmod 644 "$pkgroot/usr/share/doc/$name/copyright" \
  "$pkgroot/usr/share/doc/$name/changelog.Debian"
gzip -n -f "$pkgroot/usr/share/doc/$name/changelog.Debian"
chmod 755 \
  "$pkgroot/usr/bin/agentic-docs" \
  "$pkgroot/usr/bin/agentic-sheets" \
  "$pkgroot/usr/bin/agentic-slides" \
  "$pkgroot/usr/libexec/agentic-office/integrate-desktop" \
  "$pkgroot/usr/libexec/agentic-office/migrate-lo-profile" \
  "$pkgroot/usr/libexec/agentic-office/merge-lo-profile" \
  "$pkgroot/usr/libexec/agentic-office/seed-profile" \
  "$pkgroot/usr/libexec/agentic-office/load-apparmor" \
  "$pkgroot/usr/libexec/agentic-office/wait-apparmor"
# Les anciens SVG sur tuile restent dans le dépôt, hors du paquet.
rm -f "$pkgroot/usr/share/icons/hicolor/scalable/apps/agentic-docs.svg" \
  "$pkgroot/usr/share/icons/hicolor/scalable/apps/agentic-sheets.svg" \
  "$pkgroot/usr/share/icons/hicolor/scalable/apps/agentic-slides.svg" \
  "$pkgroot/usr/share/icons/hicolor/48x48/apps/agentic-docs.png" \
  "$pkgroot/usr/share/icons/hicolor/48x48/apps/agentic-sheets.png" \
  "$pkgroot/usr/share/icons/hicolor/48x48/apps/agentic-slides.png"
(
  cd "$pkgroot"
  find . -type f ! -path './DEBIAN/*' -print0 \
    | LC_ALL=C sort -z \
    | xargs -0 md5sum \
    | sed 's|  \./|  |' \
    > DEBIAN/md5sums
)
chmod 644 "$pkgroot/DEBIAN/md5sums"
deb="$DEST/${name}_${version}_all.deb"
dpkg-deb --root-owner-group --build "$pkgroot" "$deb" >/dev/null
dpkg-deb --info "$deb" >/dev/null
listing=$(dpkg-deb -c "$deb")
if ! grep -q 'usr/share/agentic-office/agentic-office.oxt$' <<<"$listing"; then
  log "l'extension agentic-office.oxt est absente du paquet"
  exit 1
fi
if ! grep -q 'usr/share/applications/agentic-docs.desktop$' <<<"$listing"; then
  log "le lanceur Agentic Docs est absent du paquet"
  exit 1
fi
if ! grep -q 'registrymodifications.xcu$' <<<"$listing"; then
  log "le profil LibreOffice est absent du paquet"
  exit 1
fi
if grep -Ei 'api[_-]?key|BEGIN (RSA |OPENSSH )?PRIVATE' <<<"$listing"; then
  log "le paquet semble contenir un secret"
  exit 1
fi
log "paquet construit : $deb"
rm -rf "$stage"
