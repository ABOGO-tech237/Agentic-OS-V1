#!/usr/bin/env bash
# Contrôle /etc/xdg et /etc/skel (point 4 c, emperor-themes) : les fichiers de /etc/xdg
# et /etc/skel sont posés à la première installation. Ensuite, les fichiers présents ne
# sont pas modifiés et les fichiers supprimés ne sont pas recréés. Les appels directs
# d'apply-braise-theme et d'apply-pinto-theme, sans AGENTIC_REGLAGES_XDG, gardent le
# comportement de 21ee6d2.
# usage : check-reglages-xdg.sh --self-test
# Variables : CHECK_REGLAGES_TMP (dossier des essais, défaut TMPDIR puis /tmp),
#             CHECK_REGLAGES_RUNNER=bwrap (force bwrap).
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
# shellcheck source=essais/reglages-21ee6d2/sources-anciennes.inc
source "$SCRIPT_DIR/essais/reglages-21ee6d2/sources-anciennes.inc"

if [[ "${1:-}" != --self-test || $# -ne 1 ]]; then
  echo "usage: $0 --self-test" >&2
  exit 2
fi

WORK=$(mktemp -d "${CHECK_REGLAGES_TMP:-${TMPDIR:-/tmp}}/check-reglages-xdg-XXXXXX")
nettoyer() {
  # Ne jamais supprimer sous un montage : un rm -rf y descendrait (par exemple
  # dans le /dev de la machine). Si un montage reste sous $WORK, on refuse.
  if montages_sous_work; then
    echo "check-reglages-xdg autotest : ÉCHEC : montage encore présent sous $WORK, suppression refusée" >&2
    montages_sous_work >&2
    exit 1
  fi
  # Des fichiers installés peuvent être non inscriptibles, et les racines
  # créées par sudo chroot appartiennent à root. --one-file-system : ne pas
  # descendre dans un autre système de fichiers.
  chmod -R --one-file-system u+rwX "$WORK" 2>/dev/null || sudo -n chmod -R --one-file-system u+rwX "$WORK" 2>/dev/null || true
  if montages_sous_work; then
    echo "check-reglages-xdg autotest : ÉCHEC : montage encore présent sous $WORK, suppression refusée" >&2
    exit 1
  fi
  rm -rf --one-file-system "$WORK" 2>/dev/null || sudo -n rm -rf --one-file-system "$WORK" 2>/dev/null || true
}
# Montages dont le point de montage est $WORK ou un de ses sous-dossiers.
montages_sous_work() {
  awk -v w="$WORK" '$5 == w || index($5, w "/") == 1 { print; f = 1 } END { exit !f }' /proc/self/mountinfo
}
trap nettoyer EXIT
bad=0
note() { echo "check-reglages-xdg autotest : $*"; }
ko() { echo "check-reglages-xdg autotest : ÉCHEC : $*" >&2; bad=1; }

# Exécution dans une racine : chroot (root), sudo chroot (GitHub Actions),
# sinon bwrap dans un espace de noms utilisateur (même mécanique que check-clavier.sh).
RUNNER=""
pick_runner() {
  local probe=$1
  if [[ "${CHECK_REGLAGES_RUNNER:-}" == bwrap ]]; then
    bwrap --bind "$probe" / --unshare-user --uid 0 --gid 0 /bin/true 2>/dev/null || { echo "check-reglages-xdg autotest : bwrap inutilisable" >&2; exit 1; }
    RUNNER=bwrap
  elif [[ $EUID -eq 0 ]] && chroot "$probe" /bin/true 2>/dev/null; then
    RUNNER=chroot
  elif command -v sudo >/dev/null && sudo -n chroot "$probe" /bin/true 2>/dev/null; then
    RUNNER=sudo-chroot
  elif command -v bwrap >/dev/null && bwrap --bind "$probe" / --unshare-user --uid 0 --gid 0 /bin/true 2>/dev/null; then
    RUNNER=bwrap
  else
    echo "check-reglages-xdg autotest : ni chroot (root ou sudo) ni bwrap utilisable" >&2
    exit 1
  fi
  note "exécution dans la racine par $RUNNER"
}

# Monté dans l'espace privé : /proc dans la racine, puis chroot.
DANS_CHROOT=$WORK/dans-chroot.sh
printf '%s\n' '#!/bin/sh' 'mount -t proc proc "$2/proc" || exit 125' 'exec "$@"' > "$DANS_CHROOT"
chmod 755 "$DANS_CHROOT"

# /dev minimal propre à la racine : dev/null (mknod) et dev/fd -> /proc/self/fd,
# pour la substitution de processus d'apply-pinto-theme (copie vers xdg-xubuntu).
dev_minimal() {
  local root=$1
  [[ "$RUNNER" == bwrap ]] && return 0
  if [[ ! -e "$root/dev/null" ]]; then
    mknod -m 666 "$root/dev/null" c 1 3 2>/dev/null || sudo -n mknod -m 666 "$root/dev/null" c 1 3 \
      || { echo "check-reglages-xdg autotest : impossible de créer $root/dev/null" >&2; exit 1; }
  fi
  [[ -L "$root/dev/fd" ]] || ln -s /proc/self/fd "$root/dev/fd"
}

in_root() {
  local root=$1; shift
  local -a envs=(PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive)
  case "$RUNNER" in
    # Espace de montage privé : le /proc monté dans la racine disparaît avec
    # le processus. Jamais de bind du /dev de l'hôte.
    chroot) unshare --mount --propagation private -- "$DANS_CHROOT" chroot "$root" /usr/bin/env -i "${envs[@]}" "$@" ;;
    sudo-chroot) sudo -n unshare --mount --propagation private -- "$DANS_CHROOT" chroot "$root" /usr/bin/env -i "${envs[@]}" "$@" ;;
    bwrap) bwrap --bind "$root" / --dev /dev --proc /proc --tmpfs /run --unshare-user --uid 0 --gid 0 \
             --unshare-pid --unshare-net --unshare-ipc --unshare-uts --die-with-parent --clearenv \
             --chdir / /usr/bin/env -i "${envs[@]}" "$@" ;;
  esac
}

