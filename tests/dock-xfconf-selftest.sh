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
export AGENTIC_CHAT_INTEGRATE="$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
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
for id in 11 12 13 14 15; do
  printf '[Desktop Entry]\nType=Application\nName=Base %s\nExec=base-%s\n' "$id" "$id" \
    >"$XDG_CONFIG_HOME/xfce4/panel/launcher-${id}/base-${id}.desktop"
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -n -t string -a -s "base-${id}.desktop"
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

assert_dock() {
  local ids=$1
  python3 - "$ids" "$XDG_CONFIG_HOME/xfce4/panel" <<'PY'
import subprocess
import sys
from pathlib import Path

ids = sys.argv[1].split()
panel = Path(sys.argv[2])
wanted = (
    "agentic-chat.desktop",
    "agentic-docs.desktop",
    "agentic-sheets.desktop",
    "agentic-slides.desktop",
)
found: dict[str, str] = {}
for plugin_id in ids:
    names: set[str] = set()
    queried = subprocess.run(
        ["xfconf-query", "-c", "xfce4-panel", "-p", f"/plugins/plugin-{plugin_id}/items"],
        text=True,
        capture_output=True,
    )
    if queried.returncode == 0:
        for line in queried.stdout.splitlines():
            value = line.strip()
            if value and not value.startswith("Value") and not value.startswith("["):
                names.add(value)
    kind = subprocess.run(
        ["xfconf-query", "-c", "xfce4-panel", "-p", f"/plugins/plugin-{plugin_id}"],
        text=True,
        capture_output=True,
    )
    launcher = panel / f"launcher-{plugin_id}"
    if kind.returncode == 0 and kind.stdout.splitlines()[:1] == ["launcher"]:
        desktops = list(launcher.glob("*.desktop")) if launcher.is_dir() else []
        if not desktops:
            raise SystemExit(f"lanceur vide encore sur le dock : {plugin_id} dans {ids}")
    if launcher.is_dir():
        for desktop in launcher.glob("*.desktop"):
            names.add(desktop.name)
            text = desktop.read_text(encoding="utf-8", errors="replace")
            for wanted_name in wanted:
                if f"/{wanted_name}" in text or desktop.name == wanted_name:
                    names.add(wanted_name)
    for wanted_name in wanted:
        if wanted_name in names:
            if wanted_name in found and found[wanted_name] != plugin_id:
                raise SystemExit(f"{wanted_name} présent deux fois : {found[wanted_name]} et {plugin_id}")
            found[wanted_name] = plugin_id
missing = [name for name in wanted if name not in found]
if missing:
    raise SystemExit(f"lanceurs absents du dock : {missing} dans {ids}")
if "16" not in ids:
    raise SystemExit(f"séparateur absent : {ids}")
sep = ids.index("16")
if ids[-1] != found["agentic-chat.desktop"]:
    raise SystemExit(f"le ∞ (Agentic Chat) n'est pas en dernier : {ids}")
for name in ("agentic-docs.desktop", "agentic-sheets.desktop", "agentic-slides.desktop"):
    if ids.index(found[name]) > sep:
        raise SystemExit(f"{name} est après le séparateur : {ids}")
docs_at = ids.index(found["agentic-docs.desktop"])
sheets_at = ids.index(found["agentic-sheets.desktop"])
slides_at = ids.index(found["agentic-slides.desktop"])
if not (docs_at < sheets_at < slides_at < sep):
    raise SystemExit(f"ordre Docs/Sheets/Slides incorrect : {ids}")
print("dock ok", ids, found)
PY
}

assert_dock "$after_panel2"
python3 - "$start_panel2" "$after_panel2" <<'PY'
import sys
start = sys.argv[1].split()
after = sys.argv[2].split()
for item in start:
    if item not in after:
        raise SystemExit(f"identifiant de départ perdu : {item} dans {after}")
PY

first_reloads=$(grep -c -- '-r' "$AGENTIC_PANEL_LOG" || true)
if [[ "${first_reloads:-0}" -ne 1 ]]; then
  echo "rechargement du panneau attendu une fois, obtenu ${first_reloads:-0}" >&2
  cat "$AGENTIC_PANEL_LOG" >&2 || true
  exit 1
