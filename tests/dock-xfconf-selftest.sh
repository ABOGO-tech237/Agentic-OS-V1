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

# xfconf 4.20 écrit les tableaux sur une ligne. Le module doit les décoder.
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

read_ids() {
  xfconf-query -c xfce4-panel -p "$1" | awk '/^[0-9]+$/ {print $1}' | tr '\n' ' ' | sed 's/[[:space:]]*$//'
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

seed_launcher() {
  local id=$1 file=$2
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -n -t string -s launcher >/dev/null 2>&1 || true
  mkdir -p "$PANEL/launcher-${id}"
  rm -f "$PANEL/launcher-${id}/"*.desktop
  cp "$AGENTIC_APPLICATIONS_DIR/${file}" "$PANEL/launcher-${id}/${file}"
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -n -t string -a -s "$file" >/dev/null 2>&1 \
    || xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -a -t string -s "$file"
}

seed_legacy() {
  local id=$1
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -n -t string -s launcher >/dev/null 2>&1 || true
  mkdir -p "$PANEL/launcher-${id}"
  cat >"$PANEL/launcher-${id}/17983779121.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Assistant Agentic
Exec=emperor-ia
X-XFCE-Source=file:///usr/share/applications/emperor-ia.desktop
EOF
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}/items" -n -t string -a -s 17983779121.desktop >/dev/null 2>&1 || true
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
  for id in 17 18 19 20 21 22 23 24 25 30; do
    xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -r -R >/dev/null 2>&1 || true
  done
  seed_legacy 17
  write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17
  : >"$AGENTIC_PANEL_LOG"
}

mark_integrated() {
  mkdir -p "$XDG_CONFIG_HOME/agentic-chat" "$XDG_CONFIG_HOME/agentic-office"
  printf 'ok\n' >"$XDG_CONFIG_HOME/agentic-chat/desktop-integrated"
  printf 'ok\n' >"$XDG_CONFIG_HOME/agentic-office/desktop-integrated"
}

