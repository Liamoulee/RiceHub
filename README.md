# RiceHub

**RiceHub** est une application de bureau Linux pour découvrir, télécharger et appliquer des *rices* — des configurations de bureau Linux complètes (Hyprland, bspwm, Niri, i3, Sway, KDE, XFCE…) — à partir d’un catalogue hébergé sur GitHub.

<p align="center">
  <img src="assets/icon.png" alt="Logo RiceHub" width="128">
</p>

- **Catalogue 100 % distant et léger** : aucune rice n’est codée en dur dans l’application. Au lancement, RiceHub ne télécharge qu’un seul fichier : l’index `rices.json` du dépôt de données (par défaut [`Liamoulee/RiceHub-Data`](https://github.com/Liamoulee/RiceHub-Data)), qui donne le nom, la description et l’URL de la capture de chaque rice. Les captures sont chargées depuis ces URL ; les fichiers de configuration ne sont téléchargés qu’au moment d’un clic sur *Télécharger* ou *Appliquer*.
- **Navigation par window manager** : la barre latérale liste les WMs et leur nombre de rices ; recherche, tri et filtres sont disponibles dans le catalogue.
- **Télécharger** : récupère les dotfiles hébergés dans `RiceHub-Data` (clone Git partiel limité au dossier `configs/` de la rice) ou, pour les anciens catalogues, depuis le dépôt d’origine de la rice (archive ZIP GitHub, ou clonage Git en secours) dans un dossier local. Les scripts d’installation du dépôt ne sont **jamais exécutés**.
- **Appliquer** : détecte les configurations du dépôt, montre exactement ce qui sera copié dans `$HOME`, sauvegarde tout fichier existant remplacé, puis applique. Chaque application peut être **restaurée** en un clic.
- **Hors ligne** : le dernier catalogue est mis en cache et reste consultable sans connexion.
- Interface en français, thème sombre, polices libres embarquées.

---

## Sommaire

1. [Aperçu des fonctionnalités](#aperçu-des-fonctionnalités)
2. [Version, thèmes et langues](#version-thèmes-et-langues)
3. [Installation](#installation)
4. [Utilisation](#utilisation)
5. [D’où vient le catalogue ?](#d’où-vient-le-catalogue-)
6. [Téléchargement et application des rices](#téléchargement-et-application-des-rices)
7. [Sécurité et réversibilité](#sécurité-et-réversibilité)
8. [Données locales et variables d’environnement](#données-locales-et-variables-d-environnement)
9. [Ligne de commande](#ligne-de-commande)
10. [Développement et tests](#développement-et-tests)
11. [Limites connues](#limites-connues)
12. [Licence et crédits](#licence-et-crédits)

---

## Aperçu des fonctionnalités

| Écran | Ce qu’il fait |
| --- | --- |
| **Accueil** | Met en avant les rices les plus étoilées (« Top du mois ») dans un carrousel, puis les rices récemment mises à jour. Boutons *Télécharger* / *Appliquer* directs. |
| **Tous les rices** | Catalogue complet en grille, recherche (titre, autrice/auteur, WM, description, dépôt), tri (plus récents, plus étoilés, nom, window manager), filtres par WM. |
| **Page window manager** | Toutes les rices d’un WM, avec le même tri et la même recherche. |
| **Favoris** | Les rices marquées d’un cœur, conservées localement. |
| **Téléchargés** | Bibliothèque locale : taille, date, accès au dossier téléchargé, *Appliquer*, détail. |
| **Paramètres** | Dépôt GitHub source, jeton optionnel, emplacements des données, liste des sauvegardes et restauration. |
| **Fiche d’une rice** | Capture, description, lien vers les fichiers hébergés dans `RiceHub-Data` et vers la galerie RiceHub. |
| **Application** | Analyse → liste des fichiers/dossiers copiés, conflits, taille, avertissements (scripts présents, collection fusionnée…), confirmation, succès avec accès à la restauration. |

---

## Version, thèmes et langues

- **Version automatique** : la version vit dans le fichier `VERSION` à la racine du dépôt de l'application (`github/RiceHub/VERSION`). Le module Python `ricehub` la lit à chaque import, et l'interface l'affiche. Chaque mise à jour du dépôt fait passer la version de `0.1` en `0.2`, sauf instruction contraire.
- **Thèmes** : l'interface propose *sombre* (par défaut), *clair*, *noir profond* et *violet*. Le choix est enregistré dans le stockage local (`ricehub-theme`) et sélectionnable dans la vue *Paramètres* (« Thème »).
- **Langues** : l'interface est internationalisée en français (par défaut), anglais, espagnol, russe et allemand. La langue est détectée automatiquement depuis `navigator.language` au premier lancement, puis choisissable dans la vue *Paramètres* (« Langue »). Les chaînes de l'interface sont centralisées dans `ui/i18n.js` (table de traduction par clé, avec repli sur le français).

---

## Installation

### Dépendances

| Paquet | Rôle | Arch Linux / Manjaro | Debian / Ubuntu | Fedora |
| --- | --- | --- | --- | --- |
| Python ≥ 3.10 | Exécution | `python` | `python3` | `python3` |
| PyGObject | Liaison GTK | `python-gobject` | `python3-gi` | `python3-gobject` |
| GTK 3 | Fenêtre | `gtk3` | `libgtk-3-0` + `gir1.2-gtk-3.0` | `gtk3` |
| WebKit2 4.1 | Rendu de l’interface | `webkit2gtk-4.1` | `gir1.2-webkit2-4.1` | `webkit2gtk4.1` |
| git | Configs hébergées dans `RiceHub-Data` (clone partiel), dépôts Codeberg/GitLab et secours de téléchargement | `git` | `git` | `git` |

Aucun Node.js, npm ou bundler n’est nécessaire : l’interface est en HTML/CSS/JavaScript natif, servie localement par WebKit2.

### Installation utilisateur (recommandée)

```bash
cd RiceHub
./install.sh
```

Par défaut, `install.sh` installe :

- le lanceur dans `~/.local/bin/ricehub` ;
- l’application dans `~/.local/lib/ricehub` (code Python, interface `ui/`, ressources `assets/`) ;
- le raccourci de menu dans `~/.local/share/applications/ricehub.desktop` ;
- les icônes dans `~/.local/share/icons/hicolor/` et `~/.local/share/pixmaps/`.

Options utiles :

```bash
./install.sh --prefix /chemin/vers/prefix   # installe dans un autre préfixe
./install.sh --skip-checks                  # ignore la vérification des dépendances
./install.sh --uninstall                    # retire l'application (données personnelles conservées)
./install.sh --help
```

Le script vérifie Python, PyGObject, GTK 3 et WebKit2 4.1, puis indique les paquets à installer si besoin. Il ne nécessite pas les droits administrateur (sauf installation dans `/usr` ou `/usr/local`).

### Lancement direct depuis le dépôt

```bash
./bin/ricehub            # ou : python3 -m ricehub
./bin/ricehub --debug    # journaux détaillés + inspecteur WebKit
```

> Le dossier `ricehub/` est le paquet Python ; le lanceur se trouve donc dans `bin/ricehub` (et devient `~/.local/bin/ricehub` après installation).

### Prérequis d’affichage

RiceHub est une application GTK 3 : elle fonctionne sous X11 comme sous Wayland (XWayland ou Wayland natif). Le thème GTK sombre de la session est utilisé pour la fenêtre ; l’interface elle-même est entièrement stylée par `ui/styles.css`.

---

## Utilisation

1. **Au premier lancement**, RiceHub télécharge uniquement l’index `rices.json` du dépôt source sur GitHub (par défaut `Liamoulee/RiceHub-Data`), puis affiche les rices. Les captures sont chargées depuis leurs URL ; les configs ne sont récupérées que lorsque tu cliques sur *Télécharger* ou *Appliquer*.
2. **Naviguez** avec la barre latérale (Voir tout, un window manager, Téléchargés, Favoris, Paramètres) ou la recherche du catalogue.
3. **Télécharger** récupère les dotfiles dans `~/.local/share/ricehub/downloads/<id-de-la-rice>/repo/`. Le bouton devient *Téléchargé* une fois l’opération terminée.
4. **Appliquer** télécharge d’abord la rice si nécessaire, analyse le dépôt, puis affiche une confirmation :
   - nombre de fichiers, taille totale, fichiers qui remplaceront un fichier existant ;
   - détail par dossier cible (`~/.config/…`, `~/…`) et avertissements éventuels.
5. Après confirmation, les fichiers sont copiés et une **sauvegarde** est créée. L’écran de succès propose **Restaurer l’état précédent**.
6. Les sauvegardes restent accessibles dans **Paramètres → Sauvegardes** (ou dans la fiche d’une rice appliquée).

**À noter** : appliquer une rice copie uniquement des fichiers de configuration. Les paquets, polices, thèmes GTK/icônes, scripts d’installation ou commandes post-installation du dépôt restent à installer manuellement (la liste des dépôts et les avertissements sont affichés dans la fiche et la confirmation).

---

## D’où vient le catalogue ?

Le dépôt source par défaut est **`Liamoulee/RiceHub-Data`** (dépôt de données séparé de l’application, voir [`github.com/Liamoulee/RiceHub-Data`](https://github.com/Liamoulee/RiceHub-Data)). Pour en changer : *Paramètres → Dépôt GitHub*, au format `propriétaire/dépôt` ou `https://github.com/propriétaire/dépôt`.

### Format en dossiers + index léger (recommandé — RiceHub-Data)

Les rices sont rangées par window manager puis par nom de rice, et un index léger `rices.json` est généré à la racine par `scripts/build_index.py` :

```text
RiceHub-Data/
├── rices.json                 ← index léger (nom, description, URL capture, configUrl)
├── scripts/
│   └── build_index.py         ← régénère rices.json depuis les dossiers
├── bspwm/
│   └── hynduf-s-dotfiles/
│       ├── rice.json
│       ├── screenshot.webp
│       └── configs/            ← dotfiles copiés depuis le dépôt source
├── hyprland/
│   └── monoland/
│       ├── rice.json
│       ├── screenshot.webp
│       └── configs/
└── niri/
    └── mon-bureau/
        ├── rice.json
        ├── screenshot.webp
        └── configs/
```

Exemple d’entrée de l’index `rices.json` :

```json
{
  "id": "hyprland-monoland-a6264913",
  "wm": "Hyprland",
  "author": "AdiKsOn",
  "title": "MonoLand",
  "description": "A Monochromatic themed Hyprland rice with Quickshell widgets…",
  "imageUrl": "https://raw.githubusercontent.com/Liamoulee/RiceHub-Data/HEAD/hyprland/monoland/screenshot.webp",
  "pageUrl": "https://ricehubx.vercel.app/rice/adikson-monoland-b40ff4",
  "configUrl": "https://github.com/Liamoulee/RiceHub-Data/tree/HEAD/hyprland/monoland/configs"
}
```

- **Au lancement et à l’actualisation, RiceHub ne récupère que ce `rices.json`** (une requête, avec `ETag`) : il y lit le nom, la description et l’URL de la capture (`imageUrl`) à charger, ainsi que `configUrl` pour un futur téléchargement. Aucun `rice.json` de dossier, aucune arborescence et aucun fichier de config n’est récupéré à ce moment-là.
- Les captures sont chargées directement depuis `imageUrl` ; les dotfiles ne sont téléchargés qu’au clic sur *Télécharger* ou *Appliquer* (clone Git partiel limité à `configUrl`).
- L’index ne contient pas `repoUrl` : aucune requête n’est faite au démarrage pour les étoiles ou les dates des dépôts sources.

Chaque dossier conserve sa fiche complète `rice.json` (source de vérité), avec `repoUrl`, `image` et `configs` en chemins relatifs. Si un dépôt n’a pas de `rices.json`, RiceHub retombe sur la découverte des dossiers via l’arborescence GitHub (`GET /repos/<owner>/<repo>/git/trees/HEAD?recursive=1`) et lit chaque `*/rice.json` depuis `raw.githubusercontent.com` (les chemins relatifs `image` et `configs` sont résolus automatiquement). Les entrées sans titre, sans dépôt et sans image sont ignorées ; seules les URL `https://` sont retenues. Le format complet et le guide de contribution sont documentés dans le README de [`RiceHub-Data`](https://github.com/Liamoulee/RiceHub-Data).

### Ancien format README (compatibilité)

Si le dépôt ne contient ni `rices.json` ni dossiers `*/rice.json`, RiceHub se replie sur son `README.md` au format historique (bloc `<!-- RICES:START -->` … `<!-- RICES:END -->`, ou tout le README) :

```html
## Hyprland                      <!-- un window manager -->

### Alice                       <!-- autrice / auteur de la rice -->
<p><b>Mon bureau sombre</b> · <a href="https://github.com/alice/dotfiles">View repo</a></p>
<p>Description libre de la rice, affichée dans la fiche.</p>
<p><a href="https://ricehubx.vercel.app/rice/..."><img src="https://exemple.test/capture.webp" alt="Alice"></a></p>
```

- `## <WM>` : nom du window manager ; `### <Auteur>` : nom affiché sous la rice.
- `<p><b>Titre</b> · <a href="…">View repo</a></p>` : titre et URL du dépôt de dotfiles.
- Les autres `<p>…</p>` sans image constituent la description ; un paragraphe entièrement en italique est marqué comme description de secours.
- La première image est la capture ; si elle est entourée d’un lien, ce lien devient « Voir sur RiceHub ».

Dans tous les formats, les ajouts, retraits ou corrections se font **côté GitHub**, pas dans l’application.

### Actualisation, cache et hors ligne

- RiceHub lit d’abord **`rices.json`** (API GitHub, `application/vnd.github.raw+json`, avec **ETag** ; repli `raw.githubusercontent.com` en cas de limite d’API). C’est le seul fichier récupéré au lancement : environ 21 Ko pour tout le catalogue. Si `rices.json` est absent (404), il se replie sur les **dossiers** (arborescence GitHub `git/trees/HEAD?recursive=1` puis chaque `*/rice.json` via `raw.githubusercontent.com`), puis sur `README.md` (ancien format). Pour un dépôt aussi volumineux que `RiceHub-Data`, l’index `rices.json` est **requis** : son arborescence dépasse la limite de 4 Mo de l’API GitHub, donc le repli en dossiers ne peut pas fonctionner sans lui.
- Les étoiles, dates de poussée et descriptions des dépôts sources ne sont enrichies via l’API REST que pour les catalogues qui fournissent `repoUrl` (anciens `rices.json` ou dossiers) : l’index léger n’en contient pas, donc aucun appel API n’est fait au démarrage pour ces informations.
- Sans jeton, GitHub limite l’API à **60 requêtes par heure et par IP**. Un jeton personnel (sans droit particulier) peut être renseigné dans *Paramètres → Jeton GitHub* pour relever cette limite ; il est stocké uniquement dans `~/.config/ricehub/settings.json` (mode `600`).
- Le catalogue analysé est mis en cache dans `~/.cache/ricehub/catalog_cache.json`. Si GitHub est injoignable :
  - avec un cache, l’application s’ouvre normalement, affiche un bandeau **Mode hors ligne** et le badge *Hors ligne* en bas de la barre latérale ;
  - sans cache, un écran d’erreur permet de corriger le dépôt source et de réessayer.
- L’actualisation automatique se fait au lancement si le cache date de plus de 15 minutes, puis toutes les 15 minutes lorsque la fenêtre est active ; le bouton **Actualiser** force la vérification.
- Les captures sont servies depuis le dépôt de données (`raw.githubusercontent.com/.../screenshot.webp`) ; les anciens catalogues peuvent encore pointer vers un hébergeur externe. Une image indisponible affiche un espace réservé avec une nouvelle tentative.

---

## Téléchargement et application des rices

### Téléchargement

| Type de dépôt | Méthode |
| --- | --- |
| Configs hébergées dans `RiceHub-Data` (`configUrl`, dossier `configs/` d’une rice) | Clone Git partiel du dépôt de données limité au sous-dossier : `git clone --depth 1 --filter=blob:none --no-checkout` puis `git sparse-checkout set <wm>/<rice>/configs`. Seuls les fichiers de la rice choisie sont transférés (git requis). |
| GitHub (anciens catalogues sans `configUrl`) | Archive ZIP `https://codeload.github.com/<owner>/<repo>/zip/HEAD` (ou `/zip/<branche>` pour un lien `…/tree/<branche>`), extraction sécurisée. En cas d’échec réseau (hors 404), secours par `git clone --depth 1 --single-branch --no-tags`. Une URL `…/tree/<branche>/<sous-dossier>` cible ce sous-dossier. |
| Codeberg, GitLab, SourceHut | `git clone --depth 1` du dépôt (git requis). |
| Site web, galerie, image… | Non téléchargeable : un message clair invite à ouvrir le lien pour installer le thème manuellement. |
| Dépôt supprimé ou privé (404) | Message « Dépôt introuvable (404)… » sans tentative de clonage inutile. |

Les dépôts téléchargés sont stockés dans `~/.local/share/ricehub/downloads/<id-de-la-rice>/` (le dossier `repo/` contient les fichiers, `download-meta.json` les métadonnées). Le dossier `.git` éventuel est retiré.

### Détection de la configuration à appliquer

RiceHub inspecte le dépôt téléchargé et propose un plan de copie sans jamais rien écrire en dehors de `$HOME` :

1. **`.config/` à la racine** : chaque entrée de `.config/` est copiée vers `~/.config/<nom>` (les dotfiles de l’utilisateur à la racine, comme `.zshrc`, `.bashrc`, `.gitconfig`, `.local`, sont aussi pris en compte).
2. **Sous-dossier `dotfiles/`, `dots/`, `home/`, `rice/`…** : s’il contient un `.config/` ou des dotfiles, c’est ce sous-dossier qui est utilisé comme racine.
3. **Dossier `config/` à la racine** : son contenu va dans `~/.config/`.
4. **Dossiers de configuration connus à la racine** (`hypr/`, `waybar/`, `kitty/`, `nvim/`, `rofi/`, `sway/`, `niri/`, `i3/`, `fish/`, `starship/`, `ghostty/`, `quickshell/`, etc.) : ils sont copiés vers `~/.config/<nom>` ; les fichiers connus (`starship.toml`, `mimeapps.list`, `user-dirs.dirs`) aussi.
5. **Collections de type GNU Stow** (plusieurs dossiers composants contenant chacun leur `.config/` ou leurs dotfiles, par exemple `hyprland/.config/hypr`, `waybar/.config/waybar`, `binaries/.local/bin`) : les composants sont **fusionnés** vers `~/.config/...` et `~/.local/...`. Si deux composants fournissent le même dossier, les sous-dossiers sont fusionnés ; un conflit de fichier réel garde le premier et l’indique dans les avertissements.
6. Le dossier `.config/ricehub` d’un dépôt est toujours ignoré pour ne pas écraser RiceHub lui-même.
7. Les liens symboliques, les dossiers de bruit (`.git`, `.github`, `node_modules`, `__pycache__`…) et les fichiers `.DS_Store`/`Thumbs.db` sont ignorés.

Pour chaque entrée cible, la confirmation affiche le nombre de fichiers, la taille, le nombre de fichiers qui existent déjà et un badge `nouveau` ou `remplacé`. Les scripts d’installation détectés (`install.sh`, `setup.sh`, `bootstrap.sh`, `deploy.sh`, `apply.sh`, `uninstall.sh`…) sont signalés dans un avertissement.

### Application et sauvegarde

- Chaque fichier existant sur le point d’être remplacé est d’abord copié dans `~/.local/share/ricehub/backups/<horodatage>/home/…`. Les liens symboliques, fichiers et dossiers en conflit (y compris un fichier à la place d’un dossier ou inversement) sont sauvegardés puis remplacés.
- Un manifeste `manifest.json` liste chaque fichier touché (`existed`, `type`, chemin…), les dossiers créés par RiceHub et les cibles.
- Les fichiers du dossier cible **qui ne sont pas fournis par la rice ne sont jamais supprimés** (par exemple un fichier perso dans `~/.config/hypr/` reste en place).
- Un échec en cours d’application (disque plein, permission refusée…) déclenche une **annulation automatique** : les fichiers remplacés sont restaurés, les dossiers créés sont retirés et la sauvegarde incomplète est supprimée. Si l’annulation elle-même échoue, une sauvegarde partielle est conservée et signalée.
- **Restaurer** remet les fichiers d’origine à leur place, retire les fichiers ajoutés par la rice et supprime les dossiers créés par RiceHub devenus vides. Une sauvegarde restaurée n’est plus proposée à la restauration. Une sauvegarde restaurée reste consultable dans l’historique.
- Les **25 dernières sauvegardes** sont conservées ; les plus anciennes sont supprimées automatiquement.

---

## Sécurité et réversibilité

- **Aucun script n’est exécuté** : ni les scripts d’installation des dépôts, ni aucun code venant d’un dépôt distant. Seuls des fichiers sont copiés.
- **Archives ZIP** : refus des chemins absolus, des remontées `..`, des lecteurs Windows (`C:`) et des liens symboliques ; limite de 12 000 fichiers et 500 Mo décompressés ; taille maximale d’archive 400 Mo.
- **Écriture limitée à `$HOME`** : toutes les cibles sont calculées sous `$HOME` ; un dépôt ne peut pas écrire ailleurs (les liens symboliques des dépôts ne sont jamais copiés).
- **Sauvegarde avant remplacement** et **annulation automatique** en cas d’échec.
- **Clone partiel ciblé** : pour les configs hébergées dans `RiceHub-Data`, le `sparse-checkout` est confiné au dossier `configs/` de la rice et les chemins `..` sont refusés ; le reste du dépôt de données n’est pas téléchargé.
- **Réseau** : seuls GitHub (API, `raw.githubusercontent.com`, `codeload.github.com`), les forges Git autorisées (GitHub, GitLab, Codeberg, SourceHut) via `git`, et les images distantes du catalogue sont contactés. Les liens externes s’ouvrent dans le navigateur du système ; seuls les liens `https://` peuvent être ouverts depuis l’interface (les dossiers locaux passent par le gestionnaire de fichiers).
- **Interface isolée** : le pont JavaScript ↔ Python n’expose que 11 actions whitelistées (`app.bootstrap`, `catalog.refresh`, `rice.plan`, `rice.download`, `rice.apply`, `rice.favorite`, `rice.restore`, `settings.update`, `external.open`, `folder.open`, `app.quit`) ; la navigation de la WebView est confinée à l’interface locale, les liens cliqués partent vers le navigateur système.
- **Jeton GitHub** : stocké en clair (mode `600`) dans `~/.config/ricehub/settings.json`, jamais affiché après enregistrement, uniquement envoyé à l’API GitHub.

---

## Données locales et variables d’environnement

| Emplacement | Contenu |
| --- | --- |
| `~/.local/share/ricehub/state.json` | favoris, rices téléchargées, rices appliquées, sauvegardes |
| `~/.local/share/ricehub/downloads/` | dépôts téléchargés (un dossier par rice) |
| `~/.local/share/ricehub/backups/` | sauvegardes avant application (manifeste + fichiers d’origine) |
| `~/.config/ricehub/settings.json` | dépôt source et jeton éventuel (mode `600`) |
| `~/.cache/ricehub/catalog_cache.json` | catalogue analysé (index `rices.json`, dossiers `rice.json` ou README) et dernier ETag par source |
| `~/.cache/ricehub/repo_meta.json` | étoiles, dates et descriptions des dépôts (cache 6 h) |

Les variables XDG standard (`XDG_DATA_HOME`, `XDG_CONFIG_HOME`, `XDG_CACHE_HOME`) sont respectées lorsqu’elles sont définies. Les variables d’environnement suivantes remplacent les emplacements par défaut (utiles pour les tests et les essais sans risque) :

| Variable | Effet |
| --- | --- |
| `RICEHUB_DATA_DIR` | dossier de données (état, téléchargements, sauvegardes) |
| `RICEHUB_CONFIG_DIR` | dossier de configuration (`settings.json`) |
| `RICEHUB_CACHE_DIR` | dossier de cache du catalogue |
| `RICEHUB_TARGET_HOME` | dossier où les rices sont appliquées (par défaut `$HOME`) — à ne changer que pour un essai isolé |
| `RICEHUB_DEBUG=1` | journaux détaillés (équivaut à `--debug`) |
| `RICEHUB_PYTHON` | interpréteur utilisé par le lanceur `bin/ricehub` (par défaut `python3`) |

---

## Ligne de commande

```text
bin/ricehub [--debug] [--print-dirs] [--version] [--help]

  --debug        journaux détaillés et inspecteur WebKit activé
  --print-dirs   affiche les dossiers utilisés (données, config, cache, cible) puis quitte
  --version      affiche la version
```

L’application n’a pas de mode console pour télécharger ou appliquer des rices : ces actions passent par l’interface graphique.

---

## Développement et tests

### Structure du projet

```text
RiceHub/
├── bin/ricehub            lanceur (dépôt ou installation)
├── install.sh             installateur / désinstallateur utilisateur
├── ricehub.desktop        modèle de raccourci de bureau
├── ricehub/
│   ├── __main__.py        point d’entrée CLI
│   ├── app.py             fenêtre GTK 3 + WebKit2, pont JavaScript ↔ Python
│   ├── api.py             API JSON-RPC (validation, dispatch)
│   ├── catalog.py         validation de source, parseurs dossiers + rices.json + README, cache, méta GitHub
│   ├── github.py          client HTTP (ETag, limites d’API), analyse d’URL, clone
│   ├── manager.py         téléchargement, extraction, plan, application, sauvegarde, restauration
│   └── config.py          chemins XDG, JSON atomique, horodatages
├── ui/
│   ├── index.html         coquille HTML et sprite d’icônes SVG
│   ├── styles.css         thème sombre complet (sidebar, hero, cartes, modales)
│   └── app.js             contrôleur front (état, vues, modales, toasts)
├── assets/
│   ├── icon.svg, icon.png logo RiceHub
│   └── fonts/             Manrope + Instrument Serif (woff2) et licences OFL
├── tests/                 76 tests unitaires isolés (réseau et $HOME réel non touchés)
├── .gitignore             caches Python, environnements virtuels, fichiers temporaires
├── LICENSE                licence MIT
└── README.md
```

### Lancer les tests

```bash
python3 -m unittest discover -s tests -v
```

Les tests créent leurs propres dossiers temporaires et redirigent `RICEHUB_DATA_DIR`, `RICEHUB_CONFIG_DIR`, `RICEHUB_CACHE_DIR` et `RICEHUB_TARGET_HOME` : ils ne touchent ni au vrai `$HOME`, ni au réseau. Ils couvrent :

- la validation des sources GitHub, le parseur de l’index léger `rices.json` (sans appels méta), le parseur du catalogue en dossiers (`rice.json`, chemins relatifs `image`/`configs`), le parseur README historique, les replis entre formats et le cache (`test_catalog.py`) ;
- l’analyse d’URL GitHub et les cibles de clonage (`test_github.py`) ;
- les plans de copie (`.config`, `dotfiles/`, dossiers connus, collections Stow, conflits de type), l’application, la sauvegarde, la restauration, l’annulation sur échec, les protections ZIP et le clone partiel des configs hébergées (`test_manager.py`) ;
- l’API : favoris, ouverture externe, dossiers, paramètres, plan/application/restauration (`test_api.py`).

### Débogage de l’interface

```bash
./bin/ricehub --debug
```

Les journaux Python sont écrits sur la sortie d’erreur et la console JavaScript est recopiée dans le terminal. Pour inspecter l’interface sans risque pour son `$HOME` :

```bash
RICEHUB_DATA_DIR=/tmp/rh/data RICEHUB_CONFIG_DIR=/tmp/rh/config \
RICEHUB_CACHE_DIR=/tmp/rh/cache RICEHUB_TARGET_HOME=/tmp/rh/home \
./bin/ricehub --debug
```

### Pont JavaScript ↔ Python

L’interface appelle `window.webkit.messageHandlers.ricehub.postMessage(JSON.stringify({id, method, params}))`. Python exécute la méthode sur un pool de threads (4 workers) puis renvoie `{id, ok, result}` ou `{id, ok: false, error}` via `window.__ricehubResolve(...)`. Les événements serveur (progression de téléchargement, mise à jour d’état) arrivent par `window.__ricehubEvent(name, payload)`. Les réponses sont sérialisées en JSON ASCII pour éviter tout problème d’encodage.

---

## Limites connues

- **Rices sans configs hébergées** : dans `RiceHub-Data`, deux rices n’ont pas de dossier `configs/` (dépôt source supprimé ou page non téléchargeable). Elles restent affichées, mais *Télécharger* et *Appliquer* affichent un message d’erreur explicite ; il n’y a pas de repli automatique.
- **Dépôts privés** : non pris en charge pour le téléchargement (l’archive ZIP, le clone partiel et le clone Git sont anonymes) ; le jeton GitHub ne sert qu’à l’API (catalogue, étoiles).
- **Git requis pour les configs hébergées** : le téléchargement des dossiers `configs/` de `RiceHub-Data` utilise un clone Git partiel (`sparse-checkout`). Sans Git, le catalogue reste consultable mais ces rices ne peuvent pas être téléchargées.
- **Configuration non standard** : un dépôt dont les fichiers ne suivent aucune des conventions détectées (`.config`, `config/`, dossiers connus, dotfiles à la racine, collection Stow) produit un plan vide ; l’application l’explique et propose d’ouvrir le dossier téléchargé.
- **Fichiers hors configuration** : les paquets, polices, thèmes, services et scripts ne sont pas installés ; les captures et grandes images ralentissent uniquement l’affichage.
- **Wayland** : la fenêtre est une application GTK 3 classique ; sous Wayland natif, le positionnement initial dépend du compositeur. Aucune intégration spécifique à un WM n’est requise.
- **Limite d’API** : sans jeton, la limite de 60 requêtes/heure peut affecter les étoiles et dates des anciens catalogues (ou le rafraîchissement si l’API est saturée, avec repli sur `raw.githubusercontent.com`) ; avec l’index léger, le catalogue tient en une requête conditionnelle et les téléchargements restent fonctionnels.

---

## Publier le projet sur GitHub

Le projet est organisé en **deux dépôts distincts** :

| Dépôt | Contenu |
| --- | --- |
| [`Liamoulee/RiceHub`](https://github.com/Liamoulee/RiceHub) | L’application (ce dossier). |
| [`Liamoulee/RiceHub-Data`](https://github.com/Liamoulee/RiceHub-Data) | Les données : index léger `rices.json`, dossiers `<window-manager>/<rice>/` avec `rice.json`, capture d’écran et `configs/` (dotfiles), script `scripts/build_index.py`, plus `README.md` et `LICENSE`. |

L’application lit par défaut `Liamoulee/RiceHub-Data`. Pour que le catalogue soit visible depuis GitHub, poussez les deux dépôts :

```bash
# Dépôt de l'application
git -C github/RiceHub add -A
git -C github/RiceHub commit -m "Lit le catalogue depuis RiceHub-Data"
git -C github/RiceHub push

# Dépôt de données (≈ 1,6 Go : images + dotfiles complets, le premier push peut être long)
git -C github/RiceHub-Data add -A
git -C github/RiceHub-Data commit -m "Range les rices en dossiers avec images et configs"
git -C github/RiceHub-Data push
```

Si tu héberges le tout sous un autre compte, change `DEFAULT_SOURCE` dans `ricehub/config.py` (et les valeurs de repli dans `ui/app.js`), ou renseigne le dépôt dans *Paramètres → Dépôt GitHub*. Le fichier `.gitignore` exclut déjà les caches Python, les environnements virtuels et les fichiers temporaires de l’application.

---

## Licence et crédits

- **Code RiceHub** : licence [MIT](LICENSE).
- **Polices embarquées** (dans `assets/fonts/`) :
  - *Manrope* (Mikhail Sharanda) — SIL Open Font License 1.1 (`assets/fonts/OFL-Manrope.txt`) ;
  - *Instrument Serif* (Instrument, Rodrigo Fuenzalida) — SIL Open Font License 1.1 (`assets/fonts/OFL-InstrumentSerif.txt`).
- **Catalogue et rices** : appartiennent à leurs autrices et auteurs respectifs et restent soumis à la licence de leurs dépôts d’origine. RiceHub lit le dépôt public [`Liamoulee/RiceHub-Data`](https://github.com/Liamoulee/RiceHub-Data) (dont les 34 rices initiales proviennent de [`zhaleff/RiceHub`](https://github.com/zhaleff/RiceHub)), qui héberge les fiches, captures et copies des configs, et télécharge les fichiers que vous choisissez.
- **Icônes de l’interface** : sprite SVG original dessiné pour RiceHub.
- **Logo** : `assets/icon.svg` / `assets/icon.png`.
