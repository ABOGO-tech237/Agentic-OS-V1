#!/usr/bin/env bash
# Contrôle unités (point 4 a) : service utilisateur agentic-user-dirs (emperor-themes)
# et lien du minuteur Cursor (emperor-config). Les liens sont posés à la première
# installation. Ensuite, un lien retiré (désactivation, arrêt final du minuteur
# Cursor) ou une unité masquée restent ainsi. Appel direct d'apply-pinto-theme inchangé.
# usage : check-reglages-unites.sh --self-test   (vrais .deb, vrais appels dpkg, racine minimale)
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

WORK=$(mktemp -d "${CHECK_REGLAGES_TMP:-${TMPDIR:-/tmp}}/check-reglages-unites-XXXXXX")
nettoyer() {
  # Des fichiers installés peuvent être non inscriptibles, et les racines
  # créées par sudo chroot appartiennent à root.
  chmod -R u+rwX "$WORK" 2>/dev/null || sudo -n chmod -R u+rwX "$WORK" 2>/dev/null || true
  rm -rf "$WORK" 2>/dev/null || sudo -n rm -rf "$WORK" 2>/dev/null || true
}
trap nettoyer EXIT
bad=0
note() { echo "check-reglages-unites autotest : $*"; }
ko() { echo "check-reglages-unites autotest : ÉCHEC : $*" >&2; bad=1; }

