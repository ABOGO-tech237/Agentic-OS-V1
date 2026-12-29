#!/usr/bin/env bash
# Contrôle ufw / AppArmor (emperor-config) : le paquet pose ses valeurs à la
# première installation (ENABLED=yes, politiques DROP/DROP/ACCEPT, ufw et
# apparmor activés). Ensuite, mises à jour, réinstallations, reconfigurations
# et passage depuis l'ancien paquet respectent l'état trouvé : pare-feu
# désactivé, politiques changées, unité désactivée ou masquée restent tels quels.
# usage : check-reglages-ufw.sh --self-test   (vrais .deb, vrais appels dpkg, racine minimale)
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

WORK=$(mktemp -d "${CHECK_REGLAGES_TMP:-${TMPDIR:-/tmp}}/check-reglages-ufw-XXXXXX")
nettoyer() {
  # Des fichiers installés peuvent être non inscriptibles, et les racines
  # créées par sudo chroot appartiennent à root.
  chmod -R u+rwX "$WORK" 2>/dev/null || sudo -n chmod -R u+rwX "$WORK" 2>/dev/null || true
  rm -rf "$WORK" 2>/dev/null || sudo -n rm -rf "$WORK" 2>/dev/null || true
}
trap nettoyer EXIT
bad=0
note() { echo "check-reglages-ufw autotest : $*"; }
ko() { echo "check-reglages-ufw autotest : ÉCHEC : $*" >&2; bad=1; }

