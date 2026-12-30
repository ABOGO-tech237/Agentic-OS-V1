#!/usr/bin/env bash
# Matrice du dock partagé, sous dbus-run-session et un vrai xfconfd.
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
export AGENTIC_DOCK="$ROOT/packaging/agentic-core/tree/usr/libexec/agentic-os/agentic-dock"
mkdir -p "$HOME" "$XDG_CONFIG_HOME/xfce4/panel" "$XDG_DATA_HOME" "$XDG_RUNTIME_DIR" "$AGENTIC_APPLICATIONS_DIR" "$WORKDIR/bin"
chmod 700 "$XDG_RUNTIME_DIR"

cat >"$WORKDIR/bin/xfce4-panel" <<'EOF'
#!/bin/sh
printf '%s\n' "$*" >>"${AGENTIC_PANEL_LOG:-/dev/null}"
exit 0
EOF
chmod 755 "$WORKDIR/bin/xfce4-panel"
export PATH="$WORKDIR/bin:$PATH"
export AGENTIC_PANEL_LOG="$WORKDIR/panel.log"
: >"$AGENTIC_PANEL_LOG"

python3 - "$ROOT" <<'PY'
import importlib.machinery
import importlib.util
import sys
from pathlib import Path
path = Path(sys.argv[1]) / "packaging/agentic-core/tree/usr/libexec/agentic-os/agentic-dock"
loader = importlib.machinery.SourceFileLoader("agentic_dock", str(path))
spec = importlib.util.spec_from_loader(loader.name, loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
got = mod.parse_xfconf_values("[11,12,13,14,15,16,17]\n")
if got != ["11", "12", "13", "14", "15", "16", "17"]:
    raise SystemExit(f"tableau xfconf 4.20 mal lu : {got}")
got = mod.parse_xfconf_values("Value is an array with 2 items:\n\n11\n12\n")
if got != ["11", "12"]:
    raise SystemExit(f"tableau xfconf 4.18 mal lu : {got}")
got = mod.parse_xfconf_values("La valeur est un tableau de 7 éléments :\n\n11\n12\n13\n14\n15\n16\n17\n")
if got != ["11", "12", "13", "14", "15", "16", "17"]:
    raise SystemExit(f"en-tête xfconf français mal lu : {got}")
panel = mod.Panel.__new__(mod.Panel)
panel.values = lambda prop: ["11", "pas-un-id", "12"]
try:
    panel.plugin_ids("panel-2")
except ValueError:
    pass
else:
    raise SystemExit("une entrée non numérique a été ignorée")
print("ok lecture des tableaux xfconf")
PY

"$XFCONFD" >/dev/null 2>&1 &
XFCONFD_PID=$!
trap 'kill "$XFCONFD_PID" >/dev/null 2>&1 || true; wait "$XFCONFD_PID" >/dev/null 2>&1 || true; rm -rf "$WORKDIR" || true' EXIT

for _ in $(seq 1 50); do
  if xfconf-query -c xfce4-panel -l >/dev/null 2>&1; then
    break
  fi
  sleep 0.1
done

CHAT="$ROOT/packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
OFFICE="$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
PANEL="$XDG_CONFIG_HOME/xfce4/panel"
EMPEROR_DESKTOP="$ROOT/packaging/emperor-ia/tree/usr/share/applications/emperor-ia.desktop"

write_ids() {
  local prop=$1
  shift
  local args=()
  local id
  for id in "$@"; do
    args+=(-t int -s "$id")
  done
  xfconf-query -c xfce4-panel -p "$prop" -n -a "${args[@]}" >/dev/null 2>&1 \
    || xfconf-query -c xfce4-panel -p "$prop" -a "${args[@]}"
}

read_xfconf() {
  python3 - "$ROOT" "$1" <<'PY'
import importlib.machinery
import importlib.util
import subprocess
import sys
from pathlib import Path
path = Path(sys.argv[1]) / "packaging/agentic-core/tree/usr/libexec/agentic-os/agentic-dock"
loader = importlib.machinery.SourceFileLoader("agentic_dock", str(path))
spec = importlib.util.spec_from_loader(loader.name, loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
out = subprocess.check_output(["xfconf-query", "-c", "xfce4-panel", "-p", sys.argv[2]], text=True)
print(" ".join(mod.parse_xfconf_values(out)))
PY
}

read_ids() {
  read_xfconf "$1"
}

desktop() {
  local name=$1 exec_cmd=$2
  cat >"$AGENTIC_APPLICATIONS_DIR/${name}" <<EOF
[Desktop Entry]
Type=Application
Name=${name}
Exec=${exec_cmd}
EOF
}

seed_base() {
  local id
  for id in 1 2 3 4 5 6 7 8; do
    xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -n -t string -s tasklist >/dev/null 2>&1 || true
  done
  for id in 11 12 13 14 15; do
    xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -n -t string -s launcher >/dev/null 2>&1 || true
    mkdir -p "$PANEL/launcher-${id}"
    printf '[Desktop Entry]\nType=Application\nName=Base %s\nExec=base-%s\n' "$id" "$id" \
      >"$PANEL/launcher-${id}/base-${id}.desktop"
    xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -n -t string -a -s "base-${id}.desktop" >/dev/null 2>&1 || true
  done
  xfconf-query -c xfce4-panel -p /plugins/plugin-16 -n -t string -s separator >/dev/null 2>&1 || true
  write_ids /panels/panel-1/plugin-ids 1 2 3 4 5 6 7 8
  xfconf-query -c xfce4-panel -p /panels -n -a -t int -s 1 -t int -s 2 >/dev/null 2>&1 || true
}

seed_legacy() {
  local id=$1
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -n -t string -s launcher >/dev/null 2>&1 || true
  mkdir -p "$PANEL/launcher-${id}"
  rm -f "$PANEL/launcher-${id}/"*.desktop
  cp "$EMPEROR_DESKTOP" "$PANEL/launcher-${id}/emperor-ia.desktop"
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -n -t string -a -s emperor-ia.desktop >/dev/null 2>&1 \
    || xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -a -t string -s emperor-ia.desktop
}

seed_launcher() {
  local id=$1 file=$2
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -n -t string -s launcher >/dev/null 2>&1 || true
  mkdir -p "$PANEL/launcher-${id}"
  rm -f "$PANEL/launcher-${id}/"*.desktop
  cp "$AGENTIC_APPLICATIONS_DIR/${file}" "$PANEL/launcher-${id}/${file}"
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -n -t string -a -s "$file" >/dev/null 2>&1 \
    || xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -a -t string -s "$file"
}

seed_user() {
  local id=$1 file=$2 exec_cmd=$3
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -n -t string -s launcher >/dev/null 2>&1 || true
  mkdir -p "$PANEL/launcher-${id}"
  printf '[Desktop Entry]\nType=Application\nName=%s\nExec=%s\n' "$file" "$exec_cmd" \
    >"$PANEL/launcher-${id}/${file}"
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -n -t string -a -s "$file" >/dev/null 2>&1 || true
}

reset_profile() {
  rm -rf "$XDG_CONFIG_HOME/agentic-os" "$XDG_CONFIG_HOME/agentic-chat" "$XDG_CONFIG_HOME/agentic-office"
  rm -rf "$PANEL"/launcher-1[7-9] "$PANEL"/launcher-2[0-9] "$PANEL"/launcher-30
  local id
  for id in 17 18 19 20 21 22 23 24 25 30 31; do
    xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -r -R >/dev/null 2>&1 || true
  done
  seed_legacy 17
  write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17
  : >"$AGENTIC_PANEL_LOG"
}

snapshot_users() {
  python3 - "$PANEL" "$WORKDIR/user-snap.txt" <<'PY'
import hashlib, sys
from pathlib import Path
panel = Path(sys.argv[1])
lines = []
for desktop in sorted(panel.glob("launcher-*/*.desktop")):
    text = desktop.read_text(encoding="utf-8", errors="replace")
    if (
        "Exec=agentic-" in text
        or desktop.name.startswith("agentic-")
        or desktop.name in {"17983779121.desktop", "emperor-ia.desktop"}
    ):
        continue
    digest = hashlib.sha256(desktop.read_bytes()).hexdigest()
    lines.append(f"{desktop} {digest}")
Path(sys.argv[2]).write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
PY
}

assert_users() {
  python3 - "$WORKDIR/user-snap.txt" <<'PY'
import hashlib, sys
from pathlib import Path
snap = Path(sys.argv[1])
if not snap.is_file():
    raise SystemExit(0)
for line in snap.read_text(encoding="utf-8").splitlines():
    path, digest = line.split()
    target = Path(path)
    if not target.is_file():
        raise SystemExit(f"fichier utilisateur disparu : {path}")
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
        raise SystemExit(f"fichier utilisateur modifié : {path}")
PY
}

assert_absent() {
  local case_name=$1
  shift
  local got
  got=$(read_ids /panels/panel-2/plugin-ids)
  local needle
  for needle in "$@"; do
    case " $got " in
      *" $needle "*)
        echo "$case_name : un élément retiré est revenu ($needle) dans $got" >&2
        exit 1
        ;;
    esac
  done
}

assert_order() {
  local case_name=$1 expected=$2
  local got
  got=$(read_ids /panels/panel-2/plugin-ids)
  if [[ "$got" != "$expected" ]]; then
    echo "$case_name : ordre $got, attendu $expected" >&2
    exit 1
  fi
  assert_users
  echo "ok $case_name : $got"
}

assert_one_chat() {
  python3 - "$PANEL" "$(read_ids /panels/panel-2/plugin-ids)" <<'PY'
import sys
from pathlib import Path
panel = Path(sys.argv[1])
ids = sys.argv[2].split()
chats = []
legacy = []
for plugin_id in ids:
    items = []
    directory = panel / f"launcher-{plugin_id}"
    # Les éléments affichés priment sur les fichiers restés sur le disque.
    chats_here = (directory / "agentic-chat.desktop").is_file()
    if chats_here:
        chats.append(plugin_id)
    if (directory / "emperor-ia.desktop").is_file() and not chats_here:
        legacy.append(plugin_id)
if len(chats) != 1:
    raise SystemExit(f"Chat attendu une fois, obtenu {chats} dans {ids}")
if legacy:
    raise SystemExit(f"ancien assistant encore affiché : {legacy} dans {ids}")
PY
}

reloads() {
  grep -c -- '-r' "$AGENTIC_PANEL_LOG" || true
}

run_chat() { bash "$CHAT"; }
run_office() { bash "$OFFICE"; }

desktop agentic-chat.desktop agentic-chat
desktop agentic-docs.desktop agentic-docs
desktop agentic-sheets.desktop agentic-sheets
desktop agentic-slides.desktop agentic-slides
seed_base

# Capture réelle de xfconf-query -lv, une fois le dock v0.3.0 en place.
reset_profile
xfconf-query -c xfce4-panel -lv >"$WORKDIR/xfconf-lv.txt"
python3 - "$ROOT" "$WORKDIR/xfconf-lv.txt" <<'PY'
import importlib.machinery
import importlib.util
import subprocess
import sys
from pathlib import Path
path = Path(sys.argv[1]) / "packaging/agentic-core/tree/usr/libexec/agentic-os/agentic-dock"
loader = importlib.machinery.SourceFileLoader("agentic_dock", str(path))
spec = importlib.util.spec_from_loader(loader.name, loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
raw = Path(sys.argv[2]).read_text(encoding="utf-8")
if not raw.strip():
    raise SystemExit("xfconf-query -lv n'a rien renvoyé")
if "/panels/panel-2/plugin-ids" not in raw:
    raise SystemExit("la capture -lv ne contient pas plugin-ids de panel-2")
# Décoder la capture réelle comme le fait Panel.reload : les tableaux
# xfconf 4.18 sortent en <<UNSUPPORTED>>, ceux de 4.20 sur une ligne [11,12].
plugin_line = next(line for line in raw.splitlines() if line.startswith("/panels/panel-2/plugin-ids"))
rest = plugin_line.split(" ", 1)[-1].strip() if " " in plugin_line else ""
if rest.startswith("["):
    parsed = mod.parse_xfconf_values(rest)
elif rest == "<<UNSUPPORTED>>" or not rest:
    prop = subprocess.check_output(
        ["xfconf-query", "-c", "xfce4-panel", "-p", "/panels/panel-2/plugin-ids"],
        text=True,
    )
    parsed = mod.parse_xfconf_values(prop)
else:
    parsed = mod.parse_xfconf_values(rest)
if parsed != ["11", "12", "13", "14", "15", "16", "17"]:
    raise SystemExit(f"capture -lv mal décodée : {parsed}")
print("ok capture réelle xfconf-query -lv")
PY

# 1. Installation neuve, Chat puis Office.
reset_profile
snapshot_users
run_chat
run_office
assert_order "neuf chat puis office" "11 12 13 14 15 18 19 20 16 17"
assert_one_chat
test "$(reloads)" -ge 1

# 2. Installation neuve, Office puis Chat.
reset_profile
snapshot_users
run_office
run_chat
assert_order "neuf office puis chat" "11 12 13 14 15 18 19 20 16 17"
assert_one_chat

# 3. Installation neuve, les deux en parallèle.
reset_profile
snapshot_users
run_chat &
chat_pid=$!
run_office &
office_pid=$!
wait "$chat_pid"
wait "$office_pid"
assert_order "neuf parallèle" "11 12 13 14 15 18 19 20 16 17"
assert_one_chat

# 4. v0.3.0 intact.
reset_profile
snapshot_users
run_chat
run_office
assert_order "v0.3.0 intact" "11 12 13 14 15 18 19 20 16 17"
assert_one_chat
if [[ -f "$PANEL/launcher-17/emperor-ia.desktop" ]]; then
  echo "emperor-ia.desktop est resté dans launcher-17 après la conversion" >&2
  exit 1
fi
if [[ ! -f "$PANEL/launcher-17/backup/emperor-ia.desktop" ]]; then
  echo "emperor-ia.desktop n'a pas été rangé dans la sauvegarde du lanceur" >&2
  exit 1
fi
test -f "$PANEL/launcher-17/agentic-chat.desktop"

# 5. v0.3.0, ancien assistant retiré : Chat ne revient pas.
reset_profile
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16
snapshot_users
run_chat
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
assert_absent "v0.3.0 sans assistant" 17
python3 - "$got" "$PANEL" <<'PY'
import sys
from pathlib import Path
ids = sys.argv[1].split()
panel = Path(sys.argv[2])
for plugin_id in ids:
    directory = panel / f"launcher-{plugin_id}"
    if (directory / "agentic-chat.desktop").is_file():
        raise SystemExit(f"Chat est revenu alors que l'assistant v0.3.0 était retiré : {ids}")
PY
assert_users
echo "ok v0.3.0 sans assistant : $got"

# 6. v0.3.0, séparateur retiré : il ne revient pas.
reset_profile
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 17
snapshot_users
run_chat
run_office
assert_absent "v0.3.0 sans séparateur" 16
assert_order "v0.3.0 sans séparateur" "11 12 13 14 15 18 19 20 17"
assert_one_chat

# 7. v0.3.0, terminal retiré : il ne revient pas.
reset_profile
write_ids /panels/panel-2/plugin-ids 12 13 14 15 16 17
snapshot_users
run_chat
run_office
assert_absent "v0.3.0 sans terminal" 11
assert_order "v0.3.0 sans terminal" "12 13 14 15 18 19 20 16 17"
test -f "$PANEL/launcher-11/base-11.desktop"

# 8. v0.3.0 avec lanceur personnel 30.
reset_profile
seed_user 30 perso.desktop mon-outil
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17 30
snapshot_users
run_chat
run_office
assert_order "v0.3.0 lanceur perso" "11 12 13 14 15 18 19 20 16 17 30"
test -f "$PANEL/launcher-30/perso.desktop"

# 8b. Lanceur personnel vide sans dossier : il reste.
reset_profile
xfconf-query -c xfce4-panel -p /plugins/plugin-30 -n -t string -s launcher >/dev/null 2>&1 || true
xfconf-query -c xfce4-panel -p /plugins/plugin-30/items -r >/dev/null 2>&1 || true
rm -rf "$PANEL/launcher-30"
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 30 16 17
snapshot_users
run_chat
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 30 "*) ;;
  *) echo "le lanceur personnel vide a été retiré : $got" >&2; exit 1 ;;
esac
echo "ok lanceur perso vide : $got"

# 8c. Copie numérotée Office reconnue par X-XFCE-Source.
reset_profile
run_chat
run_office
docs=$(python3 - "$PANEL" <<'PY'
import sys
from pathlib import Path
panel = Path(sys.argv[1])
for directory in sorted(panel.glob("launcher-*")):
    if (directory / "agentic-docs.desktop").is_file():
        print(directory.name.split("-", 1)[1])
        break
PY
)
test -n "$docs"
mv "$PANEL/launcher-${docs}/agentic-docs.desktop" "$PANEL/launcher-${docs}/17980000001.desktop"
printf '\nX-XFCE-Source=file:///usr/share/applications/agentic-docs.desktop\n' >>"$PANEL/launcher-${docs}/17980000001.desktop"
xfconf-query -c xfce4-panel -p "/plugins/plugin-${docs}/items" -a -t string -s 17980000001.desktop
snapshot_users
run_chat
run_office
python3 - "$PANEL" <<'PY'
import sys
from pathlib import Path
panel = Path(sys.argv[1])
count = 0
for directory in panel.glob("launcher-*"):
    for desktop in directory.glob("*.desktop"):
        text = desktop.read_text(encoding="utf-8", errors="replace")
        if desktop.name == "agentic-docs.desktop" or "agentic-docs.desktop" in text:
            count += 1
if count != 1:
    raise SystemExit(f"Docs en double après copie numérotée : {count}")
PY
echo "ok copie numérotée Docs"

# 8d. desktop-integrated sans launchers-removed : Slides n'est pas recréé.
reset_profile
run_chat
run_office
slides=$(python3 - "$PANEL" <<'PY'
import sys
from pathlib import Path
panel = Path(sys.argv[1])
for directory in sorted(panel.glob("launcher-*")):
    if (directory / "agentic-slides.desktop").is_file():
        print(directory.name.split("-", 1)[1])
        break
PY
)
ids=$(read_ids /panels/panel-2/plugin-ids)
kept=()
for id in $ids; do
  [[ "$id" == "$slides" ]] && continue
  kept+=("$id")
done
write_ids /panels/panel-2/plugin-ids "${kept[@]}"
rm -f "$XDG_CONFIG_HOME/agentic-os/dock-state"
mkdir -p "$XDG_CONFIG_HOME/agentic-office"
printf '1\n' >"$XDG_CONFIG_HOME/agentic-office/desktop-integrated"
snapshot_users
run_chat
run_office
assert_absent "desktop-integrated sans slides" "$slides"
echo "ok desktop-integrated : $(read_ids /panels/panel-2/plugin-ids)"

# 8e. desktop-integrated-v2 seul : Slides n'est pas recréé.
reset_profile
run_chat
run_office
slides=$(python3 - "$PANEL" <<'PY'
import sys
from pathlib import Path
panel = Path(sys.argv[1])
for directory in sorted(panel.glob("launcher-*")):
    if (directory / "agentic-slides.desktop").is_file():
        print(directory.name.split("-", 1)[1])
        break
PY
)
ids=$(read_ids /panels/panel-2/plugin-ids)
kept=()
for id in $ids; do
  [[ "$id" == "$slides" ]] && continue
  kept+=("$id")
done
write_ids /panels/panel-2/plugin-ids "${kept[@]}"
rm -f "$XDG_CONFIG_HOME/agentic-os/dock-state" \
  "$XDG_CONFIG_HOME/agentic-office/desktop-integrated"
mkdir -p "$XDG_CONFIG_HOME/agentic-office"
printf '1\n' >"$XDG_CONFIG_HOME/agentic-office/desktop-integrated-v2"
snapshot_users
run_chat
run_office
assert_absent "desktop-integrated-v2 sans slides" "$slides"
echo "ok desktop-integrated-v2 : $(read_ids /panels/panel-2/plugin-ids)"

# 8f. Un lanceur vide d'identifiant 17 n'est retiré que s'il est dans dock-state.
reset_profile
xfconf-query -c xfce4-panel -p /plugins/plugin-17 -n -t string -s launcher >/dev/null 2>&1 || true
xfconf-query -c xfce4-panel -p /plugins/plugin-17/items -r >/dev/null 2>&1 || true
rm -rf "$PANEL/launcher-17"
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17
mkdir -p "$XDG_CONFIG_HOME/agentic-os"
printf '%s\n' '{"offered":[],"removed":[],"owned":[]}' >"$XDG_CONFIG_HOME/agentic-os/dock-state"
run_chat
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 17 "*) ;;
  *) echo "le lanceur vide 17 a été retiré sans être dans dock-state : $got" >&2; exit 1 ;;