copy_bin() {
  local root=$1 b=$2 src l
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
  local root=$1 b
  mkdir -p "$root"/{usr/bin,usr/sbin,usr/lib,etc,var/lib/dpkg/info,var/lib/dpkg/updates,var/lib/dpkg/alternatives,var/log,tmp,proc,dev,run,root,debs}
  local l
  for l in bin sbin lib lib64; do [[ -e "$root/$l" ]] || ln -s usr/${l/64/} "$root/$l"; done
  touch "$root/var/lib/dpkg/status" "$root/var/lib/dpkg/available"
  for b in python3 sh bash dash dpkg dpkg-deb dpkg-query dpkg-divert dpkg-trigger dpkg-split tar xz gzip zstd \
           cat cp mv rm ln mkdir chmod chown ls grep sed awk find xargs env touch sort md5sum \
           rmdir head tail cut tr stat readlink dirname basename id uname true false \
           update-alternatives ldconfig start-stop-daemon test diff printf tee; do
    copy_bin "$root" "$b"
  done
  [[ -e "$root/usr/bin/sh" ]] || ln -s bash "$root/usr/bin/sh"
  # python3 : le postinst d'emperor-themes lance apply-braise-theme.
  local py
  py=$(readlink -f "$(command -v python3)")
  [[ -e "$root/usr/bin/python3" ]] || ln -s "$(basename "$py")" "$root/usr/bin/python3"
  cp -a "/usr/lib/$(basename "$py")" "$root/usr/lib/"
  cp /etc/passwd "$root/etc/passwd"
  cp /etc/group "$root/etc/group"
}



ROOT_N=0
ROOT=""
new_root() {
  ROOT_N=$((ROOT_N + 1))
  ROOT=$WORK/root-$ROOT_N
  make_root "$ROOT"
}

w() { "$@" 2>/dev/null || sudo -n "$@"; }
r() { "$@" 2>/dev/null || sudo -n "$@"; }

WN=0
# write_text DESTINATION : entrée standard vers DESTINATION, via un fichier
# temporaire (un « tee || sudo tee » viderait un fichier appartenant à root).
write_text() {
  local dst=$1 tmp
  WN=$((WN + 1))
  tmp=$WORK/ecriture-$WN
  cat >"$tmp"
  w mkdir -p "$(dirname "$dst")"
  w cp "$tmp" "$dst"
  rm -f "$tmp"
}

