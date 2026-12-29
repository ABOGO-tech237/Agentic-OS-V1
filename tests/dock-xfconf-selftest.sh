#!/usr/bin/env bash
# Test de comportement du dock sous dbus-run-session et un vrai xfconfd.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

if ! command -v dbus-run-session >/dev/null 2>&1; then
  echo "dbus-run-session absent" >&2
  exit 1
fi
if ! command -v xfconf-query >/dev/null 2>&1; then
  echo "xfconf-query absent" >&2
  exit 1
fi

XFCONFD=""
for candidate in \
  /usr/lib/x86_64-linux-gnu/xfce4/xfconf/xfconfd \
  /usr/lib/xfce4/xfconf/xfconfd \
  /usr/libexec/xfconfd; do
  if [[ -x "$candidate" ]]; then
    XFCONFD=$candidate
    break
  fi
done
if [[ -z "$XFCONFD" ]]; then
  echo "xfconfd introuvable" >&2
  exit 1
fi

dbus-run-session -- bash -s "$ROOT" "$XFCONFD" <<'EOS'
set -euo pipefail
ROOT=$1
XFCONFD=$2
WORKDIR=$(mktemp -d)
trap 'rm -rf "$WORKDIR"' EXIT
export HOME="$WORKDIR/home"
export XDG_CONFIG_HOME="$HOME/.config"
export XDG_DATA_HOME="$HOME/.local/share"
export XDG_RUNTIME_DIR="$WORKDIR/run"
export AGENTIC_APPLICATIONS_DIR="$WORKDIR/applications"
mkdir -p "$HOME" "$XDG_CONFIG_HOME/xfce4/panel" "$XDG_DATA_HOME" "$XDG_RUNTIME_DIR" "$AGENTIC_APPLICATIONS_DIR" "$WORKDIR/bin"
chmod 700 "$XDG_RUNTIME_DIR"
# Ne jamais recharger le vrai panneau de la machine de test.
cat >"$WORKDIR/bin/xfce4-panel" <<'EOF'
#!/bin/sh
printf '%s\n' "$*" >>"${AGENTIC_PANEL_LOG:-/dev/null}"
exit 0
EOF
chmod 755 "$WORKDIR/bin/xfce4-panel"
export PATH="$WORKDIR/bin:$PATH"
export AGENTIC_PANEL_LOG="$WORKDIR/panel.log"
export AGENTIC_OFFICE_INTEGRATE="$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
: >"$AGENTIC_PANEL_LOG"

"$XFCONFD" >/dev/null 2>&1 &
XFCONFD_PID=$!
trap 'kill "$XFCONFD_PID" >/dev/null 2>&1 || true; wait "$XFCONFD_PID" >/dev/null 2>&1 || true; rm -rf "$WORKDIR" || true' EXIT

for _ in $(seq 1 50); do
  if xfconf-query -c xfce4-panel -l >/dev/null 2>&1; then
    break
  fi
  sleep 0.1
done

write_ids() {
  local prop=$1
  shift
  local args=()
  local id
  for id in "$@"; do
    args+=(-t int -s "$id")
  done
  xfconf-query -c xfce4-panel -p "$prop" -n -a "${args[@]}"
}

read_ids() {
  xfconf-query -c xfce4-panel -p "$1" | awk '/^[0-9]+$/ {print $1}' | tr '\n' ' ' | sed 's/[[:space:]]*$//'
}

for id in 1 2 3 4 5 6 7 8; do
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -n -t string -s tasklist
done
for id in 11 12 13 14 15 17; do
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -n -t string -s launcher
  mkdir -p "$XDG_CONFIG_HOME/xfce4/panel/launcher-${id}"
done
xfconf-query -c xfce4-panel -p /plugins/plugin-16 -n -t string -s separator
write_ids /panels/panel-1/plugin-ids 1 2 3 4 5 6 7 8
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17
xfconf-query -c xfce4-panel -p /panels -n -a -t int -s 1 -t int -s 2

cat >"$AGENTIC_APPLICATIONS_DIR/agentic-chat.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Agentic Chat
Exec=agentic-chat
Icon=agentic-os
EOF
for name in agentic-docs agentic-sheets agentic-slides; do
  cat >"$AGENTIC_APPLICATIONS_DIR/${name}.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=${name}
Exec=${name}
Icon=libreoffice-writer
EOF
done

# Copie numérotée XFCE du lanceur v1 sur le dock.
mkdir -p "$XDG_CONFIG_HOME/xfce4/panel/launcher-17"
cat >"$XDG_CONFIG_HOME/xfce4/panel/launcher-17/17985458331.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Assistant Agentic
Exec=emperor-ia
X-XFCE-Source=file:///usr/share/applications/emperor-ia.desktop
EOF
xfconf-query -c xfce4-panel -p /plugins/plugin-17/items -n -t string -a -s 17985458331.desktop

