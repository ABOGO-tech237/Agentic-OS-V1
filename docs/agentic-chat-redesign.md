# Spécification Design : refonte d'Agentic Chat (GTK4 pur)

**Objet** : Refonte de la présentation d'Agentic Chat dans l'esprit de Claude et ChatGPT, strictement habillée avec la palette **Braise** d'Agentic OS. Le journal d'actions en mode ordinateur quitte définitivement le fil de conversation pour un panneau latéral droit (ou tiroir en superposition sur petits écrans).

Décision d’Emmanuel du 30 décembre 2026. Spec r2 de Bello, validée par Véra et Zéro.

---

## 1. Palette stricte & contrastes (WCAG)

| Rôle | Couleur | Contraste calculé | Usage exclusif |
|---|---|---|---|
| Fond principal (`@braise_bg`) | `#141418` | — | Fenêtre, colonne centrale, fond des cartes du journal, texte/icône sur accent |
| Panneau (`@braise_panel`) | `#1C1C22` | — | Barre latérale, zone de saisie, blocs de code, cartes de suggestions, bannière, journal, popovers |
| Surface / Sélection (`@braise_surface`) | `#2A2A33` | — | Bulle utilisateur, survol, sélection neutre (jamais de liseré rouge), séparateurs 1 px |
| Texte principal (`@braise_fg`) | `#ECECF1` | **15,7:1** sur `#141418` · **14,5:1** sur `#1C1C22` · **12,3:1** sur `#2A2A33` | Titres, corps, code, libellés actifs |
| Texte atténué (`@braise_muted`) | `#9A9AA3` | **6,6:1** sur `#141418` · **6,1:1** sur `#1C1C22` · **5,1:1** sur `#2A2A33` | Groupes de date, placeholder, horodatages, mention discrète, focus clavier |
| Accent (`@braise_accent`) | `#FF2A35` | **4,9:1** avec texte `#141418` (AA large/gras) | **1 seule action principale par écran** : Envoyer (actif), Arrêter (génération) ou Arrêter (bannière ordinateur) |
| Survol accent (`@braise_accent_hover`) | `#FF4550` | **5,6:1** avec texte `#141418` | Survol de l'action principale |
| Statut OK *(justifié, journal seul)* | `#3FB950` | **7,9:1** sur `#141418` | Action terminée |
| Statut Attention *(justifié, journal seul)* | `#E3B341` | **10,2:1** sur `#141418` | Action en attente de validation |

Aucun dégradé néon, aucune lueur, aucune particule.

---

## 2. Grille, dimensions et responsive

Base de grille : **4 px** (tous les espacements, marges et rayons sont des multiples de 4 px, hors ajustements optiques de 1–2 px).

| Élément | Valeur exacte |
|---|---|
| Barre de titre (`Gtk.HeaderBar`) | Hauteur `44 px`, fond `#141418`, bordure basse `1 px solid #2A2A33` |
| Barre latérale ouverte | Largeur `260 px`, padding `12 px`, bordure droite `1 px solid #2A2A33` |
| Barre latérale repliée (rail) | Largeur `56 px`, padding `12 px 8 px`, 4 icônes (Déplier, Nouvelle conv., Profil, Réglages) |
| Colonne centrale (`MaxWidthBox`, GTK4 pur) | Largeur max `760 px`, centrée, marges latérales fluides (`padding: 16px 24px`) |
| Bulle utilisateur | Alignée à droite, fond `#2A2A33`, rayon `16px 16px 4px 16px`, padding `12px 16px`, max `56 ch` (~520 px) |
| Réponse assistant | Sans cadre, logo officiel ∞ à gauche (`22×9 px`, écart `12 px`), actions au survol sous le message (`Copier`, `Régénérer`) |
| Bloc de code Markdown | Fond `#1C1C22`, bordure `1 px #2A2A33`, rayon `12 px`, en-tête (`6px 12px`) avec langage + `Copier`, contenu `12px 14px` |
| Code en ligne | Fond `#2A2A33`, police `JetBrains Mono` |
| Écran vide | Logo ∞ centré (`44×18 px`), titre `24 px`, 4 cartes de suggestions en grille 2×2 (rayon `12 px`, padding `12px 14px`, écart `10 px`) |
| Zone de saisie flottante | Fond `#1C1C22`, bordure `1 px #2A2A33` (`#9A9AA3` au focus), rayon `16 px`, padding `10px 12px 8px 12px` |
| Hauteur du champ de saisie | Auto-extensible de **1 ligne** (`28 px`) à **~8 lignes** (`max-content-height: 176 px`), puis défilement vertical |
| Boutons de la zone de saisie | `+` rond `32×32 px` (rayon `16 px`), sélecteurs compacts (`min-height: 30 px`, rayon `8 px`), `Envoyer` rond `34×34 px` (rayon `17 px`), `Arrêter` carré `34×34 px` (rayon `8 px`) |
| Bannière mode ordinateur | Hauteur `44 px`, fond `#1C1C22`, bordure basse `1 px #2A2A33`, point `8×8 px` `#FF2A35`, bouton `Arrêter` (`#FF2A35`, rayon `8 px`, `28 px` de haut) |
| Panneau journal droit | Largeur `312 px` (côte à côte en 1280/1920), tiroir superposé `280 px` en 1024×576 avec ombre `-8px 0 24px rgba(0,0,0,0.55)` |

