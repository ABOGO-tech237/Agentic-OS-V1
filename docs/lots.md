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
- `/usr/local/sbin/agentic-os-serial-marker` et l'unité `agentic-os-marker.service`, activée sur `multi-user.target` (`After=basic.target`, `DefaultDependencies=no`). Elle écrit sur `/dev/ttyS0` le marqueur, `uname -r`, la ligne `AGENTIC_OS_CMDLINE=` (contenu de `/proc/cmdline`), le bloc Secure Boot (`AGENTIC_OS_EFI`, la ligne brute `AGENTIC_OS_SECURE_BOOT_EFIVAR` lue par `od` sur `SecureBoot-*`, `mokutil --sb-state` si la commande existe), les unités systemd en échec si `systemctl` répond, et `free -m`. Aucun paquet n'est installé.
- `/usr/local/sbin/agentic-os-session-marker` et l'unité `agentic-os-session.service` (`Type=simple`, `After=display-manager.service` et `After=multi-user.target`, `WantedBy=graphical.target`, `DefaultDependencies=no`). Le script attend que `systemctl is-active lightdm` (ou `display-manager`) vaille `active` et que `xfce4-panel` et `xfdesktop` tournent, attend encore 20 s, puis écrit `AGENTIC_OS_SESSION_MARKER`.

`console=ttyS0,115200n8` est ajouté à chaque ligne `linux` des fichiers `boot/grub/*.cfg`, avant le séparateur `---`. Sur cette ISO, `iso_tools.py` modifie deux lignes de `grub.cfg` et deux lignes de `loopback.cfg`. `isolinux/` est absent : le parcours ne le cherche que s'il existe.

### Amorçage

L'ISO source n'a pas d'isolinux. Le BIOS passe par GRUB El Torito (`boot/grub/i386-pc/eltorito.img`) et l'UEFI par la partition ajoutée. La reconstruction rejoue `xorriso -report_el_torito as_mkisofs` et les options de système de fichiers de `-assess_indev_features as_mkisofs`. Aucune option El Torito n'est écrite en dur : les intervalles `local_fs` qui pointaient vers l'ISO source sont extraits avant sa suppression, puis réécrits vers ces fichiers. L'ISO source est effacée juste après l'extraction de l'arbre et de ces intervalles.

### snapd

snapd est déjà dans l'image source. Il n'est pas retiré au lot A (ce sera le lot B). Relevé dans les manifestes de `xubuntu-26.04.1-minimal-amd64.iso` :

- paquet `snapd` `2.76.3+ubuntu26.04` dans `minimal.manifest`
- snaps de la couche live : `snap:core24` stable 1643, `snap:snapd` stable 27710, `snap:ubuntu-desktop-bootstrap` `26.04/stable/ubuntu-26.04` 589

### Tests

Le workflow `build-iso.yml` part sur une pull request vers `develop` et sur `workflow_dispatch`. Un push sur `develop` ne le relance pas. Un seul job enchaîne la construction, la chaîne de signature UEFI et trois démarrages (BIOS, UEFI, UEFI Secure Boot), parce que l'ISO n'est pas publiée en artefact. Trois étapes de 45 min ne tiennent pas dans 120 min : le job est plafonné à 180 min. QEMU demande 7680 Mio (7,5 Gio). `test -w /dev/kvm` choisit kvm, sinon TCG. Chaque démarrage a un timeout de 2400 s. Le noyau attendu est `7.0.0-30-generic` (`AGENTIC_EXPECT_KERNEL`).

`AGENTIC_OS_SESSION_MARKER` est émis seulement quand LightDM (ou `display-manager`) est `active` et que `xfce4-panel` et `xfdesktop` tournent, puis après 20 s. Le harnais attend encore 20 s avant la capture (`-vga std`, VNC sur `127.0.0.1`). Le run 48429564704 prenait l'image au `multi-user` et obtenait un framebuffer 1280×800 noir d'environ 3069 octets. Pillow refuse une capture dont l'écart-type de luminance est inférieur à 12 ou qui a moins de 40 couleurs distinctes.

Le boot Secure Boot utilise `OVMF_CODE_4M.secboot.fd`, `OVMF_VARS_4M.ms.fd` et `q35,smm=on`. L'invité doit écrire `AGENTIC_OS_SECURE_BOOT=enabled` et la ligne brute `AGENTIC_OS_SECURE_BOOT_EFIVAR=1`. Le marqueur EFI est exigé : `AGENTIC_OS_EFI=present` en UEFI et en UEFI Secure Boot, `AGENTIC_OS_EFI=absent` en BIOS.

