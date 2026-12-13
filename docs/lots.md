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

### Reporté après le lot A

Le lot B traite snapd, Cursor, Flatpak, les outils propriétaires listés, xfce4-terminal, Docker, VLC, Calamares, ufw et la couche Emperor. Reste reporté :

- ADR-006 : llama.cpp, Qwen3-4B-Instruct-2507 Q4_K_M, secours Qwen3-1.7B.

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
- paquets : la liste unique est `build/forbidden.list` (anydesk, teamviewer, y compris `teamviewer*.deb`, gitlab-runner, leurs unités `anydesk.service`, `teamviewerd.service` et `gitlab-runner.service`, VNC, RDP, telnet, rsh). Le même fichier pilote la purge dans le chroot et le retrait des `.deb` du pool. Une ligne qui cite un motif pour le retirer ou pour constater son absence porte `agentic-forbidden-exception` sur cette ligne ou la précédente. Le fichier de liste, ce script de contrôle, `security-checks.yml` et `docs/` sont exclus du parcours.
- pare-feu : échec si un fichier suivi désactive ufw, et échec s'il n'y a aucune activation réelle (`ENABLED=yes` écrit dans `/etc/ufw/ufw.conf`, ou `ufw --force enable` exécuté). Une ligne qui contient `grep`, `if` ou `test` ne compte pas. Le smoke test de l'invité exige en plus `AGENTIC_OS_UFW=active`. Un contrôle « aucun écouteur hors loopback » n'est pas fait : CUPS peut être démarré.
- secure boot statique : échec sur un noyau non signé ou ≤ 5.x, `grub-efi-amd64-bin`, `mokutil --disable-validation`, `sbsign --key …pem`. Un paquet DKMS est un avertissement. Le dépôt n'a pas de liste de paquets : la présence de `shim-signed` n'y est pas exigée par une chaîne de caractères.
- gitleaks 8.30.1, archive `linux_x64` vérifiée par SHA256 `551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb`, historique complet (`fetch-depth: 0`). Le binaire tourne sans jeton.
- shellcheck `--severity=warning` sur les scripts et les shebangs `sh`/`bash`, plus l'autotest de l'extracteur ESP.

### Chaîne signée, dans le même job

`tests/signed-chain.sh` lit l'ISO que `build-iso.sh` vient d'écrire. Il ne la reconstruit pas et n'ajoute pas de quatrième démarrage QEMU.

Le rapport El Torito du lot A décrit une partition ajoutée (intervalle `6302740d-6313035d`, 5271552 octets) et un El Torito EFI caché. Le script prend le plus grand intervalle `local_fs` d'au moins 1 Mio, vérifie la signature FAT, puis copie `EFI/BOOT/BOOTX64.EFI` et `grubx64.efi` avec mtools. Si ces fichiers n'y sont pas, il essaie `/EFI/boot/bootx64.efi` et `/EFI/boot/grubx64.efi` dans l'arbre ISO9660. Le noyau est `/casper/vmlinuz`, chemin déjà exigé par la construction.