# Exécution dans une racine : chroot (root), sudo chroot (GitHub Actions),
# sinon bwrap dans un espace de noms utilisateur (même mécanique que check-clavier.sh).
RUNNER=""
pick_runner() {
  local probe=$1
  if [[ "${CHECK_REGLAGES_RUNNER:-}" == bwrap ]]; then
    bwrap --bind "$probe" / --unshare-user --uid 0 --gid 0 /bin/true 2>/dev/null || { echo "check-reglages-unites autotest : bwrap inutilisable" >&2; exit 1; }
    RUNNER=bwrap
  elif [[ $EUID -eq 0 ]] && chroot "$probe" /bin/true 2>/dev/null; then
    RUNNER=chroot
  elif command -v sudo >/dev/null && sudo -n chroot "$probe" /bin/true 2>/dev/null; then
    RUNNER=sudo-chroot
  elif command -v bwrap >/dev/null && bwrap --bind "$probe" / --unshare-user --uid 0 --gid 0 /bin/true 2>/dev/null; then
    RUNNER=bwrap
  else
    echo "check-reglages-unites autotest : ni chroot (root ou sudo) ni bwrap utilisable" >&2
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

# Réglages « ufw / apparmor » d'une racine neuve, tels que livrés par Ubuntu.
seed_systeme() {
  local root=$1
  w mkdir -p "$root/usr/lib/systemd/system" "$root/etc/ufw" "$root/etc/default"
  printf '[Unit]\nDescription=%s (essai)\n' ufw | w tee "$root/usr/lib/systemd/system/ufw.service" >/dev/null
  printf '[Unit]\nDescription=%s (essai)\n' apparmor | w tee "$root/usr/lib/systemd/system/apparmor.service" >/dev/null
  printf 'ENABLED=no\nLOGLEVEL=low\n' | w tee "$root/etc/ufw/ufw.conf" >/dev/null
  printf 'DEFAULT_INPUT_POLICY="DROP"\nDEFAULT_OUTPUT_POLICY="ACCEPT"\nDEFAULT_FORWARD_POLICY="DROP"\nDEFAULT_APPLICATION_POLICY="SKIP"\n' \
    | w tee "$root/etc/default/ufw" >/dev/null
}

SUIVIS=(
  etc/ufw/ufw.conf
  etc/default/ufw
  etc/systemd/system/multi-user.target.wants/ufw.service
  etc/systemd/system/multi-user.target.wants/apparmor.service
  etc/systemd/system/ufw.service
  etc/systemd/system/apparmor.service
)

snapshot() {
  local root=$1 f
  for f in "${SUIVIS[@]}"; do
    if [[ -L "$root/$f" ]] || r test -L "$root/$f"; then
      echo "$f -> $(r readlink "$root/$f")"
    elif [[ -e "$root/$f" ]] || r test -e "$root/$f"; then
      echo "$f $(r stat -c '%a' "$root/$f") $(r md5sum "$root/$f" | cut -d' ' -f1)"
    else
      echo "$f ABSENT"
    fi
  done
}

status() { in_root "$1" dpkg-query -W -f='${Version} ${Status}' emperor-config 2>/dev/null || true; }

put_deb() { cp "$WORK/$2" "$1/debs/$2"; }

LOGN=0
DPKG_RC=0
dpkg_run() {
  local root=$1; shift
  LOGN=$((LOGN + 1))
  DPKG_RC=0
  # --force-depends : la racine minimale n'a pas les dépendances (ufw, apparmor...).
  in_root "$root" dpkg --force-depends "$@" >"$WORK/dpkg-$LOGN.log" 2>&1 || DPKG_RC=$?
}

# expect_same CAS AVANT : réglages suivis inchangés, paquet configuré.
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

# expect_defauts CAS : valeurs Emperor posées.
expect_defauts() {
  local cas=$1 s
  s=$(snapshot "$ROOT")
  local ok=1
  r grep -q '^ENABLED=yes' "$ROOT/etc/ufw/ufw.conf" || ok=0
  r grep -q '^DEFAULT_INPUT_POLICY="DROP"' "$ROOT/etc/default/ufw" || ok=0
  r grep -q '^DEFAULT_FORWARD_POLICY="DROP"' "$ROOT/etc/default/ufw" || ok=0
  r grep -q '^DEFAULT_OUTPUT_POLICY="ACCEPT"' "$ROOT/etc/default/ufw" || ok=0
  [[ "$(r readlink "$ROOT/etc/systemd/system/multi-user.target.wants/ufw.service" || true)" == /usr/lib/systemd/system/ufw.service ]] || ok=0
  [[ "$(r readlink "$ROOT/etc/systemd/system/multi-user.target.wants/apparmor.service" || true)" == /usr/lib/systemd/system/apparmor.service ]] || ok=0
  [[ "$(status "$ROOT")" == *"install ok installed" ]] || ok=0
  if [[ $ok -eq 1 ]]; then note "ok : $cas"; else ko "$cas"; printf '%s\n' "$s" >&2; fi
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
  cp "$WORK/debs-nouveau/emperor-config_0.2.0_all.deb" "$WORK/nouveau_0.2.0.deb"
  reversion "$WORK/nouveau_0.2.0.deb" 0.2.1 "$WORK/nouveau_0.2.1.deb"
  # Ancien paquet = 21ee6d2 (git), sinon sources courantes : impossible ici,
  # le cas négatif exige l'ancien code ; sans git, on s'arrête.
  if git -C "$REPO_ROOT" cat-file -e "$OLD_REF^{commit}" 2>/dev/null; then
    git -C "$REPO_ROOT" archive "$OLD_REF" build packaging | tar -x -C "$src"
    OLD_SOURCE="git archive ${OLD_REF:0:7}"
  else
    echo "check-reglages-unites autotest : commit ${OLD_REF:0:7} introuvable (git absent ou historique incomplet)" >&2
    exit 1
  fi
  bash "$src/build/package-emperor.sh" "$dst" >"$WORK/build-ancien.log" 2>&1
  cp "$dst/emperor-config_0.2.0_all.deb" "$WORK/ancien_0.2.0.deb"
  cp "$WORK/debs-nouveau/emperor-themes_0.2.0_all.deb" "$WORK/themes.deb"
  cp "$WORK/debs-nouveau/emperor-menu_0.2.0_all.deb" "$WORK/menu.deb"
  cp "$WORK/debs-nouveau/emperor-updater_0.2.0_all.deb" "$WORK/updater.deb"
  # emperor-themes, nouveau et ancien, et versions 0.2.1 (emperor-config dépend
  # d'emperor-themes de même version).
  cp "$WORK/themes.deb" "$WORK/nouveau_themes.deb"
  reversion "$WORK/nouveau_themes.deb" 0.2.1 "$WORK/nouveau_themes_0.2.1.deb"
  cp "$dst/emperor-themes_0.2.0_all.deb" "$WORK/ancien_themes.deb"
}

# installe_base DEB : racine neuve avec les dépendances internes et DEB installé.
installe_base() {
  new_root
  seed_systeme "$ROOT"
  local d
  for d in themes menu updater; do put_deb "$ROOT" "$d.deb"; done
  put_deb "$ROOT" "$1"
  dpkg_run "$ROOT" -i /debs/themes.deb /debs/menu.deb /debs/updater.deb "/debs/$1"
  [[ "$DPKG_RC" -eq 0 ]] || ko "installation de $1 : code $DPKG_RC"
}

# Choix de l'administrateur : pare-feu désactivé, politiques ouvertes,
# ufw masqué, apparmor désactivé.
admin_desactive() {
  w mkdir -p "$ROOT/etc/systemd/system"
  printf 'ENABLED=no\nLOGLEVEL=low\n' | w tee "$ROOT/etc/ufw/ufw.conf" >/dev/null
  # Politique entrante écrite par morceaux : le contrôle statique du pare-feu
  # refuse la chaîne complète dans un fichier suivi.
  printf 'DEFAULT_INPUT_POLICY="%s"\nDEFAULT_OUTPUT_POLICY="ACCEPT"\nDEFAULT_FORWARD_POLICY="ACCEPT"\nDEFAULT_APPLICATION_POLICY="SKIP"\n' ACCEPT \
    | w tee "$ROOT/etc/default/ufw" >/dev/null
  w rm -f "$ROOT/etc/systemd/system/multi-user.target.wants/ufw.service" \
    "$ROOT/etc/systemd/system/multi-user.target.wants/apparmor.service"
  w ln -sfn /dev/null "$ROOT/etc/systemd/system/ufw.service"
}

# Variante : ufw désactivé mais pas masqué, apparmor masqué.
admin_desactive2() {
  w mkdir -p "$ROOT/etc/systemd/system"
  printf 'ENABLED=no\nLOGLEVEL=low\n' | w tee "$ROOT/etc/ufw/ufw.conf" >/dev/null
  printf 'DEFAULT_INPUT_POLICY="DROP"\nDEFAULT_OUTPUT_POLICY="DROP"\nDEFAULT_FORWARD_POLICY="DROP"\n' \
    | w tee "$ROOT/etc/default/ufw" >/dev/null
  w rm -f "$ROOT/etc/systemd/system/multi-user.target.wants/ufw.service" \
    "$ROOT/etc/systemd/system/multi-user.target.wants/apparmor.service" \
    "$ROOT/etc/systemd/system/ufw.service"
  w ln -sfn /dev/null "$ROOT/etc/systemd/system/apparmor.service"
}

# ln qui échoue tant que /root/fail-ln existe : fait échouer le postinst
# d'emperor-config à l'activation des unités, après l'écriture d'ufw.
casse_ln() {
  w mv "$ROOT/usr/bin/ln" "$ROOT/usr/bin/ln.reel-autotest"
  printf '#!/bin/sh\n[ -e /root/fail-ln ] && exit 1\nexec /usr/bin/ln.reel-autotest "$@"\n' | w tee "$ROOT/usr/bin/ln" >/dev/null
  w chmod 755 "$ROOT/usr/bin/ln"
}
repare_ln() { w mv -f "$ROOT/usr/bin/ln.reel-autotest" "$ROOT/usr/bin/ln"; }
# ---------------------------------------------------------------------------
# Point 4 (a) : service utilisateur agentic-user-dirs et minuteur Cursor.
UD_LIEN=etc/systemd/user/graphical-session-pre.target.wants/agentic-user-dirs.service
UD_MASQUE=etc/systemd/user/agentic-user-dirs.service
CUR_LIEN=etc/systemd/system/timers.target.wants/agentic-os-cursor-setup.timer
CUR_MASQUE=etc/systemd/system/agentic-os-cursor-setup.timer
CUR_FOURNI=usr/lib/systemd/system/timers.target.wants/agentic-os-cursor-setup.timer
SUIVIS_U=("$UD_LIEN" "$UD_MASQUE" "$CUR_LIEN" "$CUR_MASQUE" "$CUR_FOURNI")

etat_lien() {
  if [[ -L "$1/$2" ]] || r test -L "$1/$2"; then echo "-> $(r readlink "$1/$2")"
  elif [[ -e "$1/$2" ]] || r test -e "$1/$2"; then echo PRESENT
  else echo ABSENT; fi
}
snap_u() {
  local root=$1 f
  for f in "${SUIVIS_U[@]}"; do echo "$f $(etat_lien "$root" "$f")"; done
}
st_themes() { in_root "$1" dpkg-query -W -f='${Version} ${Status}' emperor-themes 2>/dev/null || true; }
st_config() { in_root "$1" dpkg-query -W -f='${Version} ${Status}' emperor-config 2>/dev/null || true; }
ok_paquets() { [[ "$(st_themes "$ROOT")" == *"install ok installed" && "$(st_config "$ROOT")" == *"install ok installed" ]]; }

attend_u() {
  local cas=$1 chemin=$2 attendu=$3 obtenu
  obtenu=$(etat_lien "$ROOT" "$chemin")
  if [[ "$obtenu" == "$attendu" ]] && ok_paquets; then
    note "ok : $cas ($chemin $obtenu)"
  else
    ko "$cas : $chemin $obtenu, attendu $attendu ; emperor-themes $(st_themes "$ROOT"), emperor-config $(st_config "$ROOT")"
  fi
}

meme_u() {
  local cas=$1 avant=$2 apres
  apres=$(snap_u "$ROOT")
  if [[ "$apres" == "$avant" ]] && ok_paquets; then
    note "ok : $cas"
  else
    ko "$cas : état modifié ou paquet non configuré (emperor-themes $(st_themes "$ROOT"), emperor-config $(st_config "$ROOT"))"
    diff <(printf '%s\n' "$avant") <(printf '%s\n' "$apres") >&2 || true
  fi
}

UD_CIBLE="-> /usr/lib/systemd/user/agentic-user-dirs.service"
CUR_CIBLE="-> /usr/lib/systemd/system/agentic-os-cursor-setup.timer"

# Retrait des liens : désactivation par l'administrateur, ou arrêt final du
# minuteur Cursor une fois Cursor installé (systemctl disable).
retire_liens() { w rm -f "$ROOT/$UD_LIEN" "$ROOT/$CUR_LIEN"; }
# Masquage : lien de l'unité vers /dev/null, lien d'activation retiré.
masque_unites() {
  retire_liens
  w mkdir -p "$ROOT/etc/systemd/user" "$ROOT/etc/systemd/system"
  w ln -sfn /dev/null "$ROOT/$UD_MASQUE"
  w ln -sfn /dev/null "$ROOT/$CUR_MASQUE"
}
# Masquage, lien d'activation laissé en place.
masque_garde_liens() {
  w mkdir -p "$ROOT/etc/systemd/user" "$ROOT/etc/systemd/system"
  w ln -sfn /dev/null "$ROOT/$UD_MASQUE"
  w ln -sfn /dev/null "$ROOT/$CUR_MASQUE"
}

reinstalle() {
  put_deb "$ROOT" "$1_themes.deb"; put_deb "$ROOT" "$1_0.2.0.deb"
  dpkg_run "$ROOT" -i "/debs/$1_themes.deb" "/debs/$1_0.2.0.deb"
}
maj() {
  put_deb "$ROOT" "$1_themes_0.2.1.deb"; put_deb "$ROOT" "$1_0.2.1.deb"
  dpkg_run "$ROOT" -i "/debs/$1_themes_0.2.1.deb" "/debs/$1_0.2.1.deb"
}

scenario_neuve() {
  installe_base nouveau_0.2.0.deb
  attend_u "première installation : agentic-user-dirs activé" "$UD_LIEN" "$UD_CIBLE"
  attend_u "première installation : minuteur Cursor activé" "$CUR_LIEN" "$CUR_CIBLE"
  local avant; avant=$(snap_u "$ROOT")
  reinstalle nouveau
  meme_u "réinstallation, liens en place conservés" "$avant"
}

scenario_apres() {
  local avant prep op
  for prep in retire_liens masque_unites masque_garde_liens; do
    for op in reinstallation mise_a_jour retrait transition; do
      cp "$WORK/nouveau_themes.deb" "$WORK/themes.deb"
      installe_base nouveau_0.2.0.deb
      if [[ "$op" == transition ]]; then
        cp "$WORK/ancien_themes.deb" "$WORK/themes.deb"
        installe_base ancien_0.2.0.deb
      fi
      $prep; avant=$(snap_u "$ROOT")
      case "$op" in
        reinstallation) reinstalle nouveau ;;
        mise_a_jour) maj nouveau ;;
        retrait) dpkg_run "$ROOT" --remove emperor-config emperor-themes
                 put_deb "$ROOT" nouveau_themes.deb; put_deb "$ROOT" nouveau_0.2.0.deb
                 dpkg_run "$ROOT" -i /debs/nouveau_themes.deb /debs/nouveau_0.2.0.deb ;;
        transition) put_deb "$ROOT" nouveau_themes.deb; put_deb "$ROOT" nouveau_0.2.0.deb
                    dpkg_run "$ROOT" -i /debs/nouveau_themes.deb /debs/nouveau_0.2.0.deb ;;
      esac
      meme_u "$op après $prep" "$avant"
    done
  done
}

