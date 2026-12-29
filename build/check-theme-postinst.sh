#!/usr/bin/env bash
# Contrôle du postinst d'emperor-themes face aux fichiers de configuration
# illisibles : un xfwm4.xml système invalide, vide, ou remplacé par un dossier,
# ne doit plus bloquer apt. Le postinst avertit sur la sortie d'erreur, laisse
# le fichier intact, et le paquet finit « install ok installed ». Les appels
# directs d'apply-braise-theme et d'apply-pinto-theme, sans
# AGENTIC_THEME_TOLERANT, gardent le comportement de 21ee6d2. La construction
# de l'ISO refuse un thème non appliqué (verifier_theme_applique).
# usage : check-theme-postinst.sh --self-test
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

WORK=$(mktemp -d "${CHECK_REGLAGES_TMP:-${TMPDIR:-/tmp}}/check-theme-postinst-XXXXXX")
nettoyer() {
  # Des fichiers installés peuvent être non inscriptibles, et les racines
  # créées par sudo chroot appartiennent à root.
  chmod -R u+rwX "$WORK" 2>/dev/null || sudo -n chmod -R u+rwX "$WORK" 2>/dev/null || true
  rm -rf "$WORK" 2>/dev/null || sudo -n rm -rf "$WORK" 2>/dev/null || true
}
trap nettoyer EXIT
bad=0
note() { echo "check-theme-postinst autotest : $*"; }
ko() { echo "check-theme-postinst autotest : ÉCHEC : $*" >&2; bad=1; }

# Exécution dans une racine : chroot (root), sudo chroot (GitHub Actions),
# sinon bwrap dans un espace de noms utilisateur (même mécanique que check-clavier.sh).
RUNNER=""
pick_runner() {
  local probe=$1
  if [[ "${CHECK_REGLAGES_RUNNER:-}" == bwrap ]]; then
    bwrap --bind "$probe" / --unshare-user --uid 0 --gid 0 /bin/true 2>/dev/null || { echo "check-theme-postinst autotest : bwrap inutilisable" >&2; exit 1; }
    RUNNER=bwrap
  elif [[ $EUID -eq 0 ]] && chroot "$probe" /bin/true 2>/dev/null; then
    RUNNER=chroot
  elif command -v sudo >/dev/null && sudo -n chroot "$probe" /bin/true 2>/dev/null; then
    RUNNER=sudo-chroot
  elif command -v bwrap >/dev/null && bwrap --bind "$probe" / --unshare-user --uid 0 --gid 0 /bin/true 2>/dev/null; then
    RUNNER=bwrap
  else
    echo "check-theme-postinst autotest : ni chroot (root ou sudo) ni bwrap utilisable" >&2
    exit 1
  fi
  note "exécution dans la racine par $RUNNER"
}

