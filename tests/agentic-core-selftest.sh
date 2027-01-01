#!/usr/bin/env bash
# Contrôles du socle V2-1 sans modèle, sans trousseau et sans réseau distant.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
python3 "$ROOT/tests/test_agentic_core.py"
python3 "$ROOT/tests/test_keyring_default.py"
bash "$ROOT/build/package-agentic-core.sh" "$ROOT/out/debs-v21-selftest"
test -f "$ROOT/out/debs-v21-selftest/agentic-core_2.3.20_all.deb"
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
if grep -q 'lightdm-autologin\|lightdm-greeter' "$ROOT/build/install-v21.sh"; then
  echo "install-v21 ne doit pas modifier l'autologin ni le greeter" >&2
  exit 1
fi
grep -q 'emperor-ia (>= 0.3.10)' "$ROOT/packaging/agentic-core/debian/control"
python3 "$ROOT/tests/test_ai_bench_cancel.py"
echo "agentic-core-selftest ok"