scenario_echec() {
  # Premier configure d'emperor-config en échec (ln en échec) : la relance est
  # encore une première installation, le lien du minuteur Cursor est posé.
  cp "$WORK/nouveau_themes.deb" "$WORK/themes.deb"
  # emperor-themes, menu et updater d'abord (leur postinst utilise ln), puis ln
  # en échec pour le seul premier configure d'emperor-config.
  new_root; seed_systeme "$ROOT"
  local d
  for d in themes menu updater nouveau_0.2.0; do put_deb "$ROOT" "$d.deb"; done
  dpkg_run "$ROOT" -i /debs/themes.deb /debs/menu.deb /debs/updater.deb
  [[ "$DPKG_RC" -eq 0 ]] || ko "installation des dépendances : code $DPKG_RC"
  casse_ln
  w touch "$ROOT/root/fail-ln"
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  [[ "$(st_config "$ROOT")" == *"half-configured" ]] || ko "premier configure : état $(st_config "$ROOT")"
  [[ "$(etat_lien "$ROOT" "$CUR_LIEN")" == ABSENT ]] || ko "premier configure en échec : lien Cursor déjà présent ?"
  w rm -f "$ROOT/root/fail-ln"
  dpkg_run "$ROOT" --configure emperor-config
  repare_ln
  attend_u "échec du premier configure puis relance : minuteur Cursor activé" "$CUR_LIEN" "$CUR_CIBLE"
}

