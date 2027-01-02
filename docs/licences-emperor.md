# Licences des composants Emperor

Archive officielle examinée :

- URL : `https://seilany.ir/emperor-os/XFCE/source_code/source_code_xfce.zip`
- SHA256 : `c027abcd1b7157be6cdf4208ea9820b0cac6361f5ef8b168033716da4f14bf7b`
- taille : 37490688 octets (35,7 Mio compressés, environ 86 Mio décompressés)
- contenu : instantané `xfce/` d'un système Emperor-OS 20.04 (focal), daté autour d'août 2022

L'archive ne contient pas de fichier `LICENSE` ou `COPYING` pour Emperor OS. Elle contient en revanche `/etc/shadow`, un répertoire personnel, une configuration AnyDesk et d'autres fichiers d'une machine réelle. Rien de cela n'entre dans git ni dans l'ISO. La construction vérifie seulement le SHA256, puis empaquette du code écrit dans ce dépôt sous GNU GPL v3 (ADR-007).

Un composant sans licence identifiable n'est pas recopié.

## Composants repris

Ces paquets sont des œuvres originales de ce dépôt. Ils portent le préfixe `emperor-` demandé pour la couche, sans copier les fichiers de l'archive.

| Paquet | Licence | Origine du code livré |
| --- | --- | --- |
| emperor-menu | GPL-3 | Menu XDG écrit ici. Il n'expose que la catégorie `X-AgenticOS`. |
| emperor-themes | GPL-3 | Thème GTK 3 « Agentic » (non sélectionné) et thème « Agentic-Braise », couleurs et dessin écrits ici. Braise est le thème par défaut. |
| emperor-config | GPL-3 | Réglages, Calamares, épinglage apt, hook Cursor. Textes et images écrits ici. |
| emperor-updater | GPL-3 | Réécriture : `apt-get update` puis `apt-get upgrade`. Pas de secret, pas d'appel distant. |

Le hook Cursor télécharge au premier démarrage le `.deb` officiel (`https://api2.cursor.sh/updates/download/golden/linux-x64-deb/cursor/latest`). Ce binaire n'est pas dans le dépôt. Sa licence est celle d'Anysphere, pas la GPL. ADR-002 l'accepte comme seule exception propriétaire, hors du dépôt.

Docker, VLC, Calamares, xfce4-terminal, ufw et AppArmor viennent des archives Ubuntu, avec les licences de ces paquets.

## Composants écartés, licence incertaine ou absente

| Chemin dans l'archive | Constat | Décision |
| --- | --- | --- |
| `xfce/opt/emperor-menu/` | 1228 fichiers `.desktop` (tous sous `applications/old/`), 138 fichiers `.directory`, `applications.menu` (131 ko). Aucune licence. Le menu pointe vers `/opt/openArtistMenu/` et cite des entrées propriétaires (Adobe, Steam, Nvidia). Les `.directory` ressemblent à des traductions freedesktop recopiées, sans en-tête de copyright. | Non inclus. `emperor-menu` est un menu neuf. |
| `xfce/opt/emperor-os-updater/update.sh` | 27 lignes, aucune licence. Restaure `/etc/apt-backup` à l'aveugle et installe krita, gimp et Go. | Non inclus. `emperor-updater` est une réécriture. |
| `xfce/opt/emperor-os-updater/All-python-modules-upgrade.sh` | Aucune licence. Met à jour tous les modules pip. | Non inclus. |
| `xfce/user/.themes/Emperor-Mate/index.theme` | Aucune licence. Référence des thèmes tiers absents de l'archive (Green-Submarine, Wasp-Murrine, Ambiant-MATE) et une image de fond absente (`/usr/share/backgrounds/Emperor-backgrounds/`). | Non inclus. |
| `xfce/user/.config/cairo-dock/themes/Emperor-Cairo/` | Aucune licence. Configuration de dock et lanceurs. | Non inclus. |
| `xfce/etc/conky/Emperor-conky/em-orange.conkyrc` | Aucune licence. | Non inclus. |
| `xfce/etc/lsb-release` | Déclare `Emperor-OS V2.5 LTS`, aucune licence, et le nom de marque n'est pas encore autorisé par écrit. | Non recopié. L'image garde l'identité Ubuntu pour apt. |
| `xfce/xfce.htm`, `xfce/xfce.docx`, `xfce/xfce_files/` | Document Word, licence absente. | Non inclus. |
| `xfce/etc/` hors chemins ci-dessus, `xfce/user/`, `xfce/var/`, `xfce/snap/` | Instantané de machine : mots de passe, historique, AnyDesk, services. Licence absente, et plusieurs outils propriétaires. | Non inclus. |

## Composant à licence claire, non retenu

| Chemin | Licence | Décision |
| --- | --- | --- |
| `xfce/etc/neofetch/neofetch-themes/` | MIT, copyright 2022 Senpai Legend | Thème tiers embarqué dans l'instantané, pas un composant Emperor. Non inclus. La licence est compatible avec la GPL, le fichier n'est pas pour autant repris. |

## Outils propriétaires vus dans l'archive

AnyDesk (`xfce/etc/anydesk/`), entrées Adobe, Steam et Nvidia du menu, dépôts snap. Ils ne sont pas installés. Le retrait des outils propriétaires de la base Xubuntu est celui d'ADR-004, limité à la liste codée dans `build/prune-proprietary-pool.sh` et à la purge des paquets de cette liste s'ils sont installés. Le reste du pool est conservé et journalisé.
