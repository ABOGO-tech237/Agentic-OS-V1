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

- `docs/decisions.md` — décisions ADR-001 à ADR-007
- `docs/lots.md` — lot A et points reportés

## Intégration continue

Le workflow `.github/workflows/build-iso.yml` part sur une pull request vers `develop` et sur `workflow_dispatch`. Un push sur `develop` ne le relance pas.
