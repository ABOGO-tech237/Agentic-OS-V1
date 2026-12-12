#!/usr/bin/env bash
# Vérifie shim, GRUB et le noyau de l'ISO déjà construite.
# Le firmware UEFI démarre la partition El Torito ajoutée (image FAT).
# Le noyau live est /casper/vmlinuz.
set -euo pipefail

extract_esp() {
  local report=$1 iso=$2 dest=$3
  python3 - "$report" "$iso" "$dest" <<'PY'
import shlex
import sys
from pathlib import Path

report_path, iso_path, dest_path = sys.argv[1:]
units = {"k": 1024, "m": 1024**2, "g": 1024**3, "s": 2048, "d": 512}

text = Path(report_path).read_text(encoding="utf-8", errors="replace")
tokens = []
for raw in text.splitlines():
    line = raw.strip()
    if not line or line.startswith("#"):
        continue
    tokens.extend(shlex.split(line))

best_len = -1
best_start = 0
best_token = ""
for token in tokens:
    prefix = "--interval:local_fs:"
    if not token.startswith(prefix):
        continue
    body = token[len(prefix) :]
    if ":" not in body or "-" not in body.split(":", 1)[0]:
        continue
    range_part = body.split(":", 1)[0]
    start_s, end_s = range_part.split("-", 1)
    if len(start_s) < 2 or len(end_s) < 2:
        continue
    su, eu = start_s[-1], end_s[-1]
    if su not in units or eu not in units:
        continue
    if not start_s[:-1].isdigit() or not end_s[:-1].isdigit():
        continue
    start_b = int(start_s[:-1]) * units[su]
    end_excl = (int(end_s[:-1]) + 1) * units[eu]
    length = end_excl - start_b
    if length > best_len:
        best_len = length
        best_start = start_b
        best_token = token

if best_len < 1024 * 1024:
    print("aucun intervalle El Torito >= 1 Mio", file=sys.stderr)
    sys.exit(2)

iso = Path(iso_path)
size = iso.stat().st_size
if best_start + best_len > size:
    print(
        f"intervalle hors ISO ({best_start}+{best_len} > {size})",
        file=sys.stderr,
    )
    sys.exit(2)

dest = Path(dest_path)
dest.parent.mkdir(parents=True, exist_ok=True)
with iso.open("rb") as src, dest.open("wb") as out:
    src.seek(best_start)
    remaining = best_len
    while remaining:
        chunk = src.read(min(remaining, 1024 * 1024))
        if not chunk:
            print("lecture ESP tronquée", file=sys.stderr)
            sys.exit(2)
        out.write(chunk)
        remaining -= len(chunk)

header = dest.read_bytes()[:512]
if b"FAT" not in header:
    print("en-tête sans signature FAT: " + header[:16].hex(), file=sys.stderr)
    sys.exit(3)
print(f"{best_start} {best_len} {best_token}")
PY
}

# Microsoft UEFI CA 2011 : notAfter = 2026-06-27.
# Le firmware UEFI ne rejette pas cette CA déjà enrollée dans db parce
# que le certificat a expiré. La révocation se fait par dbx.
# sbverify --cert vérifie la signature, pas l'horloge : un notAfter
# dans le passé n'est pas un échec pour CE certificat. Tout autre
# certificat expiré est refusé. Le shim Ubuntu reste signé par
# cette autorité ; le certificat 2023 n'est pas une seconde ancre.
MS_UEFI_CA_2011_SHA=bf7d86cee86a162dc27cc8a559f76dadc1bdecc34843760674b1b7568d70e31f

accept_expired_uefi_ca() {
  local pem=$1 got
  if [[ -z "${pem:-}" || ! -f "$pem" ]]; then
    echo "certificat UEFI expiré refusé : fichier absent" >&2
    return 1
  fi
  got=$(sha256sum "$pem" | awk '{print $1}')
  if [[ "$got" != "$MS_UEFI_CA_2011_SHA" ]]; then
    echo "certificat UEFI expiré refusé : empreinte ${got}" >&2
    return 1
  fi
  return 0
}

