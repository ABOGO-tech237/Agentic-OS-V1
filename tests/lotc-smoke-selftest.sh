#!/usr/bin/env bash
# Contrôle le parseur de fumée du lot C sans démarrer QEMU.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

cat >"$tmp/serial-pass.log" <<'EOF'
AGENTIC_OS_BOOT_MARKER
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
EOF

AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-pass.log" "$tmp/pass.txt"
grep -q '^resultat=PASS$' "$tmp/pass.txt"

sed 's/AGENTIC_OS_EMPEROR_IA_ACTIVE=active/AGENTIC_OS_EMPEROR_IA_ACTIVE=inactive/' \
  "$tmp/serial-pass.log" >"$tmp/serial-active.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-active.log" "$tmp/active.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand le serveur est inactif" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_EMPEROR_IA_ACTIVE' "$tmp/active.txt"

sed 's/AGENTIC_OS_EMPEROR_IA_SHA=ok/AGENTIC_OS_EMPEROR_IA_SHA=bad/' \
  "$tmp/serial-pass.log" >"$tmp/serial-model.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-model.log" "$tmp/model.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand le SHA256 des modèles est faux" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_EMPEROR_IA_SHA' "$tmp/model.txt"

sed 's#/usr/bin/llama-server (enforce)#/usr/bin/llama-server (complain)#' \
  "$tmp/serial-pass.log" >"$tmp/serial-complain.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-complain.log" "$tmp/complain.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand le profil llama-server est en complain" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_APPARMOR_LLAMA_KERNEL' "$tmp/complain.txt"

sed 's/emperor-ia (enforce)/emperor-ia (unconfined)/' \
  "$tmp/serial-pass.log" >"$tmp/serial-unconfined.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-unconfined.log" "$tmp/unconfined.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand le profil emperor-ia est unconfined" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_APPARMOR_IA_KERNEL' "$tmp/unconfined.txt"

sed '/AGENTIC_OS_APPARMOR_IA_KERNEL=/d' \
  "$tmp/serial-pass.log" >"$tmp/serial-unloaded.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-unloaded.log" "$tmp/unloaded.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand le profil n'est pas chargé" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_APPARMOR_IA_KERNEL' "$tmp/unloaded.txt"

sed 's/AGENTIC_OS_EMPEROR_IA_REPLY=200/AGENTIC_OS_EMPEROR_IA_REPLY=401/' \
  "$tmp/serial-pass.log" >"$tmp/serial-reply.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-reply.log" "$tmp/reply.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand la réponse n'est pas 200" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_EMPEROR_IA_REPLY' "$tmp/reply.txt"

sed 's/AGENTIC_OS_EMPEROR_IA_MODEL=present/AGENTIC_OS_EMPEROR_IA_MODEL=absent/' \
  "$tmp/serial-pass.log" >"$tmp/serial-absent.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-absent.log" "$tmp/absent.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand le modèle est absent" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_EMPEROR_IA_MODEL' "$tmp/absent.txt"

sed 's/AGENTIC_OS_EMPEROR_IA_SLOTS=404/AGENTIC_OS_EMPEROR_IA_SLOTS=200/' \
  "$tmp/serial-pass.log" >"$tmp/serial-slots.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-slots.log" "$tmp/slots.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand GET /slots répond 200" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_EMPEROR_IA_SLOTS' "$tmp/slots.txt"

sed 's/AGENTIC_OS_EMPEROR_IA_SLOTS_AUTH=404/AGENTIC_OS_EMPEROR_IA_SLOTS_AUTH=200/' \
  "$tmp/serial-pass.log" >"$tmp/serial-slots-auth.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-slots-auth.log" "$tmp/slots-auth.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand GET /slots avec la clé répond 200" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_EMPEROR_IA_SLOTS_AUTH' "$tmp/slots-auth.txt"

sed 's/AGENTIC_OS_EMPEROR_IA_CURL_ARGV=clean/AGENTIC_OS_EMPEROR_IA_CURL_ARGV=leak/' \
  "$tmp/serial-pass.log" >"$tmp/serial-argv.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-argv.log" "$tmp/argv.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand la clé est dans l'argv de curl" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_EMPEROR_IA_CURL_ARGV' "$tmp/argv.txt"

sed 's/AGENTIC_OS_EMPEROR_IA_RESTARTED=active/AGENTIC_OS_EMPEROR_IA_RESTARTED=inactive/' \
  "$tmp/serial-pass.log" >"$tmp/serial-restart.log"
set +e
AGENTIC_EXPECT_EFI=absent bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-restart.log" "$tmp/restart.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le contrôle aurait dû échouer quand /health ne confirme pas la relance" >&2
  exit 1