esac
printf '%s\n' '{"offered":[],"removed":[],"owned":["17"]}' >"$XDG_CONFIG_HOME/agentic-os/dock-state"
run_chat
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 17 "*) echo "le lanceur vide 17 enregistré est resté : $got" >&2; exit 1 ;;
esac
echo "ok lanceur vide 17"

# 8g. Une entrée non numérique fait échouer le dock avant toute écriture.
python3 - "$ROOT" "$XDG_CONFIG_HOME/agentic-os/dock-state" <<'PY'
import importlib.machinery
import importlib.util
import sys
from pathlib import Path
path = Path(sys.argv[1]) / "packaging/agentic-core/tree/usr/libexec/agentic-os/agentic-dock"
state = Path(sys.argv[2])
before = state.read_bytes() if state.is_file() else None
loader = importlib.machinery.SourceFileLoader("agentic_dock_e5", str(path))
spec = importlib.util.spec_from_loader(loader.name, loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
real = mod.Panel.values

def values(self, prop):
    if prop.endswith("/plugin-ids"):
        return ["11", "abc", "16"]
    return real(self, prop)

mod.Panel.values = values
rc = mod.apply()
if rc != 1:
    raise SystemExit(f"plugin-ids non numérique a rendu {rc}")
after = state.read_bytes() if state.is_file() else None
if after != before:
    raise SystemExit("dock-state a été écrit malgré l'entrée non numérique")
print("ok entrée non numérique")
PY

# 9. Lanceur groupé emperor-ia + Firefox.
reset_profile
rm -f "$PANEL/launcher-17/"*.desktop
cp "$EMPEROR_DESKTOP" "$PANEL/launcher-17/emperor-ia.desktop"
printf '[Desktop Entry]\nType=Application\nName=Firefox\nExec=firefox\n' >"$PANEL/launcher-17/firefox.desktop"
xfconf-query -c xfce4-panel -p /plugins/plugin-17/items -a -t string -s emperor-ia.desktop -t string -s firefox.desktop
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17
snapshot_users
run_chat
run_office
items=$(read_xfconf /plugins/plugin-17/items)
case " $items " in
  *" firefox.desktop "*) ;;
  *) echo "le lanceur groupé a perdu Firefox : $items" >&2; exit 1 ;;
