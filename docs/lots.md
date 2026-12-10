# Lots

## Lot A — squelette ISO

Branche `features/A-squelette-iso`. La construction vérifie l'image officielle, dépose un marqueur, reconstruit une ISO BIOS et UEFI, puis la démarre sous QEMU.

### Source

L'image est figée : `xubuntu-26.04.1-minimal-amd64.iso` (variable `AGENTIC_ISO_NAME` pour un autre nom). Son SHA256 est lu dans `SHA256SUMS` publié sur `https://cdimage.ubuntu.com/xubuntu/releases/26.04/release/`. Le script ne choisit pas une version plus récente. La signature `SHA256SUMS.gpg` doit être celle de la clé Ubuntu CD Image Automatic Signing Key (2012), empreinte `843938DF228D22F7B3742BC0D94AA3F0EFE21092`, livrée par `ubuntu-keyring`. Le SHA256 du fichier est revérifié à chaque exécution, y compris quand le cache d'Actions le restitue.

Au moment de l'écriture de ce lot, ce fichier était :

- nom : `xubuntu-26.04.1-minimal-amd64.iso`
- SHA256 : `f057788b4597321fd13b8daa54fd4492de1b39a1c35372e7fa8d73f77dc109ff`
- taille : 3232614400 octets
- signature datée du 2026-08-27

Si ce nom disparaît de `SHA256SUMS`, la construction échoue. Elle échoue aussi si la signature ou le condensat ne correspond pas.

### Couche modifiée

`casper/` contient deux systèmes de fichiers :

| fichier | octets compressés | taille annoncée |
| --- | ---: | ---: |
| `minimal.squashfs` | 1731002368 | 3983048704 (`minimal.size`) |
| `minimal.live.squashfs` | 314925056 | 523063296 (`minimal.live.size`) |

Il n'y a pas de `filesystem.squashfs` ni de couche de langue. L'initrd de démarrage contient `LAYERFS_PATH=minimal.live.squashfs`. Casper en déduit la pile `minimal.live.squashfs` au-dessus de `minimal.squashfs` : le premier lowerdir est le plus prioritaire. Le lot A modifie seulement `minimal.live.squashfs`.

Un fichier ajouté là est visible dans la session live, celle que QEMU démarre. `install-sources.yaml` continue de désigner `minimal.squashfs` comme image installable ; cette base n'est pas recompressée. La couche live est la plus petite, ce qui laisse `mksquashfs -comp zstd -Xcompression-level 19 -b 1M` dans le temps du runner.

Les manifestes amont `minimal*.manifest` sont des diffs de paquets. Aucun paquet n'est ajouté : ils sont laissés tels quels. Le script régénère `casper/filesystem.manifest` (`dpkg-query`) et `casper/filesystem.size` (vue fusionnée), ainsi que `minimal.live.size`.

### Contenu ajouté à l'image

- `/etc/agentic-os-build` : version, date UTC, SHA du commit construit, couche.
- `/usr/local/sbin/agentic-os-serial-marker` et l'unité `agentic-os-marker.service`, activée sur `multi-user.target`. Elle écrit sur `/dev/ttyS0` le marqueur, `uname -r`, les unités systemd en échec si `systemctl` répond, et `free -m`. C'est la preuve de démarrage demandée sur la console série. Aucun paquet n'est installé.

`console=ttyS0,115200n8` est ajouté aux lignes `linux` de `boot/grub/grub.cfg` et `boot/grub/loopback.cfg`, avant le séparateur `---`.

### Amorçage

L'ISO source n'a pas d'isolinux. Le BIOS passe par GRUB El Torito (`boot/grub/i386-pc/eltorito.img`) et l'UEFI par la partition ajoutée. La reconstruction rejoue `xorriso -report_el_torito as_mkisofs` et les options de système de fichiers de `-assess_indev_features as_mkisofs`. Aucune option El Torito n'est écrite en dur : les intervalles `local_fs` qui pointaient vers l'ISO source sont extraits avant sa suppression, puis réécrits vers ces fichiers. L'ISO source est effacée juste après l'extraction de l'arbre et de ces intervalles.

### snapd

