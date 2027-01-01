#!/usr/bin/env bash
# Contrôles du lot V2-4 : profil, extension, pont, paquet et non-régression.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
python3 "$ROOT/tests/test_agentic_office.py"
python3 - "$ROOT" <<'PY'
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1])
parser = "/usr/sbin/apparmor_parser"
if Path(parser).is_file():
    with tempfile.TemporaryDirectory() as tmp:
        bad = Path(tmp) / "profil-invalide"
        bad.write_text("profile libreoffice-soffice {\n  ceci n'est pas une règle AppArmor\n}\n", encoding="utf-8")
        refused = subprocess.run([parser, "-Q", "-K", str(bad)], capture_output=True, text=True)
        if refused.returncode == 0:
            raise SystemExit("apparmor_parser -Q -K a accepté un profil invalide")
        print("ok profil invalide refusé par apparmor_parser -Q -K")
script = root / "packaging/agentic-office/tree/usr/libexec/agentic-office/wait-apparmor"
with tempfile.TemporaryDirectory() as tmp:
    enabled = Path(tmp) / "enabled"
    enabled.write_text("N\n", encoding="utf-8")
    env = dict(**{k: v for k, v in __import__("os").environ.items()})
    env["AGENTIC_APPARMOR_ENABLED"] = str(enabled)
    env["AGENTIC_APPARMOR_STATE"] = str(Path(tmp) / "absent")
    env["AGENTIC_APPARMOR_WAIT_SEC"] = "2"
    result = subprocess.run(["sh", str(script)], env=env, capture_output=True, text=True)
    sys.stderr.write(result.stderr)
    if "wait-apparmor decision=" not in result.stderr:
        raise SystemExit("trace wait-apparmor absente")
    print("ok trace wait-apparmor")
PY
python3 "$ROOT/tests/test_agentic_core.py"
run_gui() {
  if command -v xvfb-run >/dev/null 2>&1; then
    xvfb-run -a "$@"
  else
    "$@"
  fi
}
run_gui python3 "$ROOT/tests/test_agentic_chat.py"
export AGENTICD_COMPUTER=mock
run_gui python3 "$ROOT/tests/test_agentic_computer.py"
unset AGENTICD_COMPUTER

bash "$ROOT/build/package-agentic-office.sh" "$ROOT/out/debs-v24-selftest"
test -f "$ROOT/out/debs-v24-selftest/agentic-office_2.5.22_all.deb"
listing=$(dpkg-deb -c "$ROOT/out/debs-v24-selftest/agentic-office_2.5.22_all.deb")
grep -q 'usr/share/agentic-office/agentic-office.oxt$' <<<"$listing"
grep -q 'usr/share/applications/agentic-docs.desktop$' <<<"$listing"
grep -q 'agentic-dock' "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
grep -q 'panel-2' "$ROOT/packaging/agentic-core/tree/usr/libexec/agentic-os/agentic-dock"
if grep -q 'plugin-ids" -t int -a -s "$next_id"' "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"; then
  echo "integrate-desktop Office remplace encore la liste du dock" >&2
  exit 1
fi
if grep -q 'sleep 75' "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"; then
  echo "l'intégration Office impose encore 75 s hors CI" >&2
  exit 1
fi
grep -q 'usr/share/applications/agentic-sheets.desktop$' <<<"$listing"
grep -q 'usr/share/applications/agentic-slides.desktop$' <<<"$listing"
grep -q 'registrymodifications.xcu$' <<<"$listing"
grep -q 'share/registry/data/zz-agentic-office.xcu$' <<<"$listing"
grep -q '56-agentic-office-metric.conf$' <<<"$listing"
grep -q 'rapport-structure.ott$' <<<"$listing"
grep -q 'cv-moderne.ott$' <<<"$listing"
grep -q 'facture-devis.ott$' <<<"$listing"
grep -q 'suivi-budget.ots$' <<<"$listing"
grep -q 'presentation-sobre.otp$' <<<"$listing"

