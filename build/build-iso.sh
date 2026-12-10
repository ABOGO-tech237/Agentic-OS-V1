#!/usr/bin/env bash
# Remasterise l'ISO Xubuntu minimale : marqueur de lot A, console série, BIOS+UEFI.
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

usage() {
  echo "usage: $0 --source-iso ISO --output ISO --work DIR --sums SHA256SUMS --sums-sig SHA256SUMS.gpg [--git-sha SHA] [--df-log FICHIER]" >&2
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
    *) usage ;;
  esac
done

[[ -n "$SOURCE_ISO" && -n "$OUTPUT" && -n "$WORK" && -n "$SUMS" && -n "$SUMS_SIG" ]] || usage

require_root
require_cmd xorriso unsquashfs mksquashfs python3 sha256sum awk findmnt mount umount

mkdir -p "$WORK" "$(dirname "$OUTPUT")"
WORK=$(cd "$WORK" && pwd)
SOURCE_ISO=$(readlink -f "$SOURCE_ISO")
OUTPUT=$(readlink -f "$OUTPUT")
SUMS=$(readlink -f "$SUMS")
SUMS_SIG=$(readlink -f "$SUMS_SIG")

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
AGENTIC_VERSION="${AGENTIC_VERSION:-0.1.0-lotA}"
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
continue de désigner l'image installable. snapd, s'il est dans la base,
n'est pas retiré au lot A.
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
AGENTIC_OS_LOT=A
AGENTIC_OS_DATE=$AGENTIC_BUILD_DATE
AGENTIC_OS_GIT_SHA=$AGENTIC_GIT_SHA
AGENTIC_OS_LAYER=$TOP
EOF
chmod 644 "$ROOTFS/etc/agentic-os-build"
install -D -m 0755 "$SCRIPT_DIR/serial-marker" "$ROOTFS/usr/local/sbin/agentic-os-serial-marker"
install -D -m 0755 "$SCRIPT_DIR/session-marker" "$ROOTFS/usr/local/sbin/agentic-os-session-marker"
install -D -m 0644 "$SCRIPT_DIR/agentic-os-marker.service" "$ROOTFS/etc/systemd/system/agentic-os-marker.service"
install -D -m 0644 "$SCRIPT_DIR/agentic-os-session.service" "$ROOTFS/etc/systemd/system/agentic-os-session.service"
mkdir -p "$ROOTFS/etc/systemd/system/multi-user.target.wants" \
  "$ROOTFS/etc/systemd/system/graphical.target.wants"
ln -sfn /etc/systemd/system/agentic-os-marker.service \
  "$ROOTFS/etc/systemd/system/multi-user.target.wants/agentic-os-marker.service"
ln -sfn /etc/systemd/system/agentic-os-session.service \
  "$ROOTFS/etc/systemd/system/graphical.target.wants/agentic-os-session.service"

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

# binary:Package conserve le suffixe :amd64 des paquets non « all »,
# comme les manifestes .full de l'ISO source. Les lignes snap: ne viennent
# pas de dpkg ; on les recopie pour ne pas les faire disparaître au lot A.
# shellcheck disable=SC2016
chroot "$ROOTFS" dpkg-query -W --showformat='${binary:Package}\t${Version}\n' \
  | LC_ALL=en_US.UTF-8 sort >"$EXTRACT/casper/filesystem.manifest"
if [[ -f "$EXTRACT/casper/minimal.live.manifest.full" ]]; then
  grep '^snap:' "$EXTRACT/casper/minimal.live.manifest.full" >>"$EXTRACT/casper/filesystem.manifest" || true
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
test -L "$UPPER/etc/systemd/system/multi-user.target.wants/agentic-os-marker.service"
test -L "$UPPER/etc/systemd/system/graphical.target.wants/agentic-os-session.service"

LAYER_SIZE=$(du -sx --block-size=1 "$UPPER" | awk '{print $1}')
STEM=${TOP%.squashfs}
printf '%s\n' "$LAYER_SIZE" >"$EXTRACT/casper/${STEM}.size"
log "${STEM}.size = $LAYER_SIZE"

log "mksquashfs -comp zstd -Xcompression-level 19"
log_df "avant mksquashfs"
mksquashfs "$UPPER" "$EXTRACT/casper/$TOP" \
  -comp zstd -Xcompression-level 19 -b 1M -noappend \
  -processors "$(nproc)"
log_df "après mksquashfs"
stat -c 'squashfs_octets=%s' "$EXTRACT/casper/$TOP"

log "ajout de console=ttyS0,115200n8"
python3 "$SCRIPT_DIR/iso_tools.py" patch-tree "$EXTRACT"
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
forbidden=$(grep -R -n -E 'mitigations=off|fsck\.mode=skip' "${cmdline_dirs[@]}")
grep_rc=$?
set -e
if [[ "$grep_rc" -eq 0 ]]; then
  log "cmdline interdite : (mitigations=off|fsck.mode=skip)"
  printf '%s\n' "$forbidden" >&2
  exit 1
fi
if [[ "$grep_rc" -ne 1 ]]; then
  log "contrôle de cmdline en échec (grep code ${grep_rc})"
  printf '%s\n' "$forbidden" >&2
  exit 1
fi
log "cmdline sans (mitigations=off|fsck.mode=skip)"

rm -f "$EXTRACT/boot.catalog" "$EXTRACT/md5sum.txt"
log "régénération de md5sum.txt"
log_df "avant md5sum"
MD5_TMP="$WORK/md5sum.txt"
(
  cd "$EXTRACT"
  find . -type f -print0 | LC_ALL=C sort -z | xargs -0 md5sum
) >"$MD5_TMP"
mv "$MD5_TMP" "$EXTRACT/md5sum.txt"
log_df "après md5sum"

log "reconstruction de l'ISO (options El Torito lues sur la source)"
log_df "avant xorriso"
python3 "$SCRIPT_DIR/iso_tools.py" pack "$WORK/mkisofs.json" "$OUTPUT" "$EXTRACT"
chmod a+r "$OUTPUT"
log_df "après xorriso"

OUT_DIR=$(dirname "$OUTPUT")
sha256sum "$OUTPUT" | tee "$OUT_DIR/SHA256SUMS"
stat -c '%s' "$OUTPUT" | tee "$OUT_DIR/iso-size.txt"
cp "$LAYER_NOTE" "$OUT_DIR/layer-choice.txt"
cat >"$OUT_DIR/marker.env" <<EOF
AGENTIC_OS_VERSION=$AGENTIC_VERSION
AGENTIC_OS_DATE=$AGENTIC_BUILD_DATE
AGENTIC_OS_GIT_SHA=$AGENTIC_GIT_SHA
AGENTIC_OS_LAYER=$TOP
EOF
chmod a+r "$OUT_DIR/SHA256SUMS" "$OUT_DIR/iso-size.txt" "$OUT_DIR/layer-choice.txt" "$OUT_DIR/marker.env"

ISO_BYTES=$(stat -c '%s' "$OUTPUT")
log "ISO produite : $OUTPUT"
log "octets : $ISO_BYTES"
log "SHA256 : $(awk '{print $1}' "$OUT_DIR/SHA256SUMS")"

log "suppression du répertoire de travail"
umount_work
rm -rf "$WORK"
log_df "fin de la construction"
trap - EXIT