esac
case " $items " in
  *" agentic-chat.desktop "*) ;;
  *) echo "le lanceur groupé n'a pas converti l'assistant : $items" >&2; exit 1 ;;
esac
test -f "$PANEL/launcher-17/firefox.desktop"
assert_users
echo "ok lanceur groupé : $items"

# 10. Exec proche, mais pas la ligne livrée : le lanceur reste personnel.
reset_profile
rm -f "$PANEL/launcher-17/"*.desktop
printf '[Desktop Entry]\nType=Application\nName=Assistant\nExec=xfce4-terminal -e "emperor-ia chat"\n' \
  >"$PANEL/launcher-17/assistant-local.desktop"
xfconf-query -c xfce4-panel -p /plugins/plugin-17/items -a -t string -s assistant-local.desktop
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17
snapshot_users
run_chat
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 17 "*) ;;
  *) echo "le lanceur personnel 17 a disparu : $got" >&2; exit 1 ;;
esac
test -f "$PANEL/launcher-17/assistant-local.desktop"
if [[ -f "$PANEL/launcher-17/agentic-chat.desktop" ]]; then
  echo "le lanceur personnel a été converti en Chat" >&2
  exit 1
fi
assert_users
echo "ok exec personnel non livré : $got"

# 10b. Lanceur personnel 25 H : Exec contient emperor-ia, il reste.
reset_profile
xfconf-query -c xfce4-panel -p /plugins/plugin-25 -n -t string -s launcher >/dev/null 2>&1 || true
mkdir -p "$PANEL/launcher-25"
printf '[Desktop Entry]\nType=Application\nName=H\nExec=emperor-ia --help\n' \
  >"$PANEL/launcher-25/h.desktop"
