#!/usr/bin/env bash
# Contrôle du clavier : une mise à jour ou une reconfiguration d'emperor-themes
# ne doit pas toucher au clavier choisi par l'utilisateur, et la construction
# de l'ISO doit poser fr dans /etc/default/keyboard et
# /etc/X11/xorg.conf.d/00-keyboard.conf.
# usage : check-clavier.sh ROOTFS       (rootfs final de l'ISO : les deux fichiers en fr)
#         check-clavier.sh --self-test  (vrais .deb, vrais appels dpkg, racine minimale)
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
KB_DEFAULT=/etc/default/keyboard
KB_XORG=/etc/X11/xorg.conf.d/00-keyboard.conf

# Référence fr : write_keyboard_fr de build/chroot-customize.sh, appelée pour de vrai.
keyboard_fr_reference() {
  local ref=$1 def
  def=$(sed -n '/^write_keyboard_fr() {$/,/^}$/p' "$SCRIPT_DIR/chroot-customize.sh")
  [[ -n "$def" ]] || { echo "check-clavier : write_keyboard_fr introuvable dans chroot-customize.sh" >&2; return 1; }
  eval "$def"
  write_keyboard_fr "$ref"
}

check_rootfs() {
  local root=${1%/} ref rc=0 f
  ref=$(mktemp -d)
  keyboard_fr_reference "$ref"
  for f in "$KB_DEFAULT" "$KB_XORG"; do
    if [[ ! -f "$root$f" ]]; then
      echo "check-clavier : $f absent du rootfs" >&2
      rc=1
    elif ! cmp -s "$ref$f" "$root$f"; then
      echo "check-clavier : $f n'est pas le clavier fr de la construction :" >&2
      diff "$ref$f" "$root$f" >&2 || true
      rc=1
    fi
  done
  rm -rf "$ref"
  [[ "$rc" -eq 0 ]] && echo "check-clavier : $KB_DEFAULT et $KB_XORG en fr"
  return "$rc"
}