XMLD=etc/xdg/xfce4/xfconf/xfce-perchannel-xml
SKELX=etc/skel/.config/xfce4/xfconf/xfce-perchannel-xml
GREETER=etc/lightdm/lightdm-gtk-greeter.conf
PLYCONF=etc/plymouth/plymouthd.conf
INVALIDE='<channel name="xfwm4"><property'

status() { in_root "$1" dpkg-query -W -f='${Version} ${Status}' emperor-themes 2>/dev/null || true; }
put_deb() { cp "$WORK/$2" "$1/debs/$2"; }
LOGN=0
DPKG_RC=0
LASTLOG=""
dpkg_run() {
  local root=$1; shift
  LOGN=$((LOGN + 1))
  DPKG_RC=0
  LASTLOG=$WORK/dpkg-$LOGN.log
  in_root "$root" dpkg "$@" >"$LASTLOG" 2>&1 || DPKG_RC=$?
}

# etat RACINE CHEMIN : empreinte, ABSENT, DOSSIER ou LIEN.
etat() {
  local p=$1/$2
  if r test -L "$p"; then echo "LIEN $(r readlink "$p")"
  elif r test -d "$p"; then echo DOSSIER
  elif r test -e "$p"; then r md5sum "$p" | cut -d' ' -f1
  else echo ABSENT
  fi
}

SUIVIS=("$XMLD/xsettings.xml" "$XMLD/xfwm4.xml" "$XMLD/xfce4-desktop.xml" "$XMLD/xfce4-panel.xml"
        "$XMLD/xfce4-notifyd.xml" "$XMLD/thunar.xml" "$SKELX/xsettings.xml" "$SKELX/xfwm4.xml"
        "$SKELX/xfce4-desktop.xml" etc/xdg/xfce4/terminal/terminalrc etc/skel/.config/xfce4/terminal/terminalrc
        "$GREETER" "$PLYCONF" etc/skel/.bashrc etc/skel/.config/user-dirs.dirs)
instantane() {
  local root=$1 f
  for f in "${SUIVIS[@]}"; do echo "$f $(etat "$root" "$f")"; done
}

installe() {
  new_root
  put_deb "$ROOT" "$1"
  dpkg_run "$ROOT" -i "/debs/$1"
  [[ "$DPKG_RC" -eq 0 ]] || { ko "installation de $1 : code $DPKG_RC"; tail -15 "$LASTLOG" >&2; }
}

# prepare CAS : met xfwm4.xml système dans l'état voulu.
prepare() {
  case "$1" in
    invalide) printf '%s' "$INVALIDE" | write_text "$ROOT/$XMLD/xfwm4.xml" ;;
    vide) : | write_text "$ROOT/$XMLD/xfwm4.xml" ;;
    absent) w rm -f "$ROOT/$XMLD/xfwm4.xml" ;;
    dossier) w rm -f "$ROOT/$XMLD/xfwm4.xml"; w mkdir -p "$ROOT/$XMLD/xfwm4.xml" ;;
    greeter-dossier) w rm -f "$ROOT/$GREETER"; w mkdir -p "$ROOT/$GREETER" ;;
    plymouth-dossier) w rm -f "$ROOT/$PLYCONF"; w mkdir -p "$ROOT/$PLYCONF" ;;
  esac
}

reinstall() {
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
}

# Le reste du thème est appliqué : xsettings et xfce4-panel système portent Agentic-Braise.
reste_applique() {
  local cas=$1
  r grep -q 'Agentic-Braise' "$ROOT/$XMLD/xsettings.xml" || ko "$cas : xsettings.xml système sans Agentic-Braise"
  r test -s "$ROOT/$XMLD/xfce4-panel.xml" || ko "$cas : xfce4-panel.xml système absent ou vide"
}

