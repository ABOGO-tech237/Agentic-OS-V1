#!/usr/bin/env bash
# Construit le paquet agentic-core (lot V2-1).
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

DEST=${1:-"$REPO_ROOT/out/debs-v21"}
mkdir -p "$DEST"
DEST=$(cd "$DEST" && pwd)

require_cmd dpkg-deb find md5sum awk python3

src="$REPO_ROOT/packaging/agentic-core"
name=agentic-core
version=$(awk -F': ' '/^Version: / {print $2; exit}' "$src/debian/control")
if [[ "$version" != "2.3.14" ]]; then
  log "version inattendue pour agentic-core : $version"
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
cp "$src/debian/conffiles" "$pkgroot/DEBIAN/conffiles"
chmod 644 "$pkgroot/DEBIAN/conffiles"
while IFS= read -r path; do
  [[ -z "$path" || "$path" =~ ^# ]] && continue
  if [[ ! -f "$pkgroot$path" ]]; then
    log "conffile absent du paquet agentic-core : $path"
    exit 1
  fi
done <"$src/debian/conffiles"
cp "$src/debian/copyright" "$pkgroot/usr/share/doc/$name/copyright"
cp "$src/debian/changelog" "$pkgroot/usr/share/doc/$name/changelog.Debian"
chmod 644 "$pkgroot/usr/share/doc/$name/copyright" \
  "$pkgroot/usr/share/doc/$name/changelog.Debian"
gzip -n -f "$pkgroot/usr/share/doc/$name/changelog.Debian"
chmod 755 \
  "$pkgroot/usr/bin/agenticd" \
  "$pkgroot/usr/bin/agentic-router" \
  "$pkgroot/usr/bin/agentic-secret" \
  "$pkgroot/usr/bin/agentic-cu-stop" \
  "$pkgroot/usr/libexec/agenticd/main.py" \
  "$pkgroot/usr/libexec/agenticd/cu-indicator.py" \
  "$pkgroot/usr/libexec/agenticd/cu-approve.py" \
  "$pkgroot/usr/libexec/agenticd/install-cu-shortcut" \
  "$pkgroot/usr/libexec/agentic-os/agentic-dock"
mkdir -p "$pkgroot/usr/lib/systemd/user/default.target.wants"
ln -sfn ../agenticd.service \
  "$pkgroot/usr/lib/systemd/user/default.target.wants/agenticd.service"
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
if ! grep -q 'usr/lib/systemd/user/agenticd.service$' <<<"$listing"; then
  log "l'unité utilisateur agenticd est absente du paquet"
  exit 1
fi
if ! grep -q 'usr/lib/systemd/user/agentic-agents.slice$' <<<"$listing"; then
  log "la tranche agentic-agents est absente du paquet"
  exit 1
fi
if ! grep -q 'etc/systemd/zram-generator.conf$' <<<"$listing"; then
  log "la configuration zram est absente du paquet"
  exit 1
fi
if ! grep -q 'usr/bin/agentic-cu-stop$' <<<"$listing"; then
  log "l'arrêt d'urgence Computer Use est absent du paquet"
  exit 1
fi
if ! grep -q 'usr/libexec/agenticd/agentic_os/computer/engine.py$' <<<"$listing"; then
  log "le moteur Computer Use est absent du paquet"
  exit 1
fi
if grep -Ei 'api[_-]?key|BEGIN (RSA |OPENSSH )?PRIVATE' <<<"$listing"; then
  log "le paquet semble contenir un secret"
  exit 1
fi
log "paquet construit : $deb"
rm -rf "$stage"
