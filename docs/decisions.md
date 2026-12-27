# Décisions

Décisions acceptées pour Agentic OS. Le lot A ne les met pas toutes en œuvre : il fixe la base et laisse les écarts au journal des lots.

La construction automatique part sur une pull request vers `develop` et sur `workflow_dispatch`. Un push sur `develop` ne la relance pas, pour limiter le quota du runner.

## ADR-001 — Base Xubuntu 26.04 LTS et couche Emperor

- Statut : accepté
- Date : 2026-12-09

Xubuntu 26.04 LTS fournit un bureau XFCE maintenu, une image officielle signée et un installateur. Agentic OS ne repart pas d'une distribution maison : il remasterise cette image et ajoute la couche Emperor OS, qui portera l'identité du projet, ses réglages et ses agents. Le lot A ne dépose dans cette couche qu'un marqueur de construction.

Conséquence : les lots suivants s'appliquent à l'ISO Xubuntu vérifiée, sans changer de base. La couche installable reste `minimal.squashfs` ; la session live empile `minimal.live.squashfs` au-dessus.

## ADR-002 — Cursor, éditeur par défaut, installé au premier démarrage

- Statut : accepté
- Date : 2026-12-09

Cursor est l'éditeur par défaut. Il est installé au premier démarrage, pas archivé dans ce dépôt. C'est la seule exception propriétaire acceptée.

Conséquence : aucun binaire Cursor n'entre dans git. Le mécanisme de premier démarrage n'est pas dans le lot A.

## ADR-003 — Ni Snap ni Flatpak

- Statut : accepté
- Date : 2026-12-09

Le système livré n'utilise ni Snap ni Flatpak. Les paquets viennent des archives Debian/Ubuntu ou d'un installeur du projet.

Conséquence : l'image source contient déjà snapd. Le lot A ne le retire pas. Le retrait est reporté au lot B, noté dans `docs/lots.md`. Aucun snap ni flatpak n'est ajouté.

## ADR-004 — Outils propriétaires retirés

- Statut : accepté
- Date : 2026-12-09

Les outils propriétaires présents dans la base sont retirés, à l'exception de Cursor (ADR-002). Le dépôt lui-même ne contient pas de logiciel propriétaire.

Conséquence : le retrait n'est pas fait au lot A. L'archive `pool/` de l'ISO source contient encore, par exemple, le paquet restricted `broadcom-sta`.

## ADR-005 — xfce4-terminal, Docker, VLC, Calamares, ufw

- Statut : accepté
- Date : 2026-12-09

Le bureau garde xfce4-terminal. Docker et VLC sont installés. L'installateur est Calamares. ufw est activé.

Conséquence : rien de cette liste n'est modifié au lot A. Docker suivra le canal des paquets (ADR-003), pas Snap.

## ADR-006 — IA locale, 8 Go, CPU, llama.cpp

- Statut : accepté
- Date : 2026-12-09

Sur une machine avec 8 Go de mémoire, l'inférence est locale, sur CPU, via llama.cpp. Le modèle par défaut est Qwen3-4B-Instruct-2507 en Q4_K_M. Le secours est Qwen3-1.7B. Aucun service cloud n'est requis pour répondre.

Conséquence : les poids ne sont pas dans ce dépôt (volume, licence des poids distincte de la GPL du code). Le lot A ne télécharge pas de modèle.

## ADR-007 — GNU GPL v3 pour tout le dépôt

- Statut : accepté
- Date : 2026-12-09

Tous les fichiers de ce dépôt sont sous la GNU GPL version 3 uniquement. Le texte officiel est le fichier `LICENSE`.

Conséquence : une contribution doit pouvoir être distribuée sous GPL v3. Les exceptions propriétaires (Cursor, poids des modèles) restent hors du dépôt.

## ADR-008 — Contrôles de sécurité dans le job qui construit l'ISO

- Statut : accepté
- Date : 2026-12-10

Les contrôles statiques (cmdline, comptes, paquets, pare-feu, références non signées, secrets, shellcheck) sont un workflow séparé. La vérification cryptographique du shim, de GRUB et du noyau lit l'ISO déjà produite, dans le même job que les trois démarrages. Les actions sont épinglées par empreinte SHA. Les workflows n'ont que `contents: read`, ne citent aucun secret, et ne partent pas sur un push.