fi
grep -q 'ECHEC AGENTIC_OS_EMPEROR_IA_RESTARTED' "$tmp/restart.txt"

cat >"$tmp/serial-noci.log" <<'EOF'
AGENTIC_OS_BOOT_MARKER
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
AGENTIC_OS_CI_PROBE=skipped
AGENTIC_OS_LIGHTDM=active
AGENTIC_OS_EMPEROR_IA_AUTOSTART=active
AGENTIC_OS_EMPEROR_IA_AUTOSTART_T60=active
AGENTIC_OS_EMPEROR_IA_HEALTH_T60=200
AGENTIC_OS_SESSION_MARKER
EOF
AGENTIC_EXPECT_EFI=absent AGENTIC_EXPECT_CI_PROBE=skipped \
  bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-noci.log" "$tmp/noci.txt"
grep -q '^resultat=PASS$' "$tmp/noci.txt"
printf '\n--- LOTC_BEGIN ---\n' >>"$tmp/serial-noci.log"
set +e
AGENTIC_EXPECT_EFI=absent AGENTIC_EXPECT_CI_PROBE=skipped \
  bash "$ROOT/tests/smoke-check.sh" "$tmp/serial-noci.log" "$tmp/noci-probe.txt"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "le boot sans credential aurait dû échouer si la sonde tourne" >&2
  exit 1
fi

bash "$ROOT/build/lotc-probe" --self-test
bash "$ROOT/build/session-marker" --self-test
bash "$ROOT/build/autostart-journal" --self-test
python3 "$ROOT/build/iso_tools.py" iso-level-self-test
bash "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/start-server" --self-test

# Retirer --no-slots du seul bloc exec : l'autotest doit échouer.
awk '
  /^exec "\$server" \\$/ { capture = 1 }
  capture && index($0, "--no-slots") { next }
  { print }
  capture && $0 !~ /\\$/ { capture = 0 }
' "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/start-server" >"$tmp/start-server"
chmod 755 "$tmp/start-server"
set +e
bash "$tmp/start-server" --self-test
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "l'autotest a accepté un exec sans --no-slots" >&2
  exit 1
fi

root=$tmp/root
mkdir -p "$root/usr/share/emperor-ia/models" \
  "$root/usr/lib/systemd/user" \
  "$root/etc/systemd/user/default.target.wants"
printf 'aaaa' >"$root/usr/share/emperor-ia/models/a.gguf"
printf 'bbbb' >"$root/usr/share/emperor-ia/models/b.gguf"
sha_a=$(sha256sum "$root/usr/share/emperor-ia/models/a.gguf" | awk '{print $1}')
sha_b=$(sha256sum "$root/usr/share/emperor-ia/models/b.gguf" | awk '{print $1}')
pin=$root/usr/share/emperor-ia/models.pin
printf '4b\thttps://example.invalid/a\t%s\t4\ta.gguf\n' "$sha_a" >"$pin"
printf '1.7b\thttps://example.invalid/b\t%s\t4\tb.gguf\n' "$sha_b" >>"$pin"
printf '%s\n' '[Unit]' 'Description=test' '[Service]' 'ExecStart=/bin/true' \
  '[Install]' 'WantedBy=default.target' \
  >"$root/usr/lib/systemd/user/emperor-ia-server.service"
ln -s /usr/lib/systemd/user/emperor-ia-server.service \
  "$root/etc/systemd/user/default.target.wants/emperor-ia-server.service"
report=$(bash "$ROOT/build/verify-installed-models.sh" "$root")
grep -qx 'modele=present' <<<"$report"
grep -qx 'sha=ok' <<<"$report"
grep -qx 'service=enabled' <<<"$report"

rm -f "$root/usr/share/emperor-ia/models/b.gguf"
set +e
bash "$ROOT/build/verify-installed-models.sh" "$root" >"$tmp/missing.out" 2>"$tmp/missing.err"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "un GGUF absent a été accepté" >&2
  exit 1
fi
grep -q 'modele=absent' "$tmp/missing.err"

printf 'bbbb' >"$root/usr/share/emperor-ia/models/b.gguf"
printf 'zz' >>"$root/usr/share/emperor-ia/models/b.gguf"
set +e
bash "$ROOT/build/verify-installed-models.sh" "$root" >"$tmp/bad.out" 2>"$tmp/bad.err"
status=$?
set -e
if [[ "$status" -eq 0 ]]; then
  echo "un SHA256 faux a été accepté" >&2
  exit 1
fi
grep -q 'sha=bad' "$tmp/bad.err"

echo "lotc-smoke-selftest ok"
