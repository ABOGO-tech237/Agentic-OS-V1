#!/usr/bin/env bash
# Paquets, durcissement et couche Emperor dans le chroot de l'ISO.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

if [[ $# -ne 2 ]]; then
  echo "usage: $0 ROOTFS DEBS_DIR" >&2
  exit 1
fi

ROOTFS=$1
DEBS=$2
require_root
require_cmd chroot apt-get dpkg python3

if [[ ! -d "$ROOTFS/etc" || ! -d "$DEBS" ]]; then
  log "chroot ou paquets introuvables"
  exit 1
fi

mapfile -t DEB_FILES < <(find "$DEBS" -maxdepth 1 -type f -name 'emperor-*_0.2.0_all.deb' | sort)
if [[ "${#DEB_FILES[@]}" -ne 4 ]]; then
  log "quatre paquets emperor-* attendus, ${#DEB_FILES[@]} trouvés"
  exit 1
fi

KEYRING=""
for cand in \
  /usr/share/keyrings/ubuntu-archive-keyring.gpg \
  /usr/share/keyrings/ubuntu-archive-keyring.pgp
do
  if [[ -f "$ROOTFS$cand" ]]; then
    KEYRING=$cand
    break
  fi
done
if [[ -z "$KEYRING" ]]; then
  log "trousseau Ubuntu introuvable dans le chroot"
  exit 1
fi

CODENAME=$(chroot "$ROOTFS" /bin/bash -c '. /etc/os-release && printf "%s" "$VERSION_CODENAME"')
if [[ ! "$CODENAME" =~ ^[a-z]+$ ]]; then
  log "nom de code inattendu : ${CODENAME:-vide}"
  exit 1
fi
log "sources apt pour $CODENAME"

python3 - "$ROOTFS" <<'PY'
import pathlib, sys
root = pathlib.Path(sys.argv[1])
files = [root / "etc/apt/sources.list"]
extra = root / "etc/apt/sources.list.d"
if extra.is_dir():
    files.extend(p for p in extra.iterdir() if p.is_file())

def comment_line(line: str) -> str:
    nl = "\n" if line.endswith("\n") else ""
    body = line[:-1] if nl else line
    if not body.strip() or body.lstrip().startswith("#"):
        return line
    return "# agentic-os: " + body + nl

for path in files:
    if not path.is_file():
        continue
    text = path.read_text(encoding="utf-8", errors="replace")
    if "cdrom:" not in text:
        continue
    # Une liste classique mélange cdrom et réseau sans ligne vide :
    # seule la ligne cdrom est commentée. Un stanza deb822 (séparé
    # par une ligne vide, ou fichier dédié) est commenté en entier.
    classic = any(
        line.lstrip().startswith("deb ") or line.lstrip().startswith("deb-src ")
        for line in text.splitlines()
    )
    chunks = text.split("\n\n") if not classic else [text]
    out = []
    for chunk in chunks:
        if "cdrom:" not in chunk:
            out.append(chunk)
            continue
        if classic:
            lines = []
            for line in chunk.splitlines(keepends=True):
                body = line.lstrip()
                if body.startswith("deb ") or body.startswith("deb-src "):
                    if "cdrom:" in body:
                        lines.append(comment_line(line))
                    else:
                        lines.append(line)
                else:
                    lines.append(line)
            out.append("".join(lines))
        else:
            out.append("".join(comment_line(line) for line in chunk.splitlines(keepends=True)))
    path.write_text("\n\n".join(out), encoding="utf-8")
    print(f"cdrom commenté : {path}")
PY

mkdir -p "$ROOTFS/etc/apt/sources.list.d" "$ROOTFS/etc/apt/apt.conf.d" \
  "$ROOTFS/etc/apt/preferences.d"
cat >"$ROOTFS/etc/apt/sources.list.d/agentic-ubuntu.sources" <<EOF
Types: deb
URIs: http://archive.ubuntu.com/ubuntu
Suites: ${CODENAME} ${CODENAME}-updates
Components: main universe
Signed-By: ${KEYRING}

Types: deb
URIs: http://security.ubuntu.com/ubuntu
Suites: ${CODENAME}-security
Components: main universe
Signed-By: ${KEYRING}
EOF
cat >"$ROOTFS/etc/apt/apt.conf.d/99agentic-build" <<'EOF'
APT::Install-Recommends "false";
APT::Install-Suggests "false";
Acquire::Retries "3";
EOF
# L'épingle est aussi dans emperor-config. Elle doit précéder apt,
# sinon une dépendance pourrait réinstaller snapd pendant la construction.
cat >"$ROOTFS/etc/apt/preferences.d/agentic-no-snap.pref" <<'EOF'
Package: snapd snapd-xdg-open gnome-software-plugin-snap
Pin: version *
Pin-Priority: -1

Package: flatpak plasma-discover-backend-flatpak
Pin: version *
Pin-Priority: -1
EOF

log "apt-get update dans le chroot"
chroot "$ROOTFS" /bin/bash -s <<'EOS'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
ok=0
for _ in 1 2 3; do
  if apt-get update; then
    ok=1
    break
  fi
  sleep 5
done
test "$ok" = 1
EOS

log "installation des paquets du lot B"
chroot "$ROOTFS" /bin/bash -s <<'EOS'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
apt-get install -y --no-install-recommends \
  xfce4-terminal \
  docker.io \
  vlc \
  calamares \
  ufw \
  apparmor \
  curl \
  ca-certificates
if ! apt-get install -y --no-install-recommends policykit-1; then
  apt-get install -y --no-install-recommends pkexec polkitd
fi
EOS

mkdir -p "$ROOTFS/tmp/agentic-debs"
cp -a "${DEB_FILES[@]}" "$ROOTFS/tmp/agentic-debs/"
log "installation des paquets emperor-*"
chroot "$ROOTFS" /bin/bash -s <<'EOS'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
cd /tmp/agentic-debs
apt-get install -y --no-install-recommends \
  -o Dpkg::Options::=--force-confdef \
  -o Dpkg::Options::=--force-confold \
  ./*.deb
rm -rf /tmp/agentic-debs
EOS

log "purge snapd, flatpak et outils propriétaires installés"
chroot "$ROOTFS" /bin/bash -s <<'EOS'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8

critical='
lightdm
xfce4
xfce4-session
xfce4-panel
xfdesktop4
xfwm4
thunar
systemd
dbus
network-manager
linux-image-generic
'

would_break() {
  local pkg=$1 sim name
  sim=$(apt-get -s purge -y "$pkg" || true)
  while read -r _ name _; do
    [[ "$name" == "$pkg" ]] && continue
    if grep -qx "$name" <<<"$critical"; then
      echo "purge de $pkg retirerait $name" >&2
      return 0
    fi
  done < <(printf '%s\n' "$sim" | awk '/^(Remv|Purg) / {print}')
  return 1
}

purge_if_installed() {
  local pkg=$1 status
  status=$(dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null || true)
  if [[ "$status" != "install ok installed" ]]; then
    return 0
  fi
  if would_break "$pkg"; then
    echo "ERREUR: purge refusée pour $pkg" >&2
    exit 1
  fi
  apt-get purge -y "$pkg"
}

for pkg in \
  snapd snapd-xdg-open gnome-software-plugin-snap flatpak \
  broadcom-sta broadcom-sta-dkms broadcom-sta-common broadcom-sta-source \
  ubuntu-restricted-extras ubuntu-restricted-addons \
  ttf-mscorefonts-installer steam steam-installer steam-devices
do
  purge_if_installed "$pkg"
done

dpkg-query -W -f='${Package}\n' | while read -r name; do
  case "$name" in
    nvidia-driver-*|nvidia-dkms-*|nvidia-kernel-source-*|nvidia-compute-utils-*)
      purge_if_installed "$name"
      ;;
  esac
done
EOS

# Répertoires de graines snap, y compris ceux qui ne sont pas des
# fichiers du paquet. ADR-003 : plus de Snap dans l'image.
rm -rf \
  "$ROOTFS/snap" \
  "$ROOTFS/var/snap" \
  "$ROOTFS/var/lib/snapd" \
  "$ROOTFS/var/cache/snapd" \
  "$ROOTFS/root/snap"

# Le fichier de construction ne doit pas rester : les recommandations
# apt redeviennent celles d'Ubuntu sur le système installé.
rm -f "$ROOTFS/etc/apt/apt.conf.d/99agentic-build"

if [[ ! -f "$ROOTFS/etc/ufw/ufw.conf" ]] || ! grep -q '^ENABLED=yes' "$ROOTFS/etc/ufw/ufw.conf"; then
  log "ufw n'est pas marqué ENABLED=yes"
  exit 1
fi
if ! grep -q '^DEFAULT_INPUT_POLICY="DROP"' "$ROOTFS/etc/default/ufw"; then
  log "politique ufw entrante inattendue"
  exit 1
fi

for pkg in emperor-menu emperor-themes emperor-config emperor-updater \
  xfce4-terminal docker.io vlc calamares ufw apparmor curl; do
  if ! chroot "$ROOTFS" dpkg-query -W -f='${Status}' "$pkg" | grep -q 'install ok installed'; then
    log "paquet absent après personnalisation : $pkg"
    exit 1
  fi
done
installed_status() {
  chroot "$ROOTFS" dpkg-query -W -f='${Status}' "$1" 2>/dev/null || true
}
if [[ "$(installed_status snapd)" == "install ok installed" ]]; then
  log "snapd est encore installé"
  exit 1
fi
if [[ "$(installed_status flatpak)" == "install ok installed" ]]; then
  log "flatpak est encore installé"
  exit 1
fi
for forbidden in openssh-server xrdp vino tigervnc-standalone-server tightvncserver x11vnc; do
  if [[ "$(installed_status "$forbidden")" == "install ok installed" ]]; then
    log "serveur distant encore installé : $forbidden"
    log "il n'est pas purgé : ce retrait n'est pas couvert par un ADR"
    exit 1
  fi
done

log "chroot personnalisé"
