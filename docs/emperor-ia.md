# Assistant Emperor

Assistant local du lot C. Le moteur est llama.cpp, les poids sont Qwen3, rien ne part vers un service cloud. Le détail de construction est dans la section Lot C de `docs/lots.md` et dans ADR-009.

## Usage

Le paquet `emperor-ia` et les deux GGUF sont dans l'ISO, dans `/usr/share/emperor-ia/models/`. `setup` ne les télécharge pas.

```bash
emperor-ia --version
emperor-ia setup
emperor-ia ask "Combien de RAM libre ?"
emperor-ia chat
emperor-ia status
```

Le service choisit Qwen3-4B-Instruct-2507 Q4_K_M. Si `MemTotal` est sous 7 Gio, il prend Qwen3-1.7B Q4_K_M. Au démarrage il revérifie le SHA256. `setup` contrôle les fichiers livrés et crée la clé locale. `setup --download` existe encore pour un banc, il n'est pas le chemin normal.

`emperor-ia status` annonce ce modèle, celui de `EMPEROR_IA_MODEL` s'il est posé, sinon le GGUF livré dans `/usr/share/emperor-ia/models/`. Il recalcule le SHA256 et écrit `sha=ok` seulement si le condensat est dans `models.pin`. `sha=bad` signifie que le fichier est là mais ne correspond pas. `modele=absent` signifie que le fichier choisi n'est pas un fichier régulier. Le statut ne regarde pas `~/.local/share/emperor-ia/models/active.gguf` : ce n'est pas le fichier que le serveur lance.

Le menu XFCE « Assistant Emperor » ouvre `emperor-ia chat` dans xfce4-terminal.

Le serveur est le service utilisateur `emperor-ia-server.service`. Il écoute uniquement sur `127.0.0.1:8088`, sans interface web. `--no-slots` ne retire pas la route `/slots` : une requête autorisée reçoit 501 Not Implemented. Un 200 signifierait que l'endpoint est ouvert. Un 404 voudrait dire que la route n'existe pas, ce que ce binaire ne fait pas. `setup` crée `~/.local/share/emperor-ia/api-key` en mode 0600. Le client envoie cette clé en `Authorization: Bearer`. Une complétion sans la clé reçoit 401. Au démarrage, le service recalcule le SHA256 du modèle et s'arrête si ce n'est pas un condensat de `models.pin`. On arrête le service avec `systemctl --user disable --now emperor-ia-server.service`.

## Mémoire

Machine visée : portable 8 Go, CPU seul. Le service pose `MemoryHigh=6G`, `MemoryMax=6.5G` et `Nice=10`. Le nombre de threads est le minimum entre les cœurs physiques lus dans `/proc/cpuinfo` et les CPU autorisés par l'affinité du processus (`sched_getaffinity`, le compte de `nproc`). Le contexte est 4096 tokens, un seul slot (`--parallel 1`), sans ajustement automatique de la mémoire (`--fit off`), pour que le cache clé-valeur du modèle 4B reste dans cette enveloppe. Le banc échoue si le RSS du processus dépasse 7 Gio.

Le modèle 4B Q4_K_M pèse 2497281120 octets. Le 1.7B Q4_K_M pèse 1107409472 octets. Les deux sont dans l'ISO, sous `/usr/share/emperor-ia/models/`.

La sonde de démarrage (`agentic-os-session.service`) ne part que si systemd a reçu la credential `agentic.ci`, passée par QEMU en CI. Sans elle, la sonde ne s'exécute pas et n'arrête pas l'assistant.

## Sécurité

Les outils que le modèle peut demander sont une liste blanche. Il n'y a pas de shell arbitraire.

Lecture, sans confirmation : mémoire, disque, batterie, réseau, services systemd, journaux récents, paquets installés, recherche de fichiers sous `$HOME`.

Écriture, après avoir tapé `oui` sur un terminal interactif : installer un paquet, mettre à jour (`apt-get upgrade`, pas `full-upgrade`), ouvrir une application dont le fichier `.desktop` existe, régler le volume, régler la luminosité. Un tube, une redirection ou un fichier à la place du terminal est un refus, même si le texte est `oui` : le résultat d'outil dit que l'action a été refusée parce qu'il n'y a pas de terminal. Si l'utilisateur répond autre chose que `oui`, le résultat dit que l'action a été annulée à sa demande. L'installation et la luminosité passent par `pkexec` et `/usr/libexec/emperor-ia/privileged`, qui refuse un nom de paquet mal formé. Si cette commande quitte avec un code non nul (pkexec, paquet inconnu, réseau absent, ouverture d'application, volume), `actions.log` reçoit `result=echec` et le résultat d'outil commence par `échec` avec ce code. Un délai dépassé n'est pas ce code : l'action est interrompue, l'état est inconnu, apt a pu commencer, et le journal porte `result=inconnu`. Un code nul est `result=ok`. Chaque demande d'écriture, acceptée, refusée ou en échec, est ajoutée à `~/.local/share/emperor-ia/actions.log` et au journal syslog, étiquette `emperor-ia`.

La preuve que les profils sont en enforce est lue dans le noyau, `/sys/kernel/security/apparmor/profiles` : les lignes `/usr/bin/llama-server (enforce)` et `emperor-ia (enforce)`. Le script de lancement refuse un hôte autre que `127.0.0.1`.

Whisper et Piper ne sont pas installés. La voix attend une décision d'Emmanuel.

Les poids Qwen3, y compris les GGUF Unsloth embarqués, sont sous Apache-2.0 (https://www.apache.org/licenses/LICENSE-2.0). Le code de ce dépôt reste GNU GPL v3. Les URL de construction sont épinglées sur une révision Git, et les condensats sont dans `models.pin`. L'ISO fait environ 7 Go : une clé USB de 8 Go au minimum.