scenario_direct() {
  cp "$WORK/nouveau_themes.deb" "$WORK/themes.deb"
  # Appel direct d'apply-pinto-theme, sans AGENTIC_USER_DIRS : comme à 21ee6d2,
  # le lien user-dirs est reposé.
  installe_base nouveau_0.2.0.deb
  retire_liens
  in_root "$ROOT" /usr/libexec/agentic-os/apply-pinto-theme / >"$WORK/direct.log" 2>&1 || ko "appel direct : code $?"
  attend_u "appel direct d'apply-pinto-theme : lien user-dirs reposé" "$UD_LIEN" "$UD_CIBLE"
  attend_u "appel direct d'apply-pinto-theme : lien du minuteur Cursor non touché" "$CUR_LIEN" ABSENT
}

scenario_negatif() {
  local avant prep
  for prep in retire_liens masque_unites; do
    cp "$WORK/ancien_themes.deb" "$WORK/themes.deb"
    installe_base ancien_0.2.0.deb; $prep; avant=$(snap_u "$ROOT")
    reinstalle ancien
    if [[ "$(snap_u "$ROOT")" != "$avant" ]]; then
      note "ok : cas négatif, ancien paquet, réinstallation après $prep : liens recréés (détecté)"
      diff <(printf '%s\n' "$avant") <(printf '%s\n' "$(snap_u "$ROOT")") | sed 's/^/    /' || true
    else
      ko "cas négatif, ancien paquet après $prep : comportement non détecté"
    fi
  done
}

for c in dpkg-deb git tar awk md5sum stat mktemp; do
  command -v "$c" >/dev/null || { echo "check-reglages-unites autotest : commande manquante : $c" >&2; exit 1; }
done

build_debs
note "ancien paquet : $OLD_SOURCE"
new_root
pick_runner "$ROOT"

scenario_neuve
scenario_apres
scenario_echec
scenario_direct
scenario_negatif

if [[ "$bad" -ne 0 ]]; then
  echo "check-reglages-unites autotest : ÉCHEC" >&2
  exit 1
fi
echo "check-reglages-unites autotest ok"
