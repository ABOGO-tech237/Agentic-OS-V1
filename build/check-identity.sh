#!/usr/bin/env bash
# Contrôle de l'identité « Agentic OS » dans un rootfs.
# usage : check-identity.sh ROOTFS
set -euo pipefail

ROOT=${1:?usage : check-identity.sh ROOTFS}
fail=0
ko() { echo "check-identity : $*" >&2; fail=1; }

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

if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
echo "check-identity : identité Agentic OS conforme"