Conséquence : il n'y a pas de second build, pas d'artefact ISO, pas de quatrième boot QEMU. La chaîne UEFI est vérifiée par `sbverify --cert` sur des certificats publics épinglés (Microsoft UEFI CA 2011 pour le shim, Canonical Secure Boot Signing 2022 v1 pour GRUB et le noyau) ; un code de retour non nul arrête le job. Le certificat Microsoft UEFI CA 2011 est expiré depuis le 2026-06-27. Cette date n'est pas un échec pour ce seul certificat épinglé : le firmware UEFI ne contrôle pas `notAfter` d'une autorité déjà enrollée, la révocation passe par `dbx`. La feuille Canonical 2022 v1 est vérifiée contre la CA maître Canonical ; `sbverify --cert` continue d'utiliser la feuille, qui est le signataire de GRUB et du noyau. Le boot Secure Boot reste la preuve que le firmware accepte cette chaîne. L'activation d'ufw est exigée dans les fichiers de construction et dans l'invité. Le détail est dans la section Lot A2 de `docs/lots.md`.

## ADR-009 — Moteur llama.cpp, poids dans l'ISO, outils confirmés

- Statut : accepté
- Date : 2026-12-10

Le lot C met en œuvre ADR-006. Ubuntu 26.04 publie `llama.cpp-tools` `8681+dfsg-1` (tag amont `b8681`, commit `506200cf8b5c8419ce97d16dc8c50f4634e21ebe`). Ce build contient `llama-server`, l'API OpenAI et les outils Jinja, et il est postérieur à Qwen3. Le paquet `ggml` associé est construit avec `GGML_NATIVE=OFF` et `GGML_CPU_ALL_VARIANTS=ON` : baseline générique, AVX2 et au-delà chargés à l'exécution. L'ISO installe ce paquet. Le banc, s'il ne tourne pas sur resolute, reconstruit le même tag en `.deb` `llama-cpp-agentic` avec `-march=x86-64-v2`, `GGML_NATIVE=OFF` et `GGML_CPU_ALL_VARIANTS=ON`.

Les poids ne sont pas dans git. Ils sont dans l'ISO, sous `/usr/share/emperor-ia/models/`, root:root 0644, donc visibles dans la session live et recopiés par Calamares avec `minimal.live.squashfs`. L'image fait environ 7 Go : une clé USB de 8 Go au minimum. Leur licence est Apache-2.0 (dépôts Qwen et Unsloth), distincte de la GPL v3 du code. Le texte est https://www.apache.org/licenses/LICENSE-2.0. `Qwen/Qwen3-4B-Instruct-2507-GGUF` répond HTTP 401 sans jeton, et aucun secret n'est utilisé. `Qwen/Qwen3-1.7B-GGUF` ne publie pas de Q4_K_M. Les fichiers embarqués sont les GGUF de référence Unsloth, quantification Q4_K_M des poids officiels, à une révision fixe et non sur `resolve/main` :

- Qwen3-4B-Instruct-2507 Q4_K_M, révision `a06e946bb6b655725eafa393f4a9745d460374c9`, SHA256 `3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597`, 2497281120 octets
- Qwen3-1.7B Q4_K_M, révision `d7f544eead698dbd1f15126ef60b45a1e1933222`, SHA256 `b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897`, 1107409472 octets