stage=$(mktemp -d)
dpkg-deb -x "$ROOT/out/debs-v24-selftest/agentic-office_2.5.22_all.deb" "$stage"
python3 - "$stage/usr/share/agentic-office/agentic-office.oxt" <<'PY'
import sys, zipfile
from xml.etree import ElementTree as ET
path = sys.argv[1]
with zipfile.ZipFile(path) as archive:
    names = set(archive.namelist())
    required = {
        "description.xml",
        "META-INF/manifest.xml",
        "Addons.xcu",
        "ProtocolHandler.xcu",
        "agentic_office_addon.py",
        "pythonpath/agentic_office/bridge.py",
        "pythonpath/agentic_office/commands.py",
        "registry/data/org/openoffice/Office/UI/Sidebar.xcu",
    }
    missing = required - names
    if missing:
        raise SystemExit(f"oxt incomplet : {sorted(missing)}")
    ET.fromstring(archive.read("description.xml"))
    ET.fromstring(archive.read("META-INF/manifest.xml"))
    ET.fromstring(archive.read("Addons.xcu"))
print("oxt ok")
PY
command -v xmllint >/dev/null
xmllint --noout "$ROOT/packaging/agentic-office/tree/usr/share/agentic-office/registrymodifications.xcu"
skel_tmp=$(mktemp -d)
python3 "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/merge-lo-profile" \
  "$ROOT/packaging/agentic-office/tree/usr/share/agentic-office/registrymodifications.xcu" \
  "$skel_tmp/registrymodifications.xcu"
xmllint --noout "$skel_tmp/registrymodifications.xcu"
# xmllint seul ne voit pas le contrôle de install-v24.sh : on exécute ce contrôle.
python3 "$ROOT/tests/test_3eafe31_fixes.py" --skel-check "$skel_tmp/registrymodifications.xcu"
if grep -q 'xmlns:oor=.*xmlns:oor=' "$skel_tmp/registrymodifications.xcu"; then
  echo "merge-lo-profile duplique xmlns:oor" >&2
  exit 1
fi
python3 - "$skel_tmp/registrymodifications.xcu" "$skel_tmp/broken-skel.xcu" <<'PY'
import sys
from pathlib import Path
src = Path(sys.argv[1]).read_text(encoding="utf-8")
Path(sys.argv[2]).write_text(
    src.replace("<oor:items", '<oor:items xmlns:oor="http://openoffice.org/2001/registry"', 1),
    encoding="utf-8",
)
PY
if python3 "$ROOT/tests/test_3eafe31_fixes.py" --skel-check "$skel_tmp/broken-skel.xcu"; then
  echo "le contrôle install-v24 a accepté un skel avec xmlns:oor en double" >&2
  exit 1
fi
# Un profil déjà cassé par bdeb10f doit être réparé par migrate-lo-profile.
broken_cfg="$skel_tmp/broken-config"
mkdir -p "$broken_cfg/libreoffice/4/user"
python3 - "$skel_tmp/registrymodifications.xcu" "$broken_cfg/libreoffice/4/user/registrymodifications.xcu" <<'PY'
import sys
from pathlib import Path
src = Path(sys.argv[1]).read_text(encoding="utf-8")
# Réintroduit volontairement le défaut bdeb10f pour le test de réparation.
broken = src.replace(
    "<oor:items",
    '<oor:items xmlns:oor="http://openoffice.org/2001/registry"',
    1,
)
Path(sys.argv[2]).write_text(broken, encoding="utf-8")
PY
if xmllint --noout "$broken_cfg/libreoffice/4/user/registrymodifications.xcu" >/dev/null 2>&1; then
  echo "le profil cassé de test est encore valide" >&2
  exit 1
fi
XDG_CONFIG_HOME="$broken_cfg" AGENTIC_OFFICE_LAYER="$ROOT/packaging/agentic-office/tree/usr/lib/libreoffice/share/registry/data/zz-agentic-office.xcu" \
  python3 "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/migrate-lo-profile"
