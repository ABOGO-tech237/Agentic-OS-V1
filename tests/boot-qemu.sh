#!/usr/bin/env bash
# Démarre l'ISO en BIOS (SeaBIOS), UEFI (OVMF) ou UEFI Secure Boot.
set -euo pipefail

if [[ $# -ne 3 ]]; then
  echo "usage: $0 bios|uefi|uefi-sb ISO.iso RÉPERTOIRE_RESULTATS" >&2
  exit 1
fi

MODE=$1
ISO=$2
RESULTS=$3
case "$MODE" in
  bios|uefi|uefi-sb|offline|noci) ;;
  *) echo "mode inconnu : $MODE" >&2; exit 1 ;;
esac

if [[ ! -f "$ISO" ]]; then
  echo "ISO introuvable : $ISO" >&2
  exit 1
fi

command -v qemu-system-x86_64 >/dev/null
mkdir -p "$RESULTS"
RESULTS=$(cd "$RESULTS" && pwd)
ISO=$(readlink -f "$ISO")

MEM_MIB=${QEMU_MEM_MIB:-7680}
TIMEOUT=${QEMU_BOOT_TIMEOUT:-2400}
SMP=${QEMU_SMP:-2}
INNER=$((TIMEOUT - 30))
if [[ "$INNER" -lt 60 ]]; then
  INNER=$TIMEOUT
fi

echo "===== mémoire hôte avant QEMU ====="
free -m || true
awk '/MemAvailable/ {print "MemAvailable_KiB="$2}' /proc/meminfo || true

if test -w /dev/kvm; then
  ACCEL=kvm
  echo "KVM: test -w /dev/kvm réussi, accélération kvm"
else
  ACCEL=tcg
  echo "KVM: test -w /dev/kvm négatif, repli TCG"
fi
echo "QEMU firmware=$MODE accel=$ACCEL mem_mib=$MEM_MIB (7680 Mio = 7,5 Gio quand mem_mib=7680) timeout_s=$TIMEOUT"

OVMF_ARGS=()
if [[ "$MODE" == "uefi-sb" ]]; then
  code=/usr/share/OVMF/OVMF_CODE_4M.secboot.fd
  vars=/usr/share/OVMF/OVMF_VARS_4M.ms.fd
  if [[ ! -f "$code" || ! -f "$vars" ]]; then
    echo "firmware Secure Boot introuvable ($code ou $vars)" >&2
    exit 1
  fi
  echo "OVMF Secure Boot code=$code vars=$vars machine=q35,smm=on"
  OVMF_ARGS=(--ovmf-code "$code" --ovmf-vars "$vars")
elif [[ "$MODE" == "uefi" ]]; then
  code=""
  for cand in \
    /usr/share/OVMF/OVMF_CODE_4M.fd \
    /usr/share/OVMF/OVMF_CODE.fd \
    /usr/share/ovmf/OVMF_CODE_4M.fd
  do
    if [[ -f "$cand" ]]; then
      code=$cand
      break
    fi
  done
  if [[ -z "$code" ]]; then
    echo "firmware OVMF introuvable" >&2
    exit 1
  fi
  vars=${code//CODE/VARS}
  if [[ ! -f "$vars" ]]; then
    echo "variables OVMF introuvables : $vars" >&2
    exit 1
  fi
  echo "OVMF code=$code vars=$vars"
  OVMF_ARGS=(--ovmf-code "$code" --ovmf-vars "$vars")
fi

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
set +e
timeout --foreground --kill-after=20s "$TIMEOUT" \
  python3 "$SCRIPT_DIR/qemu_harness.py" \
  --firmware "$MODE" \
  --iso "$ISO" \
  --results "$RESULTS" \
  --accel "$ACCEL" \
  --memory "$MEM_MIB" \
  --timeout "$INNER" \
  --smp "$SMP" \
  "${OVMF_ARGS[@]}"
HARNESS=$?
set -e
echo "harness_exit=$HARNESS"

export AGENTIC_EXPECT_KERNEL="${AGENTIC_EXPECT_KERNEL:-7.0.0-30-generic}"
case "$MODE" in
  bios|offline|noci)
    export AGENTIC_EXPECT_EFI=absent
    ;;
  uefi|uefi-sb)
    export AGENTIC_EXPECT_EFI=present
    ;;
esac
if [[ "$MODE" == "uefi-sb" ]]; then
  export AGENTIC_REQUIRE_SECURE_BOOT=1
else
  export AGENTIC_REQUIRE_SECURE_BOOT=0
fi
if [[ "$MODE" == "offline" ]]; then
  export AGENTIC_OFFLINE=1
else
  export AGENTIC_OFFLINE=0
fi
if [[ "$MODE" == "noci" ]]; then
  export AGENTIC_EXPECT_CI_PROBE=skipped
else
  export AGENTIC_EXPECT_CI_PROBE=ran
fi
set +e
bash "$SCRIPT_DIR/smoke-check.sh" \
  "$RESULTS/serial-${MODE}.log" \
  "$RESULTS/smoke-${MODE}.txt" \
  "${MARKER_ENV:-}" \
  "$RESULTS/screen-${MODE}.png"
SMOKE=$?
set -e
echo "smoke_exit=$SMOKE"

if [[ "$HARNESS" -eq 124 ]]; then
  echo "QEMU interrompu : timeout de ${TIMEOUT}s atteint (code 124)" >&2
  exit 124
fi
if [[ "$HARNESS" -ne 0 ]]; then
  echo "harnais QEMU en échec (code ${HARNESS})" >&2
  exit "$HARNESS"
fi
if [[ "$SMOKE" -ne 0 ]]; then
  exit "$SMOKE"
fi
exit 0