start_panel1=$(read_ids /panels/panel-1/plugin-ids)
start_panel2=$(read_ids /panels/panel-2/plugin-ids)

bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"

after_panel1=$(read_ids /panels/panel-1/plugin-ids)
after_panel2=$(read_ids /panels/panel-2/plugin-ids)

if [[ "$after_panel1" != "$start_panel1" ]]; then
  echo "panel-1 a été modifié : $start_panel1 -> $after_panel1" >&2
  exit 1
fi

python3 - "$start_panel2" "$after_panel2" <<'PY'
import sys
start = sys.argv[1].split()
after = sys.argv[2].split()
for item in start:
    if item not in after:
        raise SystemExit(f"identifiant de départ perdu : {item} dans {after}")
if after[-1] != "17":
    raise SystemExit(f"le dernier plugin n'est plus 17 : {after}")
if "16" not in after:
    raise SystemExit(f"séparateur absent : {after}")
sep = after.index("16")
# Les lanceurs ajoutés doivent être avant le séparateur.
added = [item for item in after if item not in start]
if not added:
    raise SystemExit(f"aucun lanceur ajouté : {after}")
for item in added:
    if after.index(item) > sep:
        raise SystemExit(f"lanceur {item} placé après le séparateur : {after}")
print("ordre ok", after)
PY

first_reloads=$(grep -c -- '-r' "$AGENTIC_PANEL_LOG" || true)
if [[ "${first_reloads:-0}" -ne 1 ]]; then
  echo "rechargement du panneau attendu une fois, obtenu ${first_reloads:-0}" >&2
  cat "$AGENTIC_PANEL_LOG" >&2 || true
  exit 1
fi

# Second passage : le marqueur empêche de réimposer le dock.
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
again=$(read_ids /panels/panel-2/plugin-ids)
if [[ "$again" != "$after_panel2" ]]; then
  echo "le second passage a modifié le dock : $after_panel2 -> $again" >&2
  exit 1
fi

# Un lanceur déjà présent sur panel-1 ne doit jamais être copié dans le dock.
xfconf-query -c xfce4-panel -p /plugins/plugin-30 -n -t string -s launcher
mkdir -p "$XDG_CONFIG_HOME/xfce4/panel/launcher-30"
write_ids /panels/panel-1/plugin-ids 1 2 3 4 5 6 7 8 30
rm -f "$HOME/.config/agentic-chat/desktop-integrated" \
  "$HOME/.config/agentic-chat/desktop-integrated-v2" \
  "$HOME/.config/agentic-office/desktop-integrated" \
  "$HOME/.config/agentic-office/desktop-integrated-v2"
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
panel1_after_foreign=$(read_ids /panels/panel-1/plugin-ids)
panel2_after_foreign=$(read_ids /panels/panel-2/plugin-ids)
if [[ "$panel1_after_foreign" != "1 2 3 4 5 6 7 8 30" ]]; then
  echo "panel-1 a perdu le lanceur 30 : $panel1_after_foreign" >&2
  exit 1
fi
case " $panel2_after_foreign " in
  *" 30 "*)
    echo "le lanceur 30 de panel-1 a été copié dans le dock : $panel2_after_foreign" >&2
    exit 1
    ;;
esac

# Mise à niveau depuis bdeb10f : marqueur déjà posé, lanceurs après le séparateur.
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 18 19 20 17
printf 'ok\n' >"$HOME/.config/agentic-chat/desktop-integrated"
printf 'ok\n' >"$HOME/.config/agentic-office/desktop-integrated"
rm -f "$HOME/.config/agentic-chat/desktop-integrated-v2" \
  "$HOME/.config/agentic-office/desktop-integrated-v2"
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
upgraded=$(read_ids /panels/panel-2/plugin-ids)
python3 - "$upgraded" <<'PY'
import sys
ids = sys.argv[1].split()
if ids[-1] != "17":
    raise SystemExit(f"le dernier plugin n'est plus 17 : {ids}")
if "16" not in ids:
    raise SystemExit(f"séparateur absent : {ids}")
sep = ids.index("16")
for item in ("18", "19", "20"):
    if item not in ids:
        raise SystemExit(f"lanceur {item} absent après réparation : {ids}")
    if ids.index(item) > sep:
        raise SystemExit(f"lanceur {item} encore après le séparateur : {ids}")
print("upgrade ok", ids)
PY

reloads=$(grep -c -- '-r' "$AGENTIC_PANEL_LOG" || true)
if [[ "${reloads:-0}" -lt 1 ]]; then
  echo "le panneau n'a pas été rechargé" >&2
  exit 1
fi
echo "dock-xfconf-selftest ok"
EOS