xfconf-query -c xfce4-panel -p /plugins/plugin-25/items -n -t string -a -s h.desktop >/dev/null 2>&1 \
  || xfconf-query -c xfce4-panel -p /plugins/plugin-25/items -a -t string -s h.desktop
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17 25
snapshot_users
run_chat
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 25 "*) ;;
  *) echo "le lanceur personnel 25 H a été retiré : $got" >&2; exit 1 ;;
esac
test -f "$PANEL/launcher-25/h.desktop"
items=$(read_xfconf /plugins/plugin-25/items)
case " $items " in
  *" h.desktop "*) ;;
  *) echo "le lanceur 25 H a changé : $items" >&2; exit 1 ;;
esac
assert_users
echo "ok lanceur perso 25 H : $got"

# 10c. Lanceur personnel 31 : Exec contient emperor-ia, il n'est pas converti.
reset_profile
xfconf-query -c xfce4-panel -p /plugins/plugin-31 -n -t string -s launcher >/dev/null 2>&1 || true
mkdir -p "$PANEL/launcher-31"
printf '[Desktop Entry]\nType=Application\nName=Perso\nExec=xfce4-terminal -e emperor-ia\n' \
  >"$PANEL/launcher-31/perso-31.desktop"
xfconf-query -c xfce4-panel -p /plugins/plugin-31/items -n -t string -a -s perso-31.desktop >/dev/null 2>&1 \
  || xfconf-query -c xfce4-panel -p /plugins/plugin-31/items -a -t string -s perso-31.desktop
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17 31
snapshot_users
run_chat
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 31 "*) ;;
  *) echo "le lanceur personnel 31 a disparu : $got" >&2; exit 1 ;;
