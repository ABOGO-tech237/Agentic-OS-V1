#!/usr/bin/env bash
# Remasterise l'ISO Xubuntu minimale : couche Emperor, durcissement, BIOS+UEFI.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

SOURCE_ISO=""
OUTPUT=""
WORK=""
SUMS=""
SUMS_SIG=""
EMPEROR_ZIP=""
MODELS_DIR=""
RELEASE_MODELS=0

usage() {
  echo "usage: $0 --source-iso ISO --output ISO --work DIR --sums SHA256SUMS --sums-sig SHA256SUMS.gpg --emperor-zip ZIP --models DIR [--git-sha SHA] [--df-log FICHIER]" >&2
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --source-iso) SOURCE_ISO=$2; shift 2 ;;
    --output) OUTPUT=$2; shift 2 ;;
    --work) WORK=$2; shift 2 ;;
    --sums) SUMS=$2; shift 2 ;;
    --sums-sig) SUMS_SIG=$2; shift 2 ;;
    --git-sha) AGENTIC_GIT_SHA=$2; shift 2 ;;
    --df-log) DF_LOG=$2; export DF_LOG; shift 2 ;;
    --emperor-zip) EMPEROR_ZIP=$2; shift 2 ;;
    --models) MODELS_DIR=$2; shift 2 ;;
    --release-model-cache) RELEASE_MODELS=1; shift ;;
    *) usage ;;
  esac
done

[[ -n "$SOURCE_ISO" && -n "$OUTPUT" && -n "$WORK" && -n "$SUMS" && -n "$SUMS_SIG" && -n "$EMPEROR_ZIP" && -n "$MODELS_DIR" ]] || usage

require_root
require_cmd zstd cpio xorriso unsquashfs mksquashfs python3 sha256sum awk findmnt mount umount dpkg-deb dpkg-query

mkdir -p "$WORK" "$(dirname "$OUTPUT")"
WORK=$(cd "$WORK" && pwd)
SOURCE_ISO=$(readlink -f "$SOURCE_ISO")
OUTPUT=$(readlink -f "$OUTPUT")
SUMS=$(readlink -f "$SUMS")
SUMS_SIG=$(readlink -f "$SUMS_SIG")
EMPEROR_ZIP=$(readlink -f "$EMPEROR_ZIP")

EMPEROR_PIN=$(tr -d '[:space:]' <"$SCRIPT_DIR/emperor-source.sha256")
EMPEROR_ACTUAL=$(sha256sum "$EMPEROR_ZIP" | awk '{print $1}')
if [[ "$EMPEROR_ACTUAL" != "$EMPEROR_PIN" ]]; then
  log "source Emperor incorrecte"
  log "attendu : $EMPEROR_PIN"
  log "obtenu  : $EMPEROR_ACTUAL"
  exit 1
fi
printf '%s\n' "$EMPEROR_ACTUAL" >"$WORK/emperor-sha256.txt"
log "source Emperor conforme : $EMPEROR_ACTUAL"
# Version de l'ISO : source unique, reprise par package-emperor.sh pour
# la version affichée par Calamares (branding.desc) et par le marqueur.
AGENTIC_VERSION="${AGENTIC_VERSION:-0.3.0-lotC}"
export AGENTIC_VERSION
bash "$SCRIPT_DIR/package-emperor.sh" "$WORK/debs"
bash "$SCRIPT_DIR/package-emperor-ia.sh" "$WORK/debs-ia"
bash "$SCRIPT_DIR/package-agentic-core.sh" "$WORK/debs-v21"
bash "$SCRIPT_DIR/package-agentic-chat.sh" "$WORK/debs-v22"
bash "$SCRIPT_DIR/package-agentic-office.sh" "$WORK/debs-v24"
bash "$SCRIPT_DIR/package-agentic-welcome.sh" "$WORK/debs-v25"

EXTRACT="$WORK/extract"
UPPER="$WORK/upper"
MERGED="$WORK/merged"
LOWERS="$WORK/lowers"

umount_work() {
  [[ -d "${WORK:-}" ]] || return 0
  local n=0 t any
  while [[ "$n" -lt 8 ]]; do
    n=$((n + 1))
    any=0
    while read -r t; do
      [[ -z "$t" ]] && continue
      any=1
      umount "$t" 2>/dev/null || umount -l "$t" 2>/dev/null || true
    done < <(findmnt -R -n -o TARGET "$WORK" 2>/dev/null | tac || true)
    [[ "$any" -eq 0 ]] && break
  done
}

trap umount_work EXIT

log_df "début de la construction"

log "vérification GPG de SHA256SUMS"
verify_sha256sums_gpg "$SUMS" "$SUMS_SIG"

read -r EXPECTED_SHA EXPECTED_NAME < <(select_minimal_iso "$SUMS")
ACTUAL_SHA=$(sha256sum "$SOURCE_ISO" | awk '{print $1}')
if [[ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]]; then
  log "l'ISO source ne correspond pas à SHA256SUMS"
  log "fichier  : $SOURCE_ISO"
  log "attendu  : $EXPECTED_SHA  ($EXPECTED_NAME)"
  log "obtenu   : $ACTUAL_SHA"
  exit 1
fi
log "ISO source conforme : $EXPECTED_NAME $ACTUAL_SHA"
log_df "après vérification de l'ISO source"

# Priorité à AGENTIC_GIT_SHA (fourni par le workflow). Ne pas lancer git
# sous sudo : le dépôt appartient à un autre utilisateur (« dubious ownership »).
if [[ -n "${AGENTIC_GIT_SHA:-}" ]]; then
  if [[ ! "$AGENTIC_GIT_SHA" =~ ^[0-9a-fA-F]{40}$ ]]; then
    log "AGENTIC_GIT_SHA invalide : $AGENTIC_GIT_SHA"
    exit 1
  fi
  AGENTIC_GIT_SHA=${AGENTIC_GIT_SHA,,}
  log "SHA git fourni par l'appelant : $AGENTIC_GIT_SHA"
elif AGENTIC_GIT_SHA=$(git -C "$REPO_ROOT" rev-parse HEAD 2>/dev/null); then
  log "SHA git lu localement (AGENTIC_GIT_SHA non défini) : $AGENTIC_GIT_SHA"
else
  log "impossible de déterminer le SHA git : définir AGENTIC_GIT_SHA"
  exit 1
