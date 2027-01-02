#!/usr/bin/env bash
# Contrôle le parseur de fumée sans démarrer QEMU.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

cat >"$tmp/serial-pass.log" <<'EOF'
AGENTIC_OS_BOOT_MARKER
AGENTIC_OS_EFI=absent
AGENTIC_OS_CMDLINE=quiet splash console=ttyS0,115200n8 security=apparmor apparmor=1
--- MARKER ---
AGENTIC_OS_VERSION=0.2.0-lotB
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
EOF

AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-pass.log" "$tmp/pass.txt"
grep -q '^resultat=PASS$' "$tmp/pass.txt"

sed 's/AGENTIC_OS_SNAPD=absent/AGENTIC_OS_SNAPD=present/' \
  "$tmp/serial-pass.log" >"$tmp/serial-fail.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-fail.log" "$tmp/fail.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand snapd est présent" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_SNAPD' "$tmp/fail.txt"

sed 's/AGENTIC_OS_CURSOR_LIVE=skipped/AGENTIC_OS_CURSOR_LIVE=installed/' \
  "$tmp/serial-pass.log" >"$tmp/serial-cursor.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-cursor.log" "$tmp/cursor.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand cursor est installé en live" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_CURSOR_LIVE' "$tmp/cursor.txt"

sed 's/AGENTIC_OS_CURSOR_TIMER=enabled/AGENTIC_OS_CURSOR_TIMER=static/' \
  "$tmp/serial-pass.log" >"$tmp/serial-timer.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-timer.log" "$tmp/timer.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand le minuteur Cursor est static" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_CURSOR_TIMER' "$tmp/timer.txt"

sed 's/AGENTIC_OS_CURSOR_CONDITION=no/AGENTIC_OS_CURSOR_CONDITION=yes/' \
  "$tmp/serial-pass.log" >"$tmp/serial-cond.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-cond.log" "$tmp/cond.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand la condition Cursor est yes" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_CURSOR_CONDITION' "$tmp/cond.txt"

sed 's/AGENTIC_OS_HOLDS=none/AGENTIC_OS_HOLDS=present/' \
  "$tmp/serial-pass.log" >"$tmp/serial-holds.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-holds.log" "$tmp/holds.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand un paquet est en hold" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_HOLDS' "$tmp/holds.txt"
echo "lotb-smoke-selftest ok"
