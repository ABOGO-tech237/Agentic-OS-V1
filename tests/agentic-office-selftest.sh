#!/usr/bin/env bash
# Contrôles du lot V2-4 : profil, extension, pont, paquet et non-régression.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
python3 "$ROOT/tests/test_agentic_office.py"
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
test -f "$ROOT/out/debs-v24-selftest/agentic-office_2.4.1_all.deb"
listing=$(dpkg-deb -c "$ROOT/out/debs-v24-selftest/agentic-office_2.4.1_all.deb")
grep -q 'usr/share/agentic-office/agentic-office.oxt$' <<<"$listing"
grep -q 'usr/share/applications/agentic-docs.desktop$' <<<"$listing"
grep -q 'panel-2' "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
grep -q 'append_plugin_id' "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/integrate-desktop"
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
dpkg-deb -x "$ROOT/out/debs-v24-selftest/agentic-office_2.4.1_all.deb" "$stage"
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
xmllint --noout "$ROOT/packaging/agentic-office/tree/usr/share/agentic-office/registrymodifications.xcu"
python3 "$ROOT/packaging/agentic-office/tree/usr/libexec/agentic-office/merge-lo-profile" \
  "$ROOT/packaging/agentic-office/tree/usr/share/agentic-office/registrymodifications.xcu" \
  "$stage/merged-profile.xcu"
grep -q 'notebookbar.ui' "$stage/merged-profile.xcu"
xmllint --noout "$ROOT/packaging/agentic-office/tree/etc/fonts/conf.d/56-agentic-office-metric.conf"
test ! -e "$ROOT/packaging/agentic-office/tree/etc/libreoffice/registry/zz-agentic-office.xcd"
grep -q 'OfficeNotebookBar' "$ROOT/packaging/agentic-office/extension/Addons.xcu"
grep -q 'Registered' "$ROOT/packaging/agentic-office/extension/registry/data/org/openoffice/Office/UI/Factories.xcu"
if grep -q 'NotebookBarItems\\|ToolBarItems' "$ROOT/packaging/agentic-office/extension/Addons.xcu"; then
  echo "Addons.xcu contient encore un nœud intermédiaire" >&2
  exit 1
fi
if grep -q 'seed-profile' "$ROOT/packaging/agentic-office/tree/usr/bin/agentic-docs"; then
  echo "agentic-docs réécrit encore le profil à chaque lancement" >&2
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
rm -rf "$stage"
echo "agentic-office-selftest ok"