xmllint --noout "$broken_cfg/libreoffice/4/user/registrymodifications.xcu"
rm -rf "$skel_tmp"
mig_cfg="$stage/migrate-config"
mkdir -p "$mig_cfg/libreoffice/4/user"
cat >"$mig_cfg/libreoffice/4/user/registrymodifications.xcu" <<'XCU'
<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="SymbolStyle" oor:op="fuse"><value>elementary</value></prop></item>
</oor:items>
XCU
XDG_CONFIG_HOME="$mig_cfg" AGENTIC_OFFICE_LAYER="$ROOT/packaging/agentic-office/tree/usr/lib/libreoffice/share/registry/data/zz-agentic-office.xcu" \
  python3 "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/migrate-lo-profile"
if grep -q 'elementary' "$mig_cfg/libreoffice/4/user/registrymodifications.xcu"; then
  echo "migrate-lo-profile laisse une clé en conflit" >&2
  exit 1
fi
grep -q 'xmlns:xs' "$mig_cfg/libreoffice/4/user/registrymodifications.xcu"
test -x "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/migrate-lo-profile"
xmllint --noout "$ROOT/packaging/agentic-office/tree/etc/fonts/conf.d/56-agentic-office-metric.conf"
test ! -e "$ROOT/packaging/agentic-office/tree/etc/libreoffice/registry/zz-agentic-office.xcd"
xmllint --noout "$ROOT/packaging/agentic-office/tree/usr/lib/libreoffice/share/registry/data/zz-agentic-office.xcu"
grep -q 'OfficeNotebookBar' "$ROOT/packaging/agentic-office/extension/Addons.xcu"
grep -q 'Registered' "$ROOT/packaging/agentic-office/extension/registry/data/org/openoffice/Office/UI/Factories.xcu"
grep -q 'migrate-lo-profile' "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
grep -q 'migrate_launcher_copies' "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
if grep -q 'NotebookBarItems\|ToolBarItems' "$ROOT/packaging/agentic-office/extension/Addons.xcu"; then
  echo "Addons.xcu contient encore un nœud intermédiaire" >&2
  exit 1
fi
if grep -q 'seed-profile' "$ROOT/packaging/agentic-office/tree/usr/bin/agentic-docs"; then
  echo "agentic-docs réécrit encore le profil à chaque lancement" >&2
  exit 1
fi
if grep -q 'agentic-docs.svg\|agentic-sheets.svg\|agentic-slides.svg' <<<"$listing"; then
  echo "les anciennes icônes Office sont encore dans le paquet" >&2
  exit 1
fi

if command -v soffice >/dev/null 2>&1 && python3 -c 'import uno' >/dev/null 2>&1; then
  run_gui python3 "$ROOT/tests/lo_headless_office.py"
else
  echo "LibreOffice headless indisponible : test sauté"
fi

# Non-régression des selftests V2-1 / V2-2 / V2-3
bash "$ROOT/tests/agentic-core-selftest.sh"
bash "$ROOT/tests/agentic-chat-selftest.sh"
bash "$ROOT/tests/agentic-computer-selftest.sh"
python3 "$ROOT/tests/test_bdeb10f_fixes.py"
python3 "$ROOT/tests/test_3eafe31_fixes.py"
python3 "$ROOT/tests/test_b4567bb_fixes.py"
grep -q 'usr/libexec/agentic-office/load-apparmor$' <<<"$listing"
grep -q 'agentic-office-apparmor.service$' <<<"$listing"
if grep -q '/etc/apparmor.d/local/usr.lib.libreoffice.program.soffice.bin' "$ROOT/packaging/agentic-office/debian/postinst"; then
  echo "le postinst recrée encore l'ancien fichier AppArmor" >&2
  exit 1
fi
rm -rf "$stage"
echo "agentic-office-selftest ok"
