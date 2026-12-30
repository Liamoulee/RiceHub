# RiceHub

**RiceHub** is a Linux desktop application for discovering, downloading and applying *rices* — complete Linux desktop configurations (Hyprland, bspwm, Niri, i3, Sway, KDE, XFCE…) — from a catalog hosted on GitHub.

<p align="center">
  <img src="assets/icon.png" alt="RiceHub logo" width="128">
</p>

- **100% remote and lightweight catalog**: no rice is hard-coded in the application. On startup, RiceHub downloads only one file: the `rices.json` index from the data repository (by default [`Liamoulee/RiceHub-Data`](https://github.com/Liamoulee/RiceHub-Data)), which provides the name, description and screenshot URL of each rice. Screenshots are loaded from those URLs; configuration files are only downloaded when you click *Download* or *Apply*.
- **Window manager navigation**: the sidebar lists WMs and their rice count; search, sorting and filters are available in the catalog.
- **Download**: fetches the dotfiles hosted in `RiceHub-Data` (a partial Git clone limited to the rice's `configs/` folder) or, for legacy catalogs, from the rice's original repository (GitHub ZIP archive, or Git clone as a fallback) into a local folder. The repositories' install scripts are **never executed**.
- **Apply**: detects the repository's configurations, shows exactly what will be copied into `$HOME`, backs up every existing file that gets replaced, then applies. Each apply can be **restored** in one click.
- **Offline**: the last catalog is cached and remains browsable without a connection.
- Translated interface (French, English, Spanish, Russian, German, Portuguese, Italian, Chinese and Japanese), eight themes (dark, light, deep black, purple, ocean, forest, amber and nord), bundled free fonts.

---

## Table of contents

1. [Features overview](#features-overview)
2. [Version, themes and languages](#version-themes-and-languages)
3. [Installation](#installation)
4. [Usage](#usage)
5. [Where does the catalog come from?](#where-does-the-catalog-come-from)
6. [Downloading and applying rices](#downloading-and-applying-rices)
7. [Security and reversibility](#security-and-reversibility)
8. [Local data and environment variables](#local-data-and-environment-variables)
9. [Command line](#command-line)
10. [Development and tests](#development-and-tests)
11. [Known limitations](#known-limitations)
12. [License and credits](#license-and-credits)

---

## Features overview

| Screen | What it does |
| --- | --- |
| **Home** | Highlights the most starred rices ("Top of the month") in a carousel, then recently updated rices. Direct *Download* / *Apply* buttons. |
| **All rices** | Full catalog in a grid, search (title, author, WM, description, repository), sorting (newest, most starred, name, window manager), filters by WM. |
| **Window manager page** | All rices for a WM, with the same sorting and search. |
| **Favorites** | Rices marked with a heart, stored locally. |
| **Downloaded** | Local library: size, date, access to the downloaded folder, *Apply*, details. |
| **Settings** | Source GitHub repository, optional token, data locations, list of backups and restore. |
| **Rice page** | Screenshot, description, link to the files hosted in `RiceHub-Data` and to the RiceHub gallery. |
| **Apply** | Analysis → list of copied files/folders, conflicts, size, warnings (scripts present, merged collection…), confirmation, success with access to restore. |

---

## Version, themes and languages

- **Automatic versioning**: the version lives in the `VERSION` file at the root of the application repository (`github/RiceHub/VERSION`). The Python module `ricehub` reads it on every import, and the interface displays it. Each update to the repository bumps the version by `0.1`, unless stated otherwise.
- **Themes**: the interface offers eight themes: *dark* (default), *light*, *deep black*, *purple*, *ocean*, *forest*, *amber* and *nord*. The choice is saved in local storage (`ricehub-theme`) and can be selected in the *Settings* view ("Theme").
- **Languages**: the interface is internationalized in French (default), English, Spanish, Russian, German, Portuguese, Italian, Chinese and Japanese. The language is automatically detected from `navigator.language` on first launch, then can be chosen in the *Settings* view ("Language"). Interface strings are centralized in `ui/i18n.js` (translation table by key, falling back to French).

---

## Installation

### Dependencies

| Package | Role | Arch Linux / Manjaro | Debian / Ubuntu | Fedora |
| --- | --- | --- | --- | --- |
| Python ≥ 3.10 | Runtime | `python` | `python3` | `python3` |
| PyGObject | GTK bindings | `python-gobject` | `python3-gi` | `python3-gobject` |
| GTK 3 | Window | `gtk3` | `libgtk-3-0` + `gir1.2-gtk-3.0` | `gtk3` |
| WebKit2 4.1 | Interface rendering | `webkit2gtk-4.1` | `gir1.2-webkit2-4.1` | `webkit2gtk4.1` |
| git | Configs hosted in `RiceHub-Data` (partial clone), Codeberg/GitLab repositories and download fallback | `git` | `git` | `git` |

No Node.js, npm or bundler is required: the interface is plain HTML/CSS/JavaScript, served locally by WebKit2.

### User installation (recommended)

```bash
cd RiceHub
./install.sh
```

By default, `install.sh` installs:

- the launcher at `~/.local/bin/ricehub`;
- the application at `~/.local/lib/ricehub` (Python code, `ui/` interface, `assets/` resources);
- the menu shortcut at `~/.local/share/applications/ricehub.desktop`;
- the icons at `~/.local/share/icons/hicolor/` and `~/.local/share/pixmaps/`.

Useful options:

```bash
./install.sh --prefix /path/to/prefix   # install into another prefix
./install.sh --skip-checks             # skip dependency checks
./install.sh --uninstall               # remove the application (personal data is kept)
./install.sh --help
```

The script checks Python, PyGObject, GTK 3 and WebKit2 4.1, then tells you which packages to install if needed. It does not require administrator privileges (unless installing into `/usr` or `/usr/local`).

### Running directly from the repository

```bash
./bin/ricehub            # or: python3 -m ricehub
./bin/ricehub --debug    # detailed logs + WebKit inspector
```

> The `ricehub/` folder is the Python package; the launcher therefore lives in `bin/ricehub` (and becomes `~/.local/bin/ricehub` after installation).

### Display prerequisites

RiceHub is a GTK 3 application: it works under both X11 and Wayland (XWayland or native Wayland). The session's dark GTK theme is used for the window; the interface itself is fully styled by `ui/styles.css`.

---

## Usage

1. **On first launch**, RiceHub downloads only the `rices.json` index from the source repository on GitHub (by default `Liamoulee/RiceHub-Data`), then displays the rices. Screenshots are loaded from their URLs; configs are only fetched when you click *Download* or *Apply*.
2. **Navigate** using the sidebar (View all, a window manager, Downloaded, Favorites, Settings) or the catalog search.
3. **Download** fetches the dotfiles into `~/.local/share/ricehub/downloads/<rice-id>/repo/`. The button becomes *Downloaded* once the operation completes.
4. **Apply** first downloads the rice if needed, analyzes the repository, then shows a confirmation:
   - number of files, total size, files that will replace an existing file;
   - breakdown by target folder (`~/.config/…`, `~/…`) and any warnings.
5. After confirmation, the files are copied and a **backup** is created. The success screen offers **Restore previous state**.
6. Backups remain accessible in **Settings → Backups** (or on the page of an applied rice).

**Please note**: applying a rice only copies configuration files. Packages, fonts, GTK/icon themes, install scripts or post-install commands from the repository still have to be installed manually (the list of repositories and warnings are shown on the rice page and in the confirmation).

---

## Where does the catalog come from?

The default source repository is **`Liamoulee/RiceHub-Data`** (a data repository separate from the application, see [`github.com/Liamoulee/RiceHub-Data`](https://github.com/Liamoulee/RiceHub-Data)). To change it: *Settings → GitHub repository*, in the `owner/repository` or `https://github.com/owner/repository` format.

### Folder + lightweight index format (recommended — RiceHub-Data)

Rices are organized by window manager then by rice name, and a lightweight `rices.json` index is generated at the root by `scripts/build_index.py`:

```text
RiceHub-Data/
├── rices.json                 ← lightweight index (name, description, screenshot URL, configUrl)
├── scripts/
│   └── build_index.py         ← regenerates rices.json from the folders
├── bspwm/
│   └── hynduf-s-dotfiles/
│       ├── rice.json
│       ├── screenshot.webp
│       └── configs/            ← dotfiles copied from the source repository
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

Example entry in the `rices.json` index:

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

- **On startup and refresh, RiceHub only fetches this `rices.json`** (one request, with `ETag`): it reads the name, description and screenshot URL (`imageUrl`) to load, as well as `configUrl` for a future download. No folder `rice.json`, directory tree or config file is fetched at that point.
- Screenshots are loaded directly from `imageUrl`; dotfiles are only downloaded when you click *Download* or *Apply* (partial Git clone limited to `configUrl`).
- The index does not contain `repoUrl`: no request is made at startup for stars or dates of the source repositories.

Each folder keeps its full `rice.json` file (source of truth), with `repoUrl`, `image` and `configs` as relative paths. If a repository has no `rices.json`, RiceHub falls back to folder discovery via the GitHub tree (`GET /repos/<owner>/<repo>/git/trees/HEAD?recursive=1`) and reads each `*/rice.json` from `raw.githubusercontent.com` (the relative `image` and `configs` paths are resolved automatically). Entries without a title, repository and image are ignored; only `https://` URLs are kept. The full format and contribution guide are documented in the [`RiceHub-Data`](https://github.com/Liamoulee/RiceHub-Data) README.

### Legacy README format (compatibility)

If the repository contains neither `rices.json` nor `*/rice.json` folders, RiceHub falls back to its `README.md` in the historical format (`<!-- RICES:START -->` … `<!-- RICES:END -->` block, or the whole README):

```html
## Hyprland                      <!-- a window manager -->

### Alice                       <!-- author of the rice -->
<p><b>My dark desktop</b> · <a href="https://github.com/alice/dotfiles">View repo</a></p>
<p>Free-form description of the rice, shown on the rice page.</p>
<p><a href="https://ricehubx.vercel.app/rice/..."><img src="https://example.test/screenshot.webp" alt="Alice"></a></p>
```

- `## <WM>`: window manager name; `### <Author>`: name displayed under the rice.
- `<p><b>Title</b> · <a href="…">View repo</a></p>`: title and URL of the dotfiles repository.
- The other `<p>…</p>` paragraphs without an image make up the description; a paragraph entirely in italics is marked as a fallback description.
- The first image is the screenshot; if it is wrapped in a link, that link becomes "View on RiceHub".

In every format, additions, removals or fixes are made **on GitHub**, not in the application.

### Refresh, cache and offline mode

- RiceHub first reads **`rices.json`** (GitHub API, `application/vnd.github.raw+json`, with **ETag**; falls back to `raw.githubusercontent.com` if the API limit is reached). It is the only file fetched on startup: about 21 KB for the whole catalog. If `rices.json` is missing (404), it falls back to **folders** (GitHub tree `git/trees/HEAD?recursive=1` then each `*/rice.json` via `raw.githubusercontent.com`), then to `README.md` (legacy format). For a repository as large as `RiceHub-Data`, the `rices.json` index is **required**: its tree exceeds the GitHub API 4 MB limit, so the folder fallback cannot work without it.
- Stars, push dates and descriptions of source repositories are only enriched via the REST API for catalogs that provide `repoUrl` (legacy `rices.json` or folders): the lightweight index does not contain it, so no API call is made at startup for this information.
- Without a token, GitHub limits the API to **60 requests per hour per IP**. A personal token (with no special scope) can be entered in *Settings → GitHub token* to raise this limit; it is stored only in `~/.config/ricehub/settings.json` (mode `600`).
- The parsed catalog is cached in `~/.cache/ricehub/catalog_cache.json`. If GitHub is unreachable:
  - with a cache, the application opens normally, shows an **Offline mode** banner and the *Offline* badge at the bottom of the sidebar;
  - without a cache, an error screen lets you fix the source repository and try again.
- Automatic refresh happens on startup if the cache is older than 15 minutes, then every 15 minutes while the window is active; the **Refresh** button forces a check.
- Screenshots are served from the data repository (`raw.githubusercontent.com/.../screenshot.webp`); legacy catalogs may still point to an external host. An unavailable image shows a placeholder with a retry.

---

## Downloading and applying rices

### Download

| Repository type | Method |
| --- | --- |
| Configs hosted in `RiceHub-Data` (`configUrl`, a rice's `configs/` folder) | Partial Git clone of the data repository limited to the subfolder: `git clone --depth 1 --filter=blob:none --no-checkout` then `git sparse-checkout set <wm>/<rice>/configs`. Only the chosen rice's files are transferred (git required). |
| GitHub (legacy catalogs without `configUrl`) | ZIP archive `https://codeload.github.com/<owner>/<repo>/zip/HEAD` (or `/zip/<branch>` for a `…/tree/<branch>` link), extracted safely. If the network fails (other than 404), fallback to `git clone --depth 1 --single-branch --no-tags`. A `…/tree/<branch>/<subfolder>` URL targets that subfolder. |
| Codeberg, GitLab, SourceHut | `git clone --depth 1` of the repository (git required). |
| Website, gallery, image… | Not downloadable: a clear message invites you to open the link to install the theme manually. |
| Deleted or private repository (404) | "Repository not found (404)…" message without pointless clone attempts. |

Downloaded repositories are stored in `~/.local/share/ricehub/downloads/<rice-id>/` (the `repo/` folder holds the files, `download-meta.json` the metadata). Any `.git` folder is removed.

### Detecting the configuration to apply

RiceHub inspects the downloaded repository and proposes a copy plan without ever writing anything outside `$HOME`:

1. **`.config/` at the root**: each entry of `.config/` is copied to `~/.config/<name>` (the user's root-level dotfiles, such as `.zshrc`, `.bashrc`, `.gitconfig`, `.local`, are also taken into account).
2. **Subfolder `dotfiles/`, `dots/`, `home/`, `rice/`…**: if it contains a `.config/` or dotfiles, that subfolder is used as the root.
3. **`config/` folder at the root**: its content goes to `~/.config/`.
4. **Known configuration folders at the root** (`hypr/`, `waybar/`, `kitty/`, `nvim/`, `rofi/`, `sway/`, `niri/`, `i3/`, `fish/`, `starship/`, `ghostty/`, `quickshell/`, etc.): they are copied to `~/.config/<name>`; known files (`starship.toml`, `mimeapps.list`, `user-dirs.dirs`) too.
5. **GNU Stow-style collections** (several component folders each containing their own `.config/` or dotfiles, for example `hyprland/.config/hypr`, `waybar/.config/waybar`, `binaries/.local/bin`): the components are **merged** into `~/.config/...` and `~/.local/...`. If two components provide the same folder, the subfolders are merged; a real file conflict keeps the first one and reports it in the warnings.
6. A repository's `.config/ricehub` folder is always ignored so as not to overwrite RiceHub itself.
7. Symlinks, noise folders (`.git`, `.github`, `node_modules`, `__pycache__`…) and `.DS_Store`/`Thumbs.db` files are ignored.

For each target entry, the confirmation shows the file count, size, number of files that already exist and a `new` or `replaced` badge. Detected install scripts (`install.sh`, `setup.sh`, `bootstrap.sh`, `deploy.sh`, `apply.sh`, `uninstall.sh`…) are reported in a warning.

### Applying and backup

- Every existing file about to be replaced is first copied to `~/.local/share/ricehub/backups/<timestamp>/home/…`. Symlinks, files and folders in conflict (including a file where a folder is expected or vice versa) are backed up then replaced.
- A `manifest.json` manifest lists every file touched (`existed`, `type`, path…), the folders created by RiceHub and the targets.
- Files in the target folder **that are not provided by the rice are never deleted** (for example a personal file in `~/.config/hypr/` stays in place).
- A failure during apply (disk full, permission denied…) triggers an **automatic rollback**: replaced files are restored, created folders are removed and the incomplete backup is deleted. If the rollback itself fails, a partial backup is kept and reported.
- **Restore** puts the original files back in place, removes files added by the rice and deletes folders created by RiceHub that have become empty. A restored backup is no longer offered for restore. A restored backup remains visible in the history.
- The **25 most recent backups** are kept; older ones are deleted automatically.

---

## Security and reversibility

- **No script is executed**: neither the repositories' install scripts nor any code from a remote repository. Only files are copied.
- **ZIP archives**: absolute paths, `..` traversals, Windows drives (`C:`) and symlinks are rejected; limit of 12,000 files and 500 MB uncompressed; maximum archive size 400 MB.
- **Writes limited to `$HOME`**: all targets are computed under `$HOME`; a repository cannot write elsewhere (repository symlinks are never copied).
- **Backup before replacement** and **automatic rollback** on failure.
- **Targeted partial clone**: for configs hosted in `RiceHub-Data`, `sparse-checkout` is confined to the rice's `configs/` folder and `..` paths are rejected; the rest of the data repository is not downloaded.
- **Network**: only GitHub (API, `raw.githubusercontent.com`, `codeload.github.com`), allowed Git forges (GitHub, GitLab, Codeberg, SourceHut) via `git`, and the catalog's remote images are contacted. External links open in the system browser; only `https://` links can be opened from the interface (local folders go through the file manager).
- **Isolated interface**: the JavaScript ↔ Python bridge only exposes 11 whitelisted actions (`app.bootstrap`, `catalog.refresh`, `rice.plan`, `rice.download`, `rice.apply`, `rice.favorite`, `rice.restore`, `settings.update`, `external.open`, `folder.open`, `app.quit`); WebView navigation is confined to the local interface, and clicked links go to the system browser.
- **GitHub token**: stored in plain text (mode `600`) in `~/.config/ricehub/settings.json`, never displayed after saving, only sent to the GitHub API.

---

## Local data and environment variables

| Location | Content |
| --- | --- |
| `~/.local/share/ricehub/state.json` | favorites, downloaded rices, applied rices, backups |
| `~/.local/share/ricehub/downloads/` | downloaded repositories (one folder per rice) |
| `~/.local/share/ricehub/backups/` | backups before applying (manifest + original files) |
| `~/.config/ricehub/settings.json` | source repository and optional token (mode `600`) |
| `~/.cache/ricehub/catalog_cache.json` | parsed catalog (`rices.json` index, `rice.json` folders or README) and last ETag per source |
| `~/.cache/ricehub/repo_meta.json` | repository stars, dates and descriptions (6 h cache) |

The standard XDG variables (`XDG_DATA_HOME`, `XDG_CONFIG_HOME`, `XDG_CACHE_HOME`) are honored when set. The following environment variables override the default locations (useful for tests and safe experiments):

| Variable | Effect |
| --- | --- |
| `RICEHUB_DATA_DIR` | data folder (state, downloads, backups) |
| `RICEHUB_CONFIG_DIR` | configuration folder (`settings.json`) |
| `RICEHUB_CACHE_DIR` | catalog cache folder |
| `RICEHUB_TARGET_HOME` | folder where rices are applied (default `$HOME`) — only change for an isolated test |
| `RICEHUB_DEBUG=1` | detailed logs (equivalent to `--debug`) |
| `RICEHUB_PYTHON` | interpreter used by the `bin/ricehub` launcher (default `python3`) |

---

## Command line

```text
bin/ricehub [--debug] [--print-dirs] [--version] [--help]

  --debug        detailed logs and WebKit inspector enabled
  --print-dirs   print the folders used (data, config, cache, target) then exit
  --version      print the version
```

The application has no console mode for downloading or applying rices: these actions go through the graphical interface.

---

## Development and tests

### Project structure

```text
RiceHub/
├── bin/ricehub            launcher (repository or installation)
├── install.sh             user installer / uninstaller
├── ricehub.desktop        desktop shortcut template
├── ricehub/
│   ├── __main__.py        CLI entry point
│   ├── app.py             GTK 3 + WebKit2 window, JavaScript ↔ Python bridge
│   ├── api.py             JSON-RPC API (validation, dispatch)
│   ├── catalog.py         source validation, folder + rices.json + README parsers, cache, GitHub meta
│   ├── github.py          HTTP client (ETag, API limits), URL parsing, clone
│   ├── manager.py         download, extraction, plan, apply, backup, restore
│   └── config.py          XDG paths, atomic JSON, timestamps
├── ui/
│   ├── index.html         HTML shell and SVG icon sprite
│   ├── styles.css         full theme styles (sidebar, hero, cards, modals)
│   ├── i18n.js            translation table (fr/en/es/ru/de)
│   └── app.js             front controller (state, views, modals, toasts)
├── assets/
│   ├── icon.svg, icon.png RiceHub logo
│   └── fonts/             Manrope + Instrument Serif (woff2) and OFL licenses
├── tests/                 76 isolated unit tests (network and real $HOME untouched)
├── VERSION                current version (0.4)
├── .gitignore             Python caches, virtual environments, temporary files
├── LICENSE                MIT license
└── README.md
```

### Running the tests

```bash
python3 -m unittest discover -s tests -v
```

The tests create their own temporary folders and redirect `RICEHUB_DATA_DIR`, `RICEHUB_CONFIG_DIR`, `RICEHUB_CACHE_DIR` and `RICEHUB_TARGET_HOME`: they touch neither the real `$HOME` nor the network. They cover:

- validation of GitHub sources, the lightweight `rices.json` index parser (without meta calls), the folder-based catalog parser (`rice.json`, relative `image`/`configs` paths), the legacy README parser, fallbacks between formats and the cache (`test_catalog.py`);
- GitHub URL parsing and clone targets (`test_github.py`);
- copy plans (`.config`, `dotfiles/`, known folders, Stow collections, type conflicts), applying, backup, restore, rollback on failure, ZIP protections and partial clone of hosted configs (`test_manager.py`);
- the API: favorites, external opening, folders, settings, plan/apply/restore (`test_api.py`).

### Debugging the interface

```bash
./bin/ricehub --debug
```

Python logs are written to standard error and the JavaScript console is copied to the terminal. To inspect the interface without risk to your `$HOME`:

```bash
RICEHUB_DATA_DIR=/tmp/rh/data RICEHUB_CONFIG_DIR=/tmp/rh/config \
RICEHUB_CACHE_DIR=/tmp/rh/cache RICEHUB_TARGET_HOME=/tmp/rh/home \
./bin/ricehub --debug
```

### JavaScript ↔ Python bridge

The interface calls `window.webkit.messageHandlers.ricehub.postMessage(JSON.stringify({id, method, params}))`. Python runs the method on a thread pool (4 workers) then returns `{id, ok, result}` or `{id, ok: false, error}` via `window.__ricehubResolve(...)`. Server events (download progress, state updates) arrive through `window.__ricehubEvent(name, payload)`. Responses are serialized as ASCII JSON to avoid any encoding issues.

---

## Known limitations

- **Rices without hosted configs**: in `RiceHub-Data`, two rices have no `configs/` folder (source repository deleted or non-downloadable page). They are still displayed, but *Download* and *Apply* show an explicit error message; there is no automatic fallback.
- **Private repositories**: not supported for download (the ZIP archive, partial clone and Git clone are anonymous); the GitHub token is only used for the API (catalog, stars).
- **Git required for hosted configs**: downloading `configs/` folders from `RiceHub-Data` uses a partial Git clone (`sparse-checkout`). Without Git, the catalog remains browsable but those rices cannot be downloaded.
- **Non-standard configuration**: a repository whose files follow none of the detected conventions (`.config`, `config/`, known folders, root dotfiles, Stow collection) produces an empty plan; the application explains this and offers to open the downloaded folder.
- **Non-configuration files**: packages, fonts, themes, services and scripts are not installed; screenshots and large images only slow down rendering.
- **Wayland**: the window is a classic GTK 3 application; under native Wayland, initial positioning depends on the compositor. No WM-specific integration is required.
- **API limit**: without a token, the 60 requests/hour limit may affect stars and dates for legacy catalogs (or refreshing if the API is saturated, with fallback to `raw.githubusercontent.com`); with the lightweight index, the catalog fits in one conditional request and downloads remain functional.

---

## Publishing the project on GitHub

The project is organized into **two separate repositories**:

| Repository | Content |
| --- | --- |
| [`Liamoulee/RiceHub`](https://github.com/Liamoulee/RiceHub) | The application (this folder). |
| [`Liamoulee/RiceHub-Data`](https://github.com/Liamoulee/RiceHub-Data) | The data: lightweight `rices.json` index, `<window-manager>/<rice>/` folders with `rice.json`, screenshot and `configs/` (dotfiles), `scripts/build_index.py` script, plus `README.md` and `LICENSE`. |

The application reads `Liamoulee/RiceHub-Data` by default. For the catalog to be visible from GitHub, push both repositories:

```bash
# Application repository
git -C github/RiceHub add -A
git -C github/RiceHub commit -m "Read the catalog from RiceHub-Data"
git -C github/RiceHub push

# Data repository (≈ 1.6 GB: images + full dotfiles, the first push may be long)
git -C github/RiceHub-Data add -A
git -C github/RiceHub-Data commit -m "Organize rices into folders with images and configs"
git -C github/RiceHub-Data push
```

If you host everything under another account, change `DEFAULT_SOURCE` in `ricehub/config.py` (and the fallback values in `ui/app.js`), or set the repository in *Settings → GitHub repository*. The `.gitignore` file already excludes Python caches, virtual environments and temporary files of the application.

---

## License and credits

- **RiceHub code**: [MIT](LICENSE) license.
- **Bundled fonts** (in `assets/fonts/`):
  - *Manrope* (Mikhail Sharanda) — SIL Open Font License 1.1 (`assets/fonts/OFL-Manrope.txt`);
  - *Instrument Serif* (Instrument, Rodrigo Fuenzalida) — SIL Open Font License 1.1 (`assets/fonts/OFL-InstrumentSerif.txt`).
- **Catalog and rices**: belong to their respective authors and remain subject to the license of their original repositories. RiceHub reads the public repository [`Liamoulee/RiceHub-Data`](https://github.com/Liamoulee/RiceHub-Data) (whose 34 initial rices come from [`zhaleff/RiceHub`](https://github.com/zhaleff/RiceHub)), which hosts the rice entries, screenshots and copies of the configs, and downloads the files you choose.
- **Interface icons**: original SVG sprite drawn for RiceHub.
- **Logo**: `assets/icon.svg` / `assets/icon.png`.
