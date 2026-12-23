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
    # Un lien n'a pas de contenu propre : sa cible, si elle est dans le dépôt,
    # est contrôlée sous son propre nom. Les icônes Agentic-Braise pointent
    # vers Papirus-Dark, absent du dépôt : grep y échouait (code 2).
    if [[ -L "$f" ]]; then
      continue
    fi
    printf '%s\n' "$f"
  done < <(git ls-files)
}

# Le glob apt « teamviewer*.deb » doit rester un motif ancré sur « .deb ».
# Échapper « * » puis le remplacer par un joker shell trop large avalait
# le suffixe : « \* » dans ${var//\\*/…} est « \ » suivi de n'importe quoi.
motif_re() {
  local raw=$1
  raw=$(printf '%s' "$raw" | sed -e 's/[][(){}.+?^$|*\\]/\\&/g')
  raw=${raw//'\*'/[^[:space:]/]*}
  printf '(^|[^[:alnum:]_.-])%s([^[:alnum:]_.-]|$)' "$raw"
}

snapd_pin_ok() {
  local file=$1
  [[ -f "$file" ]] || return 1
  awk '
    function flush() {
      if (pkg ~ /(^| )snapd( |$)/ && pri == "-1") {
        found = 1
      }
      pkg = ""
      pri = ""
    }
    /^[[:space:]]*$/ { flush(); next }
    /^[[:space:]]*#/ { next }
    /^Package:/ {
      sub(/^Package:[[:space:]]*/, "")
      pkg = $0
      next
    }
    /^Pin-Priority:/ {
      sub(/^Pin-Priority:[[:space:]]*/, "")
      pri = $0
      next
    }
    END { flush(); exit found ? 0 : 1 }
  ' "$file"
}

# Activation réelle : ENABLED=yes écrit dans /etc/ufw/ufw.conf,
# ou « ufw --force enable » exécuté. Une ligne de contrôle
# (grep, if, test) ne compte pas.
ufw_line_activates() {
  local line=$1
  local skip_re='(^|[^[:alnum:]_])(grep|if|test)([^[:alnum:]_]|$)'
  local path_re='/etc/ufw/ufw\.conf'
  local write_re='ENABLED=yes'
  local force_re='ufw[[:space:]]+--force[[:space:]]+enable'
  [[ "$line" =~ $skip_re ]] && return 1
  if [[ "$line" =~ $path_re && "$line" =~ $write_re ]]; then
    return 0
  fi
  [[ "$line" =~ $force_re ]]
}

# Désactivation réelle. « ufw --force disable » ne colle pas à
# « ufw disable » : --force est entre les deux.
UFW_DISABLE_RE='ufw[[:space:]]+(--force[[:space:]]+)?disable|systemctl[[:space:]]+(mask|disable)([[:space:]]+--[[:alnum:]-]+)*[[:space:]]+[[:alnum:]._-]*ufw|DEFAULT_INPUT_POLICY="?ACCEPT"?'

ufw_default_allow_opens() {
  local line=$1
  [[ "$line" =~ ufw[[:space:]]+default[[:space:]]+allow([^[:alnum:]_]|$) ]] || return 1
  if [[ "$line" =~ ufw[[:space:]]+default[[:space:]]+allow[[:space:]]+outgoing([^[:alnum:]_]|$) ]] \
    && [[ ! "$line" =~ incoming ]] && [[ ! "$line" =~ routed ]]; then
    return 1
  fi
  return 0
}

sed_sets_enabled_no() {
  local line=$1
  [[ "$line" =~ (^|[^[:alnum:]_])sed([^[:alnum:]_]|$) ]] || return 1
  [[ "$line" == *ENABLED=no* ]] || return 1
  if [[ "$line" == *ENABLED=no*ENABLED=yes* ]]; then
    return 1
  fi
  return 0
}

ufw_line_disables() {
  local line=$1
  if sed_sets_enabled_no "$line"; then
    return 0
  fi
  if ufw_default_allow_opens "$line"; then
    return 0
  fi
  [[ "$line" =~ $UFW_DISABLE_RE ]]
}

line_installs_forbidden() {
  local line=$1
  local re='(apt(-get)?[[:space:]]+install|dpkg[[:space:]]+(-i|--install)[[:space:]]|systemctl[[:space:]]+(enable|start|unmask|reenable)[[:space:]]|(^|[^[:alnum:]_])(wget|curl)[[:space:]])'
  [[ "$line" =~ $re ]]
}

line_is_exception() {
  local file=$1 lineno=$2 line prev
  line=$(sed -n "${lineno}p" "$file")
  if line_installs_forbidden "$line"; then
    return 1
  fi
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

MAX_FORBIDDEN_EXCEPTIONS=10

emperor_config_network_ok() {
  local f hit=0
  local allow_setup='packaging/emperor-config/tree/usr/sbin/agentic-os-cursor-setup'
  local allow_doc='packaging/emperor-config/tree/usr/share/doc/emperor-config/README.cursor'
  while IFS= read -r f; do
    [[ "$f" == packaging/emperor-config/* ]] || continue
    [[ "$f" == "$allow_setup" || "$f" == "$allow_doc" ]] && continue
    if grep -nIE '(^|[[:space:];|&])(curl|wget)([[:space:]]|$)' "$f"; then
      echo "::error file=${f}::curl ou wget hors du hook Cursor"
      hit=1
    fi
  done < <(git ls-files)
  [[ "$hit" -eq 0 ]]
}

self_test_static() {
  local re
  re=$(motif_re 'teamviewer*.deb')
  case "$re" in
    *'[^[:space:]/]*\.deb'*) ;;
    *)
      echo "motif_re a perdu le suffixe .deb : $re" >&2
      return 1
      ;;
  esac
  printf '%s\n' 'pool/teamviewer_15.4.6_amd64.deb' | grep -qE "$re"
  if printf '%s\n' 'teamviewer' | grep -qE "$re"; then
    echo "motif_re accepte teamviewer sans .deb" >&2
    return 1
  fi
  if printf '%s\n' 'not-teamviewer_1.deb' | grep -qE "$re"; then
    echo "motif_re accepte un préfixe collé" >&2
    return 1
  fi
  re=$(motif_re 'anydesk')
  printf '%s\n' 'purge anydesk' | grep -qE "$re"
  printf '%s\n' 'apt-get install -y anydesk' | grep -qE "$re"
  if printf '%s\n' 'myanydesk' | grep -qE "$re"; then
    echo "motif_re accepte myanydesk" >&2
    return 1
  fi
  re=$(motif_re 'anydesk*.deb')
  printf '%s\n' 'cp anydesk_6.3.0_amd64.deb pool/' | grep -qE "$re"
  re=$(motif_re 'gitlab-runner*.deb')
  printf '%s\n' 'dpkg -i gitlab-runner_17.0_amd64.deb' | grep -qE "$re"
  re=$(motif_re 'anydesk.socket')
  printf '%s\n' 'systemctl enable anydesk.socket' | grep -qE "$re"
  re=$(motif_re 'gitlab-runner.socket')
  printf '%s\n' 'systemctl enable gitlab-runner.socket' | grep -qE "$re"
  re=$(motif_re 'teamviewerd.socket')
  printf '%s\n' 'systemctl enable teamviewerd.socket' | grep -qE "$re"
  snapd_pin_ok "$REPO_ROOT/packaging/emperor-config/tree/etc/apt/preferences.d/agentic-no-snap.pref"
  if ! grep -q 'Package: snapd snapd-xdg-open gnome-software-plugin-snap' \
    "$REPO_ROOT/build/chroot-customize.sh"; then
    echo "l'épingle snapd du chroot a disparu" >&2
    return 1
  fi
  if ! tail -n 30 "$REPO_ROOT/build/chroot-customize.sh" | grep -q 'snapd est encore installé'; then
    echo "l'assertion snapd n'est plus en fin de chroot" >&2
    return 1
  fi
  emperor_config_network_ok
  if ufw_line_activates 'if ! grep -q '\''^DEFAULT_INPUT_POLICY="DROP"'\'''; then
    echo "une ligne grep/if a été prise pour une activation ufw" >&2
    return 1
  fi
  if ufw_line_activates 'if ! grep -q '\''^ENABLED=yes'\'' "$ROOTFS/etc/ufw/ufw.conf"'; then
    echo "un grep ENABLED=yes a été pris pour une activation ufw" >&2
    return 1
  fi
  if ufw_line_activates 'test -f /etc/ufw/ufw.conf && echo ENABLED=yes'; then
    echo "une ligne test a été prise pour une activation ufw" >&2
    return 1
  fi
  if ! ufw_line_activates 'sed -i '\''s/^ENABLED=.*/ENABLED=yes/'\'' /etc/ufw/ufw.conf'; then
    echo "l'écriture ENABLED=yes dans ufw.conf n'est pas reconnue" >&2
    return 1
  fi
  if ! ufw_line_activates 'ufw --force enable'; then
    echo "ufw --force enable n'est pas reconnu" >&2
    return 1
  fi
  local ufw_hit=0 ufw_line
  while IFS= read -r ufw_line; do
    if ufw_line_activates "$ufw_line"; then
      ufw_hit=1
    fi
  done <"$REPO_ROOT/packaging/emperor-config/debian/postinst"
  if [[ "$ufw_hit" -ne 1 ]]; then
    echo "le postinst n'écrit pas ENABLED=yes dans /etc/ufw/ufw.conf" >&2
    return 1
  fi
  ufw_line_disables 'ufw --force disable' || return 1
  ufw_line_disables 'systemctl mask ufw' || return 1
  ufw_line_disables 'systemctl disable ufw.service' || return 1
  ufw_line_disables 'ufw default allow incoming' || return 1
  ufw_line_disables 'ufw default allow' || return 1
  ufw_line_disables 'ufw default allow routed' || return 1
  if ufw_line_disables 'ufw default allow outgoing'; then
    echo "ufw default allow outgoing a été pris pour une ouverture des entrées" >&2
    return 1
  fi
  ufw_line_disables "sed -i 's/^ENABLED=.*/ENABLED=no/' /etc/ufw/ufw.conf" || return 1
  if ufw_line_disables "sed -i 's/^ENABLED=.*/ENABLED=yes/' /etc/ufw/ufw.conf"; then
    echo "un sed ENABLED=yes a été pris pour une désactivation" >&2
    return 1
  fi
  ufw_line_disables 'DEFAULT_INPUT_POLICY="ACCEPT"' || return 1
  if ufw_line_disables 'if ! grep -q '\''^DEFAULT_INPUT_POLICY="DROP"'\'''; then
    echo "une ligne de test DROP a été lue comme une désactivation" >&2
    return 1
  fi
  exc=$(mktemp)
  printf '%s\n' '# agentic-forbidden-exception' 'apt-get install -y anydesk' >"$exc"
  if line_is_exception "$exc" 2; then
    echo "le marqueur a exempté une installation" >&2
    rm -f "$exc"
    return 1
  fi
  printf '%s\n' '# agentic-forbidden-exception: constat d'\''absence' 'echo absent anydesk' >"$exc"
  if ! line_is_exception "$exc" 2; then
    echo "le marqueur n'a pas couvert un constat d'absence" >&2
    rm -f "$exc"
    return 1
  fi
  printf '%s\n' '# agentic-forbidden-exception' 'systemctl enable gitlab-runner.socket' >"$exc"
  if line_is_exception "$exc" 2; then
    echo "le marqueur a exempté un systemctl enable" >&2
    rm -f "$exc"
    return 1
  fi
  printf '%s\n' 'curl https://example.invalid/anydesk.deb # agentic-forbidden-exception' >"$exc"
  if line_is_exception "$exc" 1; then
    echo "le marqueur a exempté un téléchargement" >&2
    rm -f "$exc"
    return 1
  fi
  rm -f "$exc"
  if ! grep -q 'apt-get upgrade -y' "$REPO_ROOT/build/chroot-customize.sh"; then
    echo "le chroot ne met pas à jour les paquets installés" >&2
    return 1
  fi
  echo "static-security autotest ok"
}

usage() {
  echo "usage: $0 cmdline|credentials|packages|firewall|secure-boot|shellcheck" >&2
  exit 2
}

mode=${1:-}
if [[ "$mode" == "--self-test" ]]; then
  self_test_static
  summary "## Autotest statique"
  summary "motif_re, épingle snapd, assertion chroot, réseau emperor-config : OK"
  exit 0
fi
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
    hit=0
    exceptions=0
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
            exceptions=$((exceptions + 1))
            continue
          fi
          echo "::error file=${f},line=${lineno}::paquet ou service interdit (${motif})"
          printf '%s\n' "$match"
          hit=1
        done <<<"$matches"
      done
    done <"$REPO_ROOT/build/forbidden.list"
    summary "Exceptions de paquets : ${exceptions} (plafond ${MAX_FORBIDDEN_EXCEPTIONS})."
    if [[ "$exceptions" -gt "$MAX_FORBIDDEN_EXCEPTIONS" ]]; then
      summary "ECHEC : trop d'exceptions agentic-forbidden-exception."
      exit 1
    fi
    if [[ "$hit" -eq 0 ]]; then
      summary "Aucun paquet interdit dans les fichiers suivis."
    else
      summary "Paquet interdit trouvé."
      exit 1
    fi
    pref="$REPO_ROOT/packaging/emperor-config/tree/etc/apt/preferences.d/agentic-no-snap.pref"
    if snapd_pin_ok "$pref"; then
      summary "snapd est épinglé à Pin-Priority -1."
    else
      summary "ECHEC : snapd n'est pas épinglé à Pin-Priority -1."
      exit 1
    fi
    if emperor_config_network_ok; then
      summary "Seul le hook Cursor parle réseau dans emperor-config."
    else
      summary "ECHEC : curl ou wget hors du hook Cursor."
      exit 1
    fi
    if tail -n 30 "$REPO_ROOT/build/chroot-customize.sh" | grep -q 'snapd est encore installé'; then
      summary "L'assertion snapd est en fin de chroot."
    else
      summary "ECHEC : assertion snapd absente en fin de chroot."
      exit 1
    fi
    ;;
  firewall)
    summary "## Pare-feu"
    summary "Fichiers contrôlés : ${#files[@]}"
    ufw_hit=0
    for f in "${files[@]}"; do
      while IFS= read -r line; do
        content=${line#*:}
        if [[ "$content" =~ ^[[:space:]]*ENABLED=no([^[:alnum:]_]|$) ]] || ufw_line_disables "$content"; then
          echo "::error file=${f}::ufw désactivé explicitement"
          printf '%s\n' "$line"
          ufw_hit=1
        fi
      done < <(grep -nI -E 'ENABLED=no|ufw[[:space:]]+default[[:space:]]+allow|ufw[[:space:]]+(--force[[:space:]]+)?disable|systemctl[[:space:]]+(mask|disable).*ufw|DEFAULT_INPUT_POLICY' "$f" || true)
    done
    if [[ "$ufw_hit" -eq 0 ]]; then
      summary "Aucune désactivation d'ufw."
    else
      summary "ufw est désactivé dans un fichier suivi."
      exit 1
    fi
    enabled=0
    for f in "${files[@]}"; do
      while IFS= read -r line; do
        content=${line#*:}
        if ufw_line_activates "$content"; then
          printf '%s\n' "$f:$line"
          enabled=1
        fi
      done < <(grep -nI -E 'ENABLED=yes|ufw[[:space:]]+--force[[:space:]]+enable' "$f" || true)
    done
    if [[ "$enabled" -eq 1 ]]; then
      summary "ufw est activé : ENABLED=yes dans /etc/ufw/ufw.conf, ou ufw --force enable."
    else
      summary "ECHEC : aucune activation réelle d'ufw (ENABLED=yes dans /etc/ufw/ufw.conf, ou ufw --force enable)."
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
