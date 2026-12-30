#!/usr/bin/env bash
# Construit le paquet agentic-welcome (lot V2-5).
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

DEST=${1:-"$REPO_ROOT/out/debs-v25"}
mkdir -p "$DEST"
DEST=$(cd "$DEST" && pwd)

require_cmd dpkg-deb find md5sum awk python3

src="$REPO_ROOT/packaging/agentic-welcome"
name=agentic-welcome
version=$(awk -F': ' '/^Version: / {print $2; exit}' "$src/debian/control")
if [[ "$version" != "2.6.12" ]]; then
  log "version inattendue pour agentic-welcome : $version"
  exit 1
fi

stage=$(mktemp -d)
pkgroot="$stage/root"
mkdir -p "$pkgroot/DEBIAN" "$pkgroot/usr/share/doc/$name"
cp -a "$src/tree/." "$pkgroot/"
cp "$src/debian/control" "$pkgroot/DEBIAN/control"
chmod 644 "$pkgroot/DEBIAN/control"
cp "$src/debian/postinst" "$pkgroot/DEBIAN/postinst"
chmod 755 "$pkgroot/DEBIAN/postinst"
cp "$src/debian/copyright" "$pkgroot/usr/share/doc/$name/copyright"
cp "$src/debian/changelog" "$pkgroot/usr/share/doc/$name/changelog.Debian"
chmod 644 "$pkgroot/usr/share/doc/$name/copyright" \
  "$pkgroot/usr/share/doc/$name/changelog.Debian"
gzip -n -f "$pkgroot/usr/share/doc/$name/changelog.Debian"
chmod 755 \
  "$pkgroot/usr/bin/agentic-welcome" \
  "$pkgroot/usr/libexec/agentic-welcome/main.py" \
  "$pkgroot/usr/libexec/agentic-welcome/autostart"

# L'ancienne icône sur tuile (agentic-welcome.png) n'est plus générée : les lanceurs
# utilisent une icône existante sans tuile (voir les fichiers .desktop).
# L'ancien SVG sur tuile livré dans l'arbre du paquet est aussi écarté du paquet.
rm -f "$pkgroot/usr/share/icons/hicolor/scalable/apps/agentic-welcome.svg"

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
if ! grep -q 'usr/bin/agentic-welcome$' <<<"$listing"; then
  log "le lanceur agentic-welcome est absent du paquet"
  exit 1
fi
if ! grep -q 'usr/share/applications/agentic-welcome.desktop$' <<<"$listing"; then
  log "le fichier desktop est absent du paquet"
  exit 1
fi
if ! grep -q 'etc/xdg/autostart/agentic-welcome.desktop$' <<<"$listing"; then
  log "l'autostart agentic-welcome est absent du paquet"
  exit 1
fi
if ! grep -q 'usr/libexec/agentic-welcome/autostart$' <<<"$listing"; then
  log "le script d'autostart agentic-welcome est absent du paquet"
  exit 1
fi
if grep -Ei 'api[_-]?key|BEGIN (RSA |OPENSSH )?PRIVATE' <<<"$listing"; then
  log "le paquet semble contenir un secret"
  exit 1
fi
log "paquet construit : $deb"
rm -rf "$stage"