in_root() {
  local root=$1; shift
  local -a envs=(PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive)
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
  [[ "$DPKG_RC" -eq 0 ]] || ko "installation de $1 : code $DPKG_RC"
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

scenario_xml() {
  local cas avant apres
  for cas in invalide vide dossier; do
    installe nouveau_0.2.0.deb
    prepare "$cas"
    avant=$(etat "$ROOT" "$XMLD/xfwm4.xml")
    reinstall
    apres=$(etat "$ROOT" "$XMLD/xfwm4.xml")
    if [[ "$DPKG_RC" -eq 0 && "$(status "$ROOT")" == *"install ok installed" && "$avant" == "$apres" ]]; then
      note "ok : xfwm4.xml $cas, réinstallation : code 0, install ok installed, fichier intact ($apres)"
    else
      ko "xfwm4.xml $cas : code $DPKG_RC, état $(status "$ROOT"), avant $avant, après $apres"
    fi
    # Depuis le point 4 (c), une réinstallation ne touche plus /etc/xdg : le
    # fichier illisible n'est pas lu, donc pas d'avertissement. L'avertissement
    # est vérifié à la première installation, plus bas.
    if grep -q "avertissement : /$XMLD/xfwm4.xml" "$LASTLOG"; then
      ko "xfwm4.xml $cas, réinstallation : avertissement inattendu (fichier lu)"
    else
      note "ok : xfwm4.xml $cas, réinstallation : /etc/xdg non touché, pas d'avertissement"
    fi
    if grep -q 'Traceback' "$LASTLOG"; then ko "xfwm4.xml $cas : trace Python dans le journal"; fi
    reste_applique "xfwm4.xml $cas"
  done

  # absent : depuis le point 4 (c), une réinstallation ne recrée pas un fichier
  # supprimé de /etc/xdg.
  installe nouveau_0.2.0.deb
  prepare absent
  reinstall
  if [[ "$DPKG_RC" -eq 0 && "$(status "$ROOT")" == *"install ok installed" && "$(etat "$ROOT" "$XMLD/xfwm4.xml")" == ABSENT ]]; then
    note "ok : xfwm4.xml absent, réinstallation : reste absent (point 4 c), install ok installed"
  else
    ko "xfwm4.xml absent : code $DPKG_RC, état $(status "$ROOT"), fichier $(etat "$ROOT" "$XMLD/xfwm4.xml")"
  fi

  # première installation avec un xfwm4.xml invalide déjà présent
  new_root
  printf '%s' "$INVALIDE" | write_text "$ROOT/$XMLD/xfwm4.xml"
  avant=$(etat "$ROOT" "$XMLD/xfwm4.xml")
  put_deb "$ROOT" nouveau_0.2.0.deb
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  apres=$(etat "$ROOT" "$XMLD/xfwm4.xml")
  if [[ "$DPKG_RC" -eq 0 && "$(status "$ROOT")" == *"install ok installed" && "$avant" == "$apres" ]] \
     && grep -q "avertissement : /$XMLD/xfwm4.xml" "$LASTLOG"; then
    note "ok : première installation avec xfwm4.xml invalide : install ok installed, fichier intact, avertissement avec le chemin : $(grep -m1 'avertissement' "$LASTLOG" | cut -c1-150)"
  else
    ko "première installation, xfwm4.xml invalide : code $DPKG_RC, état $(status "$ROOT"), avant $avant, après $apres, ou avertissement avec le chemin absent"
  fi
  reste_applique "première installation, xfwm4.xml invalide"

  # greeter et plymouthd.conf remplacés par un dossier, première installation
  for cas in greeter-dossier plymouth-dossier; do
    new_root
    prepare "$cas"
    put_deb "$ROOT" nouveau_0.2.0.deb
    dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
    local cible=$GREETER; [[ "$cas" == plymouth-dossier ]] && cible=$PLYCONF
    if [[ "$DPKG_RC" -eq 0 && "$(status "$ROOT")" == *"install ok installed" && "$(etat "$ROOT" "$cible")" == DOSSIER ]] \
       && grep -q "avertissement : /$cible n'est pas un fichier ordinaire" "$LASTLOG"; then
      note "ok : première installation, /$cible est un dossier : install ok installed, dossier laissé, avertissement"
    else
      ko "première installation, $cas : code $DPKG_RC, état $(status "$ROOT"), $cible $(etat "$ROOT" "$cible")"
    fi
  done

  # mise à jour 0.2.0 -> 0.2.1 avec xfwm4.xml invalide
  installe nouveau_0.2.0.deb
  prepare invalide
  avant=$(etat "$ROOT" "$XMLD/xfwm4.xml")
  put_deb "$ROOT" nouveau_0.2.1.deb
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.1.deb
  if [[ "$DPKG_RC" -eq 0 && "$(status "$ROOT")" == "0.2.1 install ok installed" && "$avant" == "$(etat "$ROOT" "$XMLD/xfwm4.xml")" ]]; then
    note "ok : mise à jour 0.2.1 avec xfwm4.xml invalide : install ok installed, fichier intact"
  else
    ko "mise à jour 0.2.1, xfwm4.xml invalide : code $DPKG_RC, état $(status "$ROOT")"
  fi

  # une vraie erreur n'est pas masquée à la première installation :
  # /etc/xdg/xfce4 est un fichier, mkdir échoue. En réinstallation, /etc/xdg
  # n'est plus touché (point 4 c) : le postinst réussit et laisse le fichier.
  new_root
  printf 'pas un dossier\n' | write_text "$ROOT/etc/xdg/xfce4"
  put_deb "$ROOT" nouveau_0.2.0.deb
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  if [[ "$DPKG_RC" -ne 0 && "$(status "$ROOT")" == *"half-configured" ]]; then
    note "ok : vraie erreur à la première installation (/etc/xdg/xfce4 est un fichier) : le postinst échoue toujours (code $DPKG_RC, $(status "$ROOT"))"
  else
    ko "vraie erreur masquée : code $DPKG_RC, état $(status "$ROOT")"
  fi
  installe nouveau_0.2.0.deb
  w rm -rf "$ROOT/etc/xdg/xfce4"
  printf 'pas un dossier\n' | write_text "$ROOT/etc/xdg/xfce4"
  reinstall
  if [[ "$DPKG_RC" -eq 0 && "$(status "$ROOT")" == *"install ok installed" && "$(etat "$ROOT" etc/xdg/xfce4)" != DOSSIER ]]; then
    note "ok : réinstallation, /etc/xdg/xfce4 est un fichier : /etc/xdg non touché, install ok installed, fichier laissé"
  else
    ko "réinstallation, /etc/xdg/xfce4 est un fichier : code $DPKG_RC, état $(status "$ROOT"), xfce4 $(etat "$ROOT" etc/xdg/xfce4)"
  fi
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

# Appels directs sans AGENTIC_THEME_TOLERANT : même code de retour et mêmes
# effets qu'avec les scripts de 21ee6d2.
direct() {
  local deb=$1 cas=$2 rc1 rc2
  installe "$deb"
  prepare "$cas"
  in_root "$ROOT" /usr/libexec/agentic-os/apply-braise-theme >"$WORK/direct-$deb-$cas-braise.log" 2>&1 && rc1=0 || rc1=$?
  in_root "$ROOT" /usr/libexec/agentic-os/apply-pinto-theme / >"$WORK/direct-$deb-$cas-pinto.log" 2>&1 && rc2=0 || rc2=$?
  printf '%s %s\n%s\n' "$rc1" "$rc2" "$(instantane "$ROOT")"
}

scenario_directs() {
  local cas a n
  for cas in rien invalide vide absent dossier greeter-dossier plymouth-dossier; do
    direct ancien_0.2.0.deb "$cas" >"$WORK/direct-a"
    direct nouveau_0.2.0.deb "$cas" >"$WORK/direct-n"
    a=$(cat "$WORK/direct-a"); n=$(cat "$WORK/direct-n")
    if [[ "$a" == "$n" ]]; then
      note "ok : appels directs ($cas) : codes ${n%%$'\n'*} et mêmes effets qu'à 21ee6d2"
    else
      ko "appels directs ($cas) : différence avec 21ee6d2"
      diff <(printf '%s\n' "$a") <(printf '%s\n' "$n") >&2 || true
    fi
  done
}

scenario_negatif() {
  local cas avant
  for cas in invalide vide dossier; do
    installe ancien_0.2.0.deb
    prepare "$cas"
    avant=$(etat "$ROOT" "$XMLD/xfwm4.xml")
    dpkg_run "$ROOT" -i /debs/ancien_0.2.0.deb
    if [[ "$DPKG_RC" -ne 0 && "$(status "$ROOT")" == *"half-configured" ]]; then
      note "ok : cas négatif, ancien paquet, xfwm4.xml $cas : dpkg en échec (code $DPKG_RC, $(status "$ROOT")), fichier $(etat "$ROOT" "$XMLD/xfwm4.xml") (avant $avant)"
    else
      ko "cas négatif, xfwm4.xml $cas : l'ancien paquet n'a pas été rejeté (code $DPKG_RC, $(status "$ROOT"))"
    fi
  done
}

# Garde-fou de construction : verifier_theme_applique de chroot-customize.sh.
scenario_construction() {
  local def cas T rc
  def=$(sed -n '/^verifier_theme_applique() {$/,/^}$/p' "$SCRIPT_DIR/chroot-customize.sh")
  [[ -n "$def" ]] || { ko "verifier_theme_applique absent de chroot-customize.sh"; return; }
  grep -q '^verifier_theme_applique "\$ROOTFS" || exit 1$' "$SCRIPT_DIR/chroot-customize.sh" \
    || ko "verifier_theme_applique n'est pas appelé avec || exit 1 dans chroot-customize.sh"
  installe nouveau_0.2.0.deb
  for cas in bon theme-absent xml-invalide fichier-absent greeter-dossier plymouth-absent; do
    T=$WORK/constr-$cas
    cp -a "$ROOT" "$T" 2>/dev/null || sudo -n cp -a "$ROOT" "$T"
    case "$cas" in
      theme-absent) sed -i 's/Agentic-Braise/Greybird/g' "$T/$XMLD/xfwm4.xml" 2>/dev/null || sudo -n sed -i 's/Agentic-Braise/Greybird/g' "$T/$XMLD/xfwm4.xml" ;;
      xml-invalide) printf '%s' "$INVALIDE" | write_text "$T/$XMLD/xfwm4.xml" ;;
      fichier-absent) w rm -f "$T/$XMLD/xsettings.xml" ;;
      greeter-dossier) w rm -f "$T/$GREETER"; w mkdir -p "$T/$GREETER" ;;
      plymouth-absent) w rm -f "$T/$PLYCONF" ;;
    esac
    rc=0
    bash -c "log() { echo \"LOG \$*\"; }; $def; set -e; verifier_theme_applique \"\$1\" || exit 1; echo suite" _ "$T" >"$WORK/constr-$cas.log" 2>&1 || rc=$?
    if [[ "$cas" == bon ]]; then
      if [[ "$rc" -eq 0 ]]; then note "ok : construction, thème appliqué : accepté"; else ko "construction, bon cas refusé (code $rc)"; cat "$WORK/constr-$cas.log" >&2; fi
    elif [[ "$rc" -ne 0 ]] && ! grep -q '^suite$' "$WORK/constr-$cas.log"; then
      note "ok : construction, $cas : refusé (code $rc), la construction s'arrête : $(grep -m1 'thème' "$WORK/constr-$cas.log" | sed 's#/[^ ]*/constr-#…/constr-#' | cut -c1-140)"
    else
      ko "construction, $cas : non refusé (code $rc)"
    fi
    w rm -rf "$T"
  done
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
  cp "$WORK/debs-nouveau/emperor-themes_0.2.1_all.deb" "$WORK/nouveau_0.2.0.deb"
  reversion "$WORK/nouveau_0.2.0.deb" 0.2.1 "$WORK/nouveau_0.2.1.deb"
  # 21ee6d2 par git archive si le commit est accessible, sinon sources
  # courantes + copies figées (voir build/essais/reglages-21ee6d2/).
  preparer_sources_anciennes "$src"
  ajouter_reglage_voulu "$src/packaging/emperor-themes/tree/usr/libexec/agentic-os/apply-pinto-theme"
  bash "$src/build/package-emperor.sh" "$dst" >"$WORK/build-ancien.log" 2>&1
  cp "$dst/emperor-themes_0.2.0_all.deb" "$WORK/ancien_0.2.0.deb"
}

for c in dpkg-deb git tar awk gzip cmp md5sum stat mktemp python3; do
  command -v "$c" >/dev/null || { echo "check-theme-postinst autotest : commande manquante : $c" >&2; exit 1; }
done

build_debs
note "ancien paquet : $OLD_SOURCE"
new_root
pick_runner "$ROOT"

scenario_xml
scenario_directs
scenario_negatif
scenario_construction

if [[ "$bad" -ne 0 ]]; then
  echo "check-theme-postinst autotest : ÉCHEC" >&2
  exit 1
fi
echo "check-theme-postinst autotest ok"
