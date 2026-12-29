#!/usr/bin/env bash
# RiceHub — script d'installation / désinstallation pour l'utilisateur courant.
#
# Exemples :
#   ./install.sh                        # installe dans ~/.local
#   ./install.sh --prefix /chemin       # installe dans /chemin
#   ./install.sh --uninstall            # retire l'application de ~/.local
#   ./install.sh --skip-checks          # installe sans vérifier les dépendances

set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PREFIX="${PREFIX:-$HOME/.local}"
MODE="install"
SKIP_CHECKS=0

usage() {
  cat <<'EOF'
RiceHub — installateur

Utilisation : ./install.sh [options]

  --prefix DIR     Installe dans DIR (par défaut : ~/.local).
                   Le lanceur va dans DIR/bin, l'application dans DIR/lib/ricehub,
                   le raccourci dans DIR/share/applications et les icônes dans DIR/share/icons.
  --uninstall      Retire l'application installée dans le préfixe choisi.
                   Les données personnelles (téléchargements, sauvegardes, favoris)
                   ne sont jamais supprimées.
  --skip-checks    Ne vérifie pas les dépendances avant d'installer.
  -h, --help       Affiche cette aide.

Dépendances : Python 3 (>= 3.11), PyGObject, GTK 3, WebKit2 4.1.
Recommandé : git (configs hébergées dans RiceHub-Data, dépôts Codeberg/GitLab, secours).
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --prefix)
      if [ $# -lt 2 ]; then
        echo "Erreur : --prefix attend un dossier." >&2
        exit 2
      fi
      PREFIX=$2
      shift 2
      ;;
    --prefix=*)
      PREFIX=${1#*=}
      shift
      ;;
    --uninstall)
      MODE="uninstall"
      shift
      ;;
    --skip-checks)
      SKIP_CHECKS=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Option inconnue : $1" >&2
      echo >&2
      usage >&2
      exit 2
      ;;
  esac
done

# Développe un ~ éventuel et rend le préfixe absolu.
case "$PREFIX" in
  "~") PREFIX="$HOME" ;;
  "~/"*) PREFIX="$HOME/${PREFIX#\~/}" ;;
