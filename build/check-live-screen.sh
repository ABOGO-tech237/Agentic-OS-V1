#!/usr/bin/env bash
# Contrôle du maintien de l'écran allumé en session live.
# usage : check-live-screen.sh ROOTFS   (racine de l'image, les deux couches réunies)
#         check-live-screen.sh --self-test
# GNU GPL v3.
set -euo pipefail

SCRIPT=usr/libexec/agentic-os/live-keep-screen-on
DESKTOP=etc/xdg/autostart/agentic-os-live-screen.desktop

check() {
  local root=$1 fail=0
  ko() { echo "check-live-screen : $*" >&2; fail=1; }

  [[ -f "$root/$SCRIPT" ]] || ko "/$SCRIPT absent"
  [[ -x "$root/$SCRIPT" ]] || ko "/$SCRIPT non exécutable"
  [[ -f "$root/$DESKTOP" ]] || ko "/$DESKTOP absent"

  if [[ -f "$root/$SCRIPT" ]]; then
    grep -q '^LIVE_MARKER=/cdrom/casper$' "$root/$SCRIPT" \
      || ko "la condition live n'est pas /cdrom/casper"
    grep -q 'if \[\[ ! -d "\$LIVE_MARKER" \]\]; then' "$root/$SCRIPT" \
      || ko "pas de sortie immédiate hors session live"
    if grep -nE 'LIVE_MARKER=.*\$\{' "$root/$SCRIPT" >/dev/null; then
      ko "la condition live peut être remplacée par l'environnement"
    fi
    bash -n "$root/$SCRIPT" || ko "/$SCRIPT : erreur de syntaxe"
  fi

  if [[ -f "$root/$DESKTOP" ]]; then
    grep -qx 'Exec=/usr/libexec/agentic-os/live-keep-screen-on' "$root/$DESKTOP" \
      || ko "/$DESKTOP ne lance pas /$SCRIPT"
    grep -qx 'OnlyShowIn=XFCE;' "$root/$DESKTOP" || ko "/$DESKTOP sans OnlyShowIn=XFCE;"
    if grep -qE '^(Hidden|X-XFCE-Autostart-Override)=true' "$root/$DESKTOP"; then
      ko "/$DESKTOP est désactivé"
    fi
    if command -v desktop-file-validate >/dev/null 2>&1; then
      desktop-file-validate "$root/$DESKTOP" || ko "/$DESKTOP invalide"
    fi
  fi

  # Rien dans /etc/skel ni dans les réglages xfconf système : le système
  # installé et l'utilisateur créé par useradd -m gardent leurs réglages.
  local f
  while IFS= read -r f; do
    ko "valeur d'écran ou d'énergie livrée hors du script live : ${f#"$root"}"
  done < <(find "$root/etc/skel" "$root/etc/xdg" -type f \( -name 'xfce4-screensaver.xml' -o -name 'xfce4-power-manager.xml' \) \
             -exec grep -lE 'idle-activation|dpms-|inactivity-|lid-action|lock-screen-suspend' {} + 2>/dev/null || true)
  if [[ -e "$root/etc/skel/.config/autostart/agentic-os-live-screen.desktop" ]]; then
    ko "entrée d'autostart dans /etc/skel"
  fi
  # Pas de masquage des cibles de veille.
  for t in sleep.target suspend.target hibernate.target; do
    if [[ -L "$root/etc/systemd/system/$t" && "$(readlink "$root/etc/systemd/system/$t")" == /dev/null ]]; then
      ko "$t masquée"
    fi
  done

  if (( fail )); then
    return 1
  fi
  echo "check-live-screen : conforme"
}

self_test() {
  local repo tmp
  repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
  tmp=$(mktemp -d)
  mkdir -p "$tmp/ok/usr/libexec/agentic-os" "$tmp/ok/etc/xdg/autostart" "$tmp/ok/etc/skel"
  cp "$repo/packaging/emperor-config/tree/$SCRIPT" "$tmp/ok/$SCRIPT"
  cp "$repo/packaging/emperor-config/tree/$DESKTOP" "$tmp/ok/$DESKTOP"
  check "$tmp/ok" >/dev/null || { echo "autotest : la référence aurait dû passer" >&2; rm -rf "$tmp"; exit 1; }

  negative() {
    local name=$1
    if check "$tmp/$name" >/dev/null 2>&1; then
      echo "autotest : le cas négatif « $name » aurait dû échouer" >&2
      rm -rf "$tmp"
      exit 1
    fi
  }
  cp -a "$tmp/ok" "$tmp/sans-script"; rm "$tmp/sans-script/$SCRIPT"; negative sans-script
  cp -a "$tmp/ok" "$tmp/sans-desktop"; rm "$tmp/sans-desktop/$DESKTOP"; negative sans-desktop
  cp -a "$tmp/ok" "$tmp/non-executable"; chmod 644 "$tmp/non-executable/$SCRIPT"; negative non-executable
  cp -a "$tmp/ok" "$tmp/condition-remplacable"
  sed -i 's|^LIVE_MARKER=/cdrom/casper$|LIVE_MARKER=${AGENTIC_LIVE_MARKER:-/cdrom/casper}|' "$tmp/condition-remplacable/$SCRIPT"
  negative condition-remplacable
  cp -a "$tmp/ok" "$tmp/skel"
  mkdir -p "$tmp/skel/etc/skel/.config/xfce4/xfconf/xfce-perchannel-xml"
  printf '%s\n' '<channel name="xfce4-power-manager" version="1.0"><property name="xfce4-power-manager" type="empty"><property name="dpms-enabled" type="bool" value="false"/></property></channel>' \
    > "$tmp/skel/etc/skel/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-power-manager.xml"
  negative skel
  cp -a "$tmp/ok" "$tmp/masque"
  mkdir -p "$tmp/masque/etc/systemd/system"; ln -s /dev/null "$tmp/masque/etc/systemd/system/sleep.target"
  negative masque

  rm -rf "$tmp"
  echo "check-live-screen autotest ok"
}

if [[ "${1:-}" == "--self-test" ]]; then
  self_test
  exit 0
fi
check "${1:?usage : check-live-screen.sh ROOTFS | --self-test}"
