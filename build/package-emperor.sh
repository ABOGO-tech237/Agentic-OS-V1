#!/usr/bin/env bash
# Construit les quatre paquets emperor-* et agentic-os-identity à partir de packaging/.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

DEST=${1:-"$REPO_ROOT/out/debs"}
mkdir -p "$DEST"
DEST=$(cd "$DEST" && pwd)

require_cmd dpkg-deb find md5sum awk python3

# Images d'origine, sans fichier binaire dans git (*.png est ignoré).
write_brand_pngs() {
  local dest=$1
  mkdir -p "$dest"
  python3 "$SCRIPT_DIR/render-theme-assets.py" --calamares "$dest"
}

build_one() {
  local src=$1
  local name version stage pkgroot
  name=$(basename "$src")
  version=$(awk -F': ' '/^Version: / {print $2; exit}' "$src/debian/control")
  if [[ "$name" == "emperor-themes" && "$version" != "0.2.1" ]]; then
    log "version inattendue pour $name : $version"
    exit 1
  fi
  if [[ "$name" != "emperor-themes" && "$version" != "0.2.0" ]]; then
    log "version inattendue pour $name : $version"
    exit 1
  fi
  stage=$(mktemp -d)
  pkgroot="$stage/root"
  mkdir -p "$pkgroot/DEBIAN" "$pkgroot/usr/share/doc/$name"
  if [[ -d "$src/tree" ]]; then
    cp -a "$src/tree/." "$pkgroot/"
  fi
  if [[ "$name" == "emperor-themes" ]]; then
    python3 "$SCRIPT_DIR/render-theme-assets.py" --into "$pkgroot"
  fi
  cp "$src/debian/control" "$pkgroot/DEBIAN/control"
  chmod 644 "$pkgroot/DEBIAN/control"
  if [[ -f "$src/debian/postinst" ]]; then
    cp "$src/debian/postinst" "$pkgroot/DEBIAN/postinst"
    chmod 755 "$pkgroot/DEBIAN/postinst"
  fi
  for script in preinst postrm prerm; do
    if [[ -f "$src/debian/$script" ]]; then
      cp "$src/debian/$script" "$pkgroot/DEBIAN/$script"
      chmod 755 "$pkgroot/DEBIAN/$script"
    fi
  done
  if [[ -f "$src/debian/conffiles" ]]; then
    cp "$src/debian/conffiles" "$pkgroot/DEBIAN/conffiles"
    chmod 644 "$pkgroot/DEBIAN/conffiles"
    while IFS= read -r path; do
      [[ -z "$path" || "$path" =~ ^# ]] && continue
      if [[ ! -f "$pkgroot$path" ]]; then
        log "conffile absent du paquet $name : $path"
        exit 1
      fi
    done <"$src/debian/conffiles"
  fi
  cp "$src/debian/copyright" "$pkgroot/usr/share/doc/$name/copyright"
  cp "$src/debian/changelog" "$pkgroot/usr/share/doc/$name/changelog.Debian"
  chmod 644 "$pkgroot/usr/share/doc/$name/copyright" \
    "$pkgroot/usr/share/doc/$name/changelog.Debian"
  gzip -n -f "$pkgroot/usr/share/doc/$name/changelog.Debian"
  if [[ "$name" == "emperor-config" ]]; then
    mkdir -p "$pkgroot/usr/lib/systemd/system/timers.target.wants"
    ln -sfn ../agentic-os-cursor-setup.timer \
      "$pkgroot/usr/lib/systemd/system/timers.target.wants/agentic-os-cursor-setup.timer"
    write_brand_pngs "$pkgroot/usr/share/calamares/branding/agentic"
    # Version affichée par Calamares = version de l'ISO (AGENTIC_VERSION,
    # défini dans build-iso.sh ; même valeur par défaut hors build-iso.sh).
    python3 - "$pkgroot/usr/share/calamares/branding/agentic/branding.desc" "${AGENTIC_VERSION:-0.3.0-lotC}" <<'PYVER'
import re, sys
path, version = sys.argv[1], sys.argv[2]
if not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z.+~-]*", version):
    sys.exit(f"version ISO invalide pour branding.desc : {version!r}")
text = open(path, encoding="utf-8").read()
for key in ("version", "shortVersion"):
    text, n = re.subn(rf'^(  {key}: ).*$', lambda m: m.group(1) + f'"{version}"', text, flags=re.M)
    if n != 1:
        sys.exit(f"branding.desc : clé {key} trouvée {n} fois")
for key in ("versionedName", "shortVersionedName"):
    text, n = re.subn(rf'^(  {key}: )"([^"]*?) ?[0-9][^"]*"$', lambda m: m.group(1) + f'"{m.group(2)} {version}"', text, flags=re.M)
    if n != 1:
        sys.exit(f"branding.desc : clé {key} trouvée {n} fois")
open(path, "w", encoding="utf-8").write(text)
PYVER
  fi
  (
    cd "$pkgroot"
    find . -type f ! -path './DEBIAN/*' -print0 \
      | LC_ALL=C sort -z \
      | xargs -0 md5sum \
      | sed 's|  \./|  |' \
      > DEBIAN/md5sums
  )
  chmod 644 "$pkgroot/DEBIAN/md5sums"
  local deb="$DEST/${name}_${version}_all.deb"
  dpkg-deb --root-owner-group --build "$pkgroot" "$deb" >/dev/null
  dpkg-deb --info "$deb" >/dev/null
  log "paquet construit : $deb"
  rm -rf "$stage"
}

for src in "$REPO_ROOT"/packaging/emperor-*; do
  [[ -d "$src/debian" ]] || continue
  # emperor-ia est le lot C, version 0.3.0, construit par package-emperor-ia.sh.
  if [[ "$(basename "$src")" == "emperor-ia" ]]; then
    continue
  fi
  build_one "$src"
done
# Identité « Agentic OS » (os-release, lsb-release, issue, GRUB, logo hicolor).
build_one "$REPO_ROOT/packaging/agentic-os-identity"

expected=(emperor-menu emperor-themes emperor-config emperor-updater)
expected+=(agentic-os-identity)
for name in "${expected[@]}"; do
  deb_version=0.2.0
  [[ "$name" == "emperor-themes" ]] && deb_version=0.2.1
  if ! compgen -G "$DEST/${name}_${deb_version}_all.deb" >/dev/null; then
    log "paquet manquant : $name"
    exit 1
  fi
done
log "paquets emperor-* et agentic-os-identity prêts dans $DEST"