snapshot_users() {
  python3 - "$PANEL" "$WORKDIR/user-snap.txt" <<'PY'
import hashlib, sys
from pathlib import Path
panel = Path(sys.argv[1])
lines = []
for desktop in sorted(panel.glob("launcher-*/*.desktop")):
    text = desktop.read_text(encoding="utf-8", errors="replace")
    if "Exec=agentic-" in text or desktop.name == "17983779121.desktop" or desktop.name.startswith("agentic-"):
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

# 1. Installation neuve, Chat puis Office.
reset_profile
snapshot_users
run_chat
run_office
assert_order "neuf chat puis office" "11 12 13 14 15 18 19 20 16 17"
test "$(reloads)" -ge 1

# 2. Installation neuve, Office puis Chat.
reset_profile
snapshot_users
run_office
run_chat
assert_order "neuf office puis chat" "11 12 13 14 15 18 19 20 16 17"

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

# 4. Profil v1 : ancien ∞ exact, pas encore de marqueur.
reset_profile
snapshot_users
run_chat
run_office
assert_order "v1" "11 12 13 14 15 18 19 20 16 17"

# 5. bdeb10f complet : 17 ancien ∞, 18 Chat, Office déjà là. L'ordre existant reste.
reset_profile
seed_launcher 18 agentic-chat.desktop
seed_launcher 19 agentic-docs.desktop
seed_launcher 20 agentic-sheets.desktop
seed_launcher 21 agentic-slides.desktop
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17 18 19 20 21
mark_integrated
snapshot_users
run_chat
run_office
assert_order "bdeb10f" "11 12 13 14 15 19 20 21 16 18"
test -f "$PANEL/launcher-17/17983779121.desktop"

# 6. testv2 : panel-2 ne liste que 21, les dossiers orphelins restent et ne sont pas rattachés.
reset_profile
seed_launcher 18 agentic-docs.desktop
seed_launcher 19 agentic-sheets.desktop
seed_launcher 20 agentic-chat.desktop
seed_launcher 21 agentic-slides.desktop
write_ids /panels/panel-2/plugin-ids 21
mark_integrated
snapshot_users
run_chat
run_office
# Dock tronqué : Office et séparateur absents, rien n'est enregistré comme retiré.
# Réparation : Docs, Sheets, Slides, séparateur, Chat. Slides déjà présent reste 21.
assert_order "testv2" "11 12 13 14 15 22 23 21 16 24"
test -d "$PANEL/launcher-18"
test -d "$PANEL/launcher-20"

# 7. 3eafe31 contaminé : panel-2 = 2 3 13 14.
reset_profile
write_ids /panels/panel-2/plugin-ids 2 3 13 14
mark_integrated
snapshot_users
run_chat
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 2 "*|*" 3 "*)
    echo "3eafe31 garde un greffon de panel-1 : $got" >&2
    exit 1
    ;;
esac
assert_order "3eafe31" "11 12 13 14 15 18 19 20 16 21"

# Scénario D : Chat en 13, lanceur ordinaire en 14, greffons étrangers 2 et 3.
# Après réparation : 14, Docs, Sheets, Slides, Chat en dernier.
reset_profile
rm -rf "$PANEL"/launcher-11 "$PANEL"/launcher-12 "$PANEL"/launcher-15 "$PANEL"/launcher-16
for id in 11 12 15 16; do
  xfconf-query -c xfce4-panel -p "/plugins/plugin-${id}" -r -R >/dev/null 2>&1 || true
done
rm -f "$PANEL/launcher-17/"*.desktop
mkdir -p "$PANEL/launcher-17"
seed_launcher 13 agentic-chat.desktop
seed_user 14 base-14.desktop base-14
write_ids /panels/panel-2/plugin-ids 2 3 14 13
mark_integrated
snapshot_users
run_chat
run_office
assert_order "scénario D" "14 18 19 20 13"
test -f "$PANEL/launcher-13/agentic-chat.desktop"
test -f "$PANEL/launcher-14/base-14.desktop"
# Remettre les lanceurs de base pour les cas suivants.
rm -rf "$PANEL/launcher-13" "$PANEL/launcher-14"
seed_base
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17

# 8. b4567bb : deux Chat et séparateur perdu, trace 18 20 21 17 19.
reset_profile
seed_launcher 18 agentic-docs.desktop
seed_launcher 20 agentic-sheets.desktop
seed_launcher 21 agentic-slides.desktop
seed_launcher 17 agentic-chat.desktop
seed_launcher 19 agentic-chat.desktop
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 18 20 21 17 19
mark_integrated
snapshot_users
run_chat
run_office
assert_order "b4567bb" "11 12 13 14 15 18 20 21 16 17"
test -f "$PANEL/launcher-19/agentic-chat.desktop"

# 9. Terminal 11 et Slides retirés, dossier Slides conservé.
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
  [[ "$id" == "11" || "$id" == "$slides" ]] && continue
  kept+=("$id")
done
write_ids /panels/panel-2/plugin-ids "${kept[@]}"
test -d "$PANEL/launcher-${slides}"
: >"$AGENTIC_PANEL_LOG"
snapshot_users
run_chat
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 11 "*|*" $slides "*)
    echo "un lanceur retiré est revenu : $got" >&2
    exit 1
    ;;
esac
test -d "$PANEL/launcher-${slides}"
assert_users
echo "ok terminal et slides retirés : $got"

# 10. Chat retiré, dossier conservé.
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
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 17 "*)
    echo "Chat retiré a été rattaché : $got" >&2
    exit 1
    ;;
esac
test -f "$PANEL/launcher-17/agentic-chat.desktop"
echo "ok chat retiré : $got"

# 11. Slides retiré et dossier supprimé.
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
rm -rf "$PANEL/launcher-${slides}"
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
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" $slides "*)
    echo "Slides supprimé a été réépinglé : $got" >&2
    exit 1
    ;;
esac
echo "ok slides supprimé : $got"

# 12. Lanceurs personnels sur 17 à 20.
reset_profile
rm -rf "$PANEL/launcher-17"
seed_user 17 gimp.desktop gimp
seed_user 18 firefox.desktop firefox
seed_user 19 writer.desktop libreoffice-writer
seed_user 20 perso-unique.desktop /usr/bin/perso-unique
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 17 18 19 20 16
snapshot_users
run_chat
run_office
assert_order "lanceurs perso 17-20" "11 12 13 14 15 17 18 19 20 21 22 23 16 24"
test -f "$PANEL/launcher-20/perso-unique.desktop"

# 13. Lanceur personnel vide 30.
reset_profile
run_chat
run_office
xfconf-query -c xfce4-panel -p /plugins/plugin-30 -n -t string -s launcher
mkdir -p "$PANEL/launcher-30"
ids=$(read_ids /panels/panel-2/plugin-ids)
write_ids /panels/panel-2/plugin-ids $ids 30
snapshot_users
run_chat
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 30 "*) ;;
  *)
    echo "le lanceur vide 30 a été retiré : $got" >&2
    exit 1
    ;;
