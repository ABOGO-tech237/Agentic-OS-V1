# Logique commune aux contrôles build/check-reglages-*.sh et
# build/check-theme-postinst.sh : préparer les sources de l'ancien paquet
# (21ee6d2). Fichier inclus par « source », sans shebang.
#
# preparer_sources_anciennes DOSSIER
#   - 21ee6d2 accessible et CHECK_REGLAGES_OLD_FALLBACK vide :
#     git archive 21ee6d2 (comportement d'origine), puis vérification que les
#     copies figées de ce dossier sont identiques octet pour octet au commit ;
#   - sinon (clone superficiel, commit disparu après une fusion par squash, ou
#     CHECK_REGLAGES_OLD_FALLBACK=1) : sources courantes (build/ et packaging/)
#     avec les quatre fichiers figés remis à leur contenu de 21ee6d2.
#   Définit OLD_SOURCE, affiché dans le journal.
OLD_REF=21ee6d2e35f69d5b873f3a8488ef1f0c86055335
FIGE_DIR=$SCRIPT_DIR/essais/reglages-21ee6d2
FIGE_FICHIERS=(
  "emperor-config__debian__postinst.fige.gz:packaging/emperor-config/debian/postinst"
  "emperor-themes__debian__postinst.fige.gz:packaging/emperor-themes/debian/postinst"
  "emperor-themes__apply-braise-theme.fige.gz:packaging/emperor-themes/tree/usr/libexec/agentic-os/apply-braise-theme"
  "emperor-themes__apply-pinto-theme.fige.gz:packaging/emperor-themes/tree/usr/libexec/agentic-os/apply-pinto-theme"
)

preparer_sources_anciennes() {
  local src=$1 pair fige chemin nom=${0##*/}
  for pair in "${FIGE_FICHIERS[@]}"; do
    [[ -f "$FIGE_DIR/${pair%%:*}" ]] || { echo "$nom autotest : copie figée absente : $FIGE_DIR/${pair%%:*}" >&2; exit 1; }
  done
  if [[ -z "${CHECK_REGLAGES_OLD_FALLBACK:-}" ]] && git -C "$REPO_ROOT" cat-file -e "$OLD_REF^{commit}" 2>/dev/null; then
    git -C "$REPO_ROOT" archive "$OLD_REF" build packaging | tar -x -C "$src"
    OLD_SOURCE="git archive ${OLD_REF:0:7}"
    for pair in "${FIGE_FICHIERS[@]}"; do
      fige=${pair%%:*}; chemin=${pair#*:}
      gzip -dc "$FIGE_DIR/$fige" | cmp -s - "$src/$chemin" \
        || { echo "$nom autotest : la copie figée $fige diffère de $chemin à ${OLD_REF:0:7}" >&2; exit 1; }
    done
    OLD_SOURCE="$OLD_SOURCE (copies figées identiques au commit)"
  else
    cp -a "$REPO_ROOT/build" "$REPO_ROOT/packaging" "$src/"
    for pair in "${FIGE_FICHIERS[@]}"; do
      fige=${pair%%:*}; chemin=${pair#*:}
      gzip -dc "$FIGE_DIR/$fige" > "$src/$chemin"
      chmod 755 "$src/$chemin"
    done
    # emperor-themes courant est 0.2.1. L'ancien paquet de ces autotests
    # reste 0.2.0, y compris quand le clone CI n'a pas le commit 21ee6d2.
    sed -i 's/^Version: .*/Version: 0.2.0/' "$src/packaging/emperor-themes/debian/control"
    sed -i 's/^Version: .*/Version: 0.2.0/' "$src/packaging/emperor-config/debian/control"
    sed -i 's/want=0.2.1/want=0.2.0/' "$src/build/package-emperor.sh"
    sed -i 's/deb_version=0.2.1/deb_version=0.2.0/g' "$src/build/package-emperor.sh"
    OLD_SOURCE="sources courantes + copies figées de ${OLD_REF:0:7} ($FIGE_DIR)"
    if [[ -n "${CHECK_REGLAGES_OLD_FALLBACK:-}" ]]; then
      OLD_SOURCE="$OLD_SOURCE, forcé par CHECK_REGLAGES_OLD_FALLBACK"
    else
      OLD_SOURCE="$OLD_SOURCE, commit absent de l'historique"
    fi
  fi
}