# ---------------------------------------------------------------------------
# Point 4 (c) : /etc/xdg et /etc/skel.
# Arborescence complète de /etc/xdg et /etc/skel (types, cibles, contenus).
arbo() {
  local root=$1 d f rel
  for d in etc/xdg etc/skel; do
    [[ -d "$root/$d" ]] || r test -d "$root/$d" || { echo "$d ABSENT"; continue; }
    while IFS= read -r f; do
      rel=${f#"$root"/}
      echo "$rel $(etat "$root" "$rel")"
    done < <( (find "$root/$d" -mindepth 1 2>/dev/null || sudo -n find "$root/$d" -mindepth 1) | LC_ALL=C sort)
  done
}

# Racine neuve : /etc/skel/.bashrc (le script y ajoute l'invite), dossier
# xdg-xubuntu présent comme sur Xubuntu, avec un xfce4-session.xml.
new_root_x() {
  new_root
  dev_minimal "$ROOT"
  w mkdir -p "$ROOT/etc/skel" "$ROOT/etc/xdg/xdg-xubuntu/xfce4/xfconf/xfce-perchannel-xml"
  printf '# ~/.bashrc (essai)\n' | write_text "$ROOT/etc/skel/.bashrc"
  printf '<?xml version="1.0" encoding="UTF-8"?>\n<channel name="xfce4-session" version="1.0">\n  <property name="general" type="empty">\n    <property name="Failsafe" type="empty">\n      <property name="Client0_PerScreen" type="int" value="35"/>\n    </property>\n  </property>\n</channel>\n' \
    | write_text "$ROOT/etc/xdg/xdg-xubuntu/xfce4/xfconf/xfce-perchannel-xml/xfce4-session.xml"
}
installe_x() {
  new_root_x
  put_deb "$ROOT" "$1"
  dpkg_run "$ROOT" -i "/debs/$1"
  [[ "$DPKG_RC" -eq 0 ]] || { ko "installation de $1 : code $DPKG_RC"; tail -15 "$LASTLOG" >&2; }
}

# Choix de l'administrateur : fichiers modifiés et fichiers supprimés.
admin_xdg() {
  local f
  for f in "$XMLD/xfwm4.xml" etc/skel/.config/xfce4/terminal/terminalrc etc/skel/.config/user-dirs.dirs; do
    printf '# modifié par l administrateur\n' | write_text "$ROOT/$f"
  done
  printf '# ~/.bashrc administrateur\n' | write_text "$ROOT/etc/skel/.bashrc"
  w rm -f "$ROOT/$XMLD/xfce4-panel.xml" "$ROOT/$SKELX/xsettings.xml" \
    "$ROOT/etc/xdg/xfce4/terminal/terminalrc" "$ROOT/etc/skel/.config/gtk-3.0/gtk.css" \
    "$ROOT/etc/skel/.config/xfce4/panel/whiskermenu-1.rc" "$ROOT/etc/skel/.config/user-dirs.locale"
  w rm -rf "$ROOT/etc/skel/Bureau"
}

meme_x() {
  local cas=$1 avant=$2 apres
  apres=$(arbo "$ROOT")
  if [[ "$apres" == "$avant" && "$(status "$ROOT")" == *"install ok installed" ]]; then
    note "ok : $cas"
  else
    ko "$cas : /etc/xdg ou /etc/skel modifié, ou paquet non configuré ($(status "$ROOT"))"
    diff <(printf '%s\n' "$avant") <(printf '%s\n' "$apres") >&2 || true
  fi
}

scenario_neuve() {
  local neuf ancien n
  installe_x nouveau_0.2.0.deb
  neuf=$(arbo "$ROOT")
  n=$(printf '%s\n' "$neuf" | grep -c .)
  if r grep -q 'Agentic-Braise' "$ROOT/$XMLD/xfwm4.xml" && r grep -q AGENTIC_PROMPT "$ROOT/etc/skel/.bashrc" \
     && [[ "$(etat "$ROOT" etc/skel/Bureau)" == DOSSIER && "$(status "$ROOT")" == *"install ok installed" ]]; then
    note "ok : première installation : /etc/xdg et /etc/skel posés ($n entrées)"
  else
    ko "première installation : /etc/xdg ou /etc/skel incomplet"
    printf '%s\n' "$neuf" >&2
  fi
  # Même première installation avec l'ancien paquet : mêmes fichiers.
  installe_x ancien_0.2.0.deb
  ancien=$(arbo "$ROOT")
  if [[ "$neuf" == "$ancien" ]]; then
    note "ok : première installation : même /etc/xdg et /etc/skel qu'avec le paquet de 21ee6d2"
  else
    ko "première installation : différence avec 21ee6d2"
    diff <(printf '%s\n' "$ancien") <(printf '%s\n' "$neuf") >&2 || true
  fi
  installe_x nouveau_0.2.0.deb
  avant=$(arbo "$ROOT")
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  meme_x "réinstallation, fichiers Emperor en place conservés" "$avant"
}

scenario_apres() {
  local avant prep op
  for prep in rien admin_xdg; do
    for op in reinstallation mise_a_jour reconfiguration retrait transition; do
      installe_x nouveau_0.2.0.deb
      [[ "$op" == transition ]] && installe_x ancien_0.2.0.deb
      [[ "$prep" == admin_xdg ]] && admin_xdg
      avant=$(arbo "$ROOT")
      case "$op" in
        reinstallation) dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb ;;
        mise_a_jour) put_deb "$ROOT" nouveau_0.2.1.deb; dpkg_run "$ROOT" -i /debs/nouveau_0.2.1.deb ;;
        reconfiguration) dpkg_run "$ROOT" --unpack /debs/nouveau_0.2.0.deb
                         dpkg_run "$ROOT" --configure emperor-themes ;;
        retrait) dpkg_run "$ROOT" --remove emperor-themes
                 dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb ;;
        transition) dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb ;;
      esac
      meme_x "$op ($prep)" "$avant"
    done
  done
}