esac
case "$PREFIX" in
  /*) ;;
  *) PREFIX="$PWD/$PREFIX" ;;
esac
# Retire un slash final éventuel (sauf pour /).
if [ "$PREFIX" != "/" ]; then
  PREFIX=${PREFIX%/}
fi

LIB_DIR="$PREFIX/lib/ricehub"
BIN_DIR="$PREFIX/bin"
APPS_DIR="$PREFIX/share/applications"
ICONS_DIR="$PREFIX/share/icons/hicolor"
ICON_PNG="$ICONS_DIR/256x256/apps/ricehub.png"
ICON_SVG="$ICONS_DIR/scalable/apps/ricehub.svg"
PIXMAP_PNG="$PREFIX/share/pixmaps/ricehub.png"
DESKTOP_FILE="$APPS_DIR/ricehub.desktop"
LAUNCHER="$BIN_DIR/ricehub"

refresh_caches() {
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
  fi
  if command -v gtk-update-icon-cache >/dev/null 2>&1 && [ -d "$ICONS_DIR" ]; then
    gtk-update-icon-cache -q -t -f "$ICONS_DIR" >/dev/null 2>&1 || true
  fi
}

print_deps_help() {
  cat >&2 <<'EOF'
Dépendances manquantes pour RiceHub (Python 3, PyGObject, GTK 3, WebKit2 4.1).

  Arch Linux / Manjaro : sudo pacman -S python python-gobject gtk3 webkit2gtk-4.1
  Debian / Ubuntu      : sudo apt install python3 python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1
  Fedora               : sudo dnf install python3 python3-gobject gtk3 webkit2gtk4.1
  openSUSE             : sudo zypper install python3 python3-gobject gtk3 webkit2gtk-4.1

Installe ces paquets puis relance ./install.sh.
Pour forcer l'installation malgré tout : ./install.sh --skip-checks
EOF
}

check_dependencies() {
  local ok=1
  if ! command -v python3 >/dev/null 2>&1; then
    echo "✗ Python 3 est introuvable." >&2
    ok=0
  elif ! python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
    echo "✗ Python 3.10 ou plus récent est requis." >&2
    ok=0
  elif ! python3 -c "
import gi
gi.require_version('Gtk', '3.0')
gi.require_version('WebKit2', '4.1')
from gi.repository import Gtk, WebKit2
" >/dev/null 2>&1; then
    echo "✗ PyGObject, GTK 3 ou WebKit2 4.1 est manquant." >&2
    ok=0
  fi
  if [ "$ok" -ne 1 ]; then
    print_deps_help
    if [ "$SKIP_CHECKS" -eq 1 ]; then
      echo "Installation poursuivie malgré les dépendances manquantes (--skip-checks)." >&2
      return 0
    fi
    exit 1
  fi
  echo "✓ Python 3, PyGObject, GTK 3 et WebKit2 4.1 détectés."
  if command -v git >/dev/null 2>&1; then
    echo "✓ git détecté (configs hébergées dans RiceHub-Data et dépôts Git)."
  else
    echo "• git absent : les configs hébergées dans RiceHub-Data ne pourront pas être téléchargées."
  fi
}

if [ "$MODE" = "uninstall" ]; then
  echo "Désinstallation de RiceHub dans $PREFIX…"
  rm -rf "$LIB_DIR"
  rm -f "$LAUNCHER" "$DESKTOP_FILE" "$ICON_PNG" "$ICON_SVG" "$PIXMAP_PNG"
  refresh_caches
  echo "✓ RiceHub a été retiré de $PREFIX."
  echo "  Tes données personnelles n'ont pas été touchées. Pour les effacer aussi :"
  echo "    rm -rf \"\${XDG_DATA_HOME:-$HOME/.local/share}/ricehub\" \\"
  echo "           \"\${XDG_CONFIG_HOME:-$HOME/.config}/ricehub\" \\"
  echo "           \"\${XDG_CACHE_HOME:-$HOME/.cache}/ricehub\""
  exit 0
fi

for required in ricehub ui assets bin/ricehub ricehub.desktop; do
  if [ ! -e "$SCRIPT_DIR/$required" ]; then
    echo "Erreur : fichier manquant dans le dépôt : $required" >&2
    exit 1
  fi
done

if [ "$SKIP_CHECKS" -eq 1 ]; then
  echo "• Vérification des dépendances ignorée (--skip-checks)."
else
  check_dependencies
fi

if [ "$PREFIX" = "/usr" ] || [ "$PREFIX" = "/usr/local" ]; then
  echo "ℹ Installation dans $PREFIX : les droits administrateur peuvent être nécessaires."
fi

echo "Installation de RiceHub dans $PREFIX…"
rm -rf "$LIB_DIR"
mkdir -p "$LIB_DIR" "$BIN_DIR" "$APPS_DIR" \
  "$(dirname "$ICON_PNG")" "$(dirname "$ICON_SVG")" "$(dirname "$PIXMAP_PNG")"

cp -R "$SCRIPT_DIR/ricehub" "$LIB_DIR/ricehub"
cp -R "$SCRIPT_DIR/ui" "$LIB_DIR/ui"
cp -R "$SCRIPT_DIR/assets" "$LIB_DIR/assets"
if [ -f "$SCRIPT_DIR/README.md" ]; then
  cp "$SCRIPT_DIR/README.md" "$LIB_DIR/README.md"
fi
# Nettoie les caches Python et les fichiers de développement inutiles à l'exécution.
find "$LIB_DIR" -type d -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
find "$LIB_DIR" -type f -name '*.pyc' -delete 2>/dev/null || true
chmod -R u+rwX,go+rX,go-w "$LIB_DIR"

install -m 0755 "$SCRIPT_DIR/bin/ricehub" "$LAUNCHER"
install -m 0644 "$SCRIPT_DIR/assets/icon.png" "$ICON_PNG"
install -m 0644 "$SCRIPT_DIR/assets/icon.svg" "$ICON_SVG"
install -m 0644 "$SCRIPT_DIR/assets/icon.png" "$PIXMAP_PNG"

# Le raccourci pointe vers le lanceur installé, même si $PREFIX/bin n'est pas dans le PATH.
sed "s|^Exec=ricehub\$|Exec=$LAUNCHER|" "$SCRIPT_DIR/ricehub.desktop" > "$DESKTOP_FILE"
chmod 0644 "$DESKTOP_FILE"
refresh_caches

echo
echo "✓ RiceHub est installé."
echo "  Lanceur     : $LAUNCHER"
echo "  Application : $LIB_DIR"
echo "  Raccourci   : $DESKTOP_FILE"
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *)
    echo
    echo "ℹ $BIN_DIR n'est pas dans ton PATH."
    echo "  Lance l'application avec : $LAUNCHER"
    echo "  ou ajoute cette ligne à ton ~/.bashrc / ~/.zshrc :"
    echo "    export PATH=\"$BIN_DIR:\$PATH\""
    ;;
esac
echo
echo "Premier lancement : l'application télécharge le catalogue depuis GitHub (Liamoulee/RiceHub-Data)."
echo "Désinstallation : $SCRIPT_DIR/install.sh --uninstall --prefix \"$PREFIX\""