esac
test -f "$PANEL/launcher-31/perso-31.desktop"
if [[ -f "$PANEL/launcher-31/agentic-chat.desktop" ]]; then
  echo "le lanceur 31 a été converti en Chat" >&2
  exit 1
fi
items=$(read_xfconf /plugins/plugin-31/items)
case " $items " in
  *" perso-31.desktop "*) ;;
  *) echo "le lanceur 31 a changé : $items" >&2; exit 1 ;;
esac
assert_users
echo "ok lanceur perso 31 : $got"

# 10d. Ligne Exec livrée exacte, même avec des espaces en trop : conversion.
reset_profile
rm -f "$PANEL/launcher-17/"*.desktop
printf '[Desktop Entry]\nType=Application\nName=Assistant\nExec=xfce4-terminal  -T  "Assistant Agentic"  -e  "emperor-ia chat"\n' \
  >"$PANEL/launcher-17/copie-assistant.desktop"
xfconf-query -c xfce4-panel -p /plugins/plugin-17/items -a -t string -s copie-assistant.desktop
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17
snapshot_users
run_chat
run_office
assert_order "exec livré exact" "11 12 13 14 15 18 19 20 16 17"
test -f "$PANEL/launcher-17/agentic-chat.desktop"

# 11. Chat déjà présent à la place de l'ancien assistant.
reset_profile
seed_launcher 17 agentic-chat.desktop
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17
snapshot_users
run_chat
run_office
assert_order "chat déjà présent" "11 12 13 14 15 18 19 20 16 17"
assert_one_chat

