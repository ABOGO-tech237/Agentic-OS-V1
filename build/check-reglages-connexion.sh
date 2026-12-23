#!/usr/bin/env bash
# Contrôle écran de connexion / Plymouth (emperor-themes) :
# lightdm-gtk-greeter.conf, plymouthd.conf et l'alternative default.plymouth
# sont posés à la première installation, puis les mises à jour,
# réinstallations, reconfigurations et le passage depuis l'ancien paquet
# respectent l'état trouvé (fichier modifié ou supprimé, choix manuel de
# l'alternative). Les appels directs d'apply-pinto-theme et
# d'apply-braise-theme gardent leur comportement.
# usage : check-reglages-connexion.sh --self-test
# Variables : CHECK_REGLAGES_TMP (dossier des essais, défaut TMPDIR puis /tmp),
#             CHECK_REGLAGES_RUNNER=bwrap (force bwrap).
# Variables : CHECK_REGLAGES_TMP (dossier des essais, défaut TMPDIR puis /tmp),
#             CHECK_REGLAGES_RUNNER=bwrap (force bwrap).
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
OLD_REF=21ee6d2e35f69d5b873f3a8488ef1f0c86055335

if [[ "${1:-}" != --self-test || $# -ne 1 ]]; then
  echo "usage: $0 --self-test" >&2
  exit 2
fi

WORK=$(mktemp -d "${CHECK_REGLAGES_TMP:-${TMPDIR:-/tmp}}/check-reglages-connexion-XXXXXX")
nettoyer() {
  # Des fichiers installés peuvent être non inscriptibles, et les racines
  # créées par sudo chroot appartiennent à root.
  chmod -R u+rwX "$WORK" 2>/dev/null || sudo -n chmod -R u+rwX "$WORK" 2>/dev/null || true
  rm -rf "$WORK" 2>/dev/null || sudo -n rm -rf "$WORK" 2>/dev/null || true
}
trap nettoyer EXIT
bad=0
note() { echo "check-reglages-connexion autotest : $*"; }
ko() { echo "check-reglages-connexion autotest : ÉCHEC : $*" >&2; bad=1; }

# Exécution dans une racine : chroot (root), sudo chroot (GitHub Actions),
# sinon bwrap dans un espace de noms utilisateur (même mécanique que check-clavier.sh).
RUNNER=""
pick_runner() {
  local probe=$1
  if [[ "${CHECK_REGLAGES_RUNNER:-}" == bwrap ]]; then
    bwrap --bind "$probe" / --unshare-user --uid 0 --gid 0 /bin/true 2>/dev/null || { echo "check-reglages-connexion autotest : bwrap inutilisable" >&2; exit 1; }
    RUNNER=bwrap
  elif [[ $EUID -eq 0 ]] && chroot "$probe" /bin/true 2>/dev/null; then
    RUNNER=chroot
  elif command -v sudo >/dev/null && sudo -n chroot "$probe" /bin/true 2>/dev/null; then
    RUNNER=sudo-chroot
  elif command -v bwrap >/dev/null && bwrap --bind "$probe" / --unshare-user --uid 0 --gid 0 /bin/true 2>/dev/null; then
    RUNNER=bwrap
  else
    echo "check-reglages-connexion autotest : ni chroot (root ou sudo) ni bwrap utilisable" >&2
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

# Écriture dans une racine dont dpkg (sudo chroot) a pu créer des dossiers root.
w() { "$@" 2>/dev/null || sudo -n "$@"; }
r() { "$@" 2>/dev/null || sudo -n "$@"; }

# write_text DESTINATION : écrit l'entrée standard dans DESTINATION.
# L'entrée est d'abord copiée dans un fichier temporaire : « tee FICHIER ||
# sudo tee FICHIER » consommait l'entrée lors du premier tee, qui échoue sur un
# fichier appartenant à root, et le second écrivait alors un fichier vide
# (plymouthd.conf vidé, empreinte d41d8cd9, constaté).
WN=0
write_text() {
  local dst=$1 tmp
  WN=$((WN + 1))
  tmp=$WORK/ecriture-$WN
  cat >"$tmp"
  w cp "$tmp" "$dst"
  rm -f "$tmp"
}

PLY=usr/share/plymouth/themes
GREETER=etc/lightdm/lightdm-gtk-greeter.conf
PLYCONF=etc/plymouth/plymouthd.conf

# Système « Xubuntu » minimal : thèmes Plymouth bgrt, spinner et xubuntu-logo,
# alternative default.plymouth en mode automatique (comme le rootfs de
# référence, où xubuntu-logo, priorité 150, est choisi), greeter d'origine.
seed_systeme() {
  local root=$1 t
  w mkdir -p "$root/etc/lightdm" "$root/etc/plymouth" "$root/etc/alternatives" "$root/$PLY"
  for t in bgrt spinner xubuntu-logo; do
    w mkdir -p "$root/$PLY/$t"
    printf '[Plymouth Theme]\nName=%s\n' "$t" | write_text "$root/$PLY/$t/$t.plymouth"
  done
  w ln -sfn /etc/alternatives/default.plymouth "$root/$PLY/default.plymouth"
  printf '[greeter]\nbackground=/usr/share/backgrounds/xfce/xfce-x.svg\ntheme-name=Greybird\n' \
    | write_text "$root/$GREETER"
  in_root "$root" update-alternatives --install /$PLY/default.plymouth default.plymouth /$PLY/bgrt/bgrt.plymouth 110 >/dev/null
  in_root "$root" update-alternatives --install /$PLY/default.plymouth default.plymouth /$PLY/spinner/spinner.plymouth 70 >/dev/null
  in_root "$root" update-alternatives --install /$PLY/default.plymouth default.plymouth /$PLY/xubuntu-logo/xubuntu-logo.plymouth 150 >/dev/null
}

alt_state() {
  local root=$1 mode
  mode=$(r head -n1 "$root/var/lib/dpkg/alternatives/default.plymouth" 2>/dev/null || echo absent)
  echo "$mode $(r readlink "$root/etc/alternatives/default.plymouth" 2>/dev/null || echo absent)"
}

SUIVIS=("$GREETER" "$PLYCONF")

snapshot() {
  local root=$1 f
  for f in "${SUIVIS[@]}"; do
    if r test -L "$root/$f"; then
      echo "$f -> $(r readlink "$root/$f")"
    elif r test -d "$root/$f"; then
      echo "$f DOSSIER"
    elif r test -e "$root/$f"; then
      echo "$f $(r stat -c '%a' "$root/$f") $(r md5sum "$root/$f" | cut -d' ' -f1)"
    else
      echo "$f ABSENT"
    fi
  done
  echo "alternative default.plymouth : $(alt_state "$root")"
}

status() { in_root "$1" dpkg-query -W -f='${Version} ${Status}' emperor-themes 2>/dev/null || true; }

put_deb() { cp "$WORK/$2" "$1/debs/$2"; }

LOGN=0
DPKG_RC=0
dpkg_run() {
  local root=$1; shift
  LOGN=$((LOGN + 1))
  DPKG_RC=0
  in_root "$root" dpkg "$@" >"$WORK/dpkg-$LOGN.log" 2>&1 || DPKG_RC=$?
}

expect_same() {
  local cas=$1 before=$2 after st
  after=$(snapshot "$ROOT")
  st=$(status "$ROOT")
  if [[ "$after" != "$before" ]]; then
    ko "$cas : réglages modifiés"
    diff <(printf '%s\n' "$before") <(printf '%s\n' "$after") >&2 || true
  elif [[ "$st" != *"install ok installed" ]]; then
    ko "$cas : paquet non configuré ($st)"
  else
    note "ok : $cas"
  fi
}

# Valeurs Emperor de l'écran de connexion et de Plymouth.
expect_defauts() {
  local cas=$1 ok=1
  r grep -q '^theme-name=Agentic-Braise$' "$ROOT/$GREETER" 2>/dev/null || ok=0
  r grep -q 'braise-greeter-1920x1080' "$ROOT/$GREETER" 2>/dev/null || ok=0
  r grep -q '^Theme=agentic-braise$' "$ROOT/$PLYCONF" 2>/dev/null || ok=0
  [[ "$(alt_state "$ROOT")" == "manual /$PLY/agentic-braise/agentic-braise.plymouth" ]] || ok=0
  [[ "$(status "$ROOT")" == *"install ok installed" ]] || ok=0
  if [[ $ok -eq 1 ]]; then note "ok : $cas ($(alt_state "$ROOT"))"; else ko "$cas"; snapshot "$ROOT" >&2; fi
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
  cp "$WORK/debs-nouveau/emperor-themes_0.2.0_all.deb" "$WORK/nouveau_0.2.0.deb"
  reversion "$WORK/nouveau_0.2.0.deb" 0.2.1 "$WORK/nouveau_0.2.1.deb"
  if git -C "$REPO_ROOT" cat-file -e "$OLD_REF^{commit}" 2>/dev/null; then
    git -C "$REPO_ROOT" archive "$OLD_REF" build packaging | tar -x -C "$src"
    OLD_SOURCE="git archive ${OLD_REF:0:7}"
  else
    echo "check-reglages-connexion autotest : commit ${OLD_REF:0:7} introuvable (git absent ou historique incomplet)" >&2
    exit 1
  fi
  bash "$src/build/package-emperor.sh" "$dst" >"$WORK/build-ancien.log" 2>&1
  cp "$dst/emperor-themes_0.2.0_all.deb" "$WORK/ancien_0.2.0.deb"
  reversion "$WORK/ancien_0.2.0.deb" 0.2.1 "$WORK/ancien_0.2.1.deb"
}

installe_base() {
  new_root
  seed_systeme "$ROOT"
  put_deb "$ROOT" "$1"
  dpkg_run "$ROOT" -i "/debs/$1"
  [[ "$DPKG_RC" -eq 0 ]] || ko "installation de $1 : code $DPKG_RC"
}

# Choix de l'administrateur : autre greeter, autre thème Plymouth, alternative
# default.plymouth mise en mode manuel sur bgrt.
admin_modifie() {
  printf '[greeter]\nbackground=/home/alice/mon-fond.jpg\ntheme-name=Adwaita\nicon-theme-name=Adwaita\n' \
    | write_text "$ROOT/$GREETER"
  printf '[Daemon]\nTheme=bgrt\nShowDelay=5\n' | write_text "$ROOT/$PLYCONF"
  in_root "$ROOT" update-alternatives --set default.plymouth /$PLY/bgrt/bgrt.plymouth >/dev/null
  # Le contenu de départ de l'administrateur doit être celui voulu, non vide.
  r grep -q '^theme-name=Adwaita$' "$ROOT/$GREETER" || ko "admin_modifie : greeter de départ incorrect ou vide"
  r grep -q '^Theme=bgrt$' "$ROOT/$PLYCONF" || ko "admin_modifie : plymouthd.conf de départ incorrect ou vide ($(r stat -c %s "$ROOT/$PLYCONF" 2>/dev/null || echo absent) octets)"
  [[ "$(alt_state "$ROOT")" == "manual /$PLY/bgrt/bgrt.plymouth" ]] || ko "admin_modifie : alternative de départ $(alt_state "$ROOT")"
}

# Tout fichier suivi présent doit être non vide, sauf cas où l'absence est voulue.
verifie_non_vide() {
  local cas=$1 f
  for f in "$GREETER" "$PLYCONF"; do
    if r test -f "$ROOT/$f" && ! r test -s "$ROOT/$f"; then
      ko "$cas : $f vide alors que ce n'est pas voulu"
    fi
  done
}

# Fichiers supprimés par l'administrateur, alternative en manuel sur spinner.
admin_supprime() {
  w rm -f "$ROOT/$GREETER" "$ROOT/$PLYCONF"
  in_root "$ROOT" update-alternatives --set default.plymouth /$PLY/spinner/spinner.plymouth >/dev/null
}

# python3 en échec : fait échouer le postinst d'emperor-themes.
casse_postinst() {
  w mv "$ROOT/usr/bin/python3" "$ROOT/usr/bin/python3.reel-autotest"
  printf '#!/bin/sh\nexit 1\n' | write_text "$ROOT/usr/bin/python3"
  w chmod 755 "$ROOT/usr/bin/python3"
}
repare_postinst() { w mv -f "$ROOT/usr/bin/python3.reel-autotest" "$ROOT/usr/bin/python3"; }

scenario_installation_neuve() {
  installe_base nouveau_0.2.0.deb
  expect_defauts "installation neuve : greeter Emperor, plymouthd.conf Emperor, alternative agentic-braise en manuel"
}

scenario_mises_a_jour() {
  local before d
  for d in admin_modifie admin_supprime; do
    installe_base nouveau_0.2.0.deb; $d
    put_deb "$ROOT" nouveau_0.2.1.deb; before=$(snapshot "$ROOT")
    dpkg_run "$ROOT" -i /debs/nouveau_0.2.1.deb
    expect_same "mise à jour 0.2.0 -> 0.2.1, choix admin ($d)" "$before"

    installe_base nouveau_0.2.0.deb; $d; before=$(snapshot "$ROOT")
    dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
    expect_same "réinstallation 0.2.0 -> 0.2.0, choix admin ($d)" "$before"

    installe_base nouveau_0.2.0.deb; $d; before=$(snapshot "$ROOT")
    dpkg_run "$ROOT" --unpack /debs/nouveau_0.2.0.deb
    dpkg_run "$ROOT" --configure emperor-themes
    expect_same "reconfiguration (unpack + configure), choix admin ($d)" "$before"

    installe_base nouveau_0.2.0.deb; $d; before=$(snapshot "$ROOT")
    dpkg_run "$ROOT" --remove emperor-themes
    dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
    expect_same "retrait sans purge puis réinstallation, choix admin ($d)" "$before"
  done

  # Alternative en mode automatique choisie par l'admin : --install seul ne la
  # passe pas en manuel.
  installe_base nouveau_0.2.0.deb
  in_root "$ROOT" update-alternatives --auto default.plymouth >/dev/null
  before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  expect_same "réinstallation, alternative remise en automatique par l'admin" "$before"

  # Valeurs Emperor laissées telles quelles.
  installe_base nouveau_0.2.0.deb; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  expect_same "réinstallation, valeurs Emperor en place conservées" "$before"
}

scenario_transition() {
  local before d v
  for d in admin_modifie admin_supprime; do
    for v in 0.2.0 0.2.1; do
      installe_base ancien_0.2.0.deb; $d
      put_deb "$ROOT" "nouveau_$v.deb"; before=$(snapshot "$ROOT")
      dpkg_run "$ROOT" -i "/debs/nouveau_$v.deb"
      expect_same "ancien 0.2.0 -> nouveau $v, choix admin ($d)" "$before"
    done
  done
}

scenario_echec_premier_configure() {
  new_root; seed_systeme "$ROOT"; casse_postinst
  put_deb "$ROOT" nouveau_0.2.0.deb
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  [[ "$DPKG_RC" -ne 0 ]] || ko "échec du premier configure non provoqué"
  [[ "$(status "$ROOT")" == *"half-configured" ]] || ko "premier configure : état attendu half-configured, obtenu $(status "$ROOT")"
  note "échec provoqué du premier configure : code $DPKG_RC, $(status "$ROOT")"
  repare_postinst
  dpkg_run "$ROOT" --configure emperor-themes
  [[ "$DPKG_RC" -eq 0 ]] || ko "relance du premier configure : code $DPKG_RC"
  expect_defauts "échec du premier configure puis relance : valeurs Emperor posées"

  new_root; seed_systeme "$ROOT"; casse_postinst
  put_deb "$ROOT" nouveau_0.2.0.deb; put_deb "$ROOT" nouveau_0.2.1.deb
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  [[ "$(status "$ROOT")" == *"half-configured" ]] || ko "premier configure (puis 0.2.1) : état $(status "$ROOT")"
  repare_postinst
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.1.deb
  expect_defauts "échec du premier configure puis installation de 0.2.1 : valeurs Emperor posées"
}

# Appels directs : sans variable, apply-pinto-theme réécrit toujours le greeter
# et plymouthd.conf ; apply-braise-theme aussi le greeter.
scenario_appels_directs() {
  installe_base nouveau_0.2.0.deb; admin_modifie
  in_root "$ROOT" /usr/libexec/agentic-os/apply-pinto-theme / >"$WORK/direct-pinto.log" 2>&1 \
    || ko "appel direct apply-pinto-theme : échec"
  if r grep -q '^theme-name=Agentic-Braise$' "$ROOT/$GREETER" && r grep -q '^Theme=agentic-braise$' "$ROOT/$PLYCONF"; then
    note "ok : appel direct apply-pinto-theme : greeter et plymouthd.conf réécrits comme avant"
  else
    ko "appel direct apply-pinto-theme : comportement changé"
  fi
  admin_modifie
  in_root "$ROOT" /usr/libexec/agentic-os/apply-braise-theme >"$WORK/direct-braise.log" 2>&1 \
    || ko "appel direct apply-braise-theme : échec"
  if r grep -q '^theme-name=Agentic-Braise$' "$ROOT/$GREETER"; then
    note "ok : appel direct apply-braise-theme : greeter réécrit comme avant"
  else
    ko "appel direct apply-braise-theme : comportement changé"
  fi
}

# Cas négatif : l'ancien code (21ee6d2) doit être détecté.
scenario_negatif() {
  local before
  # Pour chaque élément : l'état de départ, puis l'état après l'ancien paquet.
  # On exige que CHACUN des trois ait changé.
  negatif_un() {
    local cas=$1 avant=$2 apres=$3
    local -a noms=("$GREETER" "$PLYCONF" "alternative default.plymouth")
    local k b a
    for k in 0 1 2; do
      b=$(printf '%s\n' "$avant" | grep -F -- "${noms[$k]}" || true)
      a=$(printf '%s\n' "$apres" | grep -F -- "${noms[$k]}" || true)
      if [[ "$b" != "$a" ]]; then
        note "ok : cas négatif, $cas : ${noms[$k]} écrasé par l'ancien paquet"
        printf '    avant : %s\n    après : %s\n' "$b" "$a"
      else
        ko "cas négatif, $cas : ${noms[$k]} NON écrasé par l'ancien paquet ($b)"
      fi
    done
    [[ "$(status "$ROOT")" == *"install ok installed" ]] || ko "cas négatif, $cas : état $(status "$ROOT")"
  }

  installe_base ancien_0.2.0.deb; admin_modifie; verifie_non_vide "négatif, fichiers modifiés"
  before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" -i /debs/ancien_0.2.0.deb
  negatif_un "réinstallation, fichiers modifiés" "$before" "$(snapshot "$ROOT")"

  installe_base ancien_0.2.0.deb; admin_modifie; verifie_non_vide "négatif, mise à jour"
  put_deb "$ROOT" ancien_0.2.1.deb; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" -i /debs/ancien_0.2.1.deb
  negatif_un "mise à jour 0.2.0 -> 0.2.1, fichiers modifiés" "$before" "$(snapshot "$ROOT")"

  # Fichiers supprimés : l'ancien paquet les recrée ; l'alternative spinner est remplacée.
  installe_base ancien_0.2.0.deb; admin_supprime; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" -i /debs/ancien_0.2.0.deb
  negatif_un "réinstallation, fichiers supprimés" "$before" "$(snapshot "$ROOT")"
}

for c in dpkg-deb git tar awk md5sum stat mktemp python3; do
  command -v "$c" >/dev/null || { echo "check-reglages-connexion autotest : commande manquante : $c" >&2; exit 1; }
done

build_debs
note "ancien paquet : $OLD_SOURCE"
new_root
pick_runner "$ROOT"

scenario_installation_neuve
scenario_mises_a_jour
scenario_transition
scenario_echec_premier_configure
scenario_appels_directs
scenario_negatif

if [[ "$bad" -ne 0 ]]; then
  echo "check-reglages-connexion autotest : ÉCHEC" >&2
  exit 1
fi
echo "check-reglages-connexion autotest ok"