scenario_echec() {
  # Premier configure en échec : /etc/xdg/xfce4 est un fichier, remis en place
  # avant la relance. La relance est encore une première installation.
  new_root_x
  printf 'pas un dossier\n' | write_text "$ROOT/etc/xdg/xfce4"
  put_deb "$ROOT" nouveau_0.2.0.deb
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  [[ "$(status "$ROOT")" == *"half-configured" ]] || ko "premier configure : état $(status "$ROOT")"
  w rm -f "$ROOT/etc/xdg/xfce4"
  dpkg_run "$ROOT" --configure emperor-themes
  if [[ "$DPKG_RC" -eq 0 ]] && r grep -q 'Agentic-Braise' "$ROOT/$XMLD/xfwm4.xml" && [[ "$(etat "$ROOT" etc/skel/Bureau)" == DOSSIER ]]; then
    note "ok : échec du premier configure puis relance : /etc/xdg et /etc/skel posés"
  else
    ko "échec du premier configure puis relance : code $DPKG_RC, état $(status "$ROOT")"
  fi
}

# Appels directs sans AGENTIC_REGLAGES_XDG : mêmes codes et mêmes effets
# qu'avec les scripts de 21ee6d2, fichiers modifiés ou supprimés compris.
direct_x() {
  local deb=$1 prep=$2 rc1 rc2
  installe_x "$deb"
  [[ "$prep" == admin_xdg ]] && admin_xdg
  in_root "$ROOT" /usr/libexec/agentic-os/apply-braise-theme >"$WORK/dx-braise.log" 2>&1 && rc1=0 || rc1=$?
  in_root "$ROOT" /usr/libexec/agentic-os/apply-pinto-theme / >"$WORK/dx-pinto.log" 2>&1 && rc2=0 || rc2=$?
  printf '%s %s\n%s\n' "$rc1" "$rc2" "$(arbo "$ROOT")"
}
scenario_directs() {
  local prep a n
  for prep in rien admin_xdg; do
    direct_x ancien_0.2.0.deb "$prep" >"$WORK/dx-a"
    direct_x nouveau_0.2.0.deb "$prep" >"$WORK/dx-n"
    a=$(cat "$WORK/dx-a"); n=$(cat "$WORK/dx-n")
    if [[ "$a" == "$n" ]]; then
      note "ok : appels directs ($prep) : codes ${n%%$'\n'*} et mêmes effets qu'à 21ee6d2"
    else
      ko "appels directs ($prep) : différence avec 21ee6d2"
      diff <(printf '%s\n' "$a") <(printf '%s\n' "$n") >&2 || true
    fi
  done
}

# Retire une valeur du thème sans toucher au reste : la réécriture par l'ancien
# paquet devient visible même quand les fichiers sont ceux d'Emperor.
theme_retire() {
  local f
  for f in "$ROOT/$XMLD/xsettings.xml" "$ROOT/etc/xdg/xdg-xubuntu/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml" "$ROOT/$SKELX/xsettings.xml"; do
    if r test -f "$f"; then
      r cat "$f" | sed '/Agentic-Braise/d' | write_text "$f"
    fi
  done
}

