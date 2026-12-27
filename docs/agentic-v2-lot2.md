# Lot V2-2 — application de chat native

`agentic-chat` 2.2.0 remplace l'usage terminal (`emperor-ia chat`) par une fenêtre GTK4 + Libadwaita, thème sombre Braise (`#141418`, `#1C1C22`, accent `#FF2A35`). L'interface est entièrement en français.

## Application

Le client parle à `agenticd` par `$XDG_RUNTIME_DIR/agenticd.sock`, sinon par `127.0.0.1:8090` avec le jeton loopback.

- barre latérale : conversations SQLite, création, renommage, suppression, recherche ;
- fil : envoi, streaming SSE s'il est disponible, blocs de code avec Copier, pièces jointes texte et captures ;
- journal d'actions et cartes Autoriser / Refuser, utilisés par le Computer Use du lot V2-3 ;
- réglages : profils `api` / `local` / `hybrid`, fournisseur et modèle par rôle, clés API via le coffre-fort (`present` seulement, jamais la clé).

Les routes ajoutées au daemon pour ce client : renommage et suppression de conversation, recherche `?q=`, `/v1/catalog`, `/v1/roles/<rôle>`, `/v1/actions`, `/v1/approvals`, et `POST /v1/chat` avec `"stream": true`.

## Bureau XFCE

Lanceur `Agentic Chat` / `Assistant Agentic OS`, icône ∞, catégorie `X-AgenticOS`. L'autostart `integrate-desktop --autostart` attend que XFCE soit peint, puis pose `Super+Espace` (`agentic-chat --toggle`) et épingle le lanceur sur le dock v1 (`panel-2`), sans toucher à la barre du haut ni fusionner le bouton avec un lanceur déjà présent.

## Paquet

`agentic-chat` 2.2.0, Architecture all, GPL-3. Dépendances : `agentic-core`, `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`, `xfconf`. Ni Snap ni Flatpak.

Les tests `tests/agentic-chat-selftest.sh` tournent dans `security-checks.yml`, sous Xvfb si besoin.