# 12. Office installé après Chat.
reset_profile
snapshot_users
run_chat
run_office
assert_order "office après chat" "11 12 13 14 15 18 19 20 16 17"

# 13. Retrait post-v2 de Slides.
reset_profile
run_chat
run_office
slides=$(python3 - "$PANEL" <<'PY'
import sys
from pathlib import Path
panel = Path(sys.argv[1])
for directory in sorted(panel.glob("launcher-*")):
    if (directory / "agentic-slides.desktop").is_file():
        print(directory.name.split("-", 1)[1])
        break
PY
)
ids=$(read_ids /panels/panel-2/plugin-ids)
kept=()
for id in $ids; do
  [[ "$id" == "$slides" ]] && continue
  kept+=("$id")
done
write_ids /panels/panel-2/plugin-ids "${kept[@]}"
snapshot_users
run_chat
run_office
assert_absent "slides retiré" "$slides"
assert_users
echo "ok slides retiré : $(read_ids /panels/panel-2/plugin-ids)"

# 14. Retrait post-v2 de tout Office.
reset_profile
run_chat
run_office
ids=$(read_ids /panels/panel-2/plugin-ids)
kept=()
office_ids=()
for id in $ids; do
  if [[ -f "$PANEL/launcher-${id}/agentic-docs.desktop" || -f "$PANEL/launcher-${id}/agentic-sheets.desktop" || -f "$PANEL/launcher-${id}/agentic-slides.desktop" ]]; then
    office_ids+=("$id")
    continue
  fi
  kept+=("$id")
