#!/bin/bash
# Lance une vraie session Xfce (Xvfb 1920x1080) dans la racine Xubuntu 26.04 et garde l'affichage :5.
# Usage : sudo tools/pinto/run-session.sh [install|start|stop]
set -euo pipefail
R=/workspace/agentic-os-pinto/rootfs
REPO=/workspace/agentic-os-pinto/repo
cmd=${1:-start}
mounts() { for m in proc sys dev dev/pts; do mountpoint -q $R/$m || mount --bind /$m $R/$m; done; mkdir -p $R/run/dbus; }
inroot() { unshare --uts chroot $R /bin/bash -c "hostname agentic; $1"; }
case $cmd in
install)
  mounts
  rm -f $R/usr/share/backgrounds/agentic-os/braise.png $R/usr/share/backgrounds/agentic-os/braise-centre.png
  cp -a $REPO/packaging/emperor-themes/tree/. $R/
  cp -a $REPO/packaging/emperor-ia/tree/. $R/
  chmod +x $R/usr/libexec/agentic-os/* $R/usr/bin/emperor-ia || true
  bash $REPO/packaging/emperor-themes/tree/usr/libexec/agentic-os/apply-pinto-theme $R
  chroot $R fc-cache -f >/dev/null
  chroot $R gtk-update-icon-cache -f /usr/share/icons/Agentic-Braise >/dev/null 2>&1 || true
  echo agentic > $R/etc/hostname
  grep -q agentic $R/etc/hosts || echo "127.0.1.1 agentic" >> $R/etc/hosts
  if ! chroot $R id armand >/dev/null 2>&1; then chroot $R useradd -m -s /bin/bash -c Armand armand; fi
  # re-copie la config skel (elle a pu changer)
  rm -rf $R/home/armand/.config/xfce4
  cp -a $R/etc/skel/.config $R/home/armand/
  # avatar : silhouette avatar-default de Papirus (pas de ~/.face)
  mkdir -p "$R/home/armand/Documents/Cours et rapports" $R/home/armand/Images $R/home/armand/Téléchargements $R/home/armand/Musique $R/home/armand/Vidéos $R/home/armand/Bureau
  chroot $R chown -R armand:armand /home/armand
  echo 'LANG=fr_FR.UTF-8' > $R/etc/default/locale
  echo INSTALLED ;;
start)
  mounts
  inroot "[ -e /tmp/.X5-lock ] || (Xvfb :5 -screen 0 1920x1080x24 -nolisten tcp +extension Composite +extension RANDR >/tmp/xvfb.log 2>&1 &); sleep 2; mkdir -p /run/dbus; [ -e /run/dbus/pid ] || dbus-daemon --system --fork; su - armand -c 'export DISPLAY=:5 LANG=fr_FR.UTF-8 LC_ALL=fr_FR.UTF-8 XDG_CURRENT_DESKTOP=XFCE DESKTOP_SESSION=xubuntu XDG_CONFIG_DIRS=/etc/xdg/xdg-xubuntu:/etc/xdg XDG_DATA_DIRS=/usr/share/xubuntu:/usr/share/xfce4:/usr/local/share/:/usr/share/ XDG_RUNTIME_DIR=/tmp/xdg-armand; mkdir -p /tmp/xdg-armand; chmod 700 /tmp/xdg-armand; dbus-launch --sh-syntax > /tmp/dbus-env; . /tmp/dbus-env; nohup xfce4-session >/tmp/xfce-session.log 2>&1 &'; sleep 12; echo STARTED" ;;
stop)
  # n'arrete que les processus de cette racine (session armand, Xvfb :5, dbus de la racine)
  for d in /proc/[0-9]*; do
    p=${d#/proc/}
    [[ $p =~ ^[0-9]+$ ]] || continue
    [ "$(readlink -f /proc/$p/root 2>/dev/null)" = "$R" ] && kill $p 2>/dev/null || true
  done
  rm -f $R/tmp/.X5-lock $R/tmp/.X11-unix/X5 $R/run/dbus/pid; echo STOPPED ;;
shot)
  inroot "DISPLAY=:5 import -window root /tmp/shot.png" && cp $R/tmp/shot.png ${2:-/workspace/agentic-os-pinto/shot.png}; echo SHOT ;;
run)
  printf '%s\n' "export DISPLAY=:5 LANG=fr_FR.UTF-8 LC_ALL=fr_FR.UTF-8 XDG_RUNTIME_DIR=/tmp/xdg-armand" ". /tmp/dbus-env" "cd ~" "$2" > $R/tmp/pinto-run.sh
  chmod 755 $R/tmp/pinto-run.sh
  inroot "su - armand -c 'bash /tmp/pinto-run.sh'" ;;
esac