### Comportement responsive

| Résolution | Barre latérale gauche | Colonne centrale | Journal d'actions (mode ordinateur) |
|---|---|---|---|
| **1920×1080** | Ouverte (`260 px`) | Centrée `760 px` max | Panneau fixe à droite (`312 px`) |
| **1280×800** | Ouverte (`260 px`) | Centrée `760 px` max | Panneau fixe à droite (`312 px`) |
| **1024×576** | **Repliée par défaut** en rail (`56 px`) | Fluide jusqu'à `760 px` | **À côté du fil** (`280 px`, même `Gtk.Paned` + `Gtk.Revealer`) ; le fil garde au moins `480 px`, sinon journal replié en badge « Journal (4) » |

La variante tiroir en superposition a été abandonnée en r2 : le journal reste à côté du fil.

---

## 3. Typographie

Polices réelles vérifiées dans Agentic OS (`/usr/share/fonts/truetype/agentic-os/` et système) :
- **Interface** : `"Inter", "Montserrat", "Liberation Sans", sans-serif`
- **Code et horodatages** : `"JetBrains Mono", "DejaVu Sans Mono", monospace`

| Style | Taille | Graisse | Interligne |
|---|---|---|---|
| Titre écran vide (`.empty-title`) | `24 px` | `600` | `1.25` |
| Titre Markdown H2 (`.md-h2`) | `17 px` | `700` | `1.35` |
| Titre Markdown H3 (`.md-h3`) | `15 px` | `600` | `1.4` |
| Corps / messages / saisie | `14 px` | `400` | `1.5` – `1.55` |
| Code bloc / en ligne | `13 px` | `400` | `1.5` |
| Boutons / titres sidebar / journal | `13 px` | `500` – `600` | `1.3` |
| Métadonnées / sélecteurs / actions | `12 px` | `400` – `500` | `1.3` |
| Groupes de date / horodatages / mention | `11 px` | `500` – `600` | `1.25` |

---

## 4. États, animations et accessibilité

- **États** :
  - *Normal* : fonds plats sans ombre portée (hors popovers et tiroir overlay).
  - *Survol* : `#2A2A33` sur boutons/lignes/cartes ; `#FF4550` sur bouton accent.
  - *Actif / sélectionné* : `#2A2A33` + texte `#ECECF1` (graisse `600` en sidebar), jamais de bordure rouge.
  - *Désactivé* : bouton `Envoyer` vide en `#2A2A33`, icône `#9A9AA3`, `opacity: 0.7`.
  - *Focus clavier* : `outline: 2px solid #9A9AA3; outline-offset: 2px;` sur `*:focus-visible`.
