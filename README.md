# Agentic OS

Système d'exploitation agentique : base Xubuntu 26.04 LTS, couche Emperor OS, agents IA exécutés localement.

Le dépôt est placé sous la licence GNU GPL version 3 (fichier `LICENSE`).

## But

Fournir un bureau reproductible et libre, capable de faire tourner des agents sur la machine. La construction part de l'image officielle Xubuntu. La couche Emperor OS porte l'identité et les choix du projet.

## Branches

- `main` — réservée à Emmanuel
- `develop` — intégration
- `features/<lot>-<sujet>` — un lot fonctionnel

## Documentation

- `docs/decisions.md` — décisions ADR-001 à ADR-014
- `docs/lots.md` — lots A, A2, B, B2, C, B3, thème Braise, V2-1, V2-2, V2-3, V2-4 et V2-5, liste à valider
- `docs/theme.md` — thème Braise, contrastes et fichiers
- `docs/emperor-ia.md` — assistant local, sécurité, mémoire
- `docs/agentic-v2-lot1.md` — daemon `agenticd`, routeur, coffre-fort, zram
- `docs/agentic-v2-lot2.md` — application de chat GTK4 `agentic-chat`
- `docs/agentic-v2-lot3.md` — Computer Use hybride AT-SPI2 + X11
- `docs/agentic-v2-lot4.md` — suite bureautique Agentic Office
- `docs/agentic-v2-lot5.md` — assistant de premier démarrage `agentic-welcome` et ISO v2
- `docs/licences-emperor.md` — licences de la couche Emperor

## Intégration continue

`.github/workflows/build-iso.yml` construit l'ISO, vérifie la chaîne UEFI signée, puis démarre en BIOS, UEFI, UEFI Secure Boot, BIOS hors réseau, et BIOS sans credential SMBIOS. `.github/workflows/security-checks.yml` fait les contrôles statiques. `.github/workflows/ai-bench.yml` mesure la couche IA locale. Les trois partent sur une pull request vers `develop` et sur `workflow_dispatch`. Un push sur `develop` ne les relance pas.