fi
AGENTIC_BUILD_DATE=$(date -u +%Y-%m-%dT%H:%M:%SZ)
log "marqueur version=$AGENTIC_VERSION date=$AGENTIC_BUILD_DATE sha=$AGENTIC_GIT_SHA"

log "extraction des images d'amorçage et du rapport El Torito"
log_df "avant extraction El Torito"
rm -rf "$WORK/bootimg"
python3 "$SCRIPT_DIR/iso_tools.py" extract-boot "$SOURCE_ISO" "$WORK/bootimg" "$WORK/mkisofs.json"
log_df "après extraction El Torito"
log "rapport El Torito brut :"
cat "$WORK/bootimg/report-el-torito.txt"

log "extraction de l'arborescence ISO (xorriso -osirrox)"
log_df "avant osirrox"
rm -rf "$EXTRACT"
mkdir -p "$EXTRACT"
xorriso -osirrox on -indev "$SOURCE_ISO" -extract / "$EXTRACT"
test -f "$EXTRACT/boot/grub/grub.cfg"
test -d "$EXTRACT/casper"
test -f "$EXTRACT/casper/vmlinuz"
log_df "après osirrox"

log "suppression de l'ISO source pour libérer le disque"
rm -f "$SOURCE_ISO"
if [[ -e "$SOURCE_ISO" ]]; then
  log "l'ISO source est encore présent : $SOURCE_ISO"
  exit 1
fi
log_df "après suppression de l'ISO source"

log "inventaire casper/"
find "$EXTRACT/casper" -maxdepth 1 -type f -name '*.squashfs' -printf '%s %f\n' | sort -k2
TOP=$(python3 "$SCRIPT_DIR/iso_tools.py" layerfs "$EXTRACT/casper/initrd")
if [[ ! -f "$EXTRACT/casper/$TOP" ]]; then
  log "LAYERFS_PATH=$TOP introuvable dans casper/"
  exit 1
fi
mapfile -t CHAIN < <(python3 "$SCRIPT_DIR/iso_tools.py" chain "$TOP")
for layer in "${CHAIN[@]}"; do
  if [[ ! -f "$EXTRACT/casper/$layer" ]]; then
    log "couche manquante dans la chaîne casper : $layer"
    exit 1
  fi
done

LAYER_NOTE="$WORK/layer-choice.txt"
{
  echo "Couche retenue : $TOP"
  echo "Chaîne casper (haut vers bas) : ${CHAIN[*]}"
  cat <<EOF
Justification : depuis Ubuntu 23.10 les ISO desktop empilent des squashfs.
L'initrd de cette image contient LAYERFS_PATH. Casper enlève le suffixe
après le dernier point pour trouver les couches inférieures, puis monte
la couche du haut en premier lowerdir (prioritaire). Un fichier ajouté
dans cette couche est visible dans la session live. Elle est aussi la plus
petite, donc mksquashfs -comp zstd -Xcompression-level 19 reste dans le
budget du runner. La base n'est pas recompressée : install-sources.yaml
continue de désigner l'image installable. Le lot B purge snapd dans
la vue fusionnée ; les whiteouts de la couche live masquent les
fichiers de la base. Calamares extrait les deux squashfs puis
applique la liste de ces whiteouts.
EOF
  if [[ -d "$EXTRACT/isolinux" ]]; then
    echo "isolinux : présent, les entrées append/linux seront modifiées."
  else
    echo "isolinux : absent de l'ISO source. Le BIOS démarre par GRUB El Torito. console= est ajouté à grub.cfg et loopback.cfg."
  fi
} | tee "$LAYER_NOTE"
log_df "après inventaire casper"

log "désarchivage de la couche $TOP"
log_df "avant unsquashfs"
rm -rf "$UPPER"
unsquashfs -d "$UPPER" "$EXTRACT/casper/$TOP"
log_df "après unsquashfs"
rm -f "$EXTRACT/casper/$TOP"
log_df "après suppression de l'ancienne couche dans l'arbre extrait"

log "montage des couches inférieures et du chroot"
mkdir -p "$LOWERS" "$MERGED" "$WORK/ovwork"
LOWER_LIST=""
if [[ "${#CHAIN[@]}" -gt 1 ]]; then
  for layer in "${CHAIN[@]:1}"; do
    mnt="$LOWERS/$layer"
    mkdir -p "$mnt"
    mount -o loop,ro "$EXTRACT/casper/$layer" "$mnt"
    if [[ -n "$LOWER_LIST" ]]; then
      LOWER_LIST="$LOWER_LIST:$mnt"
    else
      LOWER_LIST=$mnt
    fi
  done
  mount -t overlay overlay \
    -o "lowerdir=$LOWER_LIST,upperdir=$UPPER,workdir=$WORK/ovwork" \
    "$MERGED"
  ROOTFS=$MERGED
else
  ROOTFS=$UPPER
fi
log_df "après montages"

mount --bind /dev "$ROOTFS/dev"
mount --bind /dev/pts "$ROOTFS/dev/pts"
mount -t proc proc "$ROOTFS/proc"
mount -t sysfs sysfs "$ROOTFS/sys"
mount -t tmpfs tmpfs "$ROOTFS/run"

RESOLV_META="$WORK/resolv.meta"
if [[ -L "$ROOTFS/etc/resolv.conf" ]]; then
  printf 'symlink %s\n' "$(readlink "$ROOTFS/etc/resolv.conf")" >"$RESOLV_META"
elif [[ -e "$ROOTFS/etc/resolv.conf" ]]; then
  cp -a "$ROOTFS/etc/resolv.conf" "$WORK/resolv.backup"
  printf 'file\n' >"$RESOLV_META"
else
  printf 'absent\n' >"$RESOLV_META"
fi
rm -f "$ROOTFS/etc/resolv.conf"
if [[ -f /etc/resolv.conf ]]; then
  cp /etc/resolv.conf "$ROOTFS/etc/resolv.conf"
else
  printf 'nameserver 1.1.1.1\n' >"$ROOTFS/etc/resolv.conf"
fi
log "resolv.conf temporaire en place"

printf '#!/bin/sh\nexit 101\n' >"$ROOTFS/usr/sbin/policy-rc.d"
chmod 755 "$ROOTFS/usr/sbin/policy-rc.d"

