# Thème Braise

Palette sombre d'Agentic OS, activée par défaut. Le thème GTK « Agentic » livré au lot B reste installé et n'est pas sélectionné : Braise en reprend la forme (un court fichier de couleurs, pas une copie de Greybird) et la remplace à l'écran.

Le bureau reste celui de Xubuntu : même panneau, mêmes icônes `elementary-xfce-dark`, même curseur Adwaita. On ne change que les couleurs, le fond, le greeter et l'écran de démarrage. Pas de flou, pas de halo, pas de dock, pas de logiciel ajouté.

## Palette

| Rôle | Couleur |
| --- | --- |
| Fond | `#0B0B0D` |
| Surface | `#141418` |
| Haut du dégradé de fond | `#131316` |
| Bordure, blanc à 9 % sur une surface | `#29292D` |
| Texte principal | `#F5F4F3` |
| Texte secondaire | `#B0B0B7` |
| Rouge de marque (trait, indicateur) | `#FF2A35` |
| Aplat sous texte blanc | `#D8222B` |
| Bouton principal | fond `#F5F4F3`, texte `#0B0B0D` |
| Succès | `#4FB286` |
| Alerte | `#E8A33D` |
| Erreur | `#FF5A62` |
| Ligne survolée | `#1C1C21` |

Le rouge `#FF2A35` ne sert pas d'aplat sous du texte : le blanc y est à 3,73:1. Les aplats (erreur, entrée sélectionnée de Calamares, bouton fermer au survol) utilisent `#D8222B`. Le trait de la fenêtre active, le curseur du terminal et le filet d'indication restent `#FF2A35`.

Les coins des boutons, champs et menus sont à 4 px. Le panneau et la barre de titre restent droits. L'ombre des fenêtres est coupée (`shadow_opacity=0`). Le seul « shadow » CSS est un filet inset de 2 px, sans flou.

## Contrastes

Rapport WCAG, luminance relative sRGB. Le seuil du texte est 4,5:1. Les valeurs sont celles que `build/render-theme-assets.py --check` recalcule.

- texte principal sur le fond : #F5F4F3 sur #0B0B0D = 17,90:1
- texte principal sur une surface : #F5F4F3 sur #141418 = 16,73:1
- texte principal sur le haut du dégradé : #F5F4F3 sur #131316 = 16,88:1
- texte principal sur une ligne survolée : #F5F4F3 sur #1C1C21 = 15,45:1
- texte secondaire sur le fond : #B0B0B7 sur #0B0B0D = 9,12:1
- texte secondaire sur une surface : #B0B0B7 sur #141418 = 8,52:1
- texte de bouton principal : #0B0B0D sur #F5F4F3 = 17,90:1
- blanc sur l'aplat #D8222B : #FFFFFF sur #D8222B = 5,02:1
- erreur sur le fond : #FF5A62 sur #0B0B0D = 6,45:1
- erreur sur une surface : #FF5A62 sur #141418 = 6,03:1
- alerte sur le fond : #E8A33D sur #0B0B0D = 9,12:1
- alerte sur une surface : #E8A33D sur #141418 = 8,52:1
- succès sur le fond : #4FB286 sur #0B0B0D = 7,53:1
- succès sur une surface : #4FB286 sur #141418 = 7,04:1
- rouge de marque en texte sur le fond : #FF2A35 sur #0B0B0D = 5,28:1
- rouge de marque en texte sur une surface : #FF2A35 sur #141418 = 4,93:1

Le schéma xfce4-terminal reprend ces encres. L'index 0 de la palette (`#141418`) est la case de fond, pas une encre de texte. Les quinze autres cases sont au-dessus de 4,5:1 sur `#0B0B0D`.

## Dessin

Le symbole est une lemniscate en courbes de Bézier (douze cubiques), trait de 17 px sur un viewBox de 240×120, dégradé de `#FF2A35` vers `#D8222B`, bouts droits. Au centre, un brin passe au-dessus de l'autre : le brin du dessous est interrompu, avec un écart d'environ 4 px. Le verrouillage « Agentic OS » est un lettrage géométrique en tracés, sans police embarquée et sans balise `<text>`.

Le fond est le dégradé `#131316` → `#0B0B0D`, la même boucle en grand à 26 % d'opacité, et deux courbes plus larges, en trait de 1,5 px et 1,1 px. Rien d'autre.

Les PNG ne sont pas dans git (`*.png` est ignoré). `build/render-theme-assets.py` les produit dans le paquet, ainsi que les pixmaps xfwm4. Les SVG du dépôt sont la source, et le contrôle vérifie qu'ils correspondent au générateur.