La construction parcourt `boot/grub` et, s'il existe, `isolinux`. Une occurrence de `mitigations=off` ou `fsck.mode=skip` arrête le build. grep qui renvoie autre chose que 1 (aucune occurrence) l'arrête aussi. Le test de fumée relit la ligne `AGENTIC_OS_CMDLINE=` et refuse les mêmes deux réglages.

La console série mélange le marqueur et les lignes d'état de systemd. Le test de fumée cherche `uname -r` entre les balises `--- KERNEL ---` et `--- FAILED_UNITS_BEGIN ---`, pas sur la ligne immédiatement suivante.

Unités systemd en session live : elles sont toutes listées dans le compte-rendu. L'échec du test ne porte que sur la liste critique `display-manager.service`, `lightdm.service` (gestionnaire d'affichage Xubuntu, cible de l'alias display-manager) et `systemd-journald.service`. Exceptions, listées mais non bloquantes : toute autre unité, en particulier `snapd.service`, `snapd.seeded.service`, `NetworkManager-wait-online.service` et `systemd-networkd-wait-online.service`, qui peuvent échouer sans empêcher la session live du lot A.

Artefacts conservés 14 jours : `build.log`, `df-steps.log`, `out/SHA256SUMS`, `out/iso-size.txt`, `out/layer-choice.txt`, `out/marker.env`, journaux série, captures, fumée et `boot-*.txt` pour BIOS, UEFI et UEFI Secure Boot, et le texte `results/signed-chain/`. Pas l'ISO. L'étape Preuves recopie dans le journal et le résumé le grep `SECURE_BOOT` (dont la ligne brute `AGENTIC_OS_SECURE_BOOT_EFIVAR`), `AGENTIC_OS_EFI`, `AGENTIC_OS_CMDLINE` et le résumé de signature.

### Reporté

- Lot B : retirer snapd (et les snaps listés ci-dessus). Ne pas le faire dans le lot A.
- ADR-002 : installer Cursor au premier démarrage.
- ADR-003 : ne plus avoir de Snap ; ne pas introduire Flatpak.
- ADR-004 : retirer les outils propriétaires de la base (le pool contient encore `broadcom-sta`).
- ADR-005 : xfce4-terminal, Docker, VLC, Calamares, ufw activé.
- ADR-006 : llama.cpp, Qwen3-4B-Instruct-2507 Q4_K_M, secours Qwen3-1.7B.
- Le contenu fonctionnel de la couche Emperor, au-delà du marqueur.

Les chiffres de l'ISO produite, de `free -m` et l'issue éventuelle d'une limite du runner sont ceux du run CI, pas des estimations.

## Lot A2 — sécurité CI

Branche `features/A2-securite-ci`. Deux workflows, une pull request vers `develop`. Décision ADR-008.

### Déclencheurs et permissions

`security-checks.yml` et `build-iso.yml` partent sur `pull_request` vers `develop` et sur `workflow_dispatch`. Aucun des deux ne part sur un push. `permissions: contents: read`. Aucun secret n'est référencé. `actions/checkout` est épinglé à `11d5960a326750d5838078e36cf38b85af677262` (v4.4.0), avec `persist-credentials: false`.

Les preuves sont écrites dans le journal du job et dans `$GITHUB_STEP_SUMMARY`. L'artefact `results/signed-chain/` reprend le même texte ; il n'est pas la seule copie.

### Contrôles statiques

`tests/static-security.sh` parcourt `git ls-files`. Il laisse de côté ce script, `security-checks.yml`, `docs/` et les fichiers `*.md`, parce qu'ils citent les motifs. Un code de grep supérieur à 1 (erreur de lecture) fait échouer le job. Les jobs :

- cmdline : les réglages dangereux de la proposition de Ngono, sur les fichiers suivis. La ligne ajoutée au noyau reste `console=ttyS0,115200n8`.
- comptes : mots de passe en clair, preseed, NOPASSWD, autologin root, identifiants triviaux.
- paquets : gitlab-runner, teamviewer, anydesk, VNC, RDP, telnet, rsh.
- pare-feu : échec si un fichier suivi désactive ufw (`ufw disable` ou `ENABLED=no`). L'activation reste ADR-005 : l'image du lot A ne l'installe pas, et le journal série du lot A montre `cups.service` démarré. Un contrôle « aucun écouteur hors loopback » ferait échouer les trois boots.
- secure boot statique : échec sur un noyau non signé ou ≤ 5.x, `grub-efi-amd64-bin`, `mokutil --disable-validation`, `sbsign --key …pem`. Un paquet DKMS est un avertissement. Le dépôt n'a pas de liste de paquets : la présence de `shim-signed` n'y est pas exigée par une chaîne de caractères.
- gitleaks 8.30.1, archive `linux_x64` vérifiée par SHA256 `551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb`, historique complet (`fetch-depth: 0`). Le binaire tourne sans jeton.
- shellcheck `--severity=warning` sur les scripts et les shebangs `sh`/`bash`, plus l'autotest de l'extracteur ESP.

