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

Le menu XFCE « Assistant Emperor » ouvre `emperor-ia chat` dans xfce4-terminal.

Le serveur est le service utilisateur `emperor-ia-server.service`. Il écoute uniquement sur `127.0.0.1:8088`, sans interface web et sans endpoint `/slots`. `--metrics` est activé : `/metrics` exige la clé et expose `llamacpp:requests_processing` et `llamacpp:requests_deferred`. `/metrics` ne répond qu'à la fin de l'ubatch en cours. Sous TCG, un ubatch de 64 peut prendre plusieurs secondes, et un arrêt avant le premier jeton peut durer plusieurs minutes : c'est le temps du bloc, pas un blocage de la sonde. Une seule sonde `/metrics` reste en cours, avec un délai d'au moins 60 s. Elle n'est ni relancée ni annulée tant qu'elle n'a pas répondu. Pendant cette sonde, le dernier résultat connu reste valable. Un état inconnu n'est jamais un slot libre. `setup` crée `~/.local/share/emperor-ia/api-key` en mode 0600. Le client envoie cette clé en `Authorization: Bearer`. Une complétion sans la clé reçoit 401. Au démarrage, le service recalcule le SHA256 du modèle et s'arrête si ce n'est pas un condensat de `models.pin`. On arrête le service avec `systemctl --user disable --now emperor-ia-server.service`.

## Mémoire

Machine visée : portable 8 Go, CPU seul. Le service pose `MemoryHigh=6G`, `MemoryMax=6.5G` et `Nice=10`. Le nombre de threads est le nombre de cœurs physiques, pas le nombre de threads logiques. Le contexte est 4096 tokens, un seul slot (`--parallel 1`), sans ajustement automatique de la mémoire (`--fit off`), pour que le cache clé-valeur du modèle 4B reste dans cette enveloppe. Le banc échoue si le RSS du processus dépasse 7 Gio.

Le modèle 4B Q4_K_M pèse 2497281120 octets. Le 1.7B Q4_K_M pèse 1107409472 octets. Les deux sont dans l'ISO, sous `/usr/share/emperor-ia/models/`.

La sonde de démarrage (`agentic-os-session.service`) ne part que si systemd a reçu la credential `agentic.ci`, passée par QEMU en CI. Sans elle, la sonde ne s'exécute pas et n'arrête pas l'assistant.

## Sécurité

Les outils que le modèle peut demander sont une liste blanche. Il n'y a pas de shell arbitraire.

Lecture, sans confirmation : mémoire, disque, batterie, réseau, services systemd, journaux récents, paquets installés, recherche de fichiers sous `$HOME`.

Écriture, après avoir tapé `oui` sur un terminal interactif : installer un paquet, mettre à jour (`apt-get upgrade`, pas `full-upgrade`), ouvrir une application dont le fichier `.desktop` existe, régler le volume, régler la luminosité. Un tube, une redirection ou un fichier à la place du terminal est un refus, même si le texte est `oui`. L'installation et la luminosité passent par `pkexec` et `/usr/libexec/emperor-ia/privileged`, qui refuse un nom de paquet mal formé. Chaque demande d'écriture, acceptée ou refusée, est ajoutée à `~/.local/share/emperor-ia/actions.log` et au journal syslog, étiquette `emperor-ia`.

La preuve que les profils sont en enforce est lue dans le noyau, `/sys/kernel/security/apparmor/profiles` : les lignes `/usr/bin/llama-server (enforce)` et `emperor-ia (enforce)`. Le script de lancement refuse un hôte autre que `127.0.0.1`.

Whisper et Piper ne sont pas installés. La voix attend une décision d'Emmanuel.

Les poids Qwen3, y compris les GGUF Unsloth embarqués, sont sous Apache-2.0 (https://www.apache.org/licenses/LICENSE-2.0). Le code de ce dépôt reste GNU GPL v3. Les URL de construction sont épinglées sur une révision Git, et les condensats sont dans `models.pin`. L'ISO fait environ 7 Go : une clé USB de 8 Go au minimum.
