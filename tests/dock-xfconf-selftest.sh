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
mkdir -p "$HOME" "$XDG_CONFIG_HOME/xfce4/panel" "$XDG_DATA_HOME" "$XDG_RUNTIME_DIR" "$AGENTIC_APPLICATIONS_DIR"
chmod 700 "$XDG_RUNTIME_DIR"

"$XFCONFD" >/dev/null 2>&1 &
XFCONFD_PID=$!
trap 'kill "$XFCONFD_PID" >/dev/null 2>&1 || true; rm -rf "$WORKDIR"' EXIT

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

# Second passage : le marqueur empêche de réimposer le dock.
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
again=$(read_ids /panels/panel-2/plugin-ids)
if [[ "$again" != "$after_panel2" ]]; then
  echo "le second passage a modifié le dock : $after_panel2 -> $again" >&2
  exit 1
fi
echo "dock-xfconf-selftest ok"
EOS
