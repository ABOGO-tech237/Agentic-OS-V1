#!/usr/bin/env bash
# Paquets, durcissement et couche Emperor dans le chroot de l'ISO.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

holds_are_clear() {
  local held=$1
  [[ -z "${held//[[:space:]]/}" ]]
}

upgrade_block() {
  awk '
    /^log "mise à jour des paquets déjà installés/ { capture = 1 }
    capture { print }
    capture && /^EOS$/ { exit }
  ' "$1"
}

# Clavier francais (AZERTY) par defaut de l'ISO : /etc/default/keyboard et
# /etc/X11/xorg.conf.d/00-keyboard.conf. Ce dernier etait livre par
# emperor-themes, qui l'ecrasait a chaque mise a jour ; il est desormais pose
# ici seulement. Appelee sur le rootfs, et par build/check-clavier.sh.
write_keyboard_fr() {
  local root=${1%/}
  mkdir -p "$root/etc/default" "$root/etc/X11/xorg.conf.d"
  printf 'XKBMODEL="pc105"\nXKBLAYOUT="fr"\nXKBVARIANT=""\nXKBOPTIONS=""\n' >"$root/etc/default/keyboard"
  install -m 0644 "$SCRIPT_DIR/00-keyboard.conf" "$root/etc/X11/xorg.conf.d/00-keyboard.conf"
}

if [[ "${1:-}" == "--self-test" ]]; then
  holds_are_clear "" || exit 1
  holds_are_clear $'\n\t' || exit 1
  if holds_are_clear "linux-image-7.0.0-30-generic"; then
    echo "un hold de noyau aurait dû faire échouer le contrôle" >&2
    exit 1
  fi
  block=$(upgrade_block "$0")
  if [[ "$block" != *"apt-mark unhold"* || "$block" != *"apt-mark showhold"* ]]; then
    echo "le bloc d'upgrade ne tient pas les paquets puis ne vérifie les holds" >&2
    exit 1
  fi
  if [[ "$block" == *"showhold || true"* ]]; then
    echo "apt-mark showhold masque encore son échec" >&2
    exit 1
  fi
  if [[ "$block" == *"--self-test"* ]]; then
    echo "l'autotest lit encore son propre texte" >&2
    exit 1
  fi
  if ! grep -q "emperor-themes_0.2.1_all.deb" "$0"; then
    echo "le chroot n'installe pas emperor-themes 0.2.1" >&2
    exit 1
  fi
  echo "chroot-customize autotest ok"
  exit 0
fi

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

mapfile -t DEB_FILES < <(find "$DEBS" -maxdepth 1 -type f \( \
  -name 'emperor-menu_0.2.0_all.deb' \
  -o -name 'emperor-config_0.2.1_all.deb' \
  -o -name 'emperor-updater_0.2.0_all.deb' \
  -o -name 'emperor-themes_0.2.1_all.deb' \
  -o -name 'agentic-os-identity_0.2.0_all.deb' \
\) | sort)
if [[ "${#DEB_FILES[@]}" -ne 5 ]]; then
  log "quatre paquets emperor-* et agentic-os-identity attendus, ${#DEB_FILES[@]} trouvés"
  exit 1
fi
if [[ ! -f "$DEBS/emperor-themes_0.2.1_all.deb" ]]; then
  log "paquet emperor-themes 0.2.1 absent de $DEBS"
  exit 1
fi
if [[ ! -f "$DEBS/agentic-os-identity_0.2.0_all.deb" ]]; then
  log "paquet agentic-os-identity absent de $DEBS"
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

# Ubuntu 26.04 déclare le disque en deb822 « URIs: file:/cdrom », sans
# le préfixe « deb cdrom: ». apt-get update échoue tant que cette entrée
# reste active, le cdrom n'étant pas monté pendant la construction.
APT_FLAGS=$(python3 - "$ROOTFS" <<'PY'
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

def is_cdrom(text: str) -> bool:
    return "cdrom" in text.lower()

for path in files:
    if not path.is_file():
        continue
    text = path.read_text(encoding="utf-8", errors="replace")
    if not is_cdrom(text):
        continue
    classic = any(
        line.lstrip().startswith("deb ") or line.lstrip().startswith("deb-src ")
        for line in text.splitlines()
    )
    chunks = text.split("\n\n") if not classic else [text]
    out = []
    for chunk in chunks:
        if not is_cdrom(chunk):
            out.append(chunk)
            continue
        if classic:
            lines = []
            for line in chunk.splitlines(keepends=True):
                body = line.lstrip()
                if (body.startswith("deb ") or body.startswith("deb-src ")) and is_cdrom(body):
                    lines.append(comment_line(line))
                else:
                    lines.append(line)
            out.append("".join(lines))
        else:
            out.append("".join(comment_line(line) for line in chunk.splitlines(keepends=True)))
    path.write_text("\n\n".join(out), encoding="utf-8")
    print(f"cdrom commenté : {path}", file=sys.stderr)

network = False
universe = False
for path in files:
    if not path.is_file():
        continue
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        low = line.lower()
        if "archive.ubuntu.com" in low or "security.ubuntu.com" in low:
            network = True
        if low.startswith("components:") and "universe" in low.split():
            universe = True
        if low.startswith("deb ") and "universe" in low.split():
            universe = True
print(f"network={int(network)} universe={int(universe)}")
PY
)
log "sources apt : $APT_FLAGS"
mkdir -p "$ROOTFS/etc/apt/sources.list.d" "$ROOTFS/etc/apt/apt.conf.d" \
  "$ROOTFS/etc/apt/preferences.d"