### Chaîne signée, dans le même job

`tests/signed-chain.sh` lit l'ISO que `build-iso.sh` vient d'écrire. Il ne la reconstruit pas et n'ajoute pas de quatrième démarrage QEMU.

Le rapport El Torito du lot A décrit une partition ajoutée (intervalle `6302740d-6313035d`, 5271552 octets) et un El Torito EFI caché. Le script prend le plus grand intervalle `local_fs` d'au moins 1 Mio, vérifie la signature FAT, puis copie `EFI/BOOT/BOOTX64.EFI` et `grubx64.efi` avec mtools. Si ces fichiers n'y sont pas, il essaie `/EFI/boot/bootx64.efi` et `/EFI/boot/grubx64.efi` dans l'arbre ISO9660. Le noyau est `/casper/vmlinuz`, chemin déjà exigé par la construction.

`sbverify --list` et `pesign --show-signature` sont enregistrés. L'émetteur du shim doit être une Microsoft UEFI CA 2011 ou 2023. GRUB et le noyau doivent être émis par `Canonical Ltd. Master Certificate Authority`. L'avertissement sbverify « data remaining », vu sur le shim Ubuntu à sections SBAT, ne fait pas échouer le contrôle quand l'émetteur est présent. Une version de noyau lue comme 5.x ou moins échoue. Si `file` et `strings` ne montrent pas de version `*-generic`, la ligne est journalisée et le boot reste juge de `uname -r` (`7.0.0-30-generic`).

L'autotest `--self-test` rejoue l'intervalle `0s-15s` contre `0d-2047d` sur une image d'un mébioctet et vérifie que la FAT retenue fait 1048576 octets.

### Remarques P3 de Bob

- BIOS : `AGENTIC_OS_EFI=absent`. UEFI et UEFI Secure Boot : `AGENTIC_OS_EFI=present`. La valeur contraire fait échouer la fumée.
- L'étape Preuves lance `grep SECURE_BOOT` sur chaque journal série et le copie dans le résumé. Le boot Secure Boot exige en plus la ligne exacte `AGENTIC_OS_SECURE_BOOT_EFIVAR=1`.
- L'invité écrit `AGENTIC_OS_CMDLINE=`. La fumée refuse `mitigations=off` et `fsck.mode=skip`. Le `|| true` du grep de construction est retiré : le code 1 reste le succès, tout autre code arrête le build.
- Cette section Lot A décrit le marqueur de session, `xfce4-panel` et `xfdesktop`, les deux attentes de 20 s, et les trois journaux série. L'ancienne phrase sur un socket X11, Wayland, `xfce4-session` ou Xorg, et sur une attente de 30 s, ne correspondait pas au code.

### Écarts avec les fichiers de Ngono

- Pas de `security-iso-checks.yml`. Ce fichier se déclenchait en `workflow_run`, demandait `actions: read` et `secrets.GITHUB_TOKEN`, et retéléchargeait un artefact ISO. Le lot A ne publie pas l'ISO. Les contrôles tiennent dans l'étape « Chaîne de signature UEFI ».
- Pas de second boot QEMU Secure Boot. Les trois boots du lot A restent ceux de `tests/boot-qemu.sh`.
- Pas de service `agentic-selfcheck`. Le marqueur série existant porte la cmdline, l'EFI et l'efivar. Les lignes `SELFCHECK:` ne sont pas ajoutées.
- ufw actif, AppArmor, et l'absence d'écouteurs TCP hors loopback ne font pas échouer le boot. L'activation d'ufw reste dans la liste reportée (ADR-005). CUPS est déjà démarré dans la session live.
- `gitleaks/gitleaks-action@v2` n'est pas utilisé : l'action veut un jeton. Le binaire épinglé par empreinte le remplace.
- Les déclencheurs `push` vers `main` et `develop`, et le `pull_request` sans branche, sont remplacés par `pull_request` vers `develop` et `workflow_dispatch`.