cat >"$ROOTFS/etc/agentic-os-build" <<EOF
AGENTIC_OS_NAME=Agentic OS
AGENTIC_OS_VERSION=$AGENTIC_VERSION
AGENTIC_OS_LOT=V2-5
AGENTIC_OS_DATE=$AGENTIC_BUILD_DATE
AGENTIC_OS_GIT_SHA=$AGENTIC_GIT_SHA
AGENTIC_OS_LAYER=$TOP
EOF
chmod 644 "$ROOTFS/etc/agentic-os-build"
install -D -m 0755 "$SCRIPT_DIR/serial-marker" "$ROOTFS/usr/local/sbin/agentic-os-serial-marker"
install -D -m 0755 "$SCRIPT_DIR/session-marker" "$ROOTFS/usr/local/sbin/agentic-os-session-marker"
install -D -m 0755 "$SCRIPT_DIR/autostart-journal" "$ROOTFS/usr/local/sbin/agentic-os-autostart-journal"
install -D -m 0755 "$SCRIPT_DIR/lotb-probe" "$ROOTFS/usr/local/sbin/agentic-os-lotb-probe"
install -D -m 0755 "$SCRIPT_DIR/lotc-probe" "$ROOTFS/usr/local/sbin/agentic-os-lotc-probe"
install -D -m 0755 "$SCRIPT_DIR/lotv2-probe" "$ROOTFS/usr/local/sbin/agentic-os-lotv2-probe"
install -D -m 0644 "$SCRIPT_DIR/agentic-os-marker.service" "$ROOTFS/etc/systemd/system/agentic-os-marker.service"
install -D -m 0644 "$SCRIPT_DIR/agentic-os-session.service" "$ROOTFS/etc/systemd/system/agentic-os-session.service"
install -D -m 0644 "$SCRIPT_DIR/agentic-os-autostart-journal.service" \
  "$ROOTFS/etc/systemd/system/agentic-os-autostart-journal.service"
mkdir -p "$ROOTFS/etc/systemd/system/multi-user.target.wants" \
  "$ROOTFS/etc/systemd/system/graphical.target.wants"
ln -sfn /etc/systemd/system/agentic-os-marker.service \
  "$ROOTFS/etc/systemd/system/multi-user.target.wants/agentic-os-marker.service"
ln -sfn /etc/systemd/system/agentic-os-session.service \
  "$ROOTFS/etc/systemd/system/graphical.target.wants/agentic-os-session.service"
ln -sfn /etc/systemd/system/agentic-os-autostart-journal.service \
  "$ROOTFS/etc/systemd/system/graphical.target.wants/agentic-os-autostart-journal.service"

log "couche Emperor, paquets et durcissement"
bash "$SCRIPT_DIR/chroot-customize.sh" "$ROOTFS" "$WORK/debs"
bash "$SCRIPT_DIR/install-lotc.sh" "$ROOTFS" "$WORK/debs-ia/emperor-ia_0.3.0_all.deb"
bash "$SCRIPT_DIR/install-v21.sh" "$ROOTFS" "$WORK/debs-v21/agentic-core_2.3.1_all.deb"
bash "$SCRIPT_DIR/install-v22.sh" "$ROOTFS" "$WORK/debs-v22/agentic-chat_2.3.1_all.deb"
bash "$SCRIPT_DIR/install-v24.sh" "$ROOTFS" "$WORK/debs-v24/agentic-office_2.4.1_all.deb"
bash "$SCRIPT_DIR/install-v25.sh" "$ROOTFS" "$WORK/debs-v25/agentic-welcome_2.5.1_all.deb"
if [[ "$RELEASE_MODELS" == "1" ]]; then
  export AGENTIC_RELEASE_MODEL_CACHE=1
fi
bash "$SCRIPT_DIR/install-models.sh" "$ROOTFS" "$MODELS_DIR"

log "nettoyage dans le chroot"
chroot "$ROOTFS" /bin/bash -s <<'EOS'
set -euo pipefail
if [[ -L /etc/machine-id ]]; then
  rm -f /etc/machine-id
fi
: > /etc/machine-id
if [[ -e /var/lib/dbus/machine-id && ! -L /var/lib/dbus/machine-id ]]; then
  : > /var/lib/dbus/machine-id
fi
apt-get clean
mkdir -p /tmp /var/tmp
find /tmp /var/tmp -mindepth 1 -maxdepth 1 -exec rm -rf {} +
EOS

# binary:Package conserve le suffixe :amd64 des paquets non « all ».
# Les lignes snap: ne sont plus recopiées : snapd est purgé (ADR-003).
# shellcheck disable=SC2016
chroot "$ROOTFS" dpkg-query -W --showformat='${binary:Package}\t${Version}\n' \
  | LC_ALL=en_US.UTF-8 sort >"$EXTRACT/casper/filesystem.manifest"
if grep -q $'^snap:' "$EXTRACT/casper/filesystem.manifest"; then
  log "le manifeste contient encore des lignes snap:"
  exit 1
fi
if [[ -f "$EXTRACT/casper/minimal.live.manifest.full" ]]; then
  if cmp -s "$EXTRACT/casper/filesystem.manifest" "$EXTRACT/casper/minimal.live.manifest.full"; then
    log "filesystem.manifest identique à minimal.live.manifest.full (aucun paquet ajouté ni retiré)"
  else
    log "filesystem.manifest diffère de minimal.live.manifest.full"
    diff -u "$EXTRACT/casper/minimal.live.manifest.full" "$EXTRACT/casper/filesystem.manifest" | head -n 40 || true
  fi
fi

rm -f "$ROOTFS/usr/sbin/policy-rc.d"
rm -f "$ROOTFS/etc/resolv.conf"
case $(awk '{print $1}' "$RESOLV_META") in
  symlink)
    ln -s "$(awk '{print $2}' "$RESOLV_META")" "$ROOTFS/etc/resolv.conf"
    ;;
  file)
    cp -a "$WORK/resolv.backup" "$ROOTFS/etc/resolv.conf"
    ;;
  absent) ;;
  *)
    log "état resolv.conf inattendu"
    exit 1
    ;;
esac
if [[ -f "$ROOTFS/etc/resolv.conf" ]] && cmp -s "$ROOTFS/etc/resolv.conf" /etc/resolv.conf; then
  log "le resolv.conf de l'hôte est resté dans l'image"
  exit 1
fi
log "resolv.conf de l'hôte retiré"