scenario_negatif() {
  local avant prep
  for prep in rien admin_xdg; do
    installe_x ancien_0.2.0.deb
    if [[ "$prep" == admin_xdg ]]; then admin_xdg; else theme_retire; fi
    avant=$(arbo "$ROOT")
    dpkg_run "$ROOT" -i /debs/ancien_0.2.0.deb
    if [[ "$(arbo "$ROOT")" != "$avant" ]]; then
      note "ok : cas négatif, ancien paquet, réinstallation ($prep) : /etc/xdg ou /etc/skel réécrit (détecté)"
      diff <(printf '%s\n' "$avant") <(printf '%s\n' "$(arbo "$ROOT")") | sed 's/^/    /' | head -12 || true
    else
      ko "cas négatif, ancien paquet ($prep) : comportement non détecté"
    fi
  done
}

# Seul réglage ajouté exprès à xfce4-desktop.xml depuis 21ee6d2 : pas de
# « Add / Remove Workspace » au clic du milieu. Il est ajouté aussi à l'ancien
# script, pour que toute autre différence fasse toujours échouer l'essai.
ajouter_reglage_voulu() {
  python3 - "$1" <<'PY'
import sys
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
if "show-add-remove-workspaces" not in s:
    fin = """</channel>
EOF
} | ecrire "$XML/xfce4-desktop.xml" xml"""
    if s.count(fin) != 1:
        fin = """</channel>
EOF
} > "$XML/xfce4-desktop.xml\""""
    if s.count(fin) != 1:
        sys.exit("ancien apply-pinto-theme : bloc xfce4-desktop.xml introuvable")
    s = s.replace(fin, """  <property name="windowlist-menu" type="empty">
    <property name="show-add-remove-workspaces" type="bool" value="false"/>
  </property>
""" + fin)
    open(p, "w", encoding="utf-8").write(s)
PY
}

reversion() {
  local stage
  stage=$(mktemp -d "$WORK/stage-XXXX")
  dpkg-deb -R "$1" "$stage"
  sed -i "s/^Version: .*/Version: $2/" "$stage/DEBIAN/control"
  dpkg-deb --root-owner-group --build "$stage" "$3" >/dev/null
  rm -rf "$stage"
}

OLD_SOURCE=""
build_debs() {
  local src=$WORK/src-ancien dst=$WORK/debs-ancien
  mkdir -p "$WORK/debs-nouveau" "$src" "$dst"
  bash "$REPO_ROOT/build/package-emperor.sh" "$WORK/debs-nouveau" >"$WORK/build-nouveau.log" 2>&1
  cp "$WORK/debs-nouveau/emperor-themes_0.2.1_all.deb" "$WORK/nouveau_0.2.1.deb"
  reversion "$WORK/nouveau_0.2.1.deb" 0.2.0 "$WORK/nouveau_0.2.0.deb"
  # 21ee6d2 par git archive si le commit est accessible, sinon sources
  # courantes + copies figées (voir build/essais/reglages-21ee6d2/).
  preparer_sources_anciennes "$src"
  ajouter_reglage_voulu "$src/packaging/emperor-themes/tree/usr/libexec/agentic-os/apply-pinto-theme"
  # agentic-dock.desktop a été ajouté après 21ee6d2. On le pose aussi dans
  # l'ancien paquet, pour que toute autre différence de /etc/xdg échoue encore.
  mkdir -p "$src/packaging/emperor-themes/tree/etc/xdg/autostart"
  cp "$REPO_ROOT/packaging/emperor-themes/tree/etc/xdg/autostart/agentic-dock.desktop" \
    "$src/packaging/emperor-themes/tree/etc/xdg/autostart/agentic-dock.desktop"
  bash "$src/build/package-emperor.sh" "$dst" >"$WORK/build-ancien.log" 2>&1
  cp "$dst/emperor-themes_0.2.0_all.deb" "$WORK/ancien_0.2.0.deb"
}

for c in dpkg-deb git tar awk gzip cmp md5sum stat mktemp python3 find; do
  command -v "$c" >/dev/null || { echo "check-reglages-xdg autotest : commande manquante : $c" >&2; exit 1; }
done

build_debs
note "ancien paquet : $OLD_SOURCE"
new_root
pick_runner "$ROOT"
scenario_neuve
scenario_apres
scenario_echec
scenario_directs
scenario_negatif

if [[ "$bad" -ne 0 ]]; then
  echo "check-reglages-xdg autotest : ÉCHEC" >&2
  exit 1
fi
echo "check-reglages-xdg autotest ok"
