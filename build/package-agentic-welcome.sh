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
if [[ "$version" != "2.5.0" ]]; then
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

python3 - "$pkgroot/usr/share/icons/hicolor" <<'PY'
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
    nx, ny = x / max(w - 1, 1), y / max(h - 1, 1)
    r, g, b, a = 20, 20, 24, 255
    dx, dy = nx - 0.50, ny - 0.50
    d = (dx * dx + dy * dy) ** 0.5
    if 0.22 < d < 0.30:
        r, g, b = 255, 42, 53
    if abs(nx - 0.50) < 0.04 and 0.28 < ny < 0.52:
        r, g, b = 236, 236, 241
    if abs(ny - 0.52) < 0.035 and 0.50 < nx < 0.68:
        r, g, b = 236, 236, 241
    return bytes((r, g, b, a))

root = Path(sys.argv[1])
for size in (48, 128):
    dest = root / f"{size}x{size}/apps"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "agentic-welcome.png").write_bytes(png(size, size, mark))
PY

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