## Fichiers

Dans `emperor-themes` :

- `usr/share/themes/Agentic/` — thème d'origine, non sélectionné
- `usr/share/themes/Agentic-Braise/` — GTK 3, GTK 4, xfwm4
- `usr/share/agentic-os/logo-symbol.svg`, `logo-lockup.svg`, et les PNG produits à la construction
- `usr/share/agentic-os/fonds/braise.svg`, `braise-3840x2160.jpg` et `braise-greeter-1920x1080.jpg` (hors de la liste des fonds)
- `usr/share/backgrounds/agentic-os/` : fonds proposés dans Paramètres > Bureau : `braise-1920x1080.jpg` (défaut), `agentic-os-a-plat.jpg`, `agentic-os-uni-sombre.jpg`, `lac-de-lave-nyiragongo.jpg`, `crepuscule-yaounde.jpg`, `pont-ada-noir-et-blanc.jpg`, `eruption-de-nuit.jpg`, `crepuscule-yaounde-logo-soleil.jpg`, `eruption-de-nuit-logo-lave.jpg`, `lac-de-lave-nyiragongo-logo-lave.jpg`, `agentic-os-melange-ruban-traces.jpg` (variantes avec logo)
- `usr/share/plymouth/themes/agentic-braise/` — script, logo, invite
  - `logo-nu.png` est dérivé de `logo.png` : même image 760x420, transparente à partir de la ligne 345 (le texte « Démarrage d'Agentic OS… » est retiré). Il sert à l'arrêt, au redémarrage, aux modes de mise à jour et pendant la saisie d'un mot de passe. `render-theme-assets.py` ne le régénère pas ; si `logo.png` change, le refaire à la main.
- `usr/share/xfce4/terminal/colorschemes/agentic-braise.theme`
- `usr/libexec/agentic-os/apply-braise-theme` — pose les réglages
- `usr/libexec/agentic-os/greeter-hold` et `greeter-marker` — visibles seulement avec la credential `agentic.ci`

`apply-braise-theme` ne remplace un canal xfconf que s'il est absent. S'il existe (cas de Xubuntu), il réécrit le nom du thème, le thème xfwm4 et le chemin du fond, et il laisse le reste (police, DPI, disposition du panneau). Les mêmes clés sont copiées dans `/etc/skel` pour le compte créé au démarrage live. Le terminal reçoit les couleurs Braise dans `/etc/xdg/xfce4/terminal/terminalrc` et dans le skel, sans changer la police.

Le greeter est `lightdm-gtk-greeter.conf` : fond, `theme-name=Agentic-Braise`, logo. La police et les indicateurs déjà présents sont gardés.

Plymouth est sélectionné par `update-alternatives` sur `default.plymouth`. Le postinst ne reconstruit pas l'initrd : le noyau signé et l'initrd de la session live restent ceux de Xubuntu, donc Secure Boot n'est pas rejoué ici. L'installateur Calamares reconstruit l'initrd du système installé, qui prend alors ce thème. L'invite de déchiffrement est un rectangle `#141418`, bord `#29292D`, texte `#F5F4F3`.

Calamares avait déjà `branding: agentic`. Le logo et `welcome.png` sont le symbole Braise, la barre latérale utilise la palette, et le logo d'accueil ne s'agrandit plus tout seul.

Aucune police n'est ajoutée. Le lettrage du logo est dessiné dans le dépôt, sous GPL v3, comme le reste du paquet.

## Activation

À l'installation du paquet, le postinst lance `apply-braise-theme`. Pour le refaire sur un système déjà installé :

```sh
sudo /usr/libexec/agentic-os/apply-braise-theme
```

Puis rouvrir la session. Le sélecteur XFCE doit montrer « Agentic-Braise ». L'ancien thème « Agentic » reste dans la liste.

En CI, les quatre démarrages qui reçoivent `agentic.ci` attendent 18 s avant l'autologin live, le temps d'écrire `AGENTIC_OS_GREETER_MARKER` et une capture `results/greeter-*.png`. Le démarrage `noci` n'a pas cette credential : il ne retarde pas le bureau. La capture du bureau reste `results/screen-*.png`.

## Contrôles

`tests/theme-check.sh` vérifie les SVG (pas de `<text>`, pas de filtre), les contrastes, la présence des fichiers de thème, le poids des assets rendus (plafond 4 Mio) et le fait que l'activation ne écrase pas la police ni le DPI d'un xsettings Xubuntu. La construction de l'ISO vérifie les mêmes fichiers dans le rootfs fusionné, et refuse plus de 6 Mio d'assets de thème.