if [[ "${1:-}" != --self-test ]]; then
  [[ $# -eq 1 ]] || { echo "usage: $0 ROOTFS | --self-test" >&2; exit 2; }
  check_rootfs "$1"
  exit $?
fi

# ---------------------------------------------------------------------------
# Autotest
# ---------------------------------------------------------------------------
WORK=$(mktemp -d "${CHECK_CLAVIER_TMP:-${TMPDIR:-/tmp}}/check-clavier-XXXXXX")
trap 'if [[ $EUID -eq 0 ]]; then rm -rf "$WORK"; else sudo -n rm -rf "$WORK" 2>/dev/null || rm -rf "$WORK"; fi' EXIT
bad=0
note() { echo "check-clavier autotest : $*"; }
ko() { echo "check-clavier autotest : ÉCHEC : $*" >&2; bad=1; }

# Exécution dans une racine : chroot (root), sudo chroot (GitHub Actions),
# sinon bwrap dans un espace de noms utilisateur.
RUNNER=""
pick_runner() {
  local probe=$1
  if [[ "${CHECK_CLAVIER_RUNNER:-}" == bwrap ]]; then
    bwrap --bind "$probe" / --unshare-user --uid 0 --gid 0 /bin/true 2>/dev/null || { echo "check-clavier autotest : bwrap inutilisable" >&2; exit 1; }
    RUNNER=bwrap
  elif [[ $EUID -eq 0 ]] && chroot "$probe" /bin/true 2>/dev/null; then
    RUNNER=chroot
  elif command -v sudo >/dev/null && sudo -n chroot "$probe" /bin/true 2>/dev/null; then
    RUNNER=sudo-chroot
  elif command -v bwrap >/dev/null && bwrap --bind "$probe" / --unshare-user --uid 0 --gid 0 /bin/true 2>/dev/null; then
    RUNNER=bwrap
  else
    echo "check-clavier autotest : ni chroot (root ou sudo) ni bwrap utilisable" >&2
    exit 1
  fi
  note "exécution dans la racine par $RUNNER"
}

# in_root RACINE [VAR=val ...] -- commande...
in_root() {
  local root=$1; shift
  local -a envs=(PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root "DEBIAN_FRONTEND=${DF:-noninteractive}")
  while [[ $# -gt 0 && "$1" != -- ]]; do envs+=("$1"); shift; done
  shift
  case "$RUNNER" in
    chroot) chroot "$root" /usr/bin/env -i "${envs[@]}" "$@" ;;
    sudo-chroot) sudo -n chroot "$root" /usr/bin/env -i "${envs[@]}" "$@" ;;
    bwrap) bwrap --bind "$root" / --dev /dev --proc /proc --tmpfs /run --unshare-user --uid 0 --gid 0 \
             --unshare-pid --unshare-net --unshare-ipc --unshare-uts --die-with-parent --clearenv \
             --chdir / /usr/bin/env -i "${envs[@]}" "$@" ;;
  esac
}

copy_bin() {
  local root=$1 b=$2 src l
  # true, false... sont aussi des primitives du shell : chercher le fichier.
  src=$(PATH=$PATH:/usr/sbin:/sbin type -P "$b" 2>/dev/null || true)
  [[ "$src" == /* ]] || return 0
  src=$(readlink -f "$src")
  [[ -e "$root$src" ]] && return 0
  mkdir -p "$root$(dirname "$src")"
  cp -L "$src" "$root$src"
  while read -r l; do
    [[ -n "$l" && -e "$l" ]] || continue
    mkdir -p "$root$(dirname "$l")"
    [[ -e "$root$l" ]] || cp -L "$l" "$root$l"
  done < <(ldd "$src" 2>/dev/null | awk '/=>/ {print $3} /^\t\// {print $1}' || true)
  return 0
}

make_root() {
  local root=$1 b py pylib
  mkdir -p "$root"/{usr/bin,usr/sbin,usr/lib,etc,var/lib/dpkg/info,var/lib/dpkg/updates,var/lib/dpkg/alternatives,var/log,tmp,proc,dev,run,root}
  [[ -e "$root/bin" ]] || ln -s usr/bin "$root/bin"
  [[ -e "$root/sbin" ]] || ln -s usr/sbin "$root/sbin"
  [[ -e "$root/lib" ]] || ln -s usr/lib "$root/lib"
  [[ -e "$root/lib64" ]] || ln -s usr/lib "$root/lib64"
  touch "$root/var/lib/dpkg/status" "$root/var/lib/dpkg/available"
  for b in sh bash dash dpkg dpkg-deb dpkg-query dpkg-divert dpkg-trigger dpkg-split tar xz gzip zstd \
           cat cp mv rm ln mkdir chmod chown ls grep sed awk find xargs env touch sort md5sum iconv \
           rmdir head tail cut tr stat readlink dirname basename id uname true false python3 \
           update-alternatives ldconfig start-stop-daemon test diff; do
    copy_bin "$root" "$b"
  done
  [[ -e "$root/usr/bin/sh" ]] || ln -s bash "$root/usr/bin/sh"
  py=$(readlink -f "$(command -v python3)")
  [[ -e "$root/usr/bin/python3" ]] || ln -s "$(basename "$py")" "$root/usr/bin/python3"
  pylib=/usr/lib/$(basename "$py")
  if [[ -n "${TEMPLATE:-}" && -d "$TEMPLATE$pylib" ]]; then
    # liens physiques : ni dpkg ni les scripts du paquet ne touchent cette bibliothèque
    cp -al "$TEMPLATE$pylib" "$root/usr/lib/"
  else
    cp -a "$pylib" "$root/usr/lib/"
  fi
  cp /etc/passwd "$root/etc/passwd"
  cp /etc/group "$root/etc/group"
  mkdir -p "$root/debs"
}

ROOT_N=0
TEMPLATE=""
new_root() {
  ROOT_N=$((ROOT_N + 1))
  ROOT=$WORK/root-$ROOT_N
  make_root "$ROOT"
  # La première racine sert de modèle pour la bibliothèque Python des suivantes.
  [[ -n "$TEMPLATE" ]] || TEMPLATE=$ROOT
}

OLD_SOURCE=""
build_old_debs() {
  local dst=$WORK/debs-ancien src=$WORK/src-ancien
  mkdir -p "$dst" "$src"
  if [[ -z "${CHECK_CLAVIER_OLD_FALLBACK:-}" ]] && git -C "$REPO_ROOT" cat-file -e '6e46136^{commit}' 2>/dev/null; then
    git -C "$REPO_ROOT" archive 6e46136 build packaging | tar -x -C "$src"
    OLD_SOURCE="git archive 6e46136"
  else
    cp -a "$REPO_ROOT/build" "$REPO_ROOT/packaging" "$src/"
    mkdir -p "$src/packaging/emperor-themes/tree/etc/X11/xorg.conf.d"
    cp "$src/build/00-keyboard.conf" "$src/packaging/emperor-themes/tree/etc/X11/xorg.conf.d/00-keyboard.conf"
    # Copie temporaire de travail : le preinst du nouveau paquet n'existe pas
    # dans l'ancien, on le retire de cette copie.
    rm -f "$src/packaging/emperor-themes/debian/preinst"
    # Le clone CI est superficiel : le repli part des sources courantes,
    # dont emperor-themes est en 0.2.1. L'ancien paquet de cet autotest
    # reste 0.2.0, et le constructeur copié doit l'accepter.
    sed -i 's/^Version: .*/Version: 0.2.0/' "$src/packaging/emperor-themes/debian/control"
    sed -i 's/^Version: .*/Version: 0.2.0/' "$src/packaging/emperor-config/debian/control"
    sed -i 's/want=0.2.1/want=0.2.0/' "$src/build/package-emperor.sh"
    sed -i 's/deb_version=0.2.1/deb_version=0.2.0/g' "$src/build/package-emperor.sh"
    # Le postinst actuel remet la copie du preinst ; l'ancien ne le fait pas.
    python3 - "$src/packaging/emperor-themes/debian/postinst" <<'PYPOST'
import sys
p = sys.argv[1]
lines = open(p).read().splitlines(keepends=True)
start = next((i for i, l in enumerate(lines) if l.startswith("# Clavier : remet la copie faite par le preinst")), None)
if start is not None:
    end = next((j for j in range(start, len(lines)) if lines[j].rstrip("\n") == "fi"), None)
    if end is None:
        sys.exit("fin du bloc clavier du postinst introuvable")
    end += 1
    while end < len(lines) and lines[end].strip() == "":
        end += 1
    del lines[start:end]
open(p, "w").write("".join(lines))
PYPOST
    python3 - "$src/packaging/emperor-themes/tree/usr/libexec/agentic-os/apply-pinto-theme" <<'PYOLD'
import sys
p = sys.argv[1]
s = open(p).read()
marker = "# Clavier : ce script ne touche plus /etc/default/keyboard."
i = s.find(marker)
if i < 0:
    sys.exit("marqueur du commentaire clavier absent")
s = s[:i] + "mkdir -p \"$ROOT/etc/default\"\nprintf 'XKBMODEL=\"pc105\"\\nXKBLAYOUT=\"fr\"\\nXKBVARIANT=\"\"\\nXKBOPTIONS=\"\"\\n' > \"$ROOT/etc/default/keyboard\"\n"
open(p, "w").write(s)
PYOLD
    OLD_SOURCE="sources courantes avec l'ancien comportement rétabli"
  fi
  bash "$src/build/package-emperor.sh" "$dst" >"$WORK/build-ancien.log" 2>&1
  cp "$dst/emperor-themes_0.2.0_all.deb" "$WORK/ancien_0.2.0.deb"
  # L'ancien paquet, quelle que soit la source, ne doit avoir ni preinst ni
  # bloc clavier dans son postinst.
  if dpkg-deb --ctrl-tarfile "$WORK/ancien_0.2.0.deb" | tar -t | grep -q '^\./preinst$'; then
    echo "check-clavier autotest : l'ancien paquet reconstruit contient un preinst" >&2; exit 1
  fi
  if dpkg-deb --ctrl-tarfile "$WORK/ancien_0.2.0.deb" | tar -xO ./postinst | grep -q 'retire cette copie'; then
    echo "check-clavier autotest : le postinst de l'ancien paquet reconstruit contient le bloc clavier" >&2; exit 1
  fi
}

reversion() {
  local stage
  stage=$(mktemp -d "$WORK/stage-XXXX")
  dpkg-deb -R "$1" "$stage"
  sed -i "s/^Version: .*/Version: $2/" "$stage/DEBIAN/control"
  dpkg-deb --root-owner-group --build "$stage" "$3" >/dev/null
}

US_DEFAULT='XKBMODEL="pc105"
XKBLAYOUT="us"
XKBVARIANT="intl"
XKBOPTIONS="compose:ralt"
BACKSPACE="guess"'
US_XORG='Section "InputClass"
        Identifier "system-keyboard"
        MatchIsKeyboard "on"
        Option "XkbLayout" "us"
        Option "XkbModel" "pc105"
        Option "XkbVariant" "intl"
        Option "XkbOptions" "compose:ralt"
EndSection'

# Écriture dans une racine dont dpkg (sudo chroot) a créé les dossiers root.
put_file() {
  local src=$1 dst=$2 mode=$3
  mkdir -p "$(dirname "$dst")" 2>/dev/null || sudo -n mkdir -p "$(dirname "$dst")"
  cp "$src" "$dst" 2>/dev/null || sudo -n cp "$src" "$dst"
  chmod "$mode" "$dst" 2>/dev/null || sudo -n chmod "$mode" "$dst"
}

set_us() {
  local root=$1
  printf '%s\n' "$US_DEFAULT" >"$WORK/us-default"
  printf '%s\n' "$US_XORG" >"$WORK/us-xorg"
  put_file "$WORK/us-default" "$root$KB_DEFAULT" 640
  put_file "$WORK/us-xorg" "$root$KB_XORG" 644
}

snapshot() {
  local root=$1 f out=""
  for f in "$KB_DEFAULT" "$KB_XORG"; do
    if [[ -e "$root$f" || -L "$root$f" ]]; then
      out+="$f $(stat -c '%a %u:%g' "$root$f") $( { md5sum <"$root$f"; } 2>/dev/null || sudo -n md5sum "$root$f" | sed 's/  .*//')"$'\n'
    else
      out+="$f ABSENT"$'\n'
    fi
  done
  printf '%s' "$out"
}

status() { in_root "$1" -- dpkg-query -W -f='${Version} ${Status}' emperor-themes 2>/dev/null || true; }

# put_deb RACINE NOM_DEB : copie un .deb de $WORK dans la racine.
put_deb() { cp "$WORK/$2" "$1/debs/$2"; }

# expect_same CAS RACINE AVANT : les deux fichiers inchangés, paquet configuré.
expect_same() {
  local cas=$1 root=$2 before=$3 after st
  after=$(snapshot "$root")
  st=$(status "$root")
  if [[ "$after" != "$before" ]]; then
    ko "$cas : clavier modifié"
    diff <(printf '%s' "$before") <(printf '%s' "$after") >&2 || true
  elif [[ "$st" != *"install ok installed" ]]; then
    ko "$cas : paquet non configuré ($st)"
  else
    note "ok : $cas"
  fi
}

LOGN=0
# dpkg_run RACINE ARGS... : lance dpkg, journalise, renvoie son code.
DPKG_RC=0
dpkg_run() {
  local root=$1; shift
  LOGN=$((LOGN + 1))
  DPKG_RC=0
  in_root "$root" -- dpkg "$@" >"$WORK/dpkg-$LOGN.log" 2>&1 || DPKG_RC=$?
  if grep -q -i 'conffile prompt\|^Configuration file' "$WORK/dpkg-$LOGN.log"; then
    ko "question de conffile : dpkg $*"
  fi
}

# ---------------------------------------------------------------- scénarios
scenario_install_neuf() {
  # Nouveau paquet installé seul : ne crée pas /etc/default/keyboard (choix voulu).
  new_root; put_deb "$ROOT" nouveau_0.2.0.deb
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  [[ "$DPKG_RC" -eq 0 ]] || ko "installation neuve : code $DPKG_RC"
  if [[ -e "$ROOT$KB_DEFAULT" ]]; then ko "installation neuve : /etc/default/keyboard créé par le paquet"; else note "ok : installation neuve, /etc/default/keyboard non créé par le paquet"; fi
  if [[ -e "$ROOT$KB_XORG" ]]; then ko "installation neuve : $KB_XORG livré par le paquet"; else note "ok : installation neuve, $KB_XORG non livré par le paquet"; fi
  # Construction : la fonction de chroot-customize pose fr, contrôle du rootfs.
  # Les dossiers créés par dpkg sous sudo appartiennent à root.
  keyboard_fr_reference "$WORK/ref-fr"
  for f in "$KB_DEFAULT" "$KB_XORG"; do
    mkdir -p "$ROOT$(dirname "$f")" 2>/dev/null || sudo -n mkdir -p "$ROOT$(dirname "$f")"
    cp "$WORK/ref-fr$f" "$ROOT$f" 2>/dev/null || sudo -n cp "$WORK/ref-fr$f" "$ROOT$f"
  done
  if check_rootfs "$ROOT" >/dev/null; then note "ok : construction (write_keyboard_fr) = fr dans les deux fichiers"; else ko "construction : fichiers pas en fr"; fi
  # Reconfiguration après construction : fr reste.
  local before; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" --unpack /debs/nouveau_0.2.0.deb
  dpkg_run "$ROOT" --configure emperor-themes
  expect_same "reconfiguration après construction, fr conservé" "$ROOT" "$before"
}

# installed_us DEB : racine avec DEB installé puis clavier us.
installed_us() {
  new_root; put_deb "$ROOT" "$1"
  dpkg_run "$ROOT" -i "/debs/$1"
  [[ "$DPKG_RC" -eq 0 ]] || ko "installation de $1 : code $DPKG_RC ($(status "$ROOT"))"
  set_us "$ROOT"
}

scenario_updates() {
  local before
  # mise à jour 0.2.0 -> 0.2.1
  installed_us nouveau_0.2.0.deb; put_deb "$ROOT" nouveau_0.2.1.deb; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.1.deb
  expect_same "mise à jour 0.2.0 -> 0.2.1" "$ROOT" "$before"
  # réinstallation 0.2.0 -> 0.2.0 (version épinglée)
  installed_us nouveau_0.2.0.deb; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  expect_same "réinstallation 0.2.0 -> 0.2.0" "$ROOT" "$before"
  # reconfiguration : unpack puis configure
  installed_us nouveau_0.2.0.deb; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" --unpack /debs/nouveau_0.2.0.deb
  dpkg_run "$ROOT" --configure emperor-themes
  expect_same "reconfiguration (unpack + configure)" "$ROOT" "$before"
  # /etc/default/keyboard absent : reste absent
  installed_us nouveau_0.2.0.deb; rm -f "$ROOT$KB_DEFAULT" 2>/dev/null || sudo -n rm -f "$ROOT$KB_DEFAULT"; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  expect_same "/etc/default/keyboard absent, réinstallation" "$ROOT" "$before"
}

scenario_transition() {
  local before
  local v
  for v in 0.2.0 0.2.1; do
    installed_us ancien_0.2.0.deb; put_deb "$ROOT" "nouveau_$v.deb"; before=$(snapshot "$ROOT")
    dpkg_run "$ROOT" -i "/debs/nouveau_$v.deb"
    expect_same "transition ancien 0.2.0 -> nouveau $v" "$ROOT" "$before"
    if in_root "$ROOT" -- test -e /var/lib/emperor-themes/00-keyboard.conf.avant-mise-a-jour; then
      ko "transition -> $v : copie du preinst non retirée"
    fi
    # purge du nouveau paquet : le clavier reste
    before=$(snapshot "$ROOT")
    dpkg_run "$ROOT" --purge emperor-themes
    local after; after=$(snapshot "$ROOT")
    if [[ "$after" == "$before" ]]; then note "ok : purge du nouveau $v, clavier conservé"; else ko "purge du nouveau $v : clavier modifié"; fi
  done
  # transition, fichier non modifié (fr) : reste fr
  new_root; put_deb "$ROOT" ancien_0.2.0.deb
  dpkg_run "$ROOT" -i /debs/ancien_0.2.0.deb
  before=$(snapshot "$ROOT"); put_deb "$ROOT" nouveau_0.2.0.deb
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  expect_same "transition ancien 0.2.0 -> nouveau 0.2.0, fichier fr non modifié" "$ROOT" "$before"

  # interruption entre unpack et configure, puis configure
  installed_us ancien_0.2.0.deb; put_deb "$ROOT" nouveau_0.2.0.deb; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" --unpack /debs/nouveau_0.2.0.deb
  note "transition interrompue après unpack : $(status "$ROOT") ; $KB_XORG $( [[ -e "$ROOT$KB_XORG" ]] && echo présent || echo absent)"
  dpkg_run "$ROOT" --configure emperor-themes
  expect_same "transition interrompue entre unpack et configure, puis configure" "$ROOT" "$before"

  # échec du postinst, puis relance
  installed_us ancien_0.2.0.deb; put_deb "$ROOT" nouveau_0.2.0.deb; before=$(snapshot "$ROOT")
    break_postinst "$ROOT"
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  note "échec provoqué du postinst : code $DPKG_RC, $(status "$ROOT")"
  [[ "$DPKG_RC" -ne 0 ]] || ko "échec du postinst non provoqué"
  [[ "$(status "$ROOT")" == *"install ok half-configured" ]] || ko "échec du postinst : état attendu half-configured, obtenu $(status "$ROOT")"
  restore_postinst "$ROOT"
  dpkg_run "$ROOT" --configure emperor-themes
  expect_same "échec du postinst puis relance" "$ROOT" "$before"
}

# Le postinst lance apply-braise-theme avec python3. La décompression remet le
# script du paquet, mais pas python3 : un python3 en échec fait échouer le postinst.
break_postinst() {
  local f=$1/usr/bin/python3
  if [[ -w "$(dirname "$f")" ]]; then
    mv "$f" "$f.garde-autotest"
    printf '#!/bin/sh\nexit 1\n' >"$f"; chmod 755 "$f"
  else
    sudo -n mv "$f" "$f.garde-autotest"
    printf '#!/bin/sh\nexit 1\n' | sudo -n tee "$f" >/dev/null; sudo -n chmod 755 "$f"
  fi
}
restore_postinst() {
  local f=$1/usr/bin/python3
  mv -f "$f.garde-autotest" "$f" 2>/dev/null || sudo -n mv -f "$f.garde-autotest" "$f"
}

# Retour abort-upgrade : un paquet d'essai conflit-essai possède
# /usr/share/conflit-essai/fichier, et des variantes d'essai du nouveau
# emperor-themes livrent le même chemin. dpkg refuse la décompression
# (« trying to overwrite ») après le preinst et lance abort-upgrade.
SAVED=/var/lib/emperor-themes/00-keyboard.conf.avant-mise-a-jour

build_conflict_debs() {
  local d=$WORK/conflit v stage
  mkdir -p "$d/root/DEBIAN" "$d/root/usr/share/conflit-essai"
  printf 'Package: conflit-essai
Version: 1
Architecture: all
Maintainer: autotest <autotest@localhost>
Description: paquet essai du contrôle clavier
' >"$d/root/DEBIAN/control"
  printf 'propriétaire : conflit-essai\n' >"$d/root/usr/share/conflit-essai/fichier"
  dpkg-deb --root-owner-group --build "$d/root" "$WORK/conflit-essai.deb" >/dev/null
  for v in 0.2.0 0.2.1; do
    stage=$WORK/conflit/themes-$v
    dpkg-deb -R "$WORK/nouveau_$v.deb" "$stage"
    mkdir -p "$stage/usr/share/conflit-essai"
    printf 'propriétaire : emperor-themes essai\n' >"$stage/usr/share/conflit-essai/fichier"
    dpkg-deb --root-owner-group --build "$stage" "$WORK/nouveau-conflit_$v.deb" >/dev/null
  done
}

# saved_state RACINE : présent ou absent.
saved_state() {
  if [[ -e "$1$SAVED" || -L "$1$SAVED" ]]; then echo présent; else echo absent; fi
}

# layout_xorg RACINE : valeur de XkbLayout dans 00-keyboard.conf.
layout_xorg() {
  { cat "$1$KB_XORG" 2>/dev/null || sudo -n cat "$1$KB_XORG"; } | sed -n 's/.*"XkbLayout" "\([^"]*\)".*/\1/p'
}

# install_conflit : racine avec le paquet DEB ($1) installé, clavier us, conflit-essai installé.
install_conflit() {
  installed_us "$1"
  put_deb "$ROOT" conflit-essai.deb
  dpkg_run "$ROOT" -i /debs/conflit-essai.deb
  [[ "$DPKG_RC" -eq 0 ]] || ko "installation de conflit-essai : code $DPKG_RC"
}

# refuse_upgrade DEB CAS : la décompression doit être refusée pour conflit.
refuse_upgrade() {
  put_deb "$ROOT" "$1"
  dpkg_run "$ROOT" -i "/debs/$1"
  if grep -q 'trying to overwrite' "$WORK/dpkg-$LOGN.log"; then
    note "ok : $2, conflit de fichiers refusé par dpkg (trying to overwrite), code $DPKG_RC"
    note "journal : $(grep -m1 -i 'overwrite' "$WORK/dpkg-$LOGN.log" | cut -c1-160)"
  else
    ko "$2 : pas de refus « trying to overwrite » dans le journal"
  fi
  [[ "$DPKG_RC" -ne 0 ]] || ko "$2 : la décompression n'a pas échoué"
}

# Exigence : nouveau 0.2.0 -> nouveau 0.2.1 refusé, les deux fichiers intacts,
# paquet 0.2.0 installé, puis la vraie mise à jour réussit et garde us.
scenario_abort_upgrade_nouveau() {
  local before st
  install_conflit nouveau_0.2.0.deb
  before=$(snapshot "$ROOT")
  refuse_upgrade nouveau-conflit_0.2.1.deb "abort-upgrade nouveau 0.2.0 -> nouveau 0.2.1"
  st=$(status "$ROOT")
  if [[ "$st" == "0.2.0 install ok installed" ]]; then
    note "ok : abort-upgrade nouveau, paquet toujours installé ($st)"
  else
    ko "abort-upgrade nouveau : état du paquet : $st"
  fi
  expect_same "abort-upgrade nouveau 0.2.0 -> nouveau 0.2.1 : us/intl/compose:ralt intacts dans les deux fichiers" "$ROOT" "$before"
  put_deb "$ROOT" nouveau_0.2.1.deb
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.1.deb
  [[ "$DPKG_RC" -eq 0 ]] || ko "mise à jour après abort-upgrade nouveau : code $DPKG_RC"
  [[ "$(status "$ROOT")" == "0.2.1 install ok installed" ]] || ko "mise à jour après abort-upgrade nouveau : état $(status "$ROOT")"
  expect_same "mise à jour 0.2.1 après abort-upgrade nouveau : us conservé" "$ROOT" "$before"
}

# Cas court ancien -> nouveau refusé. On exige seulement : 00-keyboard.conf
# présent et us, ancien paquet installé, copie du preinst conservée, mise à
# jour suivante réussie. Limite connue, propre à l'ancien paquet : son
# postinst, déjà installé, est relancé par dpkg en abort-upgrade et réécrit
# /etc/default/keyboard en fr ; le nouveau paquet ne peut pas l'empêcher.
scenario_abort_upgrade_ancien() {
  local st lay
  install_conflit ancien_0.2.0.deb
  refuse_upgrade nouveau-conflit_0.2.0.deb "abort-upgrade ancien 0.2.0 -> nouveau 0.2.0"
  st=$(status "$ROOT")
  if [[ "$st" == "0.2.0 install ok installed" ]]; then
    note "ok : abort-upgrade ancien, ancien paquet toujours installé ($st)"
  else
    ko "abort-upgrade ancien : état de l'ancien paquet : $st"
  fi
  lay=$(layout_xorg "$ROOT")
  if [[ -e "$ROOT$KB_XORG" && "$lay" == us ]]; then
    note "ok : abort-upgrade ancien, $KB_XORG présent et us"
  else
    ko "abort-upgrade ancien : $KB_XORG absent ou pas us ($( [[ -e "$ROOT$KB_XORG" ]] && echo "${lay:-?}" || echo absent))"
  fi
  if [[ "$(saved_state "$ROOT")" == présent ]]; then
    note "ok : abort-upgrade ancien, copie $SAVED conservée"
  else
    ko "abort-upgrade ancien : copie $SAVED retirée"
  fi
  if grep -q 'XKBLAYOUT="fr"' "$ROOT$KB_DEFAULT" 2>/dev/null || sudo -n grep -q 'XKBLAYOUT="fr"' "$ROOT$KB_DEFAULT"; then
    note "limite connue (ancien paquet) : abort-upgrade ancien, $KB_DEFAULT repassé à fr par le postinst de l'ancien paquet ; non compté comme clavier conservé"
  else
    note "information : abort-upgrade ancien, $KB_DEFAULT n'est pas repassé à fr"
  fi
  put_deb "$ROOT" nouveau_0.2.0.deb
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  if [[ "$DPKG_RC" -eq 0 && "$(status "$ROOT")" == "0.2.0 install ok installed" ]]; then
    note "ok : mise à jour après abort-upgrade ancien réussie ($(status "$ROOT"))"
  else
    ko "mise à jour après abort-upgrade ancien : code $DPKG_RC, état $(status "$ROOT")"
  fi
  if [[ "$(saved_state "$ROOT")" == absent ]]; then
    note "ok : mise à jour après abort-upgrade ancien, copie retirée par le postinst"
  else
    ko "mise à jour après abort-upgrade ancien : copie non retirée"
  fi
}

# Copie périmée : après un refus ancien -> nouveau, la copie reste. Si l'admin
# change alors 00-keyboard.conf (us -> de), la tentative suivante doit
# rafraîchir la copie, sinon l'ancienne valeur us serait remise.
scenario_copie_rafraichie() {
  local lay
  install_conflit ancien_0.2.0.deb
  refuse_upgrade nouveau-conflit_0.2.0.deb "copie périmée, premier refus"
  [[ "$(saved_state "$ROOT")" == présent ]] || ko "copie périmée : copie absente après le refus"
  sed 's/"XkbLayout" "us"/"XkbLayout" "de"/' "$WORK/us-xorg" >"$WORK/de-xorg"
  grep -q '"XkbLayout" "de"' "$WORK/de-xorg" || ko "copie périmée : fichier de non préparé"
  put_file "$WORK/de-xorg" "$ROOT$KB_XORG" 644
  put_deb "$ROOT" nouveau_0.2.0.deb
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  [[ "$DPKG_RC" -eq 0 ]] || ko "copie périmée : mise à jour, code $DPKG_RC"
  lay=$(layout_xorg "$ROOT")
  if [[ -e "$ROOT$KB_XORG" && "$lay" == de && "$(status "$ROOT")" == "0.2.0 install ok installed" ]]; then
    note "ok : copie rafraîchie après refus, clavier de choisi entre-temps conservé"
  else
    ko "copie périmée : $KB_XORG en ${lay:-absent} au lieu de de ($(status "$ROOT"))"
  fi
  if [[ "$(saved_state "$ROOT")" == absent ]]; then
    note "ok : copie rafraîchie, copie retirée après la mise à jour"
  else
    ko "copie rafraîchie : copie non retirée"
  fi
}

# Cas négatif : l'ancien comportement doit être détecté.
scenario_negatif() {
  local before after
  installed_us ancien_0.2.0.deb; put_deb "$ROOT" ancien_0.2.1.deb; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" -i /debs/ancien_0.2.1.deb
  after=$(snapshot "$ROOT")
  if [[ "$after" != "$before" ]]; then
    note "ok : cas négatif, l'ancien paquet change le clavier à la mise à jour (détecté)"
  else
    ko "cas négatif : l'ancien comportement n'a pas été détecté"
  fi
  installed_us ancien_0.2.0.deb; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" --unpack /debs/ancien_0.2.0.deb
  dpkg_run "$ROOT" --configure emperor-themes
  after=$(snapshot "$ROOT")
  if [[ "$after" != "$before" ]]; then
    note "ok : cas négatif, l'ancien paquet change le clavier à la reconfiguration (détecté)"
  else
    ko "cas négatif : reconfiguration ancienne non détectée"
  fi
  # L'ancien paquet livre $KB_XORG : détecté aussi.
  new_root; put_deb "$ROOT" ancien_0.2.0.deb
  dpkg_run "$ROOT" -i /debs/ancien_0.2.0.deb
  if [[ -e "$ROOT$KB_XORG" ]]; then note "ok : cas négatif, l'ancien paquet livre $KB_XORG (détecté)"; else ko "cas négatif : ancien paquet sans $KB_XORG"; fi
}

for c in dpkg-deb git tar awk cmp diff md5sum stat mktemp; do
  command -v "$c" >/dev/null || { echo "check-clavier autotest : commande manquante : $c" >&2; exit 1; }
done

mkdir -p "$WORK/debs-nouveau"
bash "$REPO_ROOT/build/package-emperor.sh" "$WORK/debs-nouveau" >"$WORK/build-nouveau.log" 2>&1
cp "$WORK/debs-nouveau/emperor-themes_0.2.1_all.deb" "$WORK/nouveau_0.2.1.deb"
reversion "$WORK/nouveau_0.2.1.deb" 0.2.0 "$WORK/nouveau_0.2.0.deb"
build_old_debs
reversion "$WORK/ancien_0.2.0.deb" 0.2.1 "$WORK/ancien_0.2.1.deb"
note "ancien paquet : $OLD_SOURCE"
if dpkg-deb -c "$WORK/nouveau_0.2.0.deb" | awk '{print $6}' | grep -qxF ".$KB_XORG"; then
  ko "le nouveau paquet livre encore $KB_XORG"
else
  note "ok : le nouveau paquet ne livre pas $KB_XORG"
fi
if dpkg-deb --ctrl-tarfile "$WORK/nouveau_0.2.0.deb" | tar -tv | grep -q ' ./preinst$'; then
  mode=$(dpkg-deb --ctrl-tarfile "$WORK/nouveau_0.2.0.deb" | tar -tv | awk '$NF == "./preinst" {print $1}')
  note "preinst embarqué : $mode"
  [[ "$mode" == -rwxr-xr-x ]] || ko "preinst sans droits 755"
else
  ko "preinst absent du nouveau paquet"
fi

new_root
pick_runner "$ROOT"
in_root "$ROOT" -- python3 -c 'import xml.etree.ElementTree' || { echo "check-clavier autotest : python3 inutilisable dans la racine" >&2; exit 1; }

scenario_install_neuf
scenario_updates
scenario_transition
build_conflict_debs
scenario_abort_upgrade_nouveau
scenario_abort_upgrade_ancien
scenario_copie_rafraichie
scenario_negatif

if [[ "$bad" -ne 0 ]]; then
  echo "check-clavier autotest : ÉCHEC" >&2
  exit 1
fi
echo "check-clavier autotest ok"
