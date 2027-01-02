#!/usr/bin/env bash
# Construit le paquet emperor-ia (lot C). Les paquets 0.2.0 restent
# ceux de package-emperor.sh.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

DEST=${1:-"$REPO_ROOT/out/debs-ia"}
mkdir -p "$DEST"
DEST=$(cd "$DEST" && pwd)

require_cmd dpkg-deb find md5sum awk

src="$REPO_ROOT/packaging/emperor-ia"
name=emperor-ia
version=$(awk -F': ' '/^Version: / {print $2; exit}' "$src/debian/control")
if [[ "$version" != "0.3.10" ]]; then
  log "version inattendue pour emperor-ia : $version"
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
    log "conffile absent du paquet emperor-ia : $path"
    exit 1
  fi
done <"$src/debian/conffiles"
cp "$src/debian/copyright" "$pkgroot/usr/share/doc/$name/copyright"
cp "$src/debian/changelog" "$pkgroot/usr/share/doc/$name/changelog.Debian"
chmod 644 "$pkgroot/usr/share/doc/$name/copyright" \
  "$pkgroot/usr/share/doc/$name/changelog.Debian"
gzip -n -f "$pkgroot/usr/share/doc/$name/changelog.Debian"
chmod 755 \
  "$pkgroot/usr/bin/emperor-ia" \
  "$pkgroot/usr/libexec/emperor-ia/start-server" \
  "$pkgroot/usr/libexec/emperor-ia/privileged" \
  "$pkgroot/usr/libexec/emperor-ia/assistant.py" \
  "$pkgroot/usr/libexec/emperor-ia/load-apparmor" \
  "$pkgroot/usr/libexec/emperor-ia/require-apparmor" \
  "$pkgroot/usr/libexec/emperor-ia/check-apparmor-state"
mkdir -p "$pkgroot/usr/lib/systemd/user/default.target.wants" \
  "$pkgroot/usr/lib/systemd/system/multi-user.target.wants"
ln -sfn ../emperor-ia-server.service \
  "$pkgroot/usr/lib/systemd/user/default.target.wants/emperor-ia-server.service"
ln -sfn ../emperor-ia-apparmor.service \
  "$pkgroot/usr/lib/systemd/system/multi-user.target.wants/emperor-ia-apparmor.service"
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
# Liste lue entièrement avant grep : avec pipefail, grep -q fermait le tube
# et dpkg-deb mourait de SIGPIPE (faux négatif).
deb_list=$(dpkg-deb -c "$deb")
if ! grep -q 'usr/lib/systemd/user/emperor-ia-server.service$' <<<"$deb_list"; then
  log "l'unité utilisateur est absente du paquet"
  exit 1
fi
if ! grep -q 'default.target.wants/emperor-ia-server.service' <<<"$deb_list"; then

  log "le service utilisateur n'est pas activé dans le paquet"
  exit 1
fi
log "paquet construit : $deb"
rm -rf "$stage"
