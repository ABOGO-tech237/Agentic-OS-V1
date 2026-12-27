# Lot V2-5 — assistant de premier démarrage et ISO v2

`agentic-welcome` 2.5.0 ouvre un assistant GTK4 + Libadwaita, thème Braise, 100 % en français. Il s'affiche une seule fois à la première session XFCE, puis reste relançable depuis le menu Agentic OS ou les réglages d'Agentic Chat.

## Parcours

1. Accueil sobre.
2. Choix du profil :
   - **Clé API externe** (recommandé) : OpenAI, Anthropic, xAI/Grok, OpenRouter, Mistral ou endpoint compatible OpenAI. La clé est saisie masquée, rangée dans libsecret (`agentic-secret`), et le bouton « Tester la connexion » interroge le fournisseur sans jamais réafficher la clé. Le profil `api` arrête et désactive `emperor-ia-server.service`, ce qui rend environ 3,6 Go de RAM.
   - **Modèle local hors-ligne** : `emperor-ia-server` (Qwen3) reste actif, sans compte ni réseau.
   - **Mode Hybride** : l'API traite les tâches exigeantes et la vision, le modèle local prend le relais hors-ligne.
3. Écran de fin : `Super+Espace` (Agentic Chat), `Ctrl+Alt+Esc` (arrêt d'urgence Computer Use), suite Agentic Docs / Sheets / Slides, bouton « Ouvrir Agentic Chat ».

Le marqueur `~/.config/agentic-os/onboarding-done` n'est écrit qu'à la fin du parcours. L'autostart `/etc/xdg/autostart/agentic-welcome.desktop` appelle `/usr/libexec/agentic-welcome/autostart`, qui attend que `xfce4-panel` ainsi que `xfdesktop` tournent, puis lance `agentic-welcome --autostart`. Hors CI, l'assistant s'ouvre dès que le bureau v1 est visible. En CI, `session-marker` pose `/run/agentic-os/hold-autostart` jusqu'à 30 s après `SESSION_MARKER`. Le boot sans credential (`noci`) pose le même fichier via `autostart-journal`, pour que la capture du bureau v1 ne soit pas masquée.

Le profil par défaut de l'image reste `local` tant que l'assistant n'a pas été terminé, afin de conserver les preuves du lot C (`emperor-ia-server` actif).

## ISO v2

La construction installe `agentic-core`, `agentic-chat`, `agentic-office` et `agentic-welcome`. Le Computer Use n'a pas de paquet séparé : le moteur, `agentic-agents.slice`, zram et `Ctrl+Alt+Esc` sont dans `agentic-core`. Les contraintes restent GPLv3, sans Snap ni Flatpak, Secure Boot, base Xubuntu 26.04 LTS.

La sonde `lotv2-probe` vérifie dans l'invité QEMU les paquets, lanceurs, unités, zram et raccourcis.

## Paquet

`agentic-welcome` 2.5.0, Architecture all, GPL-3. Dépendances : `agentic-core`, `agentic-chat`, `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`.

Les tests `tests/agentic-welcome-selftest.sh` et `tests/agentic-v2-selftest.sh` tournent dans `security-checks.yml`.