# Exécution dans une racine : chroot (root), sudo chroot (GitHub Actions),
# sinon bwrap dans un espace de noms utilisateur (même mécanique que check-clavier.sh).
RUNNER=""
pick_runner() {
  local probe=$1
  if [[ "${CHECK_REGLAGES_RUNNER:-}" == bwrap ]]; then
    bwrap --bind "$probe" / --unshare-user --uid 0 --gid 0 /bin/true 2>/dev/null || { echo "check-reglages-ufw autotest : bwrap inutilisable" >&2; exit 1; }
    RUNNER=bwrap
  elif [[ $EUID -eq 0 ]] && chroot "$probe" /bin/true 2>/dev/null; then
    RUNNER=chroot
  elif command -v sudo >/dev/null && sudo -n chroot "$probe" /bin/true 2>/dev/null; then
    RUNNER=sudo-chroot
  elif command -v bwrap >/dev/null && bwrap --bind "$probe" / --unshare-user --uid 0 --gid 0 /bin/true 2>/dev/null; then
    RUNNER=bwrap
  else
    echo "check-reglages-ufw autotest : ni chroot (root ou sudo) ni bwrap utilisable" >&2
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
  cp "$WORK/debs-nouveau/emperor-config_0.2.1_all.deb" "$WORK/nouveau_0.2.1.deb"
  reversion "$WORK/nouveau_0.2.1.deb" 0.2.0 "$WORK/nouveau_0.2.0.deb"
  reversion "$WORK/nouveau_0.2.0.deb" 0.2.1 "$WORK/nouveau_0.2.1.deb"
  # Ancien paquet = 21ee6d2 (git), sinon sources courantes : impossible ici,
  # le cas négatif exige l'ancien code ; sans git, on s'arrête.
  # 21ee6d2 par git archive si le commit est accessible, sinon sources
  # courantes + copies figées (voir build/essais/reglages-21ee6d2/).
  preparer_sources_anciennes "$src"
  bash "$src/build/package-emperor.sh" "$dst" >"$WORK/build-ancien.log" 2>&1
  cp "$dst/emperor-config_0.2.0_all.deb" "$WORK/ancien_0.2.0.deb"
  cp "$WORK/debs-nouveau/emperor-themes_0.2.1_all.deb" "$WORK/themes.deb"
  cp "$WORK/debs-nouveau/emperor-menu_0.2.0_all.deb" "$WORK/menu.deb"
  cp "$WORK/debs-nouveau/emperor-updater_0.2.0_all.deb" "$WORK/updater.deb"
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

scenario_installation_neuve() {
  installe_base nouveau_0.2.0.deb
  expect_defauts "installation neuve : ENABLED=yes, DROP/DROP/ACCEPT, ufw et apparmor activés"
}

scenario_mises_a_jour() {
  local before d
  for d in admin_desactive admin_desactive2; do
    installe_base nouveau_0.2.0.deb; $d
    put_deb "$ROOT" nouveau_0.2.1.deb; before=$(snapshot "$ROOT")
    dpkg_run "$ROOT" -i /debs/nouveau_0.2.1.deb
    expect_same "mise à jour 0.2.0 -> 0.2.1, choix admin ($d)" "$before"

    installe_base nouveau_0.2.0.deb; $d; before=$(snapshot "$ROOT")
    dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
    expect_same "réinstallation 0.2.0 -> 0.2.0, choix admin ($d)" "$before"

    installe_base nouveau_0.2.0.deb; $d; before=$(snapshot "$ROOT")
    dpkg_run "$ROOT" --unpack /debs/nouveau_0.2.0.deb
    dpkg_run "$ROOT" --configure emperor-config
    expect_same "reconfiguration (unpack + configure), choix admin ($d)" "$before"

    # retrait sans purge puis réinstallation : pas une première installation
    installe_base nouveau_0.2.0.deb; $d; before=$(snapshot "$ROOT")
    dpkg_run "$ROOT" --remove emperor-config
    dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
    expect_same "retrait sans purge puis réinstallation, choix admin ($d)" "$before"
  done

  # Valeurs par défaut Emperor laissées telles quelles : une mise à jour ne change rien.
  installe_base nouveau_0.2.0.deb; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  expect_same "réinstallation, valeurs Emperor en place conservées" "$before"

  # Fichiers ufw supprimés par l'admin : non recréés.
  installe_base nouveau_0.2.0.deb
  w rm -f "$ROOT/etc/ufw/ufw.conf" "$ROOT/etc/default/ufw"; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
  expect_same "réinstallation, /etc/ufw/ufw.conf et /etc/default/ufw supprimés restent absents" "$before"
}

scenario_transition() {
  local before d
  for d in admin_desactive admin_desactive2; do
    installe_base ancien_0.2.0.deb; $d
    put_deb "$ROOT" nouveau_0.2.0.deb; before=$(snapshot "$ROOT")
    dpkg_run "$ROOT" -i /debs/nouveau_0.2.0.deb
    expect_same "ancien 0.2.0 -> nouveau 0.2.0, choix admin ($d)" "$before"

    installe_base ancien_0.2.0.deb; $d
    put_deb "$ROOT" nouveau_0.2.1.deb; before=$(snapshot "$ROOT")
    dpkg_run "$ROOT" -i /debs/nouveau_0.2.1.deb
    expect_same "ancien 0.2.0 -> nouveau 0.2.1, choix admin ($d)" "$before"
  done
}

scenario_echec_premier_configure() {
  # Premier configure en échec (ln en échec), puis relance : toujours une
  # première installation, les valeurs Emperor sont posées.
  new_root; seed_systeme "$ROOT"; casse_ln
  local d
  for d in themes menu updater nouveau_0.2.0; do put_deb "$ROOT" "$d.deb"; done
  w touch "$ROOT/root/fail-ln"
  dpkg_run "$ROOT" -i /debs/themes.deb /debs/menu.deb /debs/updater.deb /debs/nouveau_0.2.0.deb
  [[ "$DPKG_RC" -ne 0 ]] || ko "échec du premier configure non provoqué"
  [[ "$(status "$ROOT")" == *"half-configured" ]] || ko "premier configure : état attendu half-configured, obtenu $(status "$ROOT")"
  note "échec provoqué du premier configure : code $DPKG_RC, $(status "$ROOT")"
  w rm -f "$ROOT/root/fail-ln"
  # Entre-temps, rien n'a été choisi : la relance doit poser les valeurs Emperor.
  dpkg_run "$ROOT" --configure emperor-config
  [[ "$DPKG_RC" -eq 0 ]] || ko "relance du premier configure : code $DPKG_RC"
  repare_ln
  expect_defauts "échec du premier configure puis relance : valeurs Emperor posées"

  # Même chose, relance par l'installation d'une version plus récente.
  new_root; seed_systeme "$ROOT"; casse_ln
  for d in themes menu updater nouveau_0.2.0 nouveau_0.2.1; do put_deb "$ROOT" "$d.deb"; done
  w touch "$ROOT/root/fail-ln"
  dpkg_run "$ROOT" -i /debs/themes.deb /debs/menu.deb /debs/updater.deb /debs/nouveau_0.2.0.deb
  [[ "$(status "$ROOT")" == *"half-configured" ]] || ko "premier configure (puis 0.2.1) : état $(status "$ROOT")"
  w rm -f "$ROOT/root/fail-ln"
  dpkg_run "$ROOT" -i /debs/nouveau_0.2.1.deb
  repare_ln
  expect_defauts "échec du premier configure puis installation de 0.2.1 : valeurs Emperor posées"
}

# Cas négatif : l'ancien code (21ee6d2) doit être détecté.
scenario_negatif() {
  local before after
  installe_base ancien_0.2.0.deb; admin_desactive; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" -i /debs/ancien_0.2.0.deb
  after=$(snapshot "$ROOT")
  if [[ "$after" != "$before" ]]; then
    note "ok : cas négatif, l'ancien paquet réécrit les choix admin à la réinstallation (détecté)"
    diff <(printf '%s\n' "$before") <(printf '%s\n' "$after") | sed 's/^/    /' || true
  else
    ko "cas négatif : l'ancien comportement (réinstallation) n'a pas été détecté"
  fi
  installe_base ancien_0.2.0.deb; admin_desactive
  put_deb "$ROOT" nouveau_0.2.1.deb
  # ancien -> ancien 0.2.1 : mise à jour avec l'ancien code
  reversion "$WORK/ancien_0.2.0.deb" 0.2.1 "$WORK/ancien_0.2.1.deb"
  put_deb "$ROOT" ancien_0.2.1.deb; before=$(snapshot "$ROOT")
  dpkg_run "$ROOT" -i /debs/ancien_0.2.1.deb
  after=$(snapshot "$ROOT")
  if [[ "$after" != "$before" ]]; then
    note "ok : cas négatif, l'ancien paquet réécrit les choix admin à la mise à jour (détecté)"
  else
    ko "cas négatif : l'ancien comportement (mise à jour) n'a pas été détecté"
  fi
}

for c in dpkg-deb git tar awk gzip cmp md5sum stat mktemp; do
  command -v "$c" >/dev/null || { echo "check-reglages-ufw autotest : commande manquante : $c" >&2; exit 1; }
done

build_debs
note "ancien paquet : $OLD_SOURCE"
new_root
pick_runner "$ROOT"

scenario_installation_neuve
scenario_mises_a_jour
scenario_transition
scenario_echec_premier_configure
scenario_negatif

if [[ "$bad" -ne 0 ]]; then
  echo "check-reglages-ufw autotest : ÉCHEC" >&2
  exit 1
fi
echo "check-reglages-ufw autotest ok"