snapd est déjà dans l'image source. Il n'est pas retiré au lot A (ce sera le lot B). Relevé dans les manifestes de `xubuntu-26.04.1-minimal-amd64.iso` :

- paquet `snapd` `2.76.3+ubuntu26.04` dans `minimal.manifest`
- snaps de la couche live : `snap:core24` stable 1643, `snap:snapd` stable 27710, `snap:ubuntu-desktop-bootstrap` `26.04/stable/ubuntu-26.04` 589

### Tests

Le workflow part sur une pull request vers `develop` et sur `workflow_dispatch`. Un push sur `develop` ne le relance pas. Un seul job enchaîne la construction et trois démarrages TCG (BIOS, UEFI, UEFI Secure Boot), parce que l'ISO n'est pas publiée en artefact. Trois étapes de 45 min ne tiennent pas dans 120 min : le job est plafonné à 180 min. QEMU demande 7680 Mio (7,5 Gio). `test -w /dev/kvm` choisit kvm, sinon TCG. Chaque démarrage a un timeout de 2400 s. La capture (`-vga std`) part 20 s après `AGENTIC_OS_SESSION_MARKER`, lui-même émis seulement quand `systemctl is-active lightdm` vaut `active` et que la session graphique est visible. L'unité de session est `After=display-manager.service`. Le noyau attendu est `7.0.0-30-generic` (`AGENTIC_EXPECT_KERNEL`). Le boot Secure Boot utilise `OVMF_CODE_4M.secboot.fd`, `OVMF_VARS_4M.ms.fd` et `q35,smm=on` ; l'invité doit écrire `AGENTIC_OS_SECURE_BOOT=enabled` lu dans `/sys/firmware/efi/efivars`. La construction échoue si `grub.cfg` ou une cmdline contient `mitigations=off` ou `fsck.mode=skip`.

La console série mélange le marqueur et les lignes d'état de systemd. Le test de fumée cherche `uname -r` entre les balises, pas sur la ligne immédiatement suivante.

La capture VGA (`-vga std`) part 20 s après `AGENTIC_OS_SESSION_MARKER`. Ce marqueur n'est émis qu'une fois la session graphique détectée (socket X11, Wayland, `xfce4-session` ou `Xorg`), puis après 30 s pour laisser le bureau se dessiner. L'unité ne précède plus le gestionnaire d'affichage : le run 48429564704 prenait l'image au `multi-user` et obtenait un framebuffer 1280×800 noir d'environ 3069 octets. Pillow refuse une capture dont l'écart-type de luminance est inférieur à 12 ou qui a moins de 40 couleurs distinctes.

Unités systemd en session live : elles sont toutes listées dans le compte-rendu. L'échec du test ne porte que sur la liste critique `display-manager.service`, `lightdm.service` (gestionnaire d'affichage Xubuntu, cible de l'alias display-manager) et `systemd-journald.service`. Exceptions, listées mais non bloquantes : toute autre unité, en particulier `snapd.service`, `snapd.seeded.service`, `NetworkManager-wait-online.service` et `systemd-networkd-wait-online.service`, qui peuvent échouer sans empêcher la session live du lot A.

Artefacts conservés 14 jours : journaux, journaux série BIOS et UEFI, captures, SHA256 de l'ISO produite, taille, marqueur, tests de fumée. Pas l'ISO.

### Reporté

- Lot B : retirer snapd (et les snaps listés ci-dessus). Ne pas le faire dans le lot A.
- ADR-002 : installer Cursor au premier démarrage.
- ADR-003 : ne plus avoir de Snap ; ne pas introduire Flatpak.
- ADR-004 : retirer les outils propriétaires de la base (le pool contient encore `broadcom-sta`).
- ADR-005 : xfce4-terminal, Docker, VLC, Calamares, ufw activé.
- ADR-006 : llama.cpp, Qwen3-4B-Instruct-2507 Q4_K_M, secours Qwen3-1.7B.
- Le contenu fonctionnel de la couche Emperor, au-delà du marqueur.

Les chiffres de l'ISO produite, de `free -m` et l'issue éventuelle d'une limite du runner sont ceux du run CI, pas des estimations.