if [[ "$APT_FLAGS" != *"network=1"* ]]; then
  log "aucune archive Ubuntu réseau, ajout de agentic-ubuntu.sources"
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
elif [[ "$APT_FLAGS" != *"universe=1"* ]]; then
  log "universe absent des sources existantes, ajout du composant"
  cat >"$ROOTFS/etc/apt/sources.list.d/agentic-ubuntu.sources" <<EOF
Types: deb
URIs: http://archive.ubuntu.com/ubuntu
Suites: ${CODENAME} ${CODENAME}-updates ${CODENAME}-security
Components: universe
Signed-By: ${KEYRING}
EOF
else
  log "sources réseau déjà présentes, pas de second fichier apt"
fi
cat >"$ROOTFS/etc/apt/apt.conf.d/99agentic-build" <<'EOF'
APT::Install-Recommends "false";
APT::Install-Suggests "false";
Acquire::Retries "3";
EOF
# L'épingle est aussi dans emperor-config. Elle doit précéder apt,
# sinon une dépendance pourrait réinstaller snapd pendant la construction.
cat >"$ROOTFS/etc/apt/preferences.d/agentic-no-snap.pref" <<'EOF'
# Pin: origin ne retient pas un joker du type *.snapcraft.io :
# apt compare l'origine à un hôte exact, et ce joker n'est pas
# portable. La priorité -1 sur le nom du paquet bloque
# l'installation, y compris si un dépôt de cet hôte est ajouté.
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

log "mise à jour des paquets déjà installés (noyau tenu, pas de full-upgrade)"
chroot "$ROOTFS" /bin/bash -s <<'EOS'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
mapfile -t hold < <(dpkg-query -W -f='${Package}\n' | grep -E '^(linux-image|linux-headers|linux-modules|linux-modules-extra)-' || true)
if [[ "${#hold[@]}" -gt 0 ]]; then
  apt-mark hold "${hold[@]}"
fi
apt-get upgrade -y \
  -o Dpkg::Options::=--force-confdef \
  -o Dpkg::Options::=--force-confold
if [[ "${#hold[@]}" -gt 0 ]]; then
  apt-mark unhold "${hold[@]}"
fi
if ! held=$(apt-mark showhold); then
  echo "apt-mark showhold a échoué" >&2
  exit 1
fi
if [[ -n "${held//[[:space:]]/}" ]]; then
  echo "des paquets restent en hold après l'upgrade :" >&2
  printf '%s\n' "$held" >&2
  exit 1
fi
EOS

log "installation des paquets du lot B"
chroot "$ROOTFS" /bin/bash -s <<'EOS'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
apt-get install -y --no-install-recommends \
  xfce4-terminal \
  papirus-icon-theme \
  mousepad \
  docker.io \
  vlc \
  calamares \
  ufw \
  apparmor \
  curl \
  ca-certificates
apt-get install -y --no-install-recommends pkexec polkitd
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
install -D -m 0644 "$SCRIPT_DIR/forbidden.list" "$ROOTFS/tmp/forbidden.list"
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

# build/forbidden.list : la même liste que le contrôle statique.
while read -r motif classe _; do
  case "$motif" in
    ""|\#*) continue ;;
  esac
  if [[ "$classe" == package ]]; then
    purge_if_installed "$motif"
  fi
done < /tmp/forbidden.list
while read -r motif classe _; do
  case "$motif" in
    ""|\#*) continue ;;
  esac
  if [[ "$classe" == package ]]; then
    status=$(dpkg-query -W -f='${Status}' "$motif" 2>/dev/null || true)
    if [[ "$status" == "install ok installed" ]]; then
      echo "paquet interdit encore installé : $motif" >&2
      exit 1
    fi
  fi
done < /tmp/forbidden.list
rm -f /tmp/forbidden.list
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

