#!/usr/bin/env bash
# Construit les quatre paquets emperor-* à partir de packaging/.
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
  python3 - "$dest" <<'PY'
import struct, sys, zlib
from pathlib import Path

def png(w, h, pixel):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw.extend(pixel(x, y, w, h))
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")

def mark(x, y, w, h):
    nx, ny = x / (w - 1), y / (h - 1)
    r, g, b = 28, 36, 48
    if 0.18 < ny < 0.28:
        r, g, b = 176, 122, 62
    if 0.62 < nx < 0.78 and 0.35 < ny < 0.82:
        r, g, b = 232, 230, 227
    if (nx - 0.38) ** 2 + (ny - 0.58) ** 2 < 0.012:
        r, g, b = 61, 107, 140
    return bytes((r, g, b, 255))

out = Path(sys.argv[1])
(out / "logo.png").write_bytes(png(128, 128, mark))
(out / "welcome.png").write_bytes(png(640, 240, mark))
PY
}

build_one() {
  local src=$1
  local name version stage pkgroot
  name=$(basename "$src")
  version=$(awk -F': ' '/^Version: / {print $2; exit}' "$src/debian/control")
  if [[ "$version" != "0.2.0" ]]; then
    log "version inattendue pour $name : $version"
    exit 1
  fi
  stage=$(mktemp -d)
  pkgroot="$stage/root"
  mkdir -p "$pkgroot/DEBIAN" "$pkgroot/usr/share/doc/$name"
  if [[ -d "$src/tree" ]]; then
    cp -a "$src/tree/." "$pkgroot/"
  fi
  cp "$src/debian/control" "$pkgroot/DEBIAN/control"
  chmod 644 "$pkgroot/DEBIAN/control"
  if [[ -f "$src/debian/postinst" ]]; then
    cp "$src/debian/postinst" "$pkgroot/DEBIAN/postinst"
    chmod 755 "$pkgroot/DEBIAN/postinst"
  fi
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

expected=(emperor-menu emperor-themes emperor-config emperor-updater)
for name in "${expected[@]}"; do
  if ! compgen -G "$DEST/${name}_0.2.0_all.deb" >/dev/null; then
    log "paquet manquant : $name"
    exit 1
  fi
done
log "quatre paquets emperor-* prêts dans $DEST"
