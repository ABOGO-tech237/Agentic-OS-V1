# Lot V2-3 — Computer Use hybride

Le moteur natif voit le bureau XFCE / X11 et agit dessus, sans Snap ni Flatpak. Il combine l'arbre AT-SPI2 et des captures X11 redimensionnées. Les champs `password-text` sont masqués avant tout envoi au rôle `vision`.

## Observation

- AT-SPI2 (`gir1.2-atspi-2.0`) : fenêtres, rôles, noms, textes, boîtes englobantes ;
- captures `scrot` ou `import`, écran complet ou fenêtre active, plafond 1280×800 ;
- masquage Braise des boîtes mot de passe détectées dans l'arbre.

## Actions

Outils Debian/Ubuntu : `xdotool`, `wmctrl`, `xclip`. Clic, double-clic, clic droit, glisser-déposer, défilement, saisie UTF-8, raccourcis, focus de fenêtre, presse-papiers borné.

## Autonomie

Trois niveaux, choisis dans `agentic-chat` :

| Niveau | Effet |
| --- | --- |
| `observation` | lecture seule, aucune action |
| `assiste` (défaut) | cartes Autoriser / Refuser avant une action sensible ou destructrice |
| `autonome_borne` | plafond d'étapes (12) et garde-fous sur les actions destructrices ou système |

Le journal d'actions de `agentic-chat` suit la boucle. L'audit structuré est dans `~/.local/share/agenticd/computer-audit.jsonl`.

## Sécurité visible

Un cadre Braise et un bandeau apparaissent dès que l'agent contrôle l'écran. `Ctrl+Alt+Esc` appelle `/usr/bin/agentic-cu-stop`, qui coupe immédiatement la boucle dans `agenticd`. L'autostart du raccourci attend 75 s, comme l'intégration Agentic Chat, pour laisser le bureau se peindre avant la capture QEMU.

## Paquets

`agentic-core` 2.3.0 et `agentic-chat` 2.3.0, Architecture all, GPL-3. Les tests `tests/agentic-computer-selftest.sh` tournent dans `security-checks.yml`.