# Thème réellement appliqué. Le postinst d'emperor-themes n'échoue plus sur un
# fichier de configuration illisible (XML xfconf invalide ou vide, dossier à la
# place du fichier) : il avertit et laisse ce fichier intact. Dans le chroot de
# construction, un tel fichier ne doit pas passer : la construction échoue ici.
verifier_theme_applique() {
  local root=${1%/} rc=0 f
  local xml="$root/etc/xdg/xfce4/xfconf/xfce-perchannel-xml"
  for f in "$xml/xfwm4.xml" "$xml/xsettings.xml" \
           "$root/etc/skel/.config/xfce4/xfconf/xfce-perchannel-xml/xfwm4.xml" \
           "$root/etc/skel/.config/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml"; do
    if [[ ! -f "$f" ]]; then
      log "thème : $f absent ou pas un fichier ordinaire"
      rc=1
    elif ! python3 -c 'import sys, xml.etree.ElementTree as ET; ET.parse(sys.argv[1])' "$f" 2>/dev/null; then
      log "thème : $f n'est pas un XML valide"
      rc=1
    elif ! grep -q 'Agentic-Braise' "$f"; then
      log "thème : Agentic-Braise n'est pas appliqué dans $f"
      rc=1
    fi
  done
  f="$root/etc/lightdm/lightdm-gtk-greeter.conf"
  if [[ ! -f "$f" ]] || ! grep -q '^theme-name=Agentic-Braise$' "$f"; then
    log "thème : l'écran de connexion n'utilise pas Agentic-Braise ($f)"
    rc=1
  fi
  f="$root/etc/plymouth/plymouthd.conf"
  if [[ ! -f "$f" ]] || ! grep -q '^Theme=agentic-braise$' "$f"; then
    log "thème : Plymouth n'utilise pas agentic-braise ($f)"
    rc=1
  fi
  return "$rc"
}
verifier_theme_applique "$ROOTFS" || exit 1
log "thème Agentic-Braise appliqué (xfconf, skel, écran de connexion, Plymouth)"

# zfs-share échoue au boot live (rien à exporter) et était avalé comme
# exception, y compris hors réseau. On le masque s'il est dans l'image.
if [[ -e "$ROOTFS/usr/lib/systemd/system/zfs-share.service" || -e "$ROOTFS/lib/systemd/system/zfs-share.service" ]]; then
  mkdir -p "$ROOTFS/etc/systemd/system"
  ln -sfn /dev/null "$ROOTFS/etc/systemd/system/zfs-share.service"
  log "zfs-share.service masqué"
fi

# Fuseau horaire par defaut : Africa/Douala (Calamares le redemande a l'installation).
ln -sf /usr/share/zoneinfo/Africa/Douala "$ROOTFS/etc/localtime"
printf 'Africa/Douala\n' >"$ROOTFS/etc/timezone"
log "fuseau horaire : Africa/Douala"

# Interface en francais : paquets de langue francais (base + GNOME, qui portent
# les traductions GTK/XFCE) et LANG=fr_FR.UTF-8. Casper (14locales) reprend le
# LANG de /etc/default/locale quand la ligne de commande ne fixe pas de langue.
log "langue : francais"
chroot "$ROOTFS" /bin/bash -s <<'EOS'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
apt-get install -y --no-install-recommends language-pack-fr language-pack-gnome-fr
locale-gen fr_FR.UTF-8
apt-get clean
EOS
printf 'LANG=fr_FR.UTF-8\n' >"$ROOTFS/etc/default/locale"
write_keyboard_fr "$ROOTFS"

# Type MIME des dossiers en francais : shared-mime-info 2.4 ne fournit pas de
# <comment xml:lang="fr"> pour inode/directory (et son catalogue .mo ne traduit que
# « folder » en minuscules, pas « Folder »). Thunar affiche donc « Folder » meme en
# fr_FR.UTF-8. On ajoute la traduction francaise dans la base MIME generee.
MIME_DIR="$ROOTFS/usr/share/mime/inode/directory.xml"
if [ -f "$MIME_DIR" ] && ! grep -q 'xml:lang="fr"' "$MIME_DIR"; then
  python3 - "$MIME_DIR" <<'PYMIME'
import sys
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
s = s.replace("<comment>Folder</comment>", "<comment>Folder</comment>\n  <comment xml:lang=\"fr\">Dossier</comment>", 1)
open(p, "w", encoding="utf-8").write(s)
PYMIME
  grep -q 'xml:lang="fr">Dossier' "$MIME_DIR" || { echo "ERREUR: traduction fr de inode/directory non ajoutee" >&2; exit 1; }
  log "type MIME des dossiers : traduction francaise ajoutee"
fi

for pkg in emperor-menu emperor-themes emperor-config emperor-updater agentic-os-identity \
  xfce4-terminal docker.io vlc calamares ufw apparmor curl; do
  if ! chroot "$ROOTFS" dpkg-query -W -f='${Status}' "$pkg" | grep -q 'install ok installed'; then
    log "paquet absent après personnalisation : $pkg"
    exit 1
  fi
done
installed_status() {
  chroot "$ROOTFS" dpkg-query -W -f='${Status}' "$1" 2>/dev/null || true
}
# Lot B2 : snapd doit être absent avant de quitter le chroot.
if [[ "$(installed_status snapd)" == "install ok installed" ]]; then
  log "snapd est encore installé"
  exit 1
fi
if [[ "$(installed_status flatpak)" == "install ok installed" ]]; then
  log "flatpak est encore installé"
  exit 1
fi
if [[ "$(installed_status openssh-server)" == "install ok installed" ]]; then
  log "openssh-server est installé ; ce retrait n'est pas dans la liste partagée ni dans un ADR"
  exit 1
fi

log "chroot personnalisé"