done
write_ids /panels/panel-2/plugin-ids "${kept[@]}"
snapshot_users
run_chat
run_office
assert_absent "office retiré" "${office_ids[@]}"
assert_users
echo "ok office retiré : $(read_ids /panels/panel-2/plugin-ids)"

# 15. Retrait post-v2 du séparateur.
reset_profile
run_chat
run_office
ids=$(read_ids /panels/panel-2/plugin-ids)
kept=()
for id in $ids; do
  [[ "$id" == "16" ]] && continue
  kept+=("$id")
done
write_ids /panels/panel-2/plugin-ids "${kept[@]}"
snapshot_users
run_chat
run_office
assert_absent "séparateur retiré" 16
assert_users
echo "ok séparateur retiré après v2 : $(read_ids /panels/panel-2/plugin-ids)"

# 16. Retrait post-v2 du Chat.
reset_profile
run_chat
run_office
ids=$(read_ids /panels/panel-2/plugin-ids)
kept=()
for id in $ids; do
  [[ "$id" == "17" ]] && continue
  kept+=("$id")
done
write_ids /panels/panel-2/plugin-ids "${kept[@]}"
test -d "$PANEL/launcher-17"
snapshot_users
run_chat
run_office
assert_absent "chat retiré" 17
test -f "$PANEL/launcher-17/agentic-chat.desktop"
assert_users
echo "ok chat retiré : $(read_ids /panels/panel-2/plugin-ids)"

# 17. Ordre personnel conservé : Chat en premier.
reset_profile
run_chat
run_office
ids=$(read_ids /panels/panel-2/plugin-ids)
rest=()
for id in $ids; do
  [[ "$id" == "17" ]] && continue
  rest+=("$id")
done
write_ids /panels/panel-2/plugin-ids 17 "${rest[@]}"
: >"$AGENTIC_PANEL_LOG"
snapshot_users
run_chat
run_office
assert_order "chat en premier" "17 11 12 13 14 15 18 19 20 16"
if [[ "$(reloads)" -ne 0 ]]; then
  echo "chat en premier a rechargé le panneau" >&2
  cat "$AGENTIC_PANEL_LOG" >&2
  exit 1
fi

# 18. Office placé après le séparateur : l'ordre personnel reste.
reset_profile
run_chat
run_office
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 18 19 20 17
: >"$AGENTIC_PANEL_LOG"
snapshot_users
run_chat
run_office
assert_order "office après séparateur" "11 12 13 14 15 16 18 19 20 17"
test -f "$XDG_CONFIG_HOME/agentic-os/dock-state"

# 19. Second Chat épinglé volontairement : il reste.
reset_profile
run_chat
run_office
seed_launcher 30 agentic-chat.desktop
ids=$(read_ids /panels/panel-2/plugin-ids)
write_ids /panels/panel-2/plugin-ids $ids 30
snapshot_users
run_chat
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 30 "*) ;;
  *) echo "le second Chat volontaire a disparu : $got" >&2; exit 1 ;;
esac
echo "ok second chat volontaire : $got"

# 20. launchers-removed : Chat, Sheets et séparateur restent absents.
reset_profile
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15
mkdir -p "$XDG_CONFIG_HOME/agentic-chat" "$XDG_CONFIG_HOME/agentic-office"
printf '%s\n' 'agentic-chat.desktop' >"$XDG_CONFIG_HOME/agentic-chat/launchers-removed"
printf '%s\n' 'agentic-sheets.desktop' 'separator' >"$XDG_CONFIG_HOME/agentic-office/launchers-removed"
snapshot_users
run_chat
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
python3 - "$got" "$PANEL" <<'PY'
import sys
from pathlib import Path
ids = sys.argv[1].split()
panel = Path(sys.argv[2])
for plugin_id in ids:
    directory = panel / f"launcher-{plugin_id}"
    if (directory / "agentic-chat.desktop").is_file():
        raise SystemExit(f"Chat retiré a été remis : {ids}")
    if (directory / "agentic-sheets.desktop").is_file():
        raise SystemExit(f"Sheets retiré a été remis : {ids}")
if "16" in ids:
    raise SystemExit(f"séparateur retiré a été remis : {ids}")
PY
assert_users
echo "ok launchers-removed : $got"

# 21. panel-2 absent : rien n'est créé.
reset_profile
xfconf-query -c xfce4-panel -p /panels/panel-2/plugin-ids -r >/dev/null 2>&1 || true
before_plugins=$(xfconf-query -c xfce4-panel -l | sort)
run_chat || true
after_plugins=$(xfconf-query -c xfce4-panel -l | sort)
if [[ "$before_plugins" != "$after_plugins" ]]; then
  echo "panel-2 absent a quand même créé des greffons" >&2
  exit 1
