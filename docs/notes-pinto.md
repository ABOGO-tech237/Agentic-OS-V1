# Agentic OS, rendu réel du design Pinto (16/12/2026)

Base libre : Greybird-dark (thème officiel de Xubuntu, GPL-2+ ou CC-BY-SA-3.0+), recoloré avec la palette Braise par tools/pinto/build-theme.py. Icônes Papirus-Dark (GPL-3), avec par-dessus les tuiles de Pinto (SVG tirés de src/common.py). Curseur Adwaita. Polices Montserrat, Urbanist et JetBrains Mono (OFL). xfwm4 est dessiné d'après Pinto : titre centré, boutons à droite, filet rouge #FF2A35 de 2 px.
Rendu : vraie racine Xubuntu 26.04 (resolute, debootstrap), Xfce 4.20, Xvfb 1920x1080, xfce4-session, captures avec import -window root (tools/pinto/run-session.sh).

Conforme à Pinto : fond, barre du haut (logo, fenêtres, horloge, utilisateur), dock de lanceurs à tuiles avec ∞ rouge, icônes du bureau, notification, menu Whisker (favoris à gauche, catégories à droite, filet rouge), terminal JetBrains Mono, filet rouge sur la fenêtre active.
Écarts restants : Thunar en icônes Papirus colorées au lieu de la vue liste monochrome ; icônes de session de Whisker en couleur ; dock non arrondi ; pas de Wi-Fi ni de batterie dans Xvfb ; greeter LightDM, Plymouth et GRUB configurés mais pas encore capturés ; rendu de emperor-ia ask en attente du modèle 4B (téléchargement en cours).

## Tour 5 (16/12, 15:16 WAT)
- ca4d415 : Thunar en liste, icônes monochromes, fil d'Ariane, cadenas Whisker monochrome, icône d'appli à gauche (button_layout O|HMC), titre du terminal sans « Terminal - ».
- 696658f : build-iso.sh renomme le menu GRUB (« Try or Install Agentic OS »), pose le thème Plymouth de l'initrd live depuis $UPPER, fonds compressés (3,6 Mo, assets totaux 4,9 Mo < 6 Mo).
- Captures réelles ajoutées : 12-connexion-lightdm.png (lightdm --test-mode dans Xephyr, chroot), 13-demarrage-plymouth.png (plymouthd --graphical-boot, moteur x11 dans Xephyr), 14-menu-grub.png (ISO Xubuntu avec grub.cfg corrigé, QEMU UEFI, screendump).
- Écarts : le greeter n'affiche pas le logo d'en-tête, nom de machine « grok-bot-vm-… » ; Plymouth : barre de progression peu avancée ; GRUB reste le menu texte, aucun thème graphique GRUB dans le dépôt ; emperor-ia ask non capturé : modèle 4B incomplet (240 Mo sur 2 497 Mo, téléchargement coupé, curl 56).

## Tour 6 (16/12, 15:30 WAT)
- Modèle 4B : téléchargement repris (curl -C -), complet : 2 497 281 120 octets, sha256 3605803b…e597 = models.pin.
- Greeter : lightdm-gtk-greeter 2.0.9 n'a plus de clé « logo » (le binaire ne la contient pas). L'en-tête logo + « Agentic OS » est posé par le CSS du thème (gtk.css et gtk-dark.css : image de fond sur #login_window, padding-top sur #content_frame). Nom de machine « agentic » : il s'affichait déjà dès que le test tourne dans un espace de noms UTS avec hostname agentic (run-session.sh le fait) ; la capture précédente montrait le nom de la machine hôte.
- 15-assistant-reponse.png : vraie réponse du modèle 4B dans xfce4-terminal. Il a fallu « emperor-ia setup --no-service » (clé API locale) et lancer /usr/libexec/emperor-ia/start-server à la main (pas de systemd dans le chroot). La ligne de commande affichée montre des guillemets échappés (\") à cause de l'echo du script de capture.
- Thème GRUB graphique Braise : packaging/emperor-themes/tree/boot/grub/themes/agentic-braise (fond grub-1920x1080 compressé 274 Ko, logo, Montserrat en pf2, sélection rouge). build-iso.sh le copie dans /boot/grub/themes et l'active dans grub.cfg et loopback.cfg (testé sur une copie, idempotent). 14-menu-grub.png recapturé dans QEMU UEFI.
