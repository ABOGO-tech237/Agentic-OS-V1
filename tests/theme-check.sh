#!/usr/bin/env bash
# Contrôles du thème Braise : SVG, contraste, poids, activation.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
python3 "$ROOT/build/render-theme-assets.py" --check

postinst=$ROOT/packaging/emperor-themes/debian/postinst
if grep -vE '^[[:space:]]*#' "$postinst" | grep -q 'update-initramfs'; then
  echo "le postinst ne doit pas reconstruire l'initrd" >&2
  exit 1
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/etc/xdg/xdg-xubuntu/xfce4/xfconf/xfce-perchannel-xml"
cat > "$tmp/etc/xdg/xdg-xubuntu/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<channel name="xsettings" version="1.0">
  <property name="Net" type="empty">
    <property name="ThemeName" type="string" value="Greybird"/>
    <property name="IconThemeName" type="string" value="elementary-xfce-dark"/>
  </property>
  <property name="Xft" type="empty">
    <property name="DPI" type="int" value="-1"/>
  </property>
</channel>
EOF
mkdir -p "$tmp/etc/lightdm"
cat > "$tmp/etc/lightdm/lightdm-gtk-greeter.conf" <<'EOF'
[greeter]
font-name=Noto Sans 10
indicators=~host;~spacer;~clock
background=/usr/share/xfce4/backdrops/xubuntu-wallpaper.png
theme-name=Greybird
EOF
AGENTIC_SYSROOT=$tmp python3 "$ROOT/packaging/emperor-themes/tree/usr/libexec/agentic-os/apply-braise-theme"
xset=$tmp/etc/xdg/xdg-xubuntu/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml
grep -q 'value="Agentic-Braise"' "$xset"
grep -q 'value="-1"' "$xset"
grep -q 'elementary-xfce-dark' "$xset"
grep -q 'theme-name=Agentic-Braise' "$tmp/etc/lightdm/lightdm-gtk-greeter.conf"
grep -q 'font-name=Noto Sans 10' "$tmp/etc/lightdm/lightdm-gtk-greeter.conf"
grep -q 'indicators=~host;~spacer;~clock' "$tmp/etc/lightdm/lightdm-gtk-greeter.conf"
test -f "$tmp/etc/skel/.config/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml"
grep -q 'Agentic-Braise' "$tmp/etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfwm4.xml"
grep -q 'braise-1920x1080.jpg' "$tmp/etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-desktop.xml"
test -f "$ROOT/packaging/emperor-themes/tree/usr/share/backgrounds/agentic-os/braise-1920x1080.jpg"
echo "activation Braise : OK"
