#!/usr/bin/env bash
# Contrôles du socle V2-1 sans modèle, sans trousseau et sans réseau distant.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
python3 "$ROOT/tests/test_agentic_core.py"
bash "$ROOT/build/package-agentic-core.sh" "$ROOT/out/debs-v21-selftest"
test -f "$ROOT/out/debs-v21-selftest/agentic-core_2.3.16_all.deb"
python3 - "$ROOT/packaging/agentic-core/tree/usr/libexec/agenticd/main.py" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).resolve().parent))
from agentic_os.cli import main
rc = main(["--version"])
if rc != 0:
    raise SystemExit(rc)
PY
grep -q 'libpam-gnome-keyring' "$ROOT/build/install-v21.sh"
grep -q 'pam_gnome_keyring.so' "$ROOT/build/install-v21.sh"
echo "agentic-core-selftest ok"
