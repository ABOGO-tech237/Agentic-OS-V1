#!/usr/bin/env bash
# Contrôles statiques du lot A2, sur les fichiers suivis par git.
# Les motifs interdits sont dans ce script : il est exclu du parcours,
# comme les documents Markdown qui les citent.
set -euo pipefail

REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$REPO_ROOT"

EXCLUDE_RE='^(\.github/workflows/security-checks\.yml|tests/static-security\.sh|build/forbidden\.list|docs/.*|.*\.md)$'

say() {
  printf '%s\n' "$*"
}

summary() {
  say "$*"
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    printf '%s\n' "$*" >>"$GITHUB_STEP_SUMMARY"
  fi
}

list_tracked() {
  local f
  while IFS= read -r f; do
    if [[ "$f" =~ $EXCLUDE_RE ]]; then
      continue
    fi
    printf '%s\n' "$f"
  done < <(git ls-files)
}

usage() {
  echo "usage: $0 cmdline|credentials|packages|firewall|secure-boot|shellcheck" >&2
  exit 2
}

mode=${1:-}
if [[ -z "$mode" ]]; then
  usage
fi

if [[ "$mode" == "shellcheck" ]]; then
  scripts=()
  while IFS= read -r f; do
    case "$f" in
      *.sh|*.bash)
        scripts+=("$f")
        ;;
      *)
        if head -n 1 "$f" | grep -qE '^#!.*\b(ba)?sh\b'; then
          scripts+=("$f")
        fi
        ;;
    esac
  done < <(git ls-files)
  summary "## shellcheck"
  if [[ ${#scripts[@]} -eq 0 ]]; then
    summary "Aucun script shell."
    exit 0
  fi
  summary "Scripts : ${#scripts[@]}"
  printf '%s\n' "${scripts[@]}"
  shellcheck --severity=warning "${scripts[@]}"
  summary "shellcheck --severity=warning : OK"
  exit 0
fi

mapfile -t files < <(list_tracked)
if [[ ${#files[@]} -eq 0 ]]; then
  echo "::error::aucun fichier à contrôler"
  exit 1
fi

scan() {
  local re="$1"
  local msg="$2"
  local f status hit=0
  for f in "${files[@]}"; do
    set +e
    grep -nIE "$re" "$f"
    status=$?
    set -e
    if [[ "$status" -eq 0 ]]; then
      echo "::error file=${f}::${msg}"
      hit=1
    elif [[ "$status" -gt 1 ]]; then
      echo "::error file=${f}::grep en échec (code ${status})"
      hit=1
    fi
  done
  return "$hit"
}

case "$mode" in
  cmdline)
    summary "## Cmdline"
    summary "Fichiers contrôlés : ${#files[@]}"
    pattern='(^|[[:space:]"=])(mitigations=off|fsck\.mode=skip|apparmor=0|selinux=0|security=none|init=/bin/(ba)?sh|nosmt=off|nopti|nospectre_v[12]|spectre_v2=off|l1tf=off|mds=off|tsx_async_abort=off|noexec=off|module\.sig_enforce=0|lockdown=none)([[:space:]"]|$)'
    if scan "$pattern" "paramètre noyau ou GRUB dangereux"; then
      summary "Aucun paramètre dangereux dans les fichiers suivis."
    else
      summary "Paramètre dangereux trouvé."
      exit 1
    fi
    ;;
  credentials)
    summary "## Comptes"
    summary "Fichiers contrôlés : ${#files[@]}"
    fail=0
    cred() {
      if scan "$1" "$2"; then
        return 0
      fi
      fail=1
    }
    cred 'chpasswd.*<<<|echo[[:space:]]+["'\'']?[A-Za-z0-9._-]+:[^[:space:]"'\'']+["'\'']?[[:space:]]*\|[[:space:]]*(sudo[[:space:]]+)?chpasswd|^[A-Za-z0-9._-]+:[^:$*!][^:]*$.*chpasswd' \
      "chpasswd avec mot de passe en clair"
    cred 'passwd/(user-password|root-password)(-crypted)?[[:space:]]+(password|string)[[:space:]]+\S+' \
      "preseed passwd en clair ou hash fixe"
    cred 'passwd/username[[:space:]]+string[[:space:]]+user[[:space:]]*$' \
      "preseed : compte user avec mot de passe fixe"
    cred '^[[:space:]]*(password|passwd):[[:space:]]*["'\'']?([^[:space:]"'\'']+)' \
      "autoinstall : password fixe"
    cred 'NOPASSWD' "NOPASSWD dans sudoers"
    cred '(autologin-user[[:space:]]*=[[:space:]]*root|--autologin[[:space:]]+root|AutomaticLogin[[:space:]]*=[[:space:]]*root)' \
      "autologin root"
    cred '(user:user|root:root|root:toor|ubuntu:ubuntu|--password[= ]user\b)' \
      "mot de passe ou identifiant trivial"
    if [[ "$fail" -ne 0 ]]; then
      summary "Identifiant en clair ou sudo permissif trouvé."
      exit 1
    fi
    summary "Aucun mot de passe en clair, NOPASSWD ni autologin root."
    ;;
  packages)
    summary "## Paquets interdits"
    summary "Fichiers contrôlés : ${#files[@]}"
    summary "Liste : build/forbidden.list"
    line_is_exception() {
      local file=$1 lineno=$2 line prev
      line=$(sed -n "${lineno}p" "$file")
      if [[ "$line" == *"agentic-forbidden-exception"* ]]; then
        return 0
      fi
      if [[ "$lineno" -gt 1 ]]; then
        prev=$(sed -n "$((lineno - 1))p" "$file")
        if [[ "$prev" == *"agentic-forbidden-exception"* ]]; then
          return 0
        fi
      fi
      return 1
    }
    motif_re() {
      local raw
      raw=$(printf '%s' "$1" | sed -e 's/[][(){}.+?^$|*\\]/\\&/g')
      raw=${raw//\\*/[^[:space:]/]*}
      if [[ "$1" == *'*'* ]]; then
        printf '%s' "$raw"
      else
        printf '(^|[^[:alnum:]_.-])%s([^[:alnum:]_.-]|$)' "$raw"
      fi
    }
    hit=0
    while read -r motif classe _; do
      [[ -z "$motif" || "$motif" == \#* ]] && continue
      [[ "$classe" == package || "$classe" == unit || "$classe" == deb ]] || continue
      re=$(motif_re "$motif")
      for f in "${files[@]}"; do
        set +e
        matches=$(grep -nIE "$re" "$f")
        status=$?
        set -e
        if [[ "$status" -gt 1 ]]; then
          echo "::error file=${f}::grep en échec (code ${status})"
          hit=1
          continue
        fi
        [[ "$status" -eq 0 ]] || continue
        while IFS= read -r match; do
          lineno=${match%%:*}
          if line_is_exception "$f" "$lineno"; then
            echo "exception ${f}:${lineno} (${motif})"
            continue
          fi
          echo "::error file=${f},line=${lineno}::paquet ou service interdit (${motif})"
          printf '%s\n' "$match"
          hit=1
        done <<<"$matches"
      done
    done <"$REPO_ROOT/build/forbidden.list"
    if [[ "$hit" -eq 0 ]]; then
      summary "Aucun paquet interdit dans les fichiers suivis."
    else
      summary "Paquet interdit trouvé."
      exit 1
    fi
    ;;
  firewall)
    summary "## Pare-feu"
    summary "Fichiers contrôlés : ${#files[@]}"
    if scan 'ufw[[:space:]]+disable|^ENABLED=no' "ufw désactivé explicitement"; then
      summary "Aucune désactivation d'ufw."
    else
      summary "ufw est désactivé dans un fichier suivi."
      exit 1
    fi
    enabled=0
    for f in "${files[@]}"; do
      if grep -nIE 'ufw[[:space:]]+(--force[[:space:]]+)?enable|^ENABLED=yes|ufw[[:space:]]+default[[:space:]]+deny[[:space:]]+incoming|DEFAULT_INPUT_POLICY="?DROP' "$f"; then
        enabled=1
      fi
    done
    if [[ "$enabled" -eq 1 ]]; then
      summary "ufw est activé dans les fichiers de construction (ENABLED=yes ou ufw enable)."
    else
      summary "ECHEC : aucune activation d'ufw (ENABLED=yes, ufw enable ou deny incoming)."
      exit 1
    fi
    ;;
  secure-boot)
    summary "## Secure Boot statique"
    summary "Fichiers contrôlés : ${#files[@]}"
    bad='(linux-image-(unsigned|[0-4]\.[0-9]+|5\.[0-9]\b|5\.10)[-0-9a-z.]*|linux-image-unsigned-[0-9.-]+|vmlinuz-5\.10|grub-efi-amd64-bin([^[:alnum:]-]|$)|mokutil[[:space:]]+--disable-validation|sbsign[[:space:]]+--key[[:space:]]+\S+\.pem)'
    if scan "$bad" "noyau ou GRUB non signé, ou Secure Boot désactivé"; then
      summary "Aucune référence à un noyau ou un GRUB non signé."
    else
      summary "Référence interdite trouvée."
      exit 1
    fi
    dkms=0
    for f in "${files[@]}"; do
      if grep -nIE '(^|[[:space:]])[a-z0-9.+-]+-dkms([[:space:]]|$)' "$f"; then
        echo "::warning file=${f}::paquet DKMS : signature MOK à revoir"
        dkms=1
      fi
    done
    if [[ "$dkms" -eq 0 ]]; then
      summary "Aucun paquet DKMS."
    fi
    summary "La chaîne cryptographique de l'ISO est vérifiée dans build-iso.yml."
    ;;
  *)
    usage
    ;;
esac