`sbverify --cert` vérifie le shim avec `tests/certs/microsoft-uefi-ca-2011.pem` et GRUB ainsi que le noyau avec `tests/certs/canonical-secure-boot-2022-v1.pem` (feuille « Canonical Ltd. Secure Boot Signing (2022 v1) », émise par Canonical Ltd. Master Certificate Authority ; cette autorité n'est pas incluse dans la signature GRUB, et `sbverify --cert` accepte la feuille). Le code de retour n'est pas ignoré : autre chose que 0, ou l'absence de `Signature verification OK`, arrête le job. L'avertissement « data remaining » peut apparaître à cause des sections SBAT ; sur les binaires Ubuntu il n'empêche pas le code 0 quand le certificat est le bon. Les empreintes SHA256 des deux certificats sont contrôlées avant l'appel. Une version de noyau lue comme 5.x ou moins échoue. Si `file` et `strings` ne montrent pas de version `*-generic`, la ligne est journalisée et le boot reste juge de `uname -r` (`7.0.0-30-generic`). Le démarrage Secure Boot sous QEMU reste la preuve que le firmware accepte la chaîne.

L'autotest `--self-test` rejoue l'intervalle `0s-15s` contre `0d-2047d` sur une image d'un mébioctet et vérifie que la FAT retenue fait 1048576 octets.

### Remarques P3 de Bob

- BIOS : `AGENTIC_OS_EFI=absent`. UEFI et UEFI Secure Boot : `AGENTIC_OS_EFI=present`. La valeur contraire fait échouer la fumée.
- L'étape Preuves lance `grep SECURE_BOOT` sur chaque journal série et le copie dans le résumé. Le boot Secure Boot exige en plus la ligne exacte `AGENTIC_OS_SECURE_BOOT_EFIVAR=1`.
- L'invité écrit `AGENTIC_OS_CMDLINE=`. La fumée refuse `mitigations=off` et `fsck.mode=skip`. Le `|| true` du grep de construction est retiré : le code 1 reste le succès, tout autre code arrête le build. Le lot B ajoute `apparmor=0` et `security=none` au même refus.
- Cette section Lot A décrit le marqueur de session, `xfce4-panel` et `xfdesktop`, les deux attentes de 20 s, et les trois journaux série. L'ancienne phrase sur un socket X11, Wayland, `xfce4-session` ou Xorg, et sur une attente de 30 s, ne correspondait pas au code.

### Liste critique (P3-d)

Le test de fumée ne fait échouer le démarrage que si l'une de ces unités systemd est en échec :

- `display-manager.service`
- `lightdm.service`
- `systemd-journald.service`

Toute autre unité en échec est écrite dans le compte-rendu comme exception, en particulier `snapd.service` au lot A, `NetworkManager-wait-online.service` et `systemd-networkd-wait-online.service`. Les contrôles du lot B (snapd absent, ufw actif, AppArmor, pas de sshd, paquets `emperor-*`, unité Cursor, session XFCE) sont des lignes du bloc `LOTB`, distinctes de cette liste.

### Écarts avec les fichiers de Ngono

- Pas de `security-iso-checks.yml`. Ce fichier se déclenchait en `workflow_run`, demandait `actions: read` et `secrets.GITHUB_TOKEN`, et retéléchargeait un artefact ISO. Le lot A ne publie pas l'ISO. Les contrôles tiennent dans l'étape « Chaîne de signature UEFI ».
- Pas de second boot QEMU Secure Boot. Les trois boots du lot A restent ceux de `tests/boot-qemu.sh`.
- Pas de service `agentic-selfcheck`. Le marqueur série existant porte la cmdline, l'EFI et l'efivar. Les lignes `SELFCHECK:` ne sont pas ajoutées.
- L'absence d'écouteurs TCP hors loopback ne fait pas échouer le boot. CUPS peut être démarré. ufw actif est exigé depuis le lot B, dans les fichiers et dans l'invité.
- `gitleaks/gitleaks-action@v2` n'est pas utilisé : l'action veut un jeton. Le binaire épinglé par empreinte le remplace.
- Les déclencheurs `push` vers `main` et `develop`, et le `pull_request` sans branche, sont remplacés par `pull_request` vers `develop` et `workflow_dispatch`.

## Lot B — couche Emperor et durcissement

Branche `features/B-couche-emperor`. La construction du lot A est conservée. Les étapes de preuve Secure Boot du workflow ne sont pas réécrites : le lot B ajoute le téléchargement de la source Emperor, la construction des paquets dans le chroot, et un compte-rendu séparé.

Le consentement écrit de Hossein Seilany pour le nom et l'image de marque « Emperor » reste à obtenir avant toute diffusion publique. Cela ne bloque pas ce lot. Les paquets s'appellent `emperor-*`. Les textes et les images livrés sont d'origine ; le logo et le fond d'écran de la marque ne sont pas dans l'archive, et ils ne sont pas inventés à sa place.

### Source Emperor

URL `https://seilany.ir/emperor-os/XFCE/source_code/source_code_xfce.zip`, SHA256 `c027abcd1b7157be6cdf4208ea9820b0cac6361f5ef8b168033716da4f14bf7b`. Le workflow la télécharge, vérifie le condensat, et la met en cache Actions sous la clé de ce SHA256. Si le téléchargement échoue et que le cache a le bon condensat, le cache est utilisé. Si les deux manquent, la construction s'arrête. L'alternative est de déposer cette archive, déjà vérifiée, dans `cache/emperor-source.zip`.

L'archive n'est pas extraite dans l'ISO. L'inventaire est `docs/licences-emperor.md`.

### Paquets

`build/package-emperor.sh` lit `packaging/emperor-*/debian/` et produit quatre paquets `Architecture: all`, installés dans le chroot :

- `emperor-menu` — entrée de menu XDG `X-AgenticOS`
- `emperor-themes` — thème GTK 3 « Agentic », présent mais non sélectionné, pour ne pas remplacer la session Xubuntu
- `emperor-updater` — `apt-get update` puis `apt-get upgrade`, via pkexec s'il le faut
- `emperor-config` — terminal par défaut, ufw, épinglage apt, Calamares, hook Cursor

### Image

La vue fusionnée (couche live au-dessus de `minimal.squashfs`) reçoit :

- xfce4-terminal, et l'alternative `x-terminal-emulator`
- `docker.io` des archives Ubuntu, pas un dépôt Docker ni un snap
- VLC
- Calamares, qui extrait `minimal.squashfs` puis `minimal.live.squashfs` depuis `/cdrom/casper/`, puis applique `live-whiteouts.txt`
- ufw activé (`ENABLED=yes`, entrées refusées, sorties autorisées), sans lancer iptables pendant la construction
- AppArmor laissé actif, et `security=apparmor apparmor=1` ajoutés à la ligne de commande s'ils manquent
- snapd purgé, graines `/snap` et `/var/lib/snapd` retirées, priorité apt −1 pour snapd et flatpak
- les paquets propriétaires de la liste ADR-004 purgés s'ils sont installés, et leurs `.deb` retirés du `pool/`

Aucun serveur OpenSSH, VNC ou RDP n'est installé par ce lot. S'il en restait un de la base, la construction s'arrête au lieu de le supprimer : ce retrait n'est pas dans un ADR. Aucun mot de passe n'est écrit. La ligne de commande est refusée si elle contient `mitigations=off`, `fsck.mode=skip`, `apparmor=0` ou `security=none`.

Le hook Cursor est `agentic-os-cursor-setup.service`, oneshot, déclenché par un minuteur 90 s après le boot puis toutes les 15 min. Il télécharge le `.deb` officiel, vérifie le nom du paquet, et l'installe avec apt. Il ne précède pas le bureau. On le coupe avec `/etc/agentic-os/cursor-install.disabled` ou `systemctl disable --now agentic-os-cursor-setup.timer`. Le détail du lot B2, y compris ce qui n'est pas fait, est dans la section suivante.

### Preuves

Avant les trois démarrages, `tests/lotb-smoke-selftest.sh` contrôle le parseur. Dans chaque invité, `agentic-os-lotb-probe` écrit un bloc `LOTB` sur la série : snapd absent, flatpak absent, ufw actif, entrées refusées, AppArmor actif, pas de sshd ni de VNC ni de RDP, quatre paquets `emperor-*`, unité et minuteur Cursor, xfce4-terminal, Docker, VLC, Calamares, panneau et bureau XFCE, pas de fichier de mot de passe fixe, ligne de commande propre. La capture VGA et LightDM restent ceux du lot A.

La construction remonte aussi la pile squashfs et vérifie la même absence de snapd avant de fabriquer l'ISO. Le compte-rendu Emperor est une étape de journal distincte de l'étape de preuve du lot A.

### À valider par Emmanuel

Retraits envisagés et non faits :

- `linux-firmware`, microcodes `intel-microcode` et `amd64-microcode`, et les autres paquets restricted ou multiverse du pool qui ne sont pas dans la liste ADR-004 (le journal `pool-restricted-multiverse.txt` les nomme)
- whoopsie et apport
- un éventuel lanceur de l'installateur snap resté après la purge de snapd
- le snap Firefox disparaît avec snapd ; le remplacer par un paquet deb n'est pas fait
- le mot de passe ou l'autologin de l'utilisateur live hérité de Xubuntu, s'il existe : il n'est ni lu ni modifié ici
- importer le menu Emperor historique, le thème Cairo-dock, Conky, ou les images de marque : licence absente ou marque non autorisée, voir `docs/licences-emperor.md`

### Points ouverts

- Consentement écrit de Hossein Seilany pour le nom et l'image de marque « Emperor », avant toute diffusion publique.
- Calamares est configuré et présent ; le smoke test ne déroule pas une installation complète sur disque.
- ADR-006 (llama.cpp et les poids) reste hors de ce lot.

## Lot B2 — correctifs

Branche `cursor/lot-b2-correctifs-18b3`. La revue de `f77acbe` est un NO-GO. Ce qui suit est l'état après correction, pas une liste de vœux.

### Traité

- D-1. `build/forbidden.list` nomme `anydesk*.deb`, `gitlab-runner*.deb`, `anydesk.socket` et `teamviewerd.socket`. L'autotest de `motif_re` rejoue les mutations `cp anydesk_6.3.0_amd64.deb`, `dpkg -i gitlab-runner_17.0_amd64.deb` et `systemctl enable anydesk.socket`.
- D-2. La session live d'Ubuntu 26.04 n'a pas `boot=casper` sur la ligne de commande. Le service a `ConditionPathExists=!/cdrom/casper`. Le minuteur, lui, part quand même : il tente le service, la condition échoue, et `lotb-probe` écrit `AGENTIC_OS_CURSOR_CONDITION`. La fumée exige `no`. En live, la sonde appelle `systemctl start` pour que systemd enregistre ce résultat ; l'unité ne s'exécute pas.
- A. `tests/certs/canonical-master-ca.pem` est la CA maître Canonical (CA:TRUE, émettrice de la feuille 2022 v1). `openssl verify -CAfile` doit réussir. `sbverify --cert` reste sur la feuille : c'est elle qui signe GRUB et le noyau. Un certificat Microsoft présenté à cette CA est refusé par l'autotest.
- Microsoft UEFI CA 2011. `notAfter` est le 2026-06-27. `accept_expired_uefi_ca` n'accepte que le fichier dont le SHA256 est `bf7d86cee86a162dc27cc8a559f76dadc1bdecc34843760674b1b7568d70e31f`. Tout autre fichier est refusé. La révocation de cette CA passe par `dbx`. Le certificat 2023 n'est pas ajouté : le shim de cette ISO est encore signé par l'autorité 2011.
- B. Le motif `teamviewer*.deb` garde le suffixe `.deb`. Les globs manquants sont ceux de D-1.
- C. `agentic-forbidden-exception` ne couvre pas une ligne `apt-get install` ou `dpkg -i`. Le nombre d'exceptions est affiché et plafonné à 10.
- D. `lotb-probe` ne lit plus `DEFAULT_INPUT_POLICY` ni `ENABLED=yes`. Seul `ufw status verbose` décide `AGENTIC_OS_UFW_INCOMING`.
- E. Le contrôle statique refuse `ufw --force disable`, `systemctl mask|disable …ufw`, `ufw default allow incoming` et `DEFAULT_INPUT_POLICY="ACCEPT"`. Une activation est `ENABLED=yes` écrit dans `/etc/ufw/ufw.conf`, ou `ufw --force enable`. Une ligne qui contient `grep`, `if` ou `test` ne compte pas.
- G, en partie. Hôtes `api2.cursor.sh` et `downloads.cursor.com`, HTTPS, magie debian, taille, `Package: cursor`, architecture. Erreur réseau : sortie 0. Le minuteur part à 90 s puis toutes les 15 min. Le script a aussi un délai interne de 60 s, 120 s, 240 s, 480 s, 960 s, 1920 s, puis 3840 s : il ne retarde un essai du minuteur qu'à partir de 960 s. Un portail captif ou un hôte inattendu sans archive debian ne coupe pas le minuteur. Une archive debian servie par un hôte refusé, ou un fichier refusé venant d'un hôte autorisé : sortie 1 et minuteur coupé, sans `Restart=on-failure`. Un démarrage BIOS `-nic none` est dans le workflow. L'empreinte du `.deb` Cursor n'est pas décidée ici.
- H. `emperor-updater` appelle `/usr/bin/emperor-updater` par pkexec, prend le verrou `/var/lib/dpkg/lock-frontend`, crée le journal en mode 640 avec `install`, et lance `apt-get upgrade`. Il ne lance pas full-upgrade, qui pourrait retirer des paquets.
- I. `apply-live-whiteouts` sort 1 si la liste manque.
- K. Le chroot lance `apt-get upgrade` après avoir tenu les paquets `linux-image-*`, `linux-headers-*` et `linux-modules-*`, pour garder `uname -r` à `7.0.0-30-generic`, puis `apt-mark unhold`. `apt-mark showhold` doit être vide, sinon la construction échoue. La fumée exige `AGENTIC_OS_HOLDS=none`. Pas de full-upgrade.
- R-2. Plus de `Restart=on-failure`. Une erreur réseau ne laisse pas l'unité en échec. Le boot hors réseau est le quatrième démarrage.
- R-3. Le code de retour de curl est séparé d'un hôte refusé.
- R-4. La phrase qui disait que `boot=casper` coupait le hook en live était fausse. Elle est retirée.
- Le minuteur Cursor doit être `enabled`. `static` fait échouer la fumée.
- snapd reste asserté en fin de chroot et épinglé à `Pin-Priority: -1`.

### Non traité

- F. Le cache Actions de l'archive Emperor n'est pas modifié. Décision d'Emmanuel, non tranchée.
- G, empreinte. Cursor ne publie pas de condensat sur l'URL `latest`. Décider d'épingler l'URL versionnée reste à Emmanuel. `README.cursor` le dit.
- J. `minLength` de Calamares dans `users.conf` n'est pas modifié. Décision d'Emmanuel.
- L. Le tri `en_US.UTF-8` de `build-iso.sh` et les autres points P3-L d'`avis-pr3.md` restent à Emmanuel.
- Le successeur Microsoft UEFI CA 2023 n'est pas une ancre tant que le shim n'est pas resigné.

## Lot C — couche agent IA locale

Branche `features/C-couche-agent`. ADR-006 et ADR-009. La construction du lot B et les preuves du lot B2 (holds, condition Cursor, boot hors réseau) sont conservées. Ce lot ajoute l'assistant, il ne retire pas ces contrôles.

### Moteur

L'ISO installe `llama.cpp-tools` des archives Ubuntu 26.04, version au moins `8681+dfsg-1`, qui fournit `/usr/bin/llama-server`. Le paquet est récent au sens d'ADR-009 : Qwen3, API OpenAI, outils Jinja, CPU générique avec variantes. Si le runner du banc n'a pas ce paquet, `build/ensure-llama.sh` construit le tag `b8681` (commit `506200cf8b5c8419ce97d16dc8c50f4634e21ebe`) en `.deb` `llama-cpp-agentic`, avec `-march=x86-64-v2`, `GGML_NATIVE=OFF`, `BUILD_SHARED_LIBS=ON` et `GGML_CPU_ALL_VARIANTS=ON`.

### Paquet emperor-ia

`emperor-ia` `0.3.0`, Architecture all, GPL-3. Il ne contient pas de poids.

- Service utilisateur `emperor-ia-server.service`, activé pour chaque utilisateur. `llama-server` écoute sur `127.0.0.1:8088` seulement, avec `--api-key-file`, `--no-webui` et `--no-slots`. La clé est `~/.local/share/emperor-ia/api-key`, mode 0600. Le service refuse de démarrer si le SHA256 du GGUF n'est pas dans `models.pin`. Le modèle par défaut est Qwen3-4B-Instruct-2507 Q4_K_M, dans `/usr/share/emperor-ia/models/`. Le 1.7B est le secours si `MemTotal` est sous 7 Gio. `MemoryHigh=6G`, `MemoryMax=6.5G`, `Nice=10`, threads bornés aux cœurs physiques, contexte 4096, `-ngl 0`, `--parallel 1`, `--fit off`, raisonnement coupé.
- `emperor-ia setup` ne télécharge rien. Il contrôle les GGUF déjà livrés et crée la clé. `--download` reste disponible pour le banc : URL épinglée sur un commit, pas `resolve/main`, SHA256 fail-closed. Les poids sont sous Apache-2.0 ; le code reste GPL v3.
- `emperor-ia ask "…"` et `emperor-ia chat` parlent à l'API OpenAI de llama-server.
- Outils en liste blanche, sans shell. Lecture : mémoire, disque, batterie, réseau, services, journaux, paquets, recherche dans `$HOME`. Écriture : installer un paquet ou mettre à jour via `pkexec` et `/usr/libexec/emperor-ia/privileged`, ouvrir une application `.desktop`, volume, luminosité. Chaque écriture exige `oui` et une ligne dans `~/.local/share/emperor-ia/actions.log` ainsi que syslog.
- Entrée de menu « Assistant Emperor », catégorie `X-AgenticOS`, qui ouvre `emperor-ia chat` dans xfce4-terminal.
- Profils AppArmor enforce : `/etc/apparmor.d/usr.bin.llama-server` et `/etc/apparmor.d/emperor-ia`. `apparmor_parser -QTK` doit les accepter pendant la construction.

Whisper et Piper ne sont pas des dépendances et ne sont pas installés.

### Image et fumée

`build/install-lotc.sh` installe le `.deb` dans le chroot, donc `llama.cpp-tools`. `build/install-models.sh` y ajoute ensuite les deux GGUF, SHA256 vérifié avant copie, en root:root 0644. La construction les télécharge une seule fois depuis l'URL épinglée, en fail-closed, et le cache Actions reste celui de `models.pin`. Ils sont dans la couche live, donc aussi dans le système installé par Calamares. `mksquashfs` utilise zstd niveau 1 : les GGUF sont incompressibles. `xorriso` est invoqué avec `-iso-level 3`, pour qu'un fichier d'au moins 4 Gio reste possible. Le niveau écrit dans `iso9660-level.txt` est celui que `xorriso -indev -assess_indev_features plain` relit sur l'ISO produite (`Indev feature: iso_level=`). Sur l'image actuelle ce niveau relu vaut 2 : aucun fichier n'atteint 4 Gio, et xorriso n'annonce 3 que dans ce cas. `-pvd_info` ne porte pas ce niveau ; il est archivé à côté. La construction alerte si un fichier s'approche à moins de 200 Mio de 4 Gio, et elle échoue si un fichier atteint 4 Gio sans que le niveau relu soit 3. La taille de l'image est celle du journal CI (`out/iso-size.txt`), pas un nombre figé ici. Une clé USB de 8 Go au minimum, et Calamares exige 25 Go de disque. Les quatre démarrages qui reçoivent la credential `agentic.ci` exigent les deux modèles, SHA256 correct, le service actif, une réponse HTTP 200 avec la clé, et les lignes noyau `/usr/bin/llama-server (enforce)` et `emperor-ia (enforce)`. Sans cette credential, l'unité de session ne démarre pas et ne touche pas à l'assistant. Un profil en complain, unconfined, ou absent du noyau fait échouer le parseur. Whisper et Piper restent absents. La RAM QEMU reste 7680 Mio.

### Banc

`.github/workflows/ai-bench.yml` part sur une pull request vers `develop` et sur `workflow_dispatch`. Il construit `emperor-ia`, obtient `llama-server`, télécharge les deux GGUF avec vérification SHA256 (cache Actions sur l'empreinte du fichier `models.pin`), mesure pour chacun les tokens/s d'invite et de génération, le délai jusqu'au premier token et le RSS max. Un RSS au-dessus de 7 Gio arrête le job. Cinq questions en lecture seule doivent appeler l'outil attendu, dont « Combien de RAM libre ? » vers `memoire_systeme`. Les chiffres sont ceux du journal et du step summary.

### Points ouverts

- La confirmation `oui` avant chaque écriture est la décision par défaut du COO, en attendant Emmanuel.
- Whisper et Piper restent hors de l'image, en attendant Emmanuel.
- Le dépôt officiel `Qwen/Qwen3-4B-Instruct-2507-GGUF` n'est pas téléchargeable sans jeton. Les SHA256 épinglés sont ceux des GGUF Unsloth.
- Le contexte 4096 est un plafond pour 8 Go. L'élargir se décide avec la mesure de RSS du banc.
- Le banc d'outils interroge le modèle 4B. Un échec d'appel d'outil se corrige dans le client, pas en élargissant la liste blanche.

## Lot B3 — durcissement avant release

Branche `features/B3-durcissement`. Les preuves B2 et lot C restent exigées sur les quatre démarrages qui reçoivent la credential `agentic.ci`. Un cinquième démarrage BIOS, `noci`, ne passe pas la credential SMBIOS.

### Cinquième boot

`agentic-os-autostart-journal.service` a `ConditionCredential=agentic.noci`. Seul le démarrage BIOS `noci` passe `-smbios type=11,value=io.systemd.credential:agentic.noci=1`. Il ne passe pas `agentic.ci`. Sans cette credential, systemd ne démarre pas l'unité : un login réel ne l'exécute pas. Le script n'appelle pas `start`, `stop`, `kill` ni `restart` sur `emperor-ia`. L'écriture sur `/dev/ttyS0` est tolérante (`|| true`). Si la session n'est pas ouverte en 20 min, l'unité sort 0 avec `AGENTIC_OS_SESSION_ABSENT`.

Il attend LightDM, `xfce4-panel` et `xfdesktop`, lit `systemctl --user is-active emperor-ia-server`, écrit `AGENTIC_OS_CI_PROBE=skipped` et `AGENTIC_OS_EMPEROR_IA_AUTOSTART=`, attend au moins 60 s, relit l'état et fait `GET /health` avec la clé lue depuis un fichier (`-H @fichier`, pas dans l'argv). Il écrit alors `AGENTIC_OS_EMPEROR_IA_AUTOSTART_T60=` et `AGENTIC_OS_EMPEROR_IA_HEALTH_T60=`. La fumée exige `active`, `active` et `200`, et elle échoue si `LOTB_BEGIN` ou `LOTC_BEGIN` apparaît.

Les quatre boots qui ont `agentic.ci` et pas `agentic.noci` écrivent `AGENTIC_OS_JOURNAL_UNIT=inactive`. C'est le cas du quatrième, le BIOS hors réseau.

`build/chroot-customize.sh` masque `zfs-share.service` quand l'unité est dans l'image (`ln -sfn /dev/null`). Le service échoue au boot live, avec ou sans réseau, parce qu'il n'y a rien à exporter. Il était seulement listé comme exception.

### Preuves durcies

- `AGENTIC_OS_EMPEROR_IA_UNIT_AFTER_HEALTH` est l'état `is-active` de l'unité après le `GET /health` (`active` si elle tourne). Le script de session ne l'arrête pas et ne la relance pas.
- `GET /slots` avec la clé, dans un fichier d'en-tête, doit répondre 501. `--no-slots` laisse la route en place : une requête autorisée reçoit 501 Not Implemented. 200 signifierait que l'endpoint est ouvert. 404 décrivait une route absente, ce n'est pas le comportement de llama-server. Un argv de curl qui contient la clé échoue (`AGENTIC_OS_EMPEROR_IA_CURL_ARGV=clean`).
- `service=enabled` vient de `systemctl --root CHROOT --global is-enabled emperor-ia-server.service`.
- Le port 8088 en écoute doit être `127.0.0.1` (`AGENTIC_OS_EMPEROR_IA_BIND=loopback`).

### P3 corrigés

- `gitlab-runner.socket` est dans `build/forbidden.list`.
- `agentic-forbidden-exception` ne couvre plus un `systemctl enable|start`, un `wget` ou un `curl`.
- `ufw default allow` (sauf `outgoing` seul) et un `sed` qui écrit `ENABLED=no` sont des désactivations.
- Un hôte inattendu qui ne sert pas une archive debian (portail captif) ne coupe pas le minuteur Cursor.
- `emperor-updater` tient son propre verrou, sonde les verrous apt sans les garder pendant `apt-get`, et n'ouvre plus `lock-frontend` avec une troncature.
- `sbverify --list` doit montrer l'émetteur (CA maître Canonical pour GRUB et le noyau, Microsoft UEFI CA 2011 pour le shim), en plus de `sbverify --cert` sur la feuille.
- Les délais Cursor de la doc sont ceux du minuteur (90 s, puis 15 min) et du compteur du script (60 s doublés jusqu'à 3840 s).
- L'autotest du chroot lit le bloc d'upgrade, pas le texte de l'autotest. `apt-mark showhold` sans `|| true`.
- Le SHA256 de l'ISO source Xubuntu, relu dans `SHA256SUMS` le 2026-12-10, est toujours `f057788b4597321fd13b8daa54fd4492de1b39a1c35372e7fa8d73f77dc109ff`. La taille de l'ISO produite n'est plus figée dans cette page.
- `zfs-share.service` est masqué dans `build/chroot-customize.sh` quand l'unité est dans l'image. Il échoue au boot live, réseau ou pas, faute de jeu de données à exporter, et n'était qu'une exception de la fumée.
- `LLAMA_ARG_*` est effacé avant `exec`. `llama-server.service` du paquet Ubuntu est masqué. Un second `start-server` lâche le verrou s'il est déjà pris. Un modèle qui est un lien, ou dont l'inode change entre le hash et l'exec, est refusé. `apparmor_parser -QTK` échoue le `postinst`. L'autotest d'écriture couvre un stdin vide et `decision=non` dans `actions.log`.

### Reporté

- Lecture de la confirmation sur `/dev/tty` avec `termios.tcflush`.
- Injection via le résultat d'un outil.
- Profils AppArmor encore larges (`owner @{HOME}/**`, `/tmp`, `pkexec ux`, `/dev/shm`).
- Le wrapper `emperor-ia` retombe hors profil si `aa-exec` échoue, pour que `--version` reste lisible dans le chroot. `EMPEROR_IA_CONFINED=1` saute `aa-exec`.
- `IPAddressDeny` ne s'applique pas à l'unité utilisateur. L'écoute est tenue par `--host 127.0.0.1` et par la ligne `BIND`.
- Le binaire Ubuntu renvoie encore `Access-Control-Allow-Credentials` sur OPTIONS. La clé Bearer reste la mesure.
- Passer le modèle par `/proc/self/fd` pour fermer la course jusqu'au bout : non tenté, `llama-server` ouvre le chemin.
- Supports (DVD, Rufus, Ventoy) et outils d'écriture de la session live : décision d'Emmanuel.
- Le seuil de 7 Gio du banc reste celui du COO.
- Cache Actions de l'archive Emperor, empreinte du `.deb` Cursor, `minLength` Calamares, tri `en_US.UTF-8`, ancre Microsoft UEFI CA 2023 : décisions déjà laissées à Emmanuel au lot B2.
- Un autre compte local peut prendre le port 8088 en premier, ou tenir le verrou `/run/emperor-ia/server.lock` avant l'utilisateur de la session.
- Une réécriture en place du fichier `EMPEROR_IA_MODEL` reste possible entre le contrôle d'inode et l'ouverture par `llama-server`.
- La sonde `flock -n` de `emperor-updater` ne voit pas les verrous d'apt ni de dpkg. Ces programmes prennent un verrou `fcntl` sur `/var/lib/dpkg/lock-frontend`, `/var/lib/dpkg/lock`, `/var/cache/apt/archives/lock` et `/var/lib/apt/lists/lock`. `flock(1)` n'observe que `flock(2)`. Les deux ne se bloquent pas l'un l'autre : la sonde peut croire ces fichiers libres pendant qu'apt les tient. Elle ne voit qu'un autre `flock(2)`, ce que l'autotest vérifie.
- `MemoryMax=6.5G` n'est pas modifié. La RSS mesurée est d'environ 4,8 Gio et `MemAvailable` d'environ 4,2 Gio.

## Lot B4 — preuves et assistant

Branche `lot-b4`. Aucun fichier, aucun test et aucun paquet n'est retiré. La marge sous la limite squashfs de 4 Gio n'est pas dépensée : rien n'est ajouté à l'image à part le texte déjà livré par les paquets `emperor-*`.

### P3-1. Corps des scripts

L'autotest de `build/autostart-journal` traitait un script voisin absent ou vide comme un succès : la fonction rendait « pas d'action interdite » sans avoir lu de corps. Elle rend maintenant trois codes. 0, le corps contient `systemctl stop|restart|kill` ou `pkill`/`killall` vers emperor-ia ou llama-server. 1, le corps a été lu et n'en contient pas. 2, le fichier est absent, illisible ou vide.

L'autotest exige un marqueur lu dans chaque corps : `AGENTIC_OS_SESSION_MARKER` dans `session-marker`, `--- LOTC_BEGIN ---` dans `lotc-probe`, `--- LOTB_BEGIN ---` dans `lotb-probe`, `AGENTIC_OS_BOOT_MARKER` dans `serial-marker`. Le journal lui-même est coupé avant `--self-test`. Ce bloc doit contenir `health_with_key` et ne doit pas contenir la ligne `autostart-journal autotest ok`. Un fichier vide est refusé. Un fichier qui contient `systemctl stop emperor-ia-server` est détecté. Un commentaire qui cite la même commande ne l'est pas.

### P3-2. Argv de curl

L'ancien autotest lançait `sleep` et, s'il ne lisait pas `/proc/<pid>/cmdline`, classait l'échec comme une fuite. Le cas « la clé est dans l'argv » réussissait donc aussi quand rien n'avait été lu. La course a été vue 1 fois sur 300. De plus, `reply=$(observe_child …)` est un sous-shell : l'affectation de `argv_state` ne revenait pas au parent.

`observe_child` lit maintenant la cmdline avec Python pendant que le processus est encore vivant. Le secret est dans un fichier 0600, pas dans l'argv de Python. Trois états : `clean` (cmdline lue, secret absent), `leak` (cmdline lue, secret présent), `unread` (rien lu, ce n'est pas une preuve). Le parent relit `$argv_report` après la substitution. L'autotest bloque curl sur un socket le temps de la lecture. Avec `-H @fichier`, la clé est absente de `/proc/<pid>/cmdline` et le chemin du fichier d'en-tête y est. Avec `-H "Authorization: Bearer …"`, la clé y est. `unread` ne compte pas comme `leak`.

### /slots

`AGENTIC_OS_EMPEROR_IA_SLOTS_AUTH` doit valoir 501. llama-server lancé avec `--no-slots` garde la route et répond 501 Not Implemented quand la requête porte la clé. 404 était le code d'une route qui n'existe pas. 200 voudrait dire que l'endpoint est ouvert. 401 voudrait dire que la clé a été refusée avant le traitement. La fumée refuse 200 et 404.

### flock

La phrase du lot B3 qui disait que `flock` ne voyait pas un verrou apt « pris autrement que par les fichiers sondés » était fausse. apt et dpkg posent un verrou `fcntl` sur les quatre fichiers que la sonde ouvre. `flock(1)` ne parle qu'à `flock(2)`. La sonde peut donc les croire libres pendant qu'apt les tient. Le détail est dans la liste reportée ci-dessus. Le code de la sonde n'est pas modifié : l'autotest d'`emperor-updater` continue de prouver qu'un `flock(2)` est vu.

### État après /health

`AGENTIC_OS_EMPEROR_IA_RESTARTED` laissait croire que la session relançait l'assistant. `session-marker` ne le fait pas. Le champ s'appelle `AGENTIC_OS_EMPEROR_IA_UNIT_AFTER_HEALTH` : c'est `systemctl --user is-active emperor-ia-server.service` après le `GET /health`. La valeur attendue reste `active`. Les lecteurs sont `session-marker`, `tests/smoke-check.sh`, les deux autotests de fumée et le grep du journal dans `build-iso.yml`.

### Assistant, essai natif de l'ISO

`run_cmd` rendait le texte d'erreur sans regarder le code de sortie. `dispatch` journalisait alors `result=ok`, et le modèle annonçait une installation réussie. Une écriture privilégiée dont la commande quitte autrement que par 0 lève `CommandFailed`. Le journal reçoit `result=echec`. Le résultat d'outil commence par `échec` et cite le code. L'autotest simule un pkexec qui écrit `Not authorized` et quitte 127.

`emperor-ia status` lisait `~/.local/share/emperor-ia/models/active.gguf` et écrivait `modele=absent` alors que le serveur utilise les GGUF de `/usr/share/emperor-ia/models/`. Le statut suit le même choix que `start-server` (`EMPEROR_IA_MODEL`, sinon 4B ou 1.7B selon `MemTotal`) et compare le SHA256 à `models.pin` (`sha=ok`, `sha=bad` ou `sha=absent`).

`start-server` comptait les cœurs physiques dans `/proc/cpuinfo` et échouait son autotest quand ce nombre dépassait `nproc` sous une limite d'affinité. Le nombre de threads est `min(cœurs physiques, len(sched_getaffinity))`. `nproc` sert si Python ne peut pas appeler l'appel système. L'autotest vérifie le minimum sur 8 et 2, et `taskset -c 0` doit donner 1.

Après `non` sur un terminal, le résultat d'outil est « action annulée à la demande de l'utilisateur ». Sans terminal, il est « action refusée : il n'y a pas de terminal ». Le modèle a la consigne de répéter ces phrases, et de ne pas annoncer un succès quand le résultat dit `échec`.

