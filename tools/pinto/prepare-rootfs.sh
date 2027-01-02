#!/bin/bash
# Prépare la racine Xubuntu 26.04 (resolute) qui sert au rendu réel.
set -e
R=/workspace/agentic-os-pinto/rootfs
cat > $R/etc/apt/sources.list <<EOF
deb http://archive.ubuntu.com/ubuntu resolute main universe
deb http://archive.ubuntu.com/ubuntu resolute-updates main universe
EOF
for m in proc sys dev dev/pts; do mountpoint -q $R/$m || mount --bind /$m $R/$m; done
cp /etc/resolv.conf $R/etc/resolv.conf
cat > $R/usr/sbin/policy-rc.d <<EOF
#!/bin/sh
exit 101
EOF
chmod +x $R/usr/sbin/policy-rc.d
export DEBIAN_FRONTEND=noninteractive
chroot $R apt-get update -q
chroot $R apt-get install -y -q --no-install-recommends locales tzdata
chroot $R bash -c "sed -i 's/^# *fr_FR.UTF-8/fr_FR.UTF-8/' /etc/locale.gen; grep -q '^fr_FR.UTF-8' /etc/locale.gen || echo 'fr_FR.UTF-8 UTF-8' >> /etc/locale.gen; locale-gen; ln -sf /usr/share/zoneinfo/Africa/Douala /etc/localtime"
PKGS="xfce4-session xfwm4 xfce4-panel xfdesktop4 thunar xfce4-terminal xfce4-settings xfconf xfce4-whiskermenu-plugin xfce4-notifyd xfce4-pulseaudio-plugin xfce4-power-manager xfce4-power-manager-plugins xfce4-notifyd mousepad lightdm lightdm-gtk-greeter xserver-xephyr xvfb xauth plymouth plymouth-themes plymouth-label grub-common grub-pc-bin xorriso mtools dbus dbus-x11 at-spi2-core fonts-jetbrains-mono fonts-dejavu-core papirus-icon-theme greybird-gtk-theme elementary-xfce-icon-theme adwaita-icon-theme dmz-cursor-theme x11-utils x11-xserver-utils xdotool imagemagick python3 python3-gi gir1.2-gtk-3.0 librsvg2-common gvfs thunar-volman xfce4-notifyd libnotify-bin xfce4-appfinder exo-utils gnome-themes-extra"
chroot $R apt-get install -y -q --no-install-recommends $PKGS
for p in plymouth-x11 xubuntu-default-settings; do chroot $R apt-get install -y -q --no-install-recommends $p || echo "SKIP $p"; done
echo ROOTFS_READY
