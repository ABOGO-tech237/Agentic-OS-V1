# Lot V2-1 — socle système et backend

Daemon unifié, routeur multi-modèles, coffre-fort des clés API, tranche systemd et zram. Le chat GTK4 arrive au lot V2-2. Le Computer Use arrive au lot V2-3. La suite Agentic Office arrive au lot V2-4. L'assistant de premier démarrage arrive au lot V2-5. L'assistant `emperor-ia` 0.3.0 reste en place.

## Daemon `agenticd`

Service utilisateur `agenticd.service`, activé pour chaque compte. Il écoute :

- le socket Unix `$XDG_RUNTIME_DIR/agenticd.sock`, mode 0600, réservé au même UID ;
- la boucle locale `127.0.0.1:8090`, avec un jeton `~/.local/share/agenticd/loopback.token` en mode 0600.

`GET /health` sur la boucle locale est ouvert. Les autres routes loopback exigent `Authorization: Bearer`.

Routes principales : `/v1/status`, `/v1/profile`, `/v1/conversations`, `/v1/chat`, `/v1/tasks`, `/v1/secrets/<fournisseur>`.

Les conversations et la file de tâches sont dans `~/.local/share/agenticd/agenticd.sqlite`.

## Profils

| Profil | Modèle local | Routage |
| --- | --- | --- |
| `local` (défaut) | `emperor-ia-server` démarré | uniquement `local_llama` |
| `api` | service arrêté, environ 3,6 Go de RAM rendus | fournisseurs cloud seulement |
| `hybrid` | service démarré | ordre par rôle, puis repli |

Le profil par défaut reste `local` pour que la session live et les preuves du lot C (`emperor-ia-server` actif) ne changent pas.

```bash
agenticd --version
agenticd status
agenticd profile get
agenticd profile set api
agentic-router --role chat "Bonjour"
```

## Routeur

Adaptateurs : `chat_completions` (OpenAI, xAI, OpenRouter, Mistral, Ollama), `anthropic_messages`, `responses`, `local_llama`.

Les rôles `chat`, `vision`, `office` et `code` ont chacun un ordre de repli dans `/etc/agenticd/config.toml`. Les erreurs réseau, quota et authentification sont rendues en français. Une surcharge utilisateur va dans `~/.config/agenticd/config.toml`. Aucune clé API n'est admise dans ces fichiers.

## Coffre-fort

`agentic-secret set|status|delete|verify <fournisseur>` range la clé dans libsecret / GNOME Keyring. La clé n'est ni affichée, ni journalisée, ni renvoyée par l'API : seuls `present` et `verified` le sont.

Les tests CI injectent un backend mémoire (`AGENTICD_SECRETS=memory`) : aucun trousseau n'est requis.

En autologin LightDM, aucun mot de passe n'est fourni : le trousseau de session reste verrouillé ou absent. `lightdm-autologin` n'est pas modifié. L'accueil et `agenticd` ne créent jamais un trousseau vide et ne demandent pas son mot de passe. Si le trousseau est verrouillé ou absent, l'enregistrement d'une clé affiche : « Le trousseau est verrouillé. Déverrouillez le trousseau de session, puis réessayez. » Le statut d'une clé déjà enregistrée se lit sans ouvrir le trousseau. Une connexion LightDM avec mot de passe peut déverrouiller le trousseau par `pam_gnome_keyring`.

## Mémoire et CPU

La tranche utilisateur `agentic-agents.slice` porte `CPUWeight=50`, `MemoryHigh=768M`, `MemoryMax=1G`. `agenticd` y est rattaché pour laisser XFCE répondre. `llama-server` garde ses propres plafonds (`MemoryHigh=6G`, `MemoryMax=6.5G`).

zram : `/etc/systemd/zram-generator.conf`, `zstd`, `ram / 2`.

## Paquet

`agentic-core` 2.1.0, Architecture all, GPL-3. Dépendances : `emperor-ia`, `python3-secretstorage`, `libsecret-1-0`, `systemd-zram-generator`. GNOME Keyring est recommandé.

Le daemon n'ouvre le trousseau en lecture que si `key-presence.json` vaut vrai et que l'inode et l'horodatage correspondent à ceux notés au démarrage ou lors de la dernière écriture du daemon, ou qu'une saisie ou un recover a eu lieu depuis ce démarrage.

## Limitations connues

- L'arrêt d'un envoi et le changement de conversation restent synchrones et peuvent prendre environ une seconde.
- La déduplication d'un même `request_id` est faite en mémoire, pas dans SQLite.
- Le champ de clé de l'accueil n'a pas encore de texte d'indication.
- `recover` est accessible à tout client du socket appartenant au même utilisateur.
- `agentic-secret` écrit `key-presence.json` hors du daemon. Tant que le daemon n'a pas revu ce fichier par une saisie ou un recover, il n'ouvre pas le trousseau en lecture.
