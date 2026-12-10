# Assistant Emperor

Assistant local du lot C. Le moteur est llama.cpp, les poids sont Qwen3, rien ne part vers un service cloud. Le détail de construction est dans la section Lot C de `docs/lots.md` et dans ADR-009.

## Usage

Le paquet `emperor-ia` est dans l'ISO. Le modèle ne l'est pas.

```bash
emperor-ia --version
emperor-ia setup
emperor-ia setup --model 1.7b
emperor-ia ask "Combien de RAM libre ?"
emperor-ia chat
emperor-ia status
```

`setup` sans argument choisit Qwen3-4B-Instruct-2507 Q4_K_M. Si `MemTotal` dans `/proc/meminfo` est sous 7 Gio, il choisit Qwen3-1.7B Q4_K_M. Le fichier est vérifié par le SHA256 de `/usr/share/emperor-ia/models.pin`, puis lié en `~/.local/share/emperor-ia/models/active.gguf`. Un téléchargement interrompu reprend. Si le réseau manque et que le fichier vérifié est déjà là, la commande le dit et sort 0. Sinon elle affiche un message « Hors ligne » et sort 2, sans activer un fichier partiel.

Le menu XFCE « Assistant Emperor » ouvre `emperor-ia chat` dans xfce4-terminal.

Le serveur est le service utilisateur `emperor-ia-server.service`. Il écoute uniquement sur `127.0.0.1:8088`. On l'arrête avec `systemctl --user disable --now emperor-ia-server.service`.

## Mémoire

Machine visée : portable 8 Go, CPU seul. Le service pose `MemoryMax=6G` et `Nice=10`. Le nombre de threads est le nombre de cœurs physiques, pas le nombre de threads logiques. Le contexte est 4096 tokens, un seul slot (`--parallel 1`), sans ajustement automatique de la mémoire (`--fit off`), pour que le cache clé-valeur du modèle 4B reste dans cette enveloppe. Le banc échoue si le RSS du processus dépasse 7 Gio.

Le modèle 4B Q4_K_M pèse 2497281120 octets. Le 1.7B Q4_K_M pèse 1107409472 octets. Aucun des deux n'est dans l'ISO.

## Sécurité

Les outils que le modèle peut demander sont une liste blanche. Il n'y a pas de shell arbitraire.

Lecture, sans confirmation : mémoire, disque, batterie, réseau, services systemd, journaux récents, paquets installés, recherche de fichiers sous `$HOME`.

Écriture, après avoir tapé `oui` : installer un paquet, mettre à jour (`apt-get upgrade`, pas `full-upgrade`), ouvrir une application dont le fichier `.desktop` existe, régler le volume, régler la luminosité. L'installation et la luminosité passent par `pkexec` et `/usr/libexec/emperor-ia/privileged`, qui refuse un nom de paquet mal formé. Chaque demande d'écriture, acceptée ou refusée, est ajoutée à `~/.local/share/emperor-ia/actions.log` et au journal syslog, étiquette `emperor-ia`.

`llama-server` et l'assistant ont un profil AppArmor en enforce. Le serveur ne peut pas écouter ailleurs que sur la boucle locale : l'unité systemd refuse toute adresse autre que localhost, et le script de lancement refuse un hôte autre que `127.0.0.1`.

Whisper et Piper ne sont pas installés. La voix attend une décision d'Emmanuel.

Les poids ne sont pas sous GPL. Ce dépôt ne les redistribue pas. Les URL et les condensats sont dans `models.pin`.
