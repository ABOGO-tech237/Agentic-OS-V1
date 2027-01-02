# Lot V2-4 — suite bureautique Agentic Office

Agentic Docs, Agentic Sheets et Agentic Slides s'appuient sur LibreOffice des archives Ubuntu. L'interface vise la finition d'une suite bureautique moderne : ruban, formats Microsoft Office, modèles français et assistant IA natif.

## Finition

- Ruban moderne (`Tabbed NotebookBar`, `notebookbar.ui`) dans Writer, Calc et Impress ;
- thème d'icônes Colibre, apparence sombre, lanceurs Braise (`#141418` / `#FF2A35`) ;
- interface LibreOffice en français (`libreoffice-l10n-fr`, locale `fr`) ;
- enregistrement par défaut `.docx`, `.xlsx`, `.pptx` ;
- substitutions `fontconfig` : Carlito pour Calibri, Caladea pour Cambria, Liberation pour Arial, Times New Roman et Courier New.

Le profil est livré dans `/usr/share/agentic-office/registrymodifications.xcu` et fusionné par `merge-lo-profile` dans `/etc/skel/.config/libreoffice/4/user/registrymodifications.xcu` pour les comptes neufs. La couche système `/usr/lib/libreoffice/share/registry/data/zz-agentic-office.xcu` est celle que LibreOffice applique réellement. Pour les profils existants, `migrate-lo-profile` retire une seule fois les clés en conflit afin que cette couche reprenne la main, sans fusionner le profil ; les choix personnels (langue, format d'enregistrement) sont conservés. L'ancien `/etc/libreoffice/registry/zz-agentic-office.xcd` n'est plus livré. Le profil utilisateur reste prioritaire si un format a déjà été choisi.

## Modèles

Cinq modèles français sont installés dans `/usr/lib/libreoffice/share/template/common/agentic/` :

- rapport structuré ;
- CV moderne ;
- facture / devis ;
- tableau de suivi / budget ;
- présentation sobre.

## Lanceurs

`Agentic Docs`, `Agentic Sheets` et `Agentic Slides` apparaissent dans le menu Agentic OS. Au premier passage de session, `integrate-desktop` appelle `/usr/libexec/agentic-os/agentic-dock`, qui les épingle sur le dock v1 (`panel-2`), sans modifier la barre du haut.

La construction ISO exige le profil texte `/etc/apparmor.d/libreoffice-soffice.bin`. S'il est absent, `install-v24.sh` s'arrête et indique les chemins cherchés : `libreoffice-soffice.bin`, `libreoffice-soffice`, `usr.lib.libreoffice.program.soffice.bin`. Les services `agentic-office-apparmor` et `emperor-ia-apparmor` ont 300 s pour charger leurs profils, après `apparmor.service`. Ils ne précèdent pas la connexion. Le lanceur Office attend le profil au plus 120 s et affiche « Préparation de la sécurité d'Office… ». Si `aa-enabled` est faux, il n'attend pas.

La restauration du séparateur ne vise que la séquence b4567bb `18 20 21 17 19`, plus un dock tronqué où les applications Office et le séparateur manquent sans avoir été enregistrés comme retirés.

## Extension Agentic IA

`agentic-office.oxt` est une extension Python-UNO. Elle parle à `agenticd` sur le rôle `office`, par `$XDG_RUNTIME_DIR/agenticd.sock` ou `127.0.0.1:8090`. Les profils `api`, `local` et `hybrid` restent ceux du daemon.

Menu, barre d'outils et panneau latéral **Agentic IA** :

- Docs : rédiger, reformuler, résumer, corriger, structurer en titres et tableau. L'insertion est regroupée dans un contexte d'annulation UNO, donc un seul `Ctrl+Z`.
- Sheets : générer une formule, expliquer une formule, analyser une plage et écrire le résultat.
- Slides : générer un plan, créer ou enrichir des diapositives (titre, points clés, notes).

Si le daemon est indisponible ou si une clé API manque, le message est en français et propose d'ouvrir les réglages d'Agentic Chat.

## Paquet

`agentic-office` 2.5.6, Architecture all, GPL-3. Dépendances : `libreoffice-gtk3`, `libreoffice-style-colibre`, `libreoffice-writer`, `libreoffice-calc`, `libreoffice-impress`, `libreoffice-l10n-fr`, `python3-uno`, `fonts-crosextra-carlito`, `fonts-crosextra-caladea`, `fonts-liberation`. Ni Snap ni Flatpak.

Les tests `tests/agentic-office-selftest.sh` tournent dans `security-checks.yml`.

## Limitations connues

- `load-apparmor` applique `attach_disconnected` à tout le profil soffice. Avant tout passage en enforce, il faudra passer à `attach_disconnected.path` avec une règle limitée au socket.
- Avant enforce, `wait-apparmor` devra déléguer le contrôle du marqueur à `check-apparmor-state`.