`llama-server` n'écoute que sur `127.0.0.1:8088`, sans interface web (`--no-webui`) ni endpoint `/slots` (`--no-slots`). `emperor-ia setup` crée une clé locale en mode 0600, `~/.local/share/emperor-ia/api-key`, passée par `--api-key-file`. Le client envoie `Authorization: Bearer`. Sans cette clé, une complétion répond 401. Le service revérifie le SHA256 du GGUF contre `models.pin` avant de lancer le moteur et refuse de démarrer si le condensat ne correspond pas. Le contexte est borné à 4096 tokens pour rester dans 8 Go. Le service utilisateur a `MemoryHigh=6G`, `MemoryMax=6.5G`, `Nice=10`, et un nombre de threads égal aux cœurs physiques. Il est activé pour chaque utilisateur : les deux GGUF sont déjà sur le disque. Le 4B est le modèle par défaut ; le 1.7B est le secours si la RAM totale est sous 7 Gio. `emperor-ia setup` ne télécharge plus rien, sauf si on lui passe `--download`. Toute écriture (paquet, mise à jour, application, volume, luminosité) attend le mot `oui` sur un terminal interactif ; un tube ou un fichier est un refus. Whisper et Piper ne sont pas installés. La preuve AppArmor est la ligne du noyau (`/sys/kernel/security/apparmor/profiles`) : `/usr/bin/llama-server (enforce)` et `emperor-ia (enforce)`.

## ADR-010 — Socle Agentic OS v2, lot V2-1

- Statut : accepté
- Date : 2026-12-27

Le lot V2-1 pose le daemon utilisateur `agenticd`, le routeur multi-modèles, le coffre-fort libsecret, la tranche `agentic-agents.slice` et zram zstd à 50 % de la RAM. Les clients GTK4, Computer Use, Office et IDE se brancheront ensuite sur l'API locale.

Le profil par défaut reste `local` : `emperor-ia-server` continue de démarrer, pour conserver l'assistant hors-ligne et les preuves du lot C. Le profil `api` arrête ce service. Les clés API ne sont jamais écrites dans un fichier de configuration.

Conséquence : l'ISO installe `agentic-core` 2.1.0. ADR-006 et ADR-009 restent en vigueur pour le moteur local.

## ADR-011 — Application de chat native, lot V2-2

- Statut : accepté
- Date : 2026-12-27

Le lot V2-2 livre `agentic-chat`, client GTK4 + Libadwaita en Python PyGObject, thème Braise, 100 % en français. Le client ne parle qu'à `agenticd`. Les clés API restent dans libsecret. L'intégration XFCE pose le lanceur, l'icône ∞ et `Super+Espace`.

Conséquence : l'ISO installe `agentic-chat` 2.2.0. Le Computer Use, LibreOffice UNO et l'IDE restent dans les lots suivants.

## ADR-012 — Computer Use hybride, lot V2-3

- Statut : accepté
- Date : 2026-12-27

Le lot V2-3 ajoute le moteur Computer Use dans `agenticd` : arbre AT-SPI2, captures X11 masquées, actions `xdotool` / `wmctrl` / `xclip`, trois niveaux d'autonomie et arrêt d'urgence `Ctrl+Alt+Esc`. Le rôle `vision` observe, le rôle `chat` planifie. Aucun Snap ni Flatpak.

Conséquence : l'ISO installe `agentic-core` 2.3.0 et `agentic-chat` 2.3.0. LibreOffice UNO et l'IDE restent dans les lots suivants.

## ADR-013 — Suite Agentic Office, lot V2-4

- Statut : accepté
- Date : 2026-12-27

Le lot V2-4 livre Agentic Docs, Agentic Sheets et Agentic Slides sur LibreOffice. Le profil active le ruban moderne, les formats OOXML et l'interface française. L'extension `agentic-office.oxt` relie Writer, Calc et Impress au rôle `office` d'`agenticd`. Aucun Snap ni Flatpak.

Conséquence : l'ISO installe `agentic-office` 2.4.0. L'IDE reste dans un lot suivant.

## ADR-014 — Assistant de premier démarrage et ISO v2, lot V2-5

- Statut : accepté
- Date : 2026-12-27

Le lot V2-5 livre `agentic-welcome`, assistant GTK4 + Libadwaita, thème Braise, 100 % en français. Le premier démarrage propose trois profils : clé API externe, modèle local hors-ligne, ou hybride. Les clés restent dans libsecret. Le profil `api` arrête et désactive `emperor-ia-server`. L'ISO v2 assemble les lots V2-1 à V2-5. Aucun Snap ni Flatpak.

Conséquence : l'ISO installe `agentic-welcome` 2.5.0. Le profil par défaut de l'image reste `local` tant que l'assistant n'a pas été terminé, pour conserver l'assistant hors-ligne et les preuves du lot C.