fi

# Second passage sans --force : les marqueurs restent en place, le dock ne bouge pas.
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
again=$(read_ids /panels/panel-2/plugin-ids)
if [[ "$again" != "$after_panel2" ]]; then
  echo "le second passage a modifié le dock : $after_panel2 -> $again" >&2
  exit 1
fi
assert_dock "$again"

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
# Les greffons 2 et 3 de panel-1 ne doivent pas apparaître sur le dock.
case " $panel2_after_foreign " in
  *" 2 "*|*" 3 "*)
    echo "panel-2 a reçu un greffon de panel-1 : $panel2_after_foreign" >&2
    exit 1
    ;;
esac
command -v xfce4-panel | grep -q "$WORKDIR/bin/xfce4-panel"

seed_launcher() {
  local id=$1 desktop=$2
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" >/dev/null 2>&1 \
    || xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -n -t string -s launcher
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -s launcher >/dev/null 2>&1 || true
  mkdir -p "$XDG_CONFIG_HOME/xfce4/panel/launcher-${id}"
  rm -f "$XDG_CONFIG_HOME/xfce4/panel/launcher-${id}/"*.desktop
  cp "$AGENTIC_APPLICATIONS_DIR/${desktop}" "$XDG_CONFIG_HOME/xfce4/panel/launcher-${id}/${desktop}"
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -r >/dev/null 2>&1 || true
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -n -t string -a -s "$desktop"
}

