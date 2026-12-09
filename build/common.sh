#!/usr/bin/env bash
# Fonctions partagées des scripts de construction.
# Le script appelant pose set -euo pipefail avant de sourcer ce fichier.
if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
  echo "build/common.sh doit être sourcé, pas exécuté." >&2
  exit 1
fi

log() {
  printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"
}

log_df() {
  local label=$1
  local block
  block=$(
    printf '===== df -h :: %s :: %s =====\n' "$label" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    df -h
    printf '\n'
  )
  printf '%s\n' "$block"
  if [[ -n "${DF_LOG:-}" ]]; then
    printf '%s\n' "$block" >>"$DF_LOG"
  fi
}

require_cmd() {
  local c
  for c in "$@"; do
    if ! command -v "$c" >/dev/null 2>&1; then
      log "commande manquante : $c"
      exit 1
    fi
  done
}

require_root() {
  if [[ "${EUID}" -ne 0 ]]; then
    log "droits root requis (montages, chroot, nœuds de périphérique squashfs)"
    exit 1
  fi
}

export UBUNTU_CDIMAGE_FPR="843938DF228D22F7B3742BC0D94AA3F0EFE21092"
export UBUNTU_CDIMAGE_URL="https://cdimage.ubuntu.com/xubuntu/releases/26.04/release/"

verify_sha256sums_gpg() {
  local sums=$1
  local sig=$2
  local keyring="/usr/share/keyrings/ubuntu-archive-keyring.gpg"
  local out status
  if [[ ! -f "$keyring" ]]; then
    log "trousseau Ubuntu absent ($keyring) : récupération de la clé CD image"
    local ghome
    ghome=$(mktemp -d)
    gpg --homedir "$ghome" --keyserver hkps://keyserver.ubuntu.com --recv-keys "$UBUNTU_CDIMAGE_FPR"
    local fpr
    fpr=$(gpg --homedir "$ghome" --with-colons --fingerprint "$UBUNTU_CDIMAGE_FPR" | awk -F: '/^fpr:/ {print $10; exit}')
    if [[ "$fpr" != "$UBUNTU_CDIMAGE_FPR" ]]; then
      log "empreinte inattendue après import : ${fpr:-vide}"
      rm -rf "$ghome"
      exit 1
    fi
    keyring="$ghome/pubring.kbx"
  fi
  set +e
  out=$(gpgv --keyring "$keyring" "$sig" "$sums" 2>&1)
  status=$?
  set -e
  printf '%s\n' "$out"
  if [[ "$status" -ne 0 ]]; then
    log "signature GPG de SHA256SUMS refusée"
    exit 1
  fi
  if ! grep -q "$UBUNTU_CDIMAGE_FPR" <<<"$out"; then
    log "la signature n'utilise pas la clé Ubuntu CD Image $UBUNTU_CDIMAGE_FPR"
    exit 1
  fi
  if ! grep -q "Good signature" <<<"$out"; then
    log "gpgv n'a pas confirmé Good signature"
    exit 1
  fi
  log "SHA256SUMS signé par la clé Ubuntu CD Image $UBUNTU_CDIMAGE_FPR"
}

# Nom figé. Surcharge possible : AGENTIC_ISO_NAME=autre.iso
: "${AGENTIC_ISO_NAME:=xubuntu-26.04.1-minimal-amd64.iso}"

# Affiche « sha256 nom » de l'image figée, lue dans SHA256SUMS.
select_minimal_iso() {
  local sums=$1
  local wanted="${AGENTIC_ISO_NAME}"
  local line count
  line=$(
    awk -v wanted="$wanted" '
      {
        hash = $1
        name = $2
        sub(/^\*/, "", name)
        if (name == wanted) {
          print hash, name
        }
      }
    ' "$sums"
  )
  if [[ -z "$line" ]]; then
    log "image figée absente de SHA256SUMS : $wanted"
    exit 1
  fi
  count=$(printf '%s\n' "$line" | wc -l)
  if [[ "$count" -ne 1 ]]; then
    log "plusieurs lignes SHA256SUMS pour $wanted"
    exit 1
  fi
  printf '%s\n' "$line"
}