log "liste des whiteouts de la couche live"
WHITEOUTS="$ROOTFS/usr/share/agentic-os/live-whiteouts.txt"
mkdir -p "$(dirname "$WHITEOUTS")"
: >"$WHITEOUTS"
while IFS= read -r -d '' node; do
  read -r maj min < <(stat -c '%t %T' "$node")
  if [[ "$maj" == "0" && "$min" == "0" ]]; then
    rel=${node#"$UPPER"/}
    case "$rel" in
      ""|/*|*..*) log "whiteout refusé : $rel"; exit 1 ;;
    esac
    printf '%s\n' "$rel" >>"$WHITEOUTS"
  fi
done < <(find "$UPPER" -type c -print0)
sort -u -o "$WHITEOUTS" "$WHITEOUTS"
WHITEOUT_COUNT=$(wc -l <"$WHITEOUTS" | tr -d ' ')
log "whiteouts : $WHITEOUT_COUNT"
if [[ "$WHITEOUT_COUNT" -lt 1 ]]; then
  log "aucun whiteout : la purge de snapd n'a pas masqué la base"
  exit 1
fi

log_df "avant démontage"
umount "$ROOTFS/dev/pts"
umount "$ROOTFS/dev"
umount "$ROOTFS/proc"
umount "$ROOTFS/sys"
umount "$ROOTFS/run"

if [[ "$ROOTFS" == "$MERGED" ]]; then
  # -x ne compte pas les fichiers des couches inférieures à travers overlay.
  FS_SIZE=$(du -s --block-size=1 "$MERGED" | awk '{print $1}')
  if [[ "$FS_SIZE" -lt 100000000 ]]; then
    log "filesystem.size=$FS_SIZE est trop petit pour la racine fusionnée"
    exit 1
  fi
  printf '%s\n' "$FS_SIZE" >"$EXTRACT/casper/filesystem.size"
  log "filesystem.size (vue fusionnée) = $FS_SIZE"
  umount "$MERGED"
  for layer in "${CHAIN[@]:1}"; do
    umount "$LOWERS/$layer"
  done
else
  FS_SIZE=$(du -sx --block-size=1 "$UPPER" | awk '{print $1}')
  printf '%s\n' "$FS_SIZE" >"$EXTRACT/casper/filesystem.size"
fi

MOUNTS=$(findmnt -R -n -o TARGET "$WORK" || true)
if [[ -n "$MOUNTS" ]]; then
  log "démontage incomplet :"
  printf '%s\n' "$MOUNTS" >&2
  exit 1
fi
log "démontage vérifié : plus aucun montage sous $WORK"
log_df "après démontage vérifié"

test -f "$UPPER/etc/agentic-os-build"
grep -q "AGENTIC_OS_GIT_SHA=$AGENTIC_GIT_SHA" "$UPPER/etc/agentic-os-build"
test -x "$UPPER/usr/local/sbin/agentic-os-serial-marker"
test -x "$UPPER/usr/local/sbin/agentic-os-session-marker"
test -x "$UPPER/usr/local/sbin/agentic-os-autostart-journal"
test -x "$UPPER/usr/local/sbin/agentic-os-lotb-probe"
test -x "$UPPER/usr/local/sbin/agentic-os-lotc-probe"
test -x "$UPPER/usr/local/sbin/agentic-os-lotv2-probe"
test -s "$UPPER/usr/share/agentic-os/live-whiteouts.txt"
test -L "$UPPER/etc/systemd/system/multi-user.target.wants/agentic-os-marker.service"
test -L "$UPPER/etc/systemd/system/graphical.target.wants/agentic-os-session.service"
test -L "$UPPER/etc/systemd/system/graphical.target.wants/agentic-os-autostart-journal.service"
grep -q '^ConditionCredential=agentic.ci$' "$UPPER/etc/systemd/system/agentic-os-session.service"
grep -q '^ConditionCredential=agentic.noci$' "$UPPER/etc/systemd/system/agentic-os-autostart-journal.service"
grep -q '^ImportCredential=agentic.noci$' "$UPPER/etc/systemd/system/agentic-os-autostart-journal.service"
if grep -q 'agentic.ci' "$UPPER/etc/systemd/system/agentic-os-autostart-journal.service"; then
  log "le journal d'autostart ne doit pas dépendre de la credential CI"
  exit 1
fi

LAYER_SIZE=$(du -sx --block-size=1 "$UPPER" | awk '{print $1}')
STEM=${TOP%.squashfs}
printf '%s\n' "$LAYER_SIZE" >"$EXTRACT/casper/${STEM}.size"
log "${STEM}.size = $LAYER_SIZE"

# Les GGUF sont déjà compressés. zstd 19 passerait des dizaines de
# minutes à ne presque rien gagner. Le niveau 1 les stocke vite.
log "mksquashfs -comp zstd -Xcompression-level 1 (GGUF non recompressés)"
log_df "avant mksquashfs"
mksquashfs "$UPPER" "$EXTRACT/casper/$TOP" \
  -comp zstd -Xcompression-level 1 -b 1M -noappend \
  -processors "$(nproc)"
log_df "après mksquashfs"
stat -c 'squashfs_octets=%s' "$EXTRACT/casper/$TOP"

log "vérification de la pile squashfs (snapd masqué, paquets emperor présents)"
VROOT="$WORK/verify"
rm -rf "$VROOT"
mkdir -p "$VROOT/upper" "$VROOT/work" "$VROOT/merged"
VLOWER=""
for layer in "${CHAIN[@]}"; do
  vmnt="$VROOT/mnt-$layer"
  mkdir -p "$vmnt"
  mount -o loop,ro "$EXTRACT/casper/$layer" "$vmnt"
  if [[ -n "$VLOWER" ]]; then
    VLOWER="$VLOWER:$vmnt"
  else
    VLOWER=$vmnt
  fi
done
mount -t overlay overlay \
  -o "lowerdir=$VLOWER,upperdir=$VROOT/upper,workdir=$VROOT/work" \
  "$VROOT/merged"
verify_pkg() {
  local name=$1 status
  status=$(dpkg-query --admindir="$VROOT/merged/var/lib/dpkg" -W -f='${Status}' "$name" 2>/dev/null || true)
  if [[ "$status" != "install ok installed" ]]; then
    log "vérification : $name n'est pas installé (${status:-absent})"
    exit 1
  fi
  log "vérification : $name installé"
}
verify_pkg emperor-menu
verify_pkg emperor-themes
verify_pkg emperor-config
verify_pkg emperor-updater
verify_pkg agentic-os-identity
verify_pkg xfce4-terminal
verify_pkg docker.io
verify_pkg vlc
verify_pkg calamares
verify_pkg ufw
verify_pkg emperor-ia
verify_pkg llama.cpp-tools
verify_pkg agentic-core
verify_pkg systemd-zram-generator
verify_pkg agentic-chat
verify_pkg gir1.2-gtk-4.0
verify_pkg gir1.2-adw-1
verify_pkg agentic-office
verify_pkg agentic-welcome
verify_pkg libreoffice-writer
verify_pkg libreoffice-calc
verify_pkg libreoffice-impress
verify_pkg libreoffice-l10n-fr
verify_pkg python3-uno
verify_pkg fonts-crosextra-carlito
verify_pkg fonts-crosextra-caladea
verify_pkg fonts-liberation
snap_status=$(dpkg-query --admindir="$VROOT/merged/var/lib/dpkg" -W -f='${Status}' snapd 2>/dev/null || true)
if [[ "$snap_status" == "install ok installed" || -e "$VROOT/merged/usr/bin/snap" || -d "$VROOT/merged/snap" ]]; then
  log "vérification : snapd encore visible (${snap_status:-fichier})"
  exit 1
fi
log "vérification : snapd absent de la pile"
if ! grep -q '^ENABLED=yes' "$VROOT/merged/etc/ufw/ufw.conf"; then
  log "vérification : ufw non activé dans la configuration"
  exit 1
fi
if ! grep -q '^DEFAULT_INPUT_POLICY="DROP"' "$VROOT/merged/etc/default/ufw"; then
  log "vérification : politique entrante ufw inattendue"
  exit 1
fi
test -f "$VROOT/merged/usr/lib/systemd/system/agentic-os-cursor-setup.service"
test -f "$VROOT/merged/usr/lib/systemd/system/agentic-os-cursor-setup.timer"
test -x "$VROOT/merged/usr/sbin/agentic-os-cursor-setup"
test -x "$VROOT/merged/usr/bin/emperor-updater"
test -f "$VROOT/merged/etc/calamares/settings.conf"
test -f "$VROOT/merged/etc/apt/preferences.d/agentic-no-snap.pref"
test -x "$VROOT/merged/usr/bin/llama-server"
test -x "$VROOT/merged/usr/bin/emperor-ia"
test -f "$VROOT/merged/usr/lib/systemd/user/emperor-ia-server.service"
test -L "$VROOT/merged/usr/lib/systemd/user/default.target.wants/emperor-ia-server.service"
test -f "$VROOT/merged/usr/share/applications/emperor-ia.desktop"
test -f "$VROOT/merged/etc/apparmor.d/usr.bin.llama-server"
test -f "$VROOT/merged/etc/apparmor.d/emperor-ia"
theme_files=(
  usr/share/themes/Agentic/gtk-3.0/gtk.css
  usr/share/themes/Agentic-Braise/index.theme
  usr/share/themes/Agentic-Braise/gtk-3.0/gtk.css
  usr/share/themes/Agentic-Braise/gtk-4.0/gtk.css
  usr/share/themes/Agentic-Braise/xfwm4/themerc
  usr/share/themes/Agentic-Braise/xfwm4/close-active.xpm
  usr/share/themes/Agentic-Braise/xfwm4/top-left-active.xpm
  usr/share/agentic-os/logo-symbol.svg
  usr/share/agentic-os/logo-symbol.png
  usr/share/agentic-os/logo-lockup.svg
  usr/share/agentic-os/fonds/braise.svg
  usr/share/backgrounds/agentic-os/braise-1920x1080.jpg
  usr/share/agentic-os/fonds/braise-3840x2160.jpg
  usr/share/plymouth/themes/agentic-braise/agentic-braise.plymouth
  usr/share/plymouth/themes/agentic-braise/agentic-braise.script
  usr/share/plymouth/themes/agentic-braise/logo.png
  usr/share/xfce4/terminal/colorschemes/agentic-braise.theme
  usr/share/calamares/branding/agentic/branding.desc
  usr/share/calamares/branding/agentic/logo.png
  etc/lightdm/lightdm-gtk-greeter.conf
)
for rel in "${theme_files[@]}"; do
  if [[ ! -f "$VROOT/merged/$rel" ]]; then
    log "thème : fichier absent dans le rootfs : $rel"
    exit 1
  fi
done
if ! grep -R -q 'Agentic-Braise' "$VROOT/merged/etc/xdg" "$VROOT/merged/etc/skel"; then
  log "thème : Agentic-Braise n'est pas activé dans xfconf"
  exit 1
fi
if ! grep -q '^theme-name=Agentic-Braise$' "$VROOT/merged/etc/lightdm/lightdm-gtk-greeter.conf"; then
  log "thème : le greeter n'utilise pas Agentic-Braise"
  exit 1
fi
if ! grep -Eq 'braise(-centre|-greeter)?-1920x1080[.](png|jpg)' "$VROOT/merged/etc/lightdm/lightdm-gtk-greeter.conf"; then
  log "thème : le fond du greeter n'est pas posé"
  exit 1
fi
python3 - "$VROOT/merged" <<'PY'
import sys
from pathlib import Path
root = Path(sys.argv[1])
dirs = [
    root / "usr/share/agentic-os",
    root / "usr/share/backgrounds/agentic-os",
    root / "usr/share/themes/Agentic-Braise",
    root / "usr/share/plymouth/themes/agentic-braise",
]
total = 0
for folder in dirs:
    for path in folder.rglob("*"):
        if path.is_file():
            total += path.stat().st_size
limit = 6 * 1024 * 1024
print(f"thème : {total} octets d'assets dans le rootfs")
if total > limit:
    raise SystemExit(f"thème : assets {total} > {limit}")
PY
# Calamares : clés du branding, images (générées au paquet), .conf des modules
# et version affichée. Tourne sur la pile squashfs remontée, donc après la
# génération des images du branding par package-emperor.sh.
python3 "$SCRIPT_DIR/check-calamares.py" "$VROOT/merged" "$AGENTIC_VERSION"
log "vérification Calamares réussie"
# Identité : nom affiché Agentic OS, ID et nom de code Ubuntu conservés,
# diversions dpkg-divert de base-files présentes.
bash "$SCRIPT_DIR/check-identity.sh" "$VROOT/merged"
# Session live : écran toujours allumé (autostart sans effet hors live,
# rien dans /etc/skel ni dans les réglages xfconf système).
bash "$SCRIPT_DIR/check-live-screen.sh" "$VROOT/merged"
bash "$SCRIPT_DIR/check-plymouth-arret.sh" "$VROOT/merged"
# Clavier : /etc/default/keyboard et /etc/X11/xorg.conf.d/00-keyboard.conf en fr.
bash "$SCRIPT_DIR/check-clavier.sh" "$VROOT/merged"
test -x "$VROOT/merged/usr/bin/agenticd"
test -f "$VROOT/merged/usr/lib/systemd/user/agenticd.service"
test -L "$VROOT/merged/usr/lib/systemd/user/default.target.wants/agenticd.service"
test -f "$VROOT/merged/usr/lib/systemd/user/agentic-agents.slice"
test -f "$VROOT/merged/etc/systemd/zram-generator.conf"
grep -q 'compression-algorithm = zstd' "$VROOT/merged/etc/systemd/zram-generator.conf"
grep -q 'zram-size = ram / 2' "$VROOT/merged/etc/systemd/zram-generator.conf"
test -x "$VROOT/merged/usr/bin/agentic-cu-stop"
test -x "$VROOT/merged/usr/bin/xdotool"
test -x "$VROOT/merged/usr/bin/agentic-chat"
test -f "$VROOT/merged/usr/share/applications/agentic-chat.desktop"
test -f "$VROOT/merged/usr/share/icons/hicolor/scalable/apps/agentic-chat.svg"
test -x "$VROOT/merged/usr/libexec/agentic-chat/integrate-desktop"
test -x "$VROOT/merged/usr/bin/agentic-docs"
test -x "$VROOT/merged/usr/bin/agentic-sheets"
test -x "$VROOT/merged/usr/bin/agentic-slides"
test -f "$VROOT/merged/usr/share/applications/agentic-docs.desktop"
test -f "$VROOT/merged/usr/share/applications/agentic-sheets.desktop"
test -f "$VROOT/merged/usr/share/applications/agentic-slides.desktop"
test -f "$VROOT/merged/usr/share/agentic-office/agentic-office.oxt"
test -f "$VROOT/merged/etc/skel/.config/libreoffice/4/user/registrymodifications.xcu"
test -f "$VROOT/merged/etc/fonts/conf.d/56-agentic-office-metric.conf"
test -f "$VROOT/merged/usr/lib/libreoffice/share/template/common/agentic/rapport-structure.ott"
test -x "$VROOT/merged/usr/bin/agentic-welcome"
test -f "$VROOT/merged/usr/share/applications/agentic-welcome.desktop"
test -f "$VROOT/merged/etc/xdg/autostart/agentic-welcome.desktop"
test -f "$VROOT/merged/usr/share/icons/hicolor/scalable/apps/agentic-welcome.svg"
grep -q '/usr/libexec/agentic-welcome/autostart' "$VROOT/merged/etc/xdg/autostart/agentic-welcome.desktop"
test -x "$VROOT/merged/usr/libexec/agentic-welcome/autostart"
grep -q 'hold-autostart' "$VROOT/merged/usr/libexec/agentic-welcome/autostart"
test -x "$VROOT/merged/usr/libexec/agentic-office/merge-lo-profile"
test -f "$VROOT/merged/usr/share/agentic-office/registrymodifications.xcu"
test -f "$VROOT/merged/usr/lib/libreoffice/share/registry/data/zz-agentic-office.xcu"
test -f "$VROOT/merged/usr/lib/libreoffice/share/registry/data/zz-agentic-office.xcu"
test ! -e "$VROOT/merged/etc/libreoffice/registry/zz-agentic-office.xcd"
model_report=$(bash "$SCRIPT_DIR/verify-installed-models.sh" "$VROOT/merged")
log "vérification de la pile réussie"
{
  echo "emperor_sha256=$EMPEROR_ACTUAL"
  dpkg-query --admindir="$VROOT/merged/var/lib/dpkg" -W \
    emperor-menu emperor-themes emperor-config emperor-updater \
    xfce4-terminal docker.io vlc calamares ufw apparmor curl
  echo "snapd_status=${snap_status:-absent}"
  echo "whiteouts=$WHITEOUT_COUNT"
} >"$WORK/lotb-verify.txt"
{
  echo "lot=V2-5"
  dpkg-query --admindir="$VROOT/merged/var/lib/dpkg" -W emperor-ia llama.cpp-tools agentic-core systemd-zram-generator agentic-chat agentic-office agentic-welcome libreoffice-writer
  printf '%s\n' "$model_report"
} >"$WORK/lotc-verify.txt"
umount "$VROOT/merged"
for layer in "${CHAIN[@]}"; do
  umount "$VROOT/mnt-$layer"
done
rm -rf "$VROOT"

log "retrait des paquets propriétaires du pool (ADR-004)"
bash "$SCRIPT_DIR/prune-proprietary-pool.sh" \
  "$EXTRACT/pool" \
  "$WORK/proprietary-removed.txt" \
  "$WORK/pool-kept.txt"

log "ajout de console=ttyS0,115200n8"
python3 "$SCRIPT_DIR/iso_tools.py" patch-tree "$EXTRACT"

log "menu GRUB : Agentic OS a la place de Xubuntu"
for cfg in "$EXTRACT"/boot/grub/*.cfg "$EXTRACT"/isolinux/*.cfg; do
  [[ -f "$cfg" ]] || continue
  chmod u+w "$cfg"
  sed -i -e 's/Try or Install Xubuntu/Essayer ou installer Agentic OS/g' \
         -e 's/Try or Install Agentic OS/Essayer ou installer Agentic OS/g' \
         -e 's/Xubuntu (safe graphics)/Agentic OS (mode graphique sans échec)/g' \
         -e 's/Agentic OS (safe graphics)/Agentic OS (mode graphique sans échec)/g' \
         -e 's/Boot from next volume/Démarrer sur le volume suivant/g' \
         -e 's/UEFI Firmware Settings/Paramètres du microprogramme UEFI/g' \
         -e 's/\(menuentry[[:space:]]*[\"'"'"'][^\"'"'"']*\)Xubuntu/\1Agentic OS/g' "$cfg"
done
if grep -Rqs 'Xubuntu' "$EXTRACT/boot/grub"/*.cfg; then
  log "menu GRUB : Xubuntu encore present"
  grep -Rns 'Xubuntu' "$EXTRACT/boot/grub"/*.cfg >&2 || true
  exit 1
fi
grep -qs 'Essayer ou installer Agentic OS' "$EXTRACT/boot/grub/grub.cfg" || {
  log "menu GRUB : entree Essayer ou installer Agentic OS absente"
  exit 1
}

# console=tty0 en dernier : /dev/console redevient l'ecran. Plymouth force le
# plugin texte « details » des qu'une console serie est active (plymouth-debug.log :
# « serial consoles detected, managing them with details forced ») :
# plymouth.ignore-serial-consoles garde le theme graphique sur l'ecran.
# username=agentic : identifiant live (infobulle de connexion), au lieu de « xubuntu ».
# userfullname=Agentic : nom affiche de l'utilisateur live. hostname=agentic : nom de la
# machine live (casper), au lieu de « xubuntu ».
log "cmdline live : console=tty0 hostname=agentic"
for cfg in "$EXTRACT"/boot/grub/*.cfg "$EXTRACT"/isolinux/*.cfg; do
  [[ -f "$cfg" ]] || continue
  grep -q 'console=ttyS0,115200n8' "$cfg" || continue
  grep -q 'hostname=agentic' "$cfg" && continue
  chmod u+w "$cfg"
  sed -i 's|console=ttyS0,115200n8|console=ttyS0,115200n8 console=tty0 hostname=agentic username=agentic userfullname=Agentic keyboard-configuration/layoutcode=fr plymouth.ignore-serial-consoles|g' "$cfg"
done
grep -qs 'console=tty0 hostname=agentic' "$EXTRACT/boot/grub/grub.cfg" || {
  log "cmdline live : console=tty0 hostname=agentic absent de grub.cfg"
  exit 1
}

# Plymouth de la session live : le theme est lu dans la couche haute $UPPER,
# car l'overlay est deja demonte a ce stade. L'initrd casper n'est pas signe.
if [[ -f "$UPPER/usr/share/plymouth/themes/agentic-braise/agentic-braise.plymouth" ]]; then
  log "initrd live : theme Plymouth agentic-braise"
  chmod u+w "$EXTRACT/casper/initrd"
  python3 "$SCRIPT_DIR/plymouth-initrd.py" "$EXTRACT/casper/initrd" \
    "$UPPER/usr/share/plymouth/themes/agentic-braise"
else
  log "initrd live : theme agentic-braise absent de $UPPER"
  exit 1
fi
# L'initrd live (casper/initrd) n'est pas régénéré par le build : il garde une
# copie de /etc/os-release faite par Ubuntu. On y met celle du rootfs, après
# l'installation d'agentic-os-identity.
if [[ -f "$UPPER/usr/lib/os-release" ]]; then
  chmod u+w "$EXTRACT/casper/initrd"
  python3 "$SCRIPT_DIR/initrd-os-release.py" "$EXTRACT/casper/initrd" "$UPPER/usr/lib/os-release"
else
  log "initrd live : $UPPER/usr/lib/os-release absent"
  exit 1
fi
# Theme GRUB graphique Braise (design Pinto) : fichiers dans /boot/grub/themes/agentic-braise
# de l'ISO, charges par grub.cfg et loopback.cfg avant l'affichage du menu.
GRUB_THEME_SRC="$REPO_ROOT/packaging/emperor-themes/tree/boot/grub/themes/agentic-braise"
if [[ -d "$EXTRACT/boot/grub" && -f "$GRUB_THEME_SRC/theme.txt" ]]; then
  log "theme GRUB graphique agentic-braise"
  mkdir -p "$EXTRACT/boot/grub/themes"
  rm -rf "$EXTRACT/boot/grub/themes/agentic-braise"
  cp -a "$GRUB_THEME_SRC" "$EXTRACT/boot/grub/themes/agentic-braise"
  chmod -R u+w "$EXTRACT/boot/grub/themes/agentic-braise" "$EXTRACT"/boot/grub/*.cfg
  python3 - "$EXTRACT/boot/grub" <<'PYGRUB'
import sys
from pathlib import Path
block = """insmod all_video
insmod gfxmenu
insmod png
insmod jpeg
set gfxmode=1920x1080,auto
set gfxpayload=keep
loadfont /boot/grub/themes/agentic-braise/montserrat-22.pf2
loadfont /boot/grub/themes/agentic-braise/montserrat-16.pf2
insmod gfxterm
terminal_output gfxterm
set theme=/boot/grub/themes/agentic-braise/theme.txt
export theme
"""
for name in ("grub.cfg", "loopback.cfg"):
    cfg = Path(sys.argv[1]) / name
    if not cfg.is_file():
        continue
    text = cfg.read_text(encoding="utf-8")
    if "agentic-braise/theme.txt" in text:
        continue
    if "loadfont unicode\n" in text:
        text = text.replace("loadfont unicode\n", "loadfont unicode\n" + block, 1)
    else:
        text = block + text
    cfg.write_text(text, encoding="utf-8")
PYGRUB
fi
log_df "après modification GRUB/isolinux"
cmdline_dirs=()
if [[ -d "$EXTRACT/boot/grub" ]]; then
  cmdline_dirs+=("$EXTRACT/boot/grub")
fi
if [[ -d "$EXTRACT/isolinux" ]]; then
  cmdline_dirs+=("$EXTRACT/isolinux")
fi
if [[ ${#cmdline_dirs[@]} -eq 0 ]]; then
  log "aucun répertoire boot/grub ou isolinux à contrôler"
  exit 1
fi
# grep renvoie 1 quand il n'y a aucune occurrence : c'est le succès.
# Un autre code (répertoire illisible, erreur de grep) arrête le build.
set +e
forbidden=$(grep -R -n -E 'mitigations=off|fsck\.mode=skip|apparmor=0|security=none' "${cmdline_dirs[@]}")
grep_rc=$?
set -e
if [[ "$grep_rc" -eq 0 ]]; then
  log "cmdline interdite : (mitigations=off|fsck.mode=skip|apparmor=0|security=none)"
  printf '%s\n' "$forbidden" >&2
  exit 1
fi
if [[ "$grep_rc" -ne 1 ]]; then
  log "contrôle de cmdline en échec (grep code ${grep_rc})"
  printf '%s\n' "$forbidden" >&2
  exit 1
fi
log "cmdline sans (mitigations=off|fsck.mode=skip|apparmor=0|security=none)"

rm -f "$EXTRACT/boot.catalog" "$EXTRACT/md5sum.txt"
log "régénération de md5sum.txt"
log_df "avant md5sum"
MD5_TMP="$WORK/md5sum.txt"
(
  cd "$EXTRACT"
  # ./boot/grub/i386-pc/eltorito.img est exclu : xorriso le réécrit ensuite
  # (-boot-info-table --grub2-boot-info), et le md5sum.txt de l'ISO source
  # Xubuntu ne le liste pas non plus. Seul ce chemin exact est exclu.
  find . -type f ! -path './boot/grub/i386-pc/eltorito.img' -print0 \
    | LC_ALL=C sort -z | xargs -0 md5sum
) >"$MD5_TMP"
mv "$MD5_TMP" "$EXTRACT/md5sum.txt"
log_df "après md5sum"

log "reconstruction de l'ISO (options El Torito lues sur la source)"
log_df "avant xorriso"
# Alerte si un fichier approche la limite de 4 Gio d'un ISO niveau 1.
iso_limit=$((4 * 1024 * 1024 * 1024))
iso_warn=$((iso_limit - 200 * 1024 * 1024))
while read -r iso_bytes iso_path; do
  if [[ "$iso_bytes" -ge "$iso_warn" ]]; then
    iso_marge=$((iso_limit - iso_bytes))
    log "iso_fichier_proche_4gio=${iso_path#"$EXTRACT"/} octets=$iso_bytes marge_octets=$iso_marge"
  fi
done < <(find "$EXTRACT" -type f -printf '%s %p\n')
python3 "$SCRIPT_DIR/iso_tools.py" pack "$WORK/mkisofs.json" "$OUTPUT" "$EXTRACT"
chmod a+r "$OUTPUT"
log_df "après xorriso"
OUT_DIR=$(dirname "$OUTPUT")
iso_level=$(python3 "$SCRIPT_DIR/iso_tools.py" iso-level "$OUTPUT")
{
  printf 'iso9660_level=%s\n' "$iso_level"
  printf '%s\n' "iso9660_level_source=xorriso -indev -assess_indev_features plain"
} >"$OUT_DIR/iso9660-level.txt"
xorriso -indev "$OUTPUT" -pvd_info >"$OUT_DIR/pvd-info.txt"
if [[ ! "$iso_level" =~ ^[123]$ ]]; then
  log "niveau ISO 9660 illisible : ${iso_level:-vide}"
  exit 1
fi
# Un fichier d'au moins 4 Gio n'existe dans l'image que si le niveau lu est 3.
iso_limit=$((4 * 1024 * 1024 * 1024))
while read -r iso_bytes _; do
  if [[ "$iso_bytes" -ge "$iso_limit" && "$iso_level" != 3 ]]; then
    log "fichier >= 4 Gio alors que le niveau lu est $iso_level"
    exit 1
  fi
done < <(find "$EXTRACT" -type f -printf '%s %p\n')
log "niveau ISO 9660 lu sur l'image : $iso_level"
xorriso -indev "$OUTPUT" -report_el_torito plain >"$OUT_DIR/xorriso-report.txt"
log "rapport xorriso : $OUT_DIR/xorriso-report.txt"

# Contrôle de md5sum.txt sur l'ISO finale, après la dernière écriture par xorriso.
log "contrôle de md5sum.txt dans l'ISO finale"
python3 "$SCRIPT_DIR/check-iso-md5.py" "$OUTPUT"
log "md5sum.txt conforme au contenu de l'ISO finale"

sha256sum "$OUTPUT" | tee "$OUT_DIR/SHA256SUMS"
stat -c '%s' "$OUTPUT" | tee "$OUT_DIR/iso-size.txt"
cp "$LAYER_NOTE" "$OUT_DIR/layer-choice.txt"
cp "$WORK/emperor-sha256.txt" "$OUT_DIR/emperor-sha256.txt"
cp "$WORK/lotb-verify.txt" "$OUT_DIR/lotb-verify.txt"
cp "$WORK/lotc-verify.txt" "$OUT_DIR/lotc-verify.txt"
cp "$WORK/proprietary-removed.txt" "$OUT_DIR/proprietary-removed.txt"
# Le pool complet est long. On n'archive que les paquets restricted
# et multiverse encore présents, pour la liste à valider.
if [[ -d "$EXTRACT/pool" ]]; then
  find "$EXTRACT/pool" \( -path '*/restricted/*' -o -path '*/multiverse/*' \) -name '*.deb' -printf '%P\n' \
    | sort >"$OUT_DIR/pool-restricted-multiverse.txt" || true
else
  : >"$OUT_DIR/pool-restricted-multiverse.txt"
fi
cat >"$OUT_DIR/marker.env" <<EOF
AGENTIC_OS_VERSION=$AGENTIC_VERSION
AGENTIC_OS_DATE=$AGENTIC_BUILD_DATE
AGENTIC_OS_GIT_SHA=$AGENTIC_GIT_SHA
AGENTIC_OS_LAYER=$TOP
EOF
chmod a+r "$OUT_DIR/SHA256SUMS" "$OUT_DIR/iso-size.txt" "$OUT_DIR/layer-choice.txt" \
  "$OUT_DIR/marker.env" "$OUT_DIR/emperor-sha256.txt" "$OUT_DIR/lotb-verify.txt" \
  "$OUT_DIR/proprietary-removed.txt" "$OUT_DIR/pool-restricted-multiverse.txt" \
  "$OUT_DIR/lotc-verify.txt" "$OUT_DIR/iso9660-level.txt" "$OUT_DIR/pvd-info.txt" \
  "$OUT_DIR/xorriso-report.txt"

ISO_BYTES=$(stat -c '%s' "$OUTPUT")
log "ISO produite : $OUTPUT"
log "octets : $ISO_BYTES"
log "SHA256 : $(awk '{print $1}' "$OUT_DIR/SHA256SUMS")"

log "suppression du répertoire de travail"
umount_work
rm -rf "$WORK"
log_df "fin de la construction"
trap - EXIT
