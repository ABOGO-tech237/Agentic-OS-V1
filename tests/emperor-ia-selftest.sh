#!/usr/bin/env bash
# Contrôles de l'assistant sans modèle et sans réseau.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
python3 "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/assistant.py" self-test
bash "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/start-server" --self-test
bash "$ROOT/packaging/emperor-ia/tree/usr/libexec/emperor-ia/privileged" --self-test
bash "$ROOT/build/package-emperor-ia.sh" "$ROOT/out/debs-ia-selftest"
test -f "$ROOT/out/debs-ia-selftest/emperor-ia_0.3.0_all.deb"
echo "emperor-ia-selftest ok"