fi
echo "ok panel-2 absent"
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17

# 22. Trois sessions : aucun doublon.
reset_profile
run_chat
run_office
: >"$AGENTIC_PANEL_LOG"
run_chat
run_office
if [[ "$(reloads)" -ne 0 ]]; then
  echo "la session 2 a rechargé le panneau" >&2
  cat "$AGENTIC_PANEL_LOG" >&2
  exit 1
fi
: >"$AGENTIC_PANEL_LOG"
run_chat
run_office
if [[ "$(reloads)" -ne 0 ]]; then
  echo "la session 3 a rechargé le panneau" >&2
  cat "$AGENTIC_PANEL_LOG" >&2
  exit 1
fi
python3 - "$PANEL" <<'PY'
import sys
from pathlib import Path
panel = Path(sys.argv[1])
counts = {}
for path in panel.glob("launcher-*/agentic-*.desktop"):
    counts[path.name] = counts.get(path.name, 0) + 1
dups = {name: n for name, n in counts.items() if n > 1}
if dups:
    raise SystemExit(f"doublons après trois sessions : {dups}")
PY
echo "ok trois sessions sans doublon"

# 23. Second passage : aucun changement, aucun rechargement.
reset_profile
run_chat
run_office
before=$(read_ids /panels/panel-2/plugin-ids)
: >"$AGENTIC_PANEL_LOG"
run_chat
run_office
after=$(read_ids /panels/panel-2/plugin-ids)
if [[ "$after" != "$before" ]]; then
  echo "le second passage a modifié le dock : $before -> $after" >&2
  exit 1
fi
if [[ "$(reloads)" -ne 0 ]]; then
  echo "le second passage a rechargé le panneau" >&2
  cat "$AGENTIC_PANEL_LOG" >&2
  exit 1
fi
echo "ok second passage : $after"

# 24. Échec d'écriture xfconf : le marqueur n'est pas posé.
reset_profile
cat >"$WORKDIR/bin/xfconf-query" <<'EOF'
#!/bin/sh
for arg in "$@"; do
  if [ "$arg" = "/panels/panel-2/plugin-ids" ]; then
    prev=""
    for item in "$@"; do
      if [ "$prev" = "-a" ] || [ "$item" = "-a" ]; then
        echo "écriture refusée" >&2
        exit 1
      fi
      prev=$item
    done
  fi
done
exec /usr/bin/xfconf-query "$@"
EOF
chmod 755 "$WORKDIR/bin/xfconf-query"
if run_chat; then
  echo "un échec d'écriture a été pris pour un succès" >&2
  exit 1
fi
if [[ -f "$XDG_CONFIG_HOME/agentic-os/dock-state" ]]; then
  echo "le marqueur a été posé malgré l'échec d'écriture" >&2
  exit 1
fi
rm -f "$WORKDIR/bin/xfconf-query"
echo "ok échec d'écriture"

# 25. Installation tardive d'Office.
reset_profile
rm -f "$AGENTIC_APPLICATIONS_DIR/agentic-docs.desktop" \
  "$AGENTIC_APPLICATIONS_DIR/agentic-sheets.desktop" \
  "$AGENTIC_APPLICATIONS_DIR/agentic-slides.desktop"
run_chat
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 18 "*|*" 19 "*|*" 20 "*) echo "Office est apparu trop tôt : $got" >&2; exit 1 ;;
esac
desktop agentic-docs.desktop agentic-docs
desktop agentic-sheets.desktop agentic-sheets
desktop agentic-slides.desktop agentic-slides
run_office
assert_order "office tardif" "11 12 13 14 15 18 19 20 16 17"
echo "ok office tardif"

echo "dock-xfconf-selftest ok"
if [[ "${DOCK_SELFTEST_LOCALE:-}" == fr ]]; then
  header=$(LC_ALL=fr_FR.UTF-8 LANGUAGE=fr xfconf-query -c xfce4-panel -p /panels/panel-2/plugin-ids || true)
  case "$header" in
    *"La valeur est un tableau"*) ;;
    *)
      echo "xfconf-query n'a pas produit l'en-tête français : $header" >&2
      exit 1
      ;;
  esac
  echo "ok en-tête xfconf français"
fi
if [[ -z "${DOCK_SELFTEST_LOCALE:-}" ]]; then
  if locale -a 2>/dev/null | grep -qi '^fr_FR\.utf-\?8$'; then
    echo "relance du selftest dock sous fr_FR.UTF-8"
    DOCK_SELFTEST_LOCALE=fr LANG=fr_FR.UTF-8 LANGUAGE=fr LC_ALL=fr_FR.UTF-8 \
      bash "$ROOT/tests/dock-xfconf-selftest.sh"
  elif [[ -n "${CI:-}" ]]; then
    echo "fr_FR.UTF-8 est absent : le selftest dock français ne peut pas être sauté" >&2
    exit 1
  fi
fi
EOS