esac
test -d "$PANEL/launcher-30"
echo "ok lanceur vide 30 : $got"

# 14. Lanceur personnel emperor-ia.
reset_profile
rm -f "$PANEL/launcher-17/"*.desktop
seed_user 17 mon-emperor.desktop emperor-ia
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17
snapshot_users
run_chat
run_office
assert_order "emperor-ia personnel" "11 12 13 14 15 18 19 20 16 17 21"
grep -q '^Exec=emperor-ia$' "$PANEL/launcher-17/mon-emperor.desktop"

# 15. Chat placé en premier : l'ordre personnalisé reste.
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

# 16. Firefox entre le séparateur et le Chat.
reset_profile
run_chat
run_office
seed_user 30 firefox.desktop firefox
ids=$(read_ids /panels/panel-2/plugin-ids)
kept=()
for id in $ids; do
  if [[ "$id" == "17" ]]; then
    kept+=(30 17)
  else
    kept+=("$id")
  fi
done
write_ids /panels/panel-2/plugin-ids "${kept[@]}"
snapshot_users
run_chat
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 16 30 17 "*) ;;
  *)
    echo "Firefox n'est plus entre le séparateur et le Chat : $got" >&2
    exit 1
    ;;
esac
test -f "$PANEL/launcher-30/firefox.desktop"
echo "ok firefox entre séparateur et chat : $got"

# 17. Office seul, sans lanceur Chat installé.
reset_profile
rm -f "$AGENTIC_APPLICATIONS_DIR/agentic-chat.desktop"
snapshot_users
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 16 17 "*) ;;
  *)
    echo "office seul a modifié la fin du dock : $got" >&2
    exit 1
    ;;
esac
test -f "$PANEL/launcher-17/17983779121.desktop"
python3 - "$got" "$PANEL" <<'PY'
import sys
from pathlib import Path
ids = sys.argv[1].split()
panel = Path(sys.argv[2])
found = set()
for plugin_id in ids:
    directory = panel / f"launcher-{plugin_id}"
    if (directory / "agentic-docs.desktop").is_file():
        found.add("docs")
    if (directory / "agentic-sheets.desktop").is_file():
        found.add("sheets")
    if (directory / "agentic-slides.desktop").is_file():
        found.add("slides")
    if (directory / "agentic-chat.desktop").is_file():
        raise SystemExit("Chat ajouté alors que le lanceur est absent")
if found != {"docs", "sheets", "slides"}:
    raise SystemExit(f"Office incomplet : {found} dans {ids}")
PY
echo "ok office seul : $got"
desktop agentic-chat.desktop agentic-chat

# M2. Lanceur personnel seul en 18 : Docs n'est pas marqué vu, et revient.
reset_profile
run_chat
run_office
rm -f "$PANEL/launcher-18/"*.desktop
seed_user 18 perso-18.desktop /usr/bin/perso-18
rm -rf "$XDG_CONFIG_HOME/agentic-os"
mark_integrated
snapshot_users
run_chat
run_office
test -f "$PANEL/launcher-18/perso-18.desktop"
python3 - "$PANEL" <<'PY'
import sys
from pathlib import Path
panel = Path(sys.argv[1])
if not any(path.name == "agentic-docs.desktop" for path in panel.glob("launcher-*/agentic-docs.desktop")):
    raise SystemExit("Docs absent alors que le slot 18 est un lanceur personnel")
PY
echo "ok perso seul en 18"

# M2. Lanceur personnel seul en 20 : Sheets revient.
reset_profile
run_chat
run_office
rm -f "$PANEL/launcher-20/"*.desktop
seed_user 20 perso-20.desktop /usr/bin/perso-20
rm -rf "$XDG_CONFIG_HOME/agentic-os"
mark_integrated
snapshot_users
run_chat
run_office
test -f "$PANEL/launcher-20/perso-20.desktop"
python3 - "$PANEL" <<'PY'
import sys
from pathlib import Path
panel = Path(sys.argv[1])
if not any(path.name == "agentic-sheets.desktop" for path in panel.glob("launcher-*/agentic-sheets.desktop")):
    raise SystemExit("Sheets absent alors que le slot 20 est un lanceur personnel")