note_ms_expiry() {
  local pem=$1
  local end epoch now
  end=$(openssl x509 -in "$pem" -noout -enddate | sed 's/^notAfter=//')
  epoch=$(date -u -d "$end" +%s)
  now=$(date -u +%s)
  printf 'microsoft_uefi_ca_2011_not_after=%s\n' "$end"
  if [[ "$epoch" -lt "$now" ]]; then
    printf '%s\n' "microsoft_uefi_ca_2011_expiry_policy=ignored_uefi_db_revocation_is_dbx"
  else
    printf '%s\n' "microsoft_uefi_ca_2011_expiry_policy=not_yet_expired"
  fi
}

signature_has_issuer() {
  local text=$1 issuer=$2
  grep -F -- "$issuer" <<<"$text" >/dev/null
}

self_test() {
  local tmp meta
  tmp=$(mktemp -d)
  python3 - "$tmp" <<'PY'
import sys
from pathlib import Path

root = Path(sys.argv[1])
size = 2048 * 512
data = bytearray(size)
data[54:58] = b"FAT1"
(root / "fake.iso").write_bytes(data)
(root / "report.txt").write_text(
    "--interval:local_fs:0s-15s:zero:'/tmp/unused'\n"
    "--interval:local_fs:0d-2047d::'/tmp/unused'\n",
    encoding="utf-8",
)
PY
  if ! meta=$(extract_esp "$tmp/report.txt" "$tmp/fake.iso" "$tmp/esp.img"); then
    echo "autotest extracteur ESP en échec" >&2
    rm -rf "$tmp"
    exit 1
  fi
  python3 - "$tmp/esp.img" "$meta" <<'PY'
import sys
from pathlib import Path

blob = Path(sys.argv[1]).read_bytes()
meta = sys.argv[2]
if len(blob) != 2048 * 512 or blob[54:58] != b"FAT1" or not meta.startswith("0 1048576 "):
    raise SystemExit(f"autotest inattendu len={len(blob)} meta={meta}")
print("autotest extracteur ESP ok")
PY
  rm -rf "$tmp"

  local cert_dir ms got expiry
  cert_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/certs
  ms=$cert_dir/microsoft-uefi-ca-2011.pem
  if ! command -v openssl >/dev/null 2>&1; then
    echo "openssl manquant pour l'autotest du certificat" >&2
    exit 1
  fi
  got=$(sha256sum "$ms" | awk '{print $1}')
  if [[ "$got" != "$MS_UEFI_CA_2011_SHA" ]]; then
    echo "empreinte Microsoft UEFI CA 2011 inattendue : $got" >&2
    exit 1
  fi
  expiry=$(note_ms_expiry "$ms")
  printf '%s\n' "$expiry"
  if ! grep -q 'expiry_policy=ignored_uefi_db_revocation_is_dbx' <<<"$expiry"; then
    echo "autotest : le certificat 2011 devrait être expiré et accepté" >&2
    exit 1
  fi
  if ! accept_expired_uefi_ca "$ms"; then
    echo "autotest : la CA Microsoft UEFI 2011 a été rejetée" >&2
    exit 1
  fi
  if accept_expired_uefi_ca "$cert_dir/canonical-secure-boot-2022-v1.pem"; then
    echo "autotest : un autre certificat expiré a été accepté" >&2
    exit 1
  fi
  canon_ca=$cert_dir/canonical-master-ca.pem
  canon_leaf=$cert_dir/canonical-secure-boot-2022-v1.pem
  ca_sha=$(sha256sum "$canon_ca" | awk '{print $1}')
  if [[ "$ca_sha" != "98933813f963f6567835e0be915a64f9a9d888e556981d8e1d21f73ff8185384" ]]; then
    echo "empreinte de la CA maître Canonical inattendue : $ca_sha" >&2
    exit 1
  fi
  if ! openssl verify -CAfile "$canon_ca" "$canon_leaf" >/dev/null; then
    echo "autotest : la feuille Canonical n'est pas signée par la CA maître" >&2
    exit 1
  fi
  if openssl verify -CAfile "$canon_ca" "$ms" >/dev/null 2>&1; then
    echo "autotest : la CA Canonical a accepté le certificat Microsoft" >&2
    exit 1
  fi
  autre=$(mktemp)
  printf 'pas la CA Microsoft\n' >"$autre"
  if accept_expired_uefi_ca "$autre"; then
    echo "autotest : un fichier quelconque a été accepté comme CA" >&2
    rm -f "$autre"
    exit 1
  fi
  rm -f "$autre"
  sample=$'image signature issuers:\n - /CN=Canonical Ltd. Master Certificate Authority\n'
  if ! signature_has_issuer "$sample" "CN=Canonical Ltd. Master Certificate Authority"; then
    echo "autotest : l'émetteur de la chaîne n'a pas été lu" >&2
    exit 1
  fi
  leaf_only=$'image signature certificates:\n - subject: /CN=Canonical Ltd. Secure Boot Signing (2022 v1)\n'
  if signature_has_issuer "$leaf_only" "CN=Canonical Ltd. Master Certificate Authority"; then
    echo "autotest : une signature limitée à la feuille a été acceptée" >&2
    exit 1
  fi
  echo "autotest certificat Microsoft 2011 expiré, signature conservée (dbx)"
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    {
      echo "## Certificat Microsoft UEFI CA 2011"
      echo
      printf '%s\n' "$expiry"
      echo
      echo "notAfter dans le passé : la signature reste acceptée (révocation par dbx)."
    } >>"$GITHUB_STEP_SUMMARY"
  fi
}

