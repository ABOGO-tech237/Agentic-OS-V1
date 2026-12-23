#!/usr/bin/env bash
# Contrôle de l'identité « Agentic OS » dans un rootfs.
# usage : check-identity.sh ROOTFS
#         check-identity.sh --self-test
set -euo pipefail

REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
GRUB_THEME_PATH=/boot/grub/themes/agentic-braise/theme.txt
fail=0
ko() { echo "check-identity : $*" >&2; fail=1; }

# Thème GRUB du système installé : zz-agentic-os.cfg fixe GRUB_THEME, et le
# thème d'emperor-themes existe avec ses deux polices Montserrat.
check_grub_theme() {
  local root=$1 themes=$2 n
  n=$(grep -cE '^GRUB_THEME=' "$root/etc/default/grub.d/zz-agentic-os.cfg" 2>/dev/null || true)
  if [[ "$n" != 1 ]] || ! grep -qxF "GRUB_THEME=$GRUB_THEME_PATH" "$root/etc/default/grub.d/zz-agentic-os.cfg"; then
    ko "zz-agentic-os.cfg : GRUB_THEME=$GRUB_THEME_PATH attendu une fois (trouvé $n ligne(s) GRUB_THEME)"
  fi
  local f
  for f in theme.txt montserrat-16.pf2 montserrat-22.pf2; do
    [[ -f "$themes/boot/grub/themes/agentic-braise/$f" ]]       || ko "thème GRUB : $f absent d'emperor-themes"
  done
}

if [[ "${1:-}" == --self-test ]]; then
  fail=0
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  mkdir -p "$tmp/root/etc/default/grub.d" "$tmp/themes/boot/grub/themes/agentic-braise"
  zz="$tmp/root/etc/default/grub.d/zz-agentic-os.cfg"
  td="$tmp/themes/boot/grub/themes/agentic-braise"
  touch "$td/theme.txt" "$td/montserrat-16.pf2" "$td/montserrat-22.pf2"
  bad=0
  expect_rc() {
    fail=0
    check_grub_theme "$tmp/root" "$tmp/themes" 2>/dev/null
    if [[ "$fail" != "$2" ]]; then
      echo "check-identity autotest : cas « $1 » : $fail, attendu $2" >&2
      bad=1
    fi
  }
  echo "GRUB_THEME=$GRUB_THEME_PATH" > "$zz"
  expect_rc "thème complet" 0
  echo '# sans thème' > "$zz"
  expect_rc "GRUB_THEME absent" 1
  echo 'GRUB_THEME=/boot/grub/themes/autre/theme.txt' > "$zz"
  expect_rc "GRUB_THEME vers un autre thème" 1
  printf 'GRUB_THEME=%s
GRUB_THEME=%s
' "$GRUB_THEME_PATH" "$GRUB_THEME_PATH" > "$zz"
  expect_rc "GRUB_THEME en double" 1
  echo "GRUB_THEME=$GRUB_THEME_PATH" > "$zz"
  mv "$td/montserrat-22.pf2" "$tmp/garde"
  expect_rc "montserrat-22.pf2 absent" 1
  mv "$tmp/garde" "$td/montserrat-22.pf2"
  mv "$td/theme.txt" "$tmp/garde"
  expect_rc "theme.txt absent" 1
  if [[ "$bad" -ne 0 ]]; then exit 1; fi
  echo "check-identity autotest ok"
  exit 0
fi

ROOT=${1:?usage : check-identity.sh ROOTFS}

status=$(dpkg-query --admindir="$ROOT/var/lib/dpkg" -W -f='${Status}' agentic-os-identity 2>/dev/null || true)
[[ "$status" == "install ok installed" ]] || ko "agentic-os-identity n'est pas installé (${status:-absent})"

[[ -L "$ROOT/etc/os-release" && "$(readlink "$ROOT/etc/os-release")" == "../usr/lib/os-release" ]] \
  || ko "/etc/os-release n'est plus le lien ../usr/lib/os-release"

val() { sed -n "s/^$2=//p" "$ROOT/$1" | head -n1 | sed -e 's/^"//' -e 's/"$//'; }
expect() {
  local got
  got=$(val "$1" "$2")
  [[ "$got" == "$3" ]] || ko "$1 : $2 = « $got », attendu « $3 »"
}
expect usr/lib/os-release ID ubuntu
expect usr/lib/os-release ID_LIKE debian
expect usr/lib/os-release VERSION_ID 26.04
expect usr/lib/os-release VERSION_CODENAME resolute
expect usr/lib/os-release UBUNTU_CODENAME resolute
expect usr/lib/os-release NAME "Agentic OS"
expect usr/lib/os-release PRETTY_NAME "Agentic OS"
expect usr/lib/os-release LOGO agentic-os
if grep -q '^PRIVACY_POLICY_URL=' "$ROOT/usr/lib/os-release"; then
  ko "os-release contient encore PRIVACY_POLICY_URL"
fi
expect etc/lsb-release DISTRIB_ID Ubuntu
expect etc/lsb-release DISTRIB_RELEASE 26.04
expect etc/lsb-release DISTRIB_CODENAME resolute
expect etc/lsb-release DISTRIB_DESCRIPTION "Agentic OS"

for f in lsb-release issue issue.net; do
  [[ -L "$ROOT/etc/$f" ]] || ko "/etc/$f n'est pas un lien"
  [[ "$(readlink "$ROOT/etc/$f")" == "../usr/lib/agentic-os/$f" ]] \
    || ko "/etc/$f ne pointe pas vers ../usr/lib/agentic-os/$f"
done
grep -q '^Agentic OS ' "$ROOT/etc/issue" || ko "/etc/issue ne commence pas par Agentic OS"
grep -q '^Agentic OS ' "$ROOT/etc/issue.net" || ko "/etc/issue.net ne commence pas par Agentic OS"

diverts=$(dpkg-divert --admindir "$ROOT/var/lib/dpkg" --list 2>/dev/null || true)
for f in /usr/lib/os-release /etc/lsb-release /etc/issue /etc/issue.net; do
  grep -qx "diversion of $f to $f.ubuntu by agentic-os-identity" <<<"$diverts" \
    || ko "diversion absente : $f"
  [[ -e "$ROOT$f.ubuntu" ]] || ko "fichier d'origine absent : $f.ubuntu"
done

[[ -f "$ROOT/etc/default/grub.d/zz-agentic-os.cfg" ]] || ko "zz-agentic-os.cfg absent"
[[ -f "$ROOT/usr/share/icons/hicolor/scalable/apps/agentic-os.svg" ]] || ko "logo hicolor absent"

check_grub_theme "$ROOT" "$REPO_ROOT/packaging/emperor-themes/tree"

if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
echo "check-identity : identité Agentic OS conforme"