PY
echo "ok perso seul en 20"

# M3. Dock tronqué à 21, Chat enregistré comme retiré : Office et séparateur reviennent, pas le Chat.
reset_profile
seed_launcher 21 agentic-slides.desktop
write_ids /panels/panel-2/plugin-ids 21
mark_integrated
mkdir -p "$XDG_CONFIG_HOME/agentic-os"
printf '%s\n' '{"proposed":["agentic-chat.desktop"],"removed":["agentic-chat.desktop"],"owned":[]}' \
  >"$XDG_CONFIG_HOME/agentic-os/dock-state"
snapshot_users
run_chat
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
case " $got " in
  *" 16 "*) ;;
  *)
    echo "dock tronqué non réparé, séparateur absent : $got" >&2
    exit 1
    ;;
esac
python3 - "$got" "$PANEL" <<'PY'
import sys
from pathlib import Path
ids = sys.argv[1].split()
panel = Path(sys.argv[2])
found = set()
for plugin_id in ids:
    directory = panel / f"launcher-{plugin_id}"
    for name in ("agentic-docs.desktop", "agentic-sheets.desktop", "agentic-slides.desktop"):
        if (directory / name).is_file():
            found.add(name)
    if (directory / "agentic-chat.desktop").is_file():
        raise SystemExit(f"Chat retiré a été réajouté : {ids}")
missing = {"agentic-docs.desktop", "agentic-sheets.desktop", "agentic-slides.desktop"} - found
if missing:
    raise SystemExit(f"Office manquant après réparation : {missing} dans {ids}")
PY
echo "ok dock tronqué chat retiré : $got"

# M3. Ancien launchers-removed : Chat, Sheets et séparateur retirés restent absents.
reset_profile
seed_launcher 21 agentic-slides.desktop
write_ids /panels/panel-2/plugin-ids 21
mark_integrated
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
echo "ok launchers-removed : $got"

# emperor-ia.desktop livré : converti en Chat, sans second lanceur.
reset_profile
rm -f "$PANEL/launcher-17/"*.desktop
mkdir -p "$PANEL/launcher-17"
cp "$ROOT/packaging/emperor-ia/tree/usr/share/applications/emperor-ia.desktop" \
  "$PANEL/launcher-17/emperor-ia.desktop"
grep -q '^Exec=xfce4-terminal ' "$PANEL/launcher-17/emperor-ia.desktop"
xfconf-query -c xfce4-panel -p /plugins/plugin-17/items -n -t string -a -s emperor-ia.desktop >/dev/null 2>&1 \
  || xfconf-query -c xfce4-panel -p /plugins/plugin-17/items -a -t string -s emperor-ia.desktop
write_ids /panels/panel-2/plugin-ids 11 12 13 14 15 16 17
snapshot_users
run_chat
run_office
got=$(read_ids /panels/panel-2/plugin-ids)
python3 - "$got" "$PANEL" <<'PY'
import sys
from pathlib import Path
ids = sys.argv[1].split()
panel = Path(sys.argv[2])
chats = []
for plugin_id in ids:
    directory = panel / f"launcher-{plugin_id}"
    if (directory / "agentic-chat.desktop").is_file() or (directory / "emperor-ia.desktop").is_file():
        chats.append(plugin_id)
if len(chats) != 1:
    raise SystemExit(f"Chat attendu une fois, obtenu {chats} dans {ids}")
if ids[-1] != chats[0]:
    raise SystemExit(f"Chat n'est pas en dernier : {ids}")
PY
test -f "$PANEL/launcher-17/emperor-ia.desktop"
test -f "$PANEL/launcher-17/agentic-chat.desktop"
assert_order "emperor-ia livré" "11 12 13 14 15 18 19 20 16 17"
if [[ "$(reloads)" -lt 1 ]]; then
  echo "le panneau n'a pas été rechargé après l'installation neuve" >&2
  exit 1
fi
for id in 22 23 24 25; do
  case " $got " in
    *" $id "*)
      echo "installation neuve a créé le greffon $id : $got" >&2
      exit 1
      ;;
  esac
done

# panel-2 absent : rien n'est créé.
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

# Trois sessions : aucun doublon.
reset_profile
run_chat
run_office
run_chat
run_office
run_chat
run_office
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

# 18. Second passage : aucun changement, aucun rechargement.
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

echo "dock-xfconf-selftest ok"
EOS