if [[ "${1:-}" == "--self-test" ]]; then
  self_test
  exit 0
fi

if [[ $# -ne 2 ]]; then
  echo "usage: $0 ISO.iso RÉPERTOIRE | --self-test" >&2
  exit 2
fi

ISO=$(readlink -f "$1")
DEST=$(readlink -f "$2")
if [[ ! -f "$ISO" ]]; then
  echo "ISO introuvable : $ISO" >&2
  exit 2
fi
mkdir -p "$DEST/extract"
for cmd in xorriso python3 sbverify pesign mcopy mdir file sha256sum openssl; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "commande manquante : $cmd" >&2
    exit 2
  fi
done

export MTOOLS_SKIP_CHECK=1
self_test

extract_file() {
  local path=$1 dest=$2
  rm -f "$dest"
  if xorriso -osirrox on -indev "$ISO" -extract "$path" "$dest" >>"$DEST/xorriso-extract.log" 2>&1; then
    if [[ -s "$dest" ]]; then
      return 0
    fi
  fi
  rm -f "$dest"
  return 1
}

copy_fat() {
  local img=$1 dest=$2 candidate
  shift 2
  for candidate in "$@"; do
    rm -f "$dest"
    if mcopy -i "$img" -n "$candidate" "$dest" >>"$DEST/mcopy.log" 2>&1; then
      if [[ -s "$dest" ]]; then
        printf '%s\n' "$candidate" >"${dest}.source"
        return 0
      fi
    fi
  done
  rm -f "$dest"
  return 1
}

: >"$DEST/mcopy.log"
: >"$DEST/xorriso-extract.log"
esp_meta=""
esp="$DEST/esp.img"
if xorriso -indev "$ISO" -report_el_torito as_mkisofs >"$DEST/eltorito.txt" 2>"$DEST/eltorito.err"; then
  if esp_meta=$(extract_esp "$DEST/eltorito.txt" "$ISO" "$esp"); then
    echo "ESP extrait : $esp_meta"
    if ! mdir -i "$esp" -/ >"$DEST/esp-list.txt" 2>&1; then
      echo "mdir a échoué" >>"$DEST/esp-list.txt"
    fi
  else
    echo "partition EFI El Torito non exploitable" | tee "$DEST/esp-error.txt"
    rm -f "$esp"
  fi
else
  echo "rapport El Torito illisible" | tee "$DEST/eltorito.err"
fi

shim="$DEST/extract/BOOTX64.EFI"
grub="$DEST/extract/grubx64.efi"
kernel="$DEST/extract/vmlinuz"
shim_from=""
grub_from=""

if [[ -s "${esp}" ]]; then
  if copy_fat "$esp" "$shim" \
    "::/EFI/BOOT/BOOTX64.EFI" \
    "::/EFI/boot/bootx64.efi" \
    "::/efi/boot/bootx64.efi"
  then
    shim_from="esp:$(cat "${shim}.source")"
  fi
  if copy_fat "$esp" "$grub" \
    "::/EFI/BOOT/grubx64.efi" \
    "::/EFI/boot/grubx64.efi" \
    "::/EFI/BOOT/GRUBX64.EFI"
  then
    grub_from="esp:$(cat "${grub}.source")"
  fi
fi

if [[ ! -s "$shim" ]]; then
  for path in /EFI/boot/bootx64.efi /EFI/BOOT/BOOTX64.EFI; do
    if extract_file "$path" "$shim"; then
      shim_from="iso9660:${path}"
      break
    fi
  done
fi
if [[ ! -s "$grub" ]]; then
  for path in /EFI/boot/grubx64.efi /EFI/BOOT/grubx64.efi /EFI/BOOT/GRUBX64.EFI; do
    if extract_file "$path" "$grub"; then
      grub_from="iso9660:${path}"
      break
    fi
  done
fi
if ! extract_file /casper/vmlinuz "$kernel"; then
  echo "casper/vmlinuz introuvable dans l'ISO"
fi

fail=0
if [[ ! -s "$shim" ]]; then
  echo "BOOTX64.EFI introuvable (ESP et ISO9660)"
  fail=1
fi
if [[ ! -s "$grub" ]]; then
  echo "grubx64.efi introuvable (ESP et ISO9660)"
  fail=1
fi
if [[ ! -s "$kernel" ]]; then
  echo "casper/vmlinuz introuvable"
  fail=1
fi

# Certificats publics épinglés. sbverify --cert doit rendre 0 :
# l'avertissement « data remaining » (sections SBAT) ne suffit pas
# à rejeter une signature valide sur les binaires Ubuntu testés.
CERT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/certs
MS_CERT=$CERT_DIR/microsoft-uefi-ca-2011.pem
CANON_CERT=$CERT_DIR/canonical-secure-boot-2022-v1.pem
CANON_CA=$CERT_DIR/canonical-master-ca.pem
MS_SHA=$MS_UEFI_CA_2011_SHA
CANON_SHA=023c0cb00c9405527ed9726b59e1673633639dcb51ab5d7455903ff2aab91b7e
# CA maître Canonical, pas la feuille de signature. sbverify --cert
# a besoin de la feuille : c'est elle qui signe GRUB et le noyau.
# openssl verify prouve qu'elle est émise par cette CA.
CANON_CA_SHA=98933813f963f6567835e0be915a64f9a9d888e556981d8e1d21f73ff8185384

pin_cert() {
  local file=$1 expect got
  expect=$2
  got=$(sha256sum "$file" | awk '{print $1}')
  if [[ "$got" != "$expect" ]]; then
    echo "certificat inattendu : $file"
    echo "attendu $expect"
    echo "obtenu  $got"
    fail=1
  fi
}
pin_cert "$MS_CERT" "$MS_SHA"
pin_cert "$CANON_CERT" "$CANON_SHA"
pin_cert "$CANON_CA" "$CANON_CA_SHA"
if ! openssl verify -CAfile "$CANON_CA" "$CANON_CERT" >"$DEST/canon-chain.txt" 2>&1; then
  echo "ECHEC : la feuille Canonical n'est pas signée par la CA maître"
  cat "$DEST/canon-chain.txt"
  fail=1
else
  echo "OK chaîne Canonical : feuille signée par la CA maître"
fi
ms_expiry_note=$(note_ms_expiry "$MS_CERT")
printf '%s\n' "$ms_expiry_note"
if ! accept_expired_uefi_ca "$MS_CERT"; then
  echo "ECHEC : le certificat Microsoft UEFI CA 2011 n'est pas celui qui est épinglé"
  fail=1
fi

check_sig() {
  local file=$1 cert=$2 label=$3 issuer=$4
  local base sig rc list_out
  base=$(basename "$file")
  sig="$DEST/sig-${base}.txt"
  set +e
  sbverify --cert "$cert" "$file" >"$sig" 2>&1
  rc=$?
  set -e
  {
    echo "### sbverify --cert $(basename "$cert") ${base}"
    cat "$sig"
    echo "sbverify_exit=$rc"
    echo "### sbverify --list ${base}"
    sbverify --list "$file" >"$DEST/list-${base}.txt" 2>&1 || true
    cat "$DEST/list-${base}.txt"
  } >"$DEST/verify-${base}.txt"
  cp "$DEST/verify-${base}.txt" "$sig"
  if [[ "$rc" -ne 0 ]] || ! grep -q 'Signature verification OK' "$sig"; then
    echo "ECHEC ${label} : sbverify --cert $(basename "$cert") a refusé ${base} (code ${rc})"
    fail=1
    return
  fi
  list_out=$(cat "$DEST/list-${base}.txt" 2>/dev/null || true)
  if ! signature_has_issuer "$list_out" "$issuer"; then
    echo "ECHEC ${label} : sbverify --list ne montre pas l'émetteur ${issuer}"
    fail=1
    return
  fi
  printf 'OK %s : sbverify --cert %s, issuer %s\n' "$label" "$(basename "$cert")" "$issuer" >"$DEST/issuer-${label}.txt"
  printf 'OK %s : sbverify --cert %s (code %s), issuer présent\n' "$label" "$(basename "$cert")" "$rc"
}

if [[ "$fail" -eq 0 && -s "$shim" ]]; then
  check_sig "$shim" "$MS_CERT" "shim" "CN=Microsoft Corporation UEFI CA 2011"
fi
if [[ "$fail" -eq 0 && -s "$grub" ]]; then
  check_sig "$grub" "$CANON_CERT" "grub" "CN=Canonical Ltd. Master Certificate Authority"
fi
if [[ "$fail" -eq 0 && -s "$kernel" ]]; then
  check_sig "$kernel" "$CANON_CERT" "noyau" "CN=Canonical Ltd. Master Certificate Authority"
fi

ver_note="version noyau non calculée"
ver_rc=0
if [[ -s "$kernel" ]]; then
  {
    echo "file: $(file -b "$kernel")"
    if strings -a -n 8 "$kernel" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+-[0-9]+-generic' >"$DEST/kernel-strings.txt"; then
      echo "strings: $(head -n 5 "$DEST/kernel-strings.txt" | paste -sd ' ' -)"
    else
      echo "strings:"
    fi
  } >"$DEST/kernel-version.txt"
  set +e
  ver_note=$(python3 - "$DEST/kernel-version.txt" <<'PY'
import re
import sys
from pathlib import Path

text = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
file_text = "\n".join(line for line in text.splitlines() if line.startswith("file:"))
strings_text = "\n".join(line for line in text.splitlines() if line.startswith("strings:"))
pattern = re.compile(r"(?:version )?([0-9]+)\.[0-9]+\.[0-9]+-[0-9]+-generic")

def majors(blob):
    return sorted({int(item) for item in pattern.findall(blob)})

found = majors(file_text)
source = "file"
if not found:
    found = majors(strings_text)
    source = "strings"
if not found:
    print("version noyau non lue (le boot exige uname 7.0.0-30-generic)")
    sys.exit(0)
print("version noyau (%s) : %s.x" % (source, ",".join(str(item) for item in found)))
if any(item <= 5 for item in found):
    sys.exit(1)
sys.exit(0)
PY
)
  ver_rc=$?
  set -e
fi
echo "$ver_note"
if [[ "$ver_rc" -ne 0 ]]; then
  echo "ECHEC noyau <= 5.x"
  fail=1
fi

{
  if [[ "$fail" -eq 0 ]]; then
    echo "resultat=PASS"
  else
    echo "resultat=FAIL"
  fi
  echo "shim_source=${shim_from:-absent}"
  echo "grub_source=${grub_from:-absent}"
  echo "kernel_source=iso9660:/casper/vmlinuz"
  if [[ -n "$esp_meta" ]]; then
    echo "esp=${esp_meta}"
  else
    echo "esp=absent"
  fi
  if [[ -f "$DEST/issuer-shim.txt" ]]; then
    echo "shim_issuer=$(cat "$DEST/issuer-shim.txt")"
  fi
  if [[ -f "$DEST/issuer-grub.txt" ]]; then
    echo "grub_issuer=$(cat "$DEST/issuer-grub.txt")"
  fi
  if [[ -f "$DEST/issuer-noyau.txt" ]]; then
    echo "kernel_issuer=$(cat "$DEST/issuer-noyau.txt")"
  fi
  echo "$ver_note"
  if [[ -n "${ms_expiry_note:-}" ]]; then
    printf '%s\n' "$ms_expiry_note"
  fi
  echo "--- sha256 ---"
  if [[ -s "$shim" ]]; then
    sha256sum "$shim"
  fi
  if [[ -s "$grub" ]]; then
    sha256sum "$grub"
  fi
  if [[ -s "$kernel" ]]; then
    sha256sum "$kernel"
  fi
} >"$DEST/summary.txt"

echo "===== résumé chaîne signée ====="
cat "$DEST/summary.txt"
shopt -s nullglob
for sig in "$DEST"/sig-*.txt; do
  echo "===== $(basename "$sig") ====="
  cat "$sig"
done
exit "$fail"