# Mise à niveau réelle depuis bdeb10f : dock 11..21, 17 ancien ∞, 18 Chat.
for id in 11 12 13 14 15; do
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -s launcher >/dev/null 2>&1 || true
done
mkdir -p "$XDG_CONFIG_HOME/xfce4/panel/launcher-17"
rm -f "$XDG_CONFIG_HOME/xfce4/panel/launcher-17/"*.desktop
cat >"$XDG_CONFIG_HOME/xfce4/panel/launcher-17/17985458331.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Assistant Agentic
Exec=emperor-ia
X-XFCE-Source=file:///usr/share/applications/emperor-ia.desktop
EOF
xfconf-query -c xfce4-panel -p /plugins/plugin-17/items -r >/dev/null 2>&1 || true
xfconf-query -c xfce4-panel -p /plugins/plugin-17/items -n -t string -a -s 17985458331.desktop
seed_launcher 18 agentic-chat.desktop
seed_launcher 19 agentic-docs.desktop
seed_launcher 20 agentic-sheets.desktop
seed_launcher 21 agentic-slides.desktop
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17 18 19 20 21
printf 'ok\n' >"$HOME/.config/agentic-chat/desktop-integrated"
printf 'ok\n' >"$HOME/.config/agentic-office/desktop-integrated"
rm -f "$HOME/.config/agentic-chat/desktop-integrated-v2" \
  "$HOME/.config/agentic-office/desktop-integrated-v2"
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
upgraded=$(read_ids /panels/panel-2/plugin-ids)
assert_dock "$upgraded"
chat_count=$(grep -l 'agentic-chat.desktop\|Exec=agentic-chat' "$XDG_CONFIG_HOME/xfce4/panel"/launcher-*/*.desktop 2>/dev/null | wc -l)
# Un seul plugin du dock doit encore porter le Chat.
python3 - "$upgraded" "$XDG_CONFIG_HOME/xfce4/panel" <<'PY'
import subprocess, sys
from pathlib import Path
ids = sys.argv[1].split()
panel = Path(sys.argv[2])
hits = []
for plugin_id in ids:
    launcher = panel / f"launcher-{plugin_id}"
    if not launcher.is_dir():
        continue
    for desktop in launcher.glob("*.desktop"):
        text = desktop.read_text(encoding="utf-8", errors="replace")
        if desktop.name == "agentic-chat.desktop" or "Exec=agentic-chat" in text:
            hits.append(plugin_id)
if len(hits) != 1 or ids[-1] != hits[0]:
    raise SystemExit(f"Chat dupliqué ou mal placé : {hits} dans {ids}")
PY

# État testv2 / testv2b : panel-2 ne liste que 21, le plugin 19 est déjà le Chat.
seed_launcher 19 agentic-chat.desktop
seed_launcher 21 agentic-slides.desktop
seed_launcher 18 agentic-docs.desktop
seed_launcher 20 agentic-sheets.desktop
write_ids /panels/panel-2/plugin-ids 21
printf 'ok\n' >"$HOME/.config/agentic-chat/desktop-integrated"
printf 'ok\n' >"$HOME/.config/agentic-office/desktop-integrated"
rm -f "$HOME/.config/agentic-chat/desktop-integrated-v2" \
  "$HOME/.config/agentic-office/desktop-integrated-v2"
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
reattached=$(read_ids /panels/panel-2/plugin-ids)
assert_dock "$reattached"

# Repartir d'un dock sans lanceurs Agentic résiduels des cas précédents.
for id in 17 18 19 20 21 22 23 24; do
  rm -rf "$XDG_CONFIG_HOME/xfce4/panel/launcher-${id}"
done
# Lanceurs utilisateur sur 17 à 20, dont un .desktop personnalisé unique.
write_user_launcher() {
  local id=$1 file=$2 name=$3 exec_cmd=$4
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" >/dev/null 2>&1 \
    || xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -n -t string -s launcher
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -s launcher >/dev/null 2>&1 || true
  mkdir -p "$XDG_CONFIG_HOME/xfce4/panel/launcher-${id}"
  cat >"$XDG_CONFIG_HOME/xfce4/panel/launcher-${id}/${file}" <<EOF
[Desktop Entry]
Type=Application
Name=${name}
Exec=${exec_cmd}
EOF
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -r >/dev/null 2>&1 || true
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -n -t string -a -s "$file"
}
write_user_launcher 17 gimp.desktop GIMP gimp
write_user_launcher 18 firefox.desktop Firefox firefox
write_user_launcher 19 writer.desktop Writer libreoffice-writer
write_user_launcher 20 perso-unique.desktop "Lanceur unique" /usr/bin/perso-unique
cp "$XDG_CONFIG_HOME/xfce4/panel/launcher-17/gimp.desktop" "$WORKDIR/gimp.desktop"
cp "$XDG_CONFIG_HOME/xfce4/panel/launcher-18/firefox.desktop" "$WORKDIR/firefox.desktop"
cp "$XDG_CONFIG_HOME/xfce4/panel/launcher-19/writer.desktop" "$WORKDIR/writer.desktop"
cp "$XDG_CONFIG_HOME/xfce4/panel/launcher-20/perso-unique.desktop" "$WORKDIR/perso-unique.desktop"
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 17 18 19 20 16
rm -f "$HOME/.config/agentic-chat/desktop-integrated" \
  "$HOME/.config/agentic-chat/desktop-integrated-v2" \
  "$HOME/.config/agentic-office/desktop-integrated" \
  "$HOME/.config/agentic-office/desktop-integrated-v2" \
  "$HOME/.config/agentic-chat/launchers-seen" \
  "$HOME/.config/agentic-chat/launchers-removed" \
  "$HOME/.config/agentic-office/launchers-seen" \
  "$HOME/.config/agentic-office/launchers-removed"
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
user_ids=$(read_ids /panels/panel-2/plugin-ids)
for id in 17 18 19 20; do
  case " $user_ids " in
    *" $id "*) ;;
    *)
      echo "le lanceur utilisateur $id a disparu du dock : $user_ids" >&2
      exit 1
      ;;
  esac
done
cmp -s "$WORKDIR/gimp.desktop" "$XDG_CONFIG_HOME/xfce4/panel/launcher-17/gimp.desktop"
cmp -s "$WORKDIR/firefox.desktop" "$XDG_CONFIG_HOME/xfce4/panel/launcher-18/firefox.desktop"
cmp -s "$WORKDIR/writer.desktop" "$XDG_CONFIG_HOME/xfce4/panel/launcher-19/writer.desktop"
cmp -s "$WORKDIR/perso-unique.desktop" "$XDG_CONFIG_HOME/xfce4/panel/launcher-20/perso-unique.desktop"
assert_dock "$user_ids"

# Profil contaminé : panel-2 ne liste plus que 2 3 14 17.
write_ids /panels/panel-2/plugin-ids 2 3 14 17
printf 'ok\n' >"$HOME/.config/agentic-chat/desktop-integrated"
printf 'ok\n' >"$HOME/.config/agentic-office/desktop-integrated"
rm -f "$HOME/.config/agentic-chat/desktop-integrated-v2" \
  "$HOME/.config/agentic-office/desktop-integrated-v2"
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
repaired=$(read_ids /panels/panel-2/plugin-ids)
case " $repaired " in
  *" 2 "*|*" 3 "*)
    echo "le profil contaminé garde un greffon de panel-1 : $repaired" >&2
    exit 1
    ;;
esac
assert_dock "$repaired"

# Marqueur v2 posé sur l'ordre faux de b4567bb, avec deux lanceurs Chat.
seed_launcher 19 agentic-docs.desktop
seed_launcher 20 agentic-sheets.desktop
seed_launcher 21 agentic-slides.desktop
seed_launcher 17 agentic-chat.desktop
seed_launcher 18 agentic-chat.desktop
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 19 20 21 17 16 18
printf 'ok\n' >"$HOME/.config/agentic-chat/desktop-integrated"
printf 'ok\n' >"$HOME/.config/agentic-office/desktop-integrated"
printf 'ok\n' >"$HOME/.config/agentic-chat/desktop-integrated-v2"
printf 'ok\n' >"$HOME/.config/agentic-office/desktop-integrated-v2"
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
marked=$(read_ids /panels/panel-2/plugin-ids)
assert_dock "$marked"

# Un lanceur retiré par l'utilisateur ne doit pas revenir, même si son dossier reste.
slides_id=$(python3 - "$marked" "$XDG_CONFIG_HOME/xfce4/panel" <<'PY'
import sys
from pathlib import Path
ids = sys.argv[1].split()
panel = Path(sys.argv[2])
for plugin_id in ids:
    launcher = panel / f"launcher-{plugin_id}"
    if launcher.is_dir() and any("slides" in p.name or "slides" in p.read_text(errors="replace") for p in launcher.glob("*.desktop")):
        print(plugin_id)
        break
PY
)
kept=()
for id in $marked; do
  [[ "$id" == "$slides_id" ]] && continue
  kept+=("$id")
done
write_ids /panels/panel-2/plugin-ids "${kept[@]}"
test -d "$XDG_CONFIG_HOME/xfce4/panel/launcher-${slides_id}"
printf 'ok\n' >"$HOME/.config/agentic-chat/desktop-integrated"
printf 'ok\n' >"$HOME/.config/agentic-office/desktop-integrated"
rm -f "$HOME/.config/agentic-chat/desktop-integrated-v2" \
  "$HOME/.config/agentic-office/desktop-integrated-v2"
printf 'ok\n' >"$HOME/.config/agentic-chat/desktop-integrated"
printf 'ok\n' >"$HOME/.config/agentic-office/desktop-integrated"
rm -f "$HOME/.config/agentic-chat/desktop-integrated-v2" \
  "$HOME/.config/agentic-office/desktop-integrated-v2"
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
removed=$(read_ids /panels/panel-2/plugin-ids)
case " $removed " in
  *" $slides_id "*)
    echo "Slides retiré a été réépinglé : $removed" >&2
    exit 1
    ;;
esac
if [[ ! -d "$XDG_CONFIG_HOME/xfce4/panel/launcher-${slides_id}" ]]; then
  echo "le test doit conserver le dossier orphelin de Slides" >&2
  exit 1
fi
# Second passage sans --force après réparation : toujours pas de réépingle.
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
removed_again=$(read_ids /panels/panel-2/plugin-ids)
if [[ "$removed_again" != "$removed" ]]; then
  echo "le second passage sans --force a modifié le dock : $removed -> $removed_again" >&2
  exit 1
fi

# Un lanceur Office retiré, dossier supprimé, ne revient pas au premier passage v2.
slides_gone=""
for id in $removed_again; do
  :
done
# Reprendre un dock complet, puis retirer Slides et supprimer son dossier.
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 19 20 21 16 17
seed_launcher 19 agentic-docs.desktop
seed_launcher 20 agentic-sheets.desktop
seed_launcher 21 agentic-slides.desktop
seed_launcher 17 agentic-chat.desktop
rm -rf "$XDG_CONFIG_HOME/xfce4/panel/launcher-21"
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 19 20 16 17
rm -f "$HOME/.config/agentic-office/launchers-seen" \
  "$HOME/.config/agentic-office/launchers-removed" \
  "$HOME/.config/agentic-office/desktop-integrated-v2" \
  "$HOME/.config/agentic-chat/desktop-integrated-v2"
printf 'ok\n' >"$HOME/.config/agentic-office/desktop-integrated"
printf 'ok\n' >"$HOME/.config/agentic-chat/desktop-integrated"
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
office_removed=$(read_ids /panels/panel-2/plugin-ids)
python3 - "$office_removed" "$XDG_CONFIG_HOME/xfce4/panel" <<'PY'
import sys
from pathlib import Path
ids = sys.argv[1].split()
panel = Path(sys.argv[2])
for plugin_id in ids:
    launcher = panel / f"launcher-{plugin_id}"
    if not launcher.is_dir():
        continue
    for desktop in launcher.glob("*.desktop"):
        text = desktop.read_text(encoding="utf-8", errors="replace")
        if desktop.name == "agentic-slides.desktop" or "agentic-slides" in text:
            raise SystemExit(f"Slides retiré a été réépinglé : {ids}")
PY

# Trace b4567bb : le séparateur absent est remis.
seed_launcher 18 agentic-docs.desktop
seed_launcher 20 agentic-sheets.desktop
seed_launcher 21 agentic-slides.desktop
seed_launcher 17 agentic-chat.desktop
xfconf-query -c xfce4-panel -p /plugins/plugin-19 -n -t string -s launcher >/dev/null 2>&1 || true
mkdir -p "$XDG_CONFIG_HOME/xfce4/panel/launcher-19"
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 18 20 21 17 19
rm -f "$HOME/.config/agentic-chat/desktop-integrated-v2" \
  "$HOME/.config/agentic-office/desktop-integrated-v2"
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
traced=$(read_ids /panels/panel-2/plugin-ids)
case " $traced " in
  *" 16 "*) ;;
  *)
    echo "la trace b4567bb n'a pas remis le séparateur : $traced" >&2
    exit 1
    ;;
esac

# Un séparateur retiré avant la mise à jour ne doit pas être rattaché.
sep_ids=()
for id in $removed_again; do
  [[ "$(xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" 2>/dev/null | head -n 1)" == "separator" ]] && continue
  sep_ids+=("$id")
done
write_ids /panels/panel-2/plugin-ids "${sep_ids[@]}"
printf 'ok\n' >"$HOME/.config/agentic-chat/desktop-integrated"
printf 'ok\n' >"$HOME/.config/agentic-office/desktop-integrated"
rm -f "$HOME/.config/agentic-chat/desktop-integrated-v2" \
  "$HOME/.config/agentic-office/desktop-integrated-v2"
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
no_sep=$(read_ids /panels/panel-2/plugin-ids)
for id in $no_sep; do
  if [[ "$(xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" 2>/dev/null | head -n 1)" == "separator" ]]; then
    echo "le séparateur retiré a été rattaché : $no_sep" >&2
    exit 1
  fi
done
bash "$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
bash "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
no_sep_again=$(read_ids /panels/panel-2/plugin-ids)
if [[ "$no_sep_again" != "$no_sep" ]]; then
  echo "le second passage a modifié le dock sans séparateur : $no_sep -> $no_sep_again" >&2
  exit 1
fi

reloads=$(grep -c -- '-r' "$AGENTIC_PANEL_LOG" || true)
if [[ "${reloads:-0}" -lt 1 ]]; then
  echo "le panneau n'a pas été rechargé" >&2
  exit 1
fi
echo "dock-xfconf-selftest ok"
EOS
