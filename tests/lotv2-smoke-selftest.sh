#!/usr/bin/env bash
# Contrôle le parseur de fumée Agentic OS v2 sans démarrer QEMU.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Réutilise le journal de succès du lot C, déjà enrichi du bloc LOTV2.
bash "$ROOT/tests/lotc-smoke-selftest.sh" >/dev/null

# Construit un journal minimal PASS, puis retire le paquet welcome.
python3 - "$ROOT" "$tmp" <<'PY'
from pathlib import Path
import subprocess, sys
root = Path(sys.argv[1])
tmp = Path(sys.argv[2])
# Relit le journal PASS produit conceptuellement : on régénère via le selftest lot C
# en copiant le fixture interne n'est pas exposé. On reconstruit un journal compact.
text = r'''AGENTIC_OS_BOOT_MARKER
AGENTIC_OS_EFI=absent
AGENTIC_OS_CMDLINE=quiet splash console=ttyS0,115200n8 security=apparmor apparmor=1
--- MARKER ---
AGENTIC_OS_VERSION=0.3.0-lotC
AGENTIC_OS_GIT_SHA=0123456789abcdef0123456789abcdef01234567
--- KERNEL ---
7.0.0-30-generic
--- FAILED_UNITS_BEGIN ---
--- FAILED_UNITS_OBSERVABLE ---
--- FAILED_UNITS_END ---
--- FREE_BEGIN ---
Mem:            7000        1000        5000
--- FREE_END ---
AGENTIC_OS_SMOKE_DONE
AGENTIC_OS_LIGHTDM=active
--- LOTB_BEGIN ---
AGENTIC_OS_SNAPD=absent
AGENTIC_OS_FLATPAK=absent
AGENTIC_OS_UFW=active
AGENTIC_OS_UFW_INCOMING=deny
AGENTIC_OS_APPARMOR=active
AGENTIC_OS_SSHD=absent
AGENTIC_OS_VNC=absent
AGENTIC_OS_RDP=absent
AGENTIC_OS_EMPEROR_MENU=installed
AGENTIC_OS_EMPEROR_THEMES=installed
AGENTIC_OS_EMPEROR_CONFIG=installed
AGENTIC_OS_EMPEROR_UPDATER=installed
AGENTIC_OS_CURSOR_UNIT=present
AGENTIC_OS_CURSOR_TIMER=enabled
AGENTIC_OS_CURSOR_LIVE=skipped
AGENTIC_OS_CURSOR_CONDITION=no
AGENTIC_OS_XFCE4_TERMINAL=installed
AGENTIC_OS_DOCKER=installed
AGENTIC_OS_VLC=installed
AGENTIC_OS_CALAMARES=installed
AGENTIC_OS_XFCE_PANEL=present
AGENTIC_OS_XFDESKTOP=present
AGENTIC_OS_FIXED_PASSWORD=absent
AGENTIC_OS_CMDLINE_CLEAN=yes
AGENTIC_OS_HOLDS=none
--- LOTB_END ---
--- LOTC_BEGIN ---
AGENTIC_OS_LLAMA_SERVER=present
AGENTIC_OS_EMPEROR_IA=installed
AGENTIC_OS_EMPEROR_IA_VERSION=0.3.10
AGENTIC_OS_EMPEROR_IA_UNIT=installed
AGENTIC_OS_EMPEROR_IA_ENABLED=yes
AGENTIC_OS_EMPEROR_IA_ACTIVE=active
AGENTIC_OS_EMPEROR_IA_MODEL=present
AGENTIC_OS_EMPEROR_IA_SHA=ok
AGENTIC_OS_EMPEROR_IA_REPLY=200
AGENTIC_OS_EMPEROR_IA_DESKTOP=present
AGENTIC_OS_APPARMOR_LLAMA_KERNEL=/usr/bin/llama-server (enforce)
AGENTIC_OS_APPARMOR_IA_KERNEL=emperor-ia (enforce)
AGENTIC_OS_APPARMOR_LLAMA=enforce
AGENTIC_OS_APPARMOR_IA=enforce
AGENTIC_OS_EMPEROR_IA_API_FLAGS=present
AGENTIC_OS_EMPEROR_IA_CMDLINE_KEY=absent
AGENTIC_OS_EMPEROR_IA_GUEST_MEM=MemAvailable_KiB=123456 rss_kio=456789
AGENTIC_OS_EMPEROR_IA_SLOTS=404
AGENTIC_OS_EMPEROR_IA_SLOTS_AUTH=404
AGENTIC_OS_EMPEROR_IA_CURL_ARGV=clean
AGENTIC_OS_EMPEROR_IA_BIND=loopback
AGENTIC_OS_WHISPER=absent
AGENTIC_OS_PIPER=absent
--- LOTC_END ---
--- LOTV2_BEGIN ---
AGENTIC_OS_AGENTIC_CORE=installed
AGENTIC_OS_AGENTIC_CHAT=installed
AGENTIC_OS_AGENTIC_OFFICE=installed
AGENTIC_OS_AGENTIC_WELCOME=installed
AGENTIC_OS_ZRAM_PKG=installed
AGENTIC_OS_AGENTICD=present
AGENTIC_OS_AGENTIC_CHAT_BIN=present
AGENTIC_OS_AGENTIC_WELCOME_BIN=present
AGENTIC_OS_AGENTIC_DOCS=present
AGENTIC_OS_CU_STOP=present
AGENTIC_OS_AGENTICD_UNIT=present
AGENTIC_OS_AGENTS_SLICE=present
AGENTIC_OS_ZRAM_CONF=present
AGENTIC_OS_CHAT_DESKTOP=present
AGENTIC_OS_OFFICE_DESKTOP=present
AGENTIC_OS_WELCOME_DESKTOP=present
AGENTIC_OS_WELCOME_AUTOSTART=present
AGENTIC_OS_ZRAM_ZSTD=yes
AGENTIC_OS_ZRAM_HALF=yes
AGENTIC_OS_SHORTCUT_CHAT=yes
AGENTIC_OS_SHORTCUT_CU=yes
AGENTIC_OS_AGENTICD_ENABLED=enabled
AGENTIC_OS_LO_APPARMOR=loaded
AGENTIC_OS_LO_APPARMOR_UNIT=active/exited
--- LOTV2_END ---
AGENTIC_OS_JOURNAL_UNIT=inactive
AGENTIC_OS_EMPEROR_IA_RESTARTED=active
AGENTIC_OS_SESSION_MARKER
'''
(tmp / "serial-pass.log").write_text(text, encoding="utf-8")
PY

AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-pass.log" "$tmp/pass.txt"
grep -q '^resultat=PASS$' "$tmp/pass.txt"

sed 's/AGENTIC_OS_AGENTIC_WELCOME=installed/AGENTIC_OS_AGENTIC_WELCOME=absent/' \
  "$tmp/serial-pass.log" >"$tmp/serial-welcome.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-welcome.log" "$tmp/welcome.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand agentic-welcome est absent" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_AGENTIC_WELCOME' "$tmp/welcome.txt"

sed 's/AGENTIC_OS_AGENTS_SLICE=present/AGENTIC_OS_AGENTS_SLICE=absent/' \
  "$tmp/serial-pass.log" >"$tmp/serial-slice.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-slice.log" "$tmp/slice.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand agentic-agents.slice est absent" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_AGENTS_SLICE' "$tmp/slice.txt"

bash "$ROOT/build/lotv2-probe" --self-test
echo "lotv2-smoke-selftest ok"