- **Animations** : transitions courtes uniquement (`120 ms ease-out` sur fonds/couleurs/bordures, `150 ms ease-out` sur l'opacité des actions au survol).
- **Navigation clavier & raccourcis** :
  - `Ctrl+N` : Nouvelle conversation.
  - `Ctrl+Maj+S` : Replier / déplier la barre latérale.
  - `Échap` : Arrêter la génération ou le contrôle de l'écran (avec `Ctrl+Alt+Échap` en raccourci global bureau).
  - `Ctrl+A` : Sélectionner tout dans le champ de saisie.
  - `Entrée` : Envoyer (`Maj+Entrée` pour un saut de ligne).
  - Tous les boutons icônes portent un libellé accessible via `update_property([Gtk.AccessibleProperty.LABEL], [...])` et un `tooltip-text`.

---

## 5. Icônes Papirus-Dark (noms exacts vérifiés)

Thème : `Papirus-Dark` (`/usr/share/icons/Papirus-Dark/`).

| Action | Nom exact Papirus-Dark | Taille |
|---|---|---|
| Replier barre latérale | `sidebar-collapse-left` | 16 px |
| Déplier barre latérale | `sidebar-expand-left` | 16 px |
| Masquer panneau journal | `sidebar-collapse-right` | 16 px |
| Nouvelle conversation | `document-edit` | 16 px |
| Profil utilisateur | `user-identity` | 18 px / 16 px |
| Réglages | `configure` | 16 px |
| Copier (message & code) | `edit-copy` | 14 px |
| Régénérer la réponse | `view-refresh` | 14 px |
| Bouton menu `+` | `list-add` | 16 px |
| Joindre un fichier | `mail-attachment` | 16 px |
| Capturer l'écran | `camera-photo` | 16 px |
| Agir sur l'écran / bannière | `video-display` | 16 px |
| Envoyer | `go-up` | 16 px |
| Arrêter (génération) | `media-playback-stop` | 16 px |
| Chevron sélecteur compact | `pan-down` | 12 px |
| Journal : Terminé / En cours / Validation | `checkmark` / `system-run` / `dialog-warning` | 14 px |

Logo officiel ∞ : symbole Agentic OS, affiché par `Gtk.Picture` en `CONTAIN`.

---

## 6. Correspondance GTK4 pur (sans libadwaita)

Décision du COO : pas de libadwaita (marge squashfs négative, environ -57 Mo). Les widgets libadwaita de la r1 sont rejetés : `Adw.ApplicationWindow`, `Adw.HeaderBar`, `Adw.Clamp`, `Adw.OverlaySplitView`, `Adw.StyleManager`.

| Zone | Widget GTK4 pur | Classe(s) CSS |
|---|---|---|
| Fenêtre et barre | `Gtk.ApplicationWindow`, `Gtk.HeaderBar` | `.chat-window`, `headerbar.chat-headerbar` |
| Barre latérale | `Gtk.Box` 260 px ou rail 56 px, échangés dans un emplacement selon le seuil | `.chat-sidebar`, `.chat-sidebar-rail`, `.sidebar-list` |
| Colonne centrée | `MaxWidthBox` (sous-classe de `Gtk.Widget`) | `.thread-column` |
| Journal | `Gtk.Paned` (`FixedEndPaned`) + `Gtk.Revealer` slide-left, 160 ms | `paned.journal-paned`, `.journal-pane`, `.journal-entry` |
| Menu + | `Gtk.MenuButton` + `Gtk.Popover` (has-arrow, position TOP) | `menubutton.plus-btn`, `popover.plus-popover` |

### Journal : Gtk.Paned + Gtk.Revealer

- `Gtk.Paned` horizontal : enfant de début = colonne du fil, enfant de fin = `Gtk.Revealer` contenant le journal.
- `resize-end-child=False`, `shrink-end-child=False`, `resize-start-child=True`, `shrink-start-child=True`.
- Position du séparateur : largeur du Paned moins 312 (280 sous 1280 px), recalée dans `do_size_allocate` du Paned.
- Revealer : `slide-left`, 160 ms.
- Seuil de bascule : largeur de fenêtre < 1280 px. Sous le seuil : barre latérale en rail 56 px, journal 280 px.
- Fil minimum 480 px : si largeur - barre latérale - journal < 480, le Revealer replie le journal et un badge « Journal (4) » apparaît. À 1024 px : 1024 - 56 - 280 = 688 px pour le fil, journal ouvert à côté.
- Variante tiroir `Gtk.Overlay` + voile : abandonnée, car elle recouvrait le fil et le bouton Arrêter.

## Changelog

- r1 : première spec et maquette.
- r2 : sans libadwaita. GTK4 pur (MaxWidthBox, Paned + Revealer, Gtk.HeaderBar). Journal à côté du fil en 1024×576, fil >= 480 px, sinon badge avec compteur ; Arrêter et Envoyer toujours visibles. Menu + au-dessus du bouton, sans masquer le + ni les sélecteurs. Apostrophes ’. Puces alignées sur la ligne de base, retrait 20 px. Avatar ∞ dans une gouttière de 32 px. Titre d’accueil « Agentic Chat ». Une ligne de 3 puces : Docs, Sheets, agir sur l’écran. Mention « Agentic Chat peut se tromper. Vérifiez les actions importantes. ». Ligatures du code désactivées. Placeholder « Message ». « Nouvelle conversation » en ligne simple. Compteur du journal en texte « (4) ». Modèle « Qwen3 4B (local) ». Couleurs d’état déclarées en tokens @status_ok et @status_warn.

Les conversations affichées sont les conversations réelles du démon. Aucune donnée d’exemple n’est livrée.
