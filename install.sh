#!/usr/bin/env bash
# RiceHub — install / uninstall script for the current user.
#
# Examples:
#   ./install.sh                        # install into ~/.local
#   ./install.sh --prefix /path         # install into /path
#   ./install.sh --uninstall            # remove the application from ~/.local
#   ./install.sh --skip-checks          # install without checking dependencies

set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PREFIX="${PREFIX:-$HOME/.local}"
MODE="install"
SKIP_CHECKS=0

usage() {
  cat <<'EOF'
RiceHub — installer

Usage: ./install.sh [options]

  --prefix DIR     Install into DIR (default: ~/.local).
                   The launcher goes to DIR/bin, the application to DIR/lib/ricehub,
                   the shortcut to DIR/share/applications and the icons to DIR/share/icons.
  --uninstall      Remove the application installed in the chosen prefix.
                   Personal data (downloads, backups, favorites)
                   is never deleted.
  --skip-checks    Do not check dependencies before installing.
  -h, --help       Show this help.

Dependencies: Python 3 (>= 3.10), PyGObject, GTK 3, WebKit2 4.1.
Recommended: git (configs hosted in RiceHub-Data, Codeberg/GitLab repositories, fallback).
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --prefix)
      if [ $# -lt 2 ]; then
        echo "Error: --prefix expects a folder." >&2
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
      echo "Unknown option: $1" >&2
      echo >&2
      usage >&2
      exit 2
      ;;
  esac
done

# Expand a possible ~ and make the prefix absolute.
case "$PREFIX" in
  "~") PREFIX="$HOME" ;;
  "~/"*) PREFIX="$HOME/${PREFIX#\~/}" ;;
esac
case "$PREFIX" in
  /*) ;;
  *) PREFIX="$PWD/$PREFIX" ;;
esac
# Remove a possible trailing slash (except for /).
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
Missing dependencies for RiceHub (Python 3, PyGObject, GTK 3, WebKit2 4.1).

  Arch Linux / Manjaro : sudo pacman -S python python-gobject gtk3 webkit2gtk-4.1
  Debian / Ubuntu      : sudo apt install python3 python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1
  Fedora               : sudo dnf install python3 python3-gobject gtk3 webkit2gtk4.1
  openSUSE             : sudo zypper install python3 python3-gobject gtk3 webkit2gtk-4.1

Install these packages then rerun ./install.sh.
To force installation anyway: ./install.sh --skip-checks
EOF
}

check_dependencies() {
  local ok=1
  if ! command -v python3 >/dev/null 2>&1; then
    echo "✗ Python 3 not found." >&2
    ok=0
  elif ! python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
    echo "✗ Python 3.10 or newer is required." >&2
    ok=0
  elif ! python3 -c "
import gi
gi.require_version('Gtk', '3.0')
gi.require_version('WebKit2', '4.1')
from gi.repository import Gtk, WebKit2
" >/dev/null 2>&1; then
    echo "✗ PyGObject, GTK 3 or WebKit2 4.1 is missing." >&2
    ok=0
  fi
  if [ "$ok" -ne 1 ]; then
    print_deps_help
    if [ "$SKIP_CHECKS" -eq 1 ]; then
      echo "Continuing installation despite missing dependencies (--skip-checks)." >&2
      return 0
    fi
    exit 1
  fi
  echo "✓ Python 3, PyGObject, GTK 3 and WebKit2 4.1 detected."
  if command -v git >/dev/null 2>&1; then
    echo "✓ git detected (configs hosted in RiceHub-Data and Git repositories)."
  else
    echo "• git missing: configs hosted in RiceHub-Data cannot be downloaded."
  fi
}

if [ "$MODE" = "uninstall" ]; then
  echo "Uninstalling RiceHub from $PREFIX…"
  rm -rf "$LIB_DIR"
  rm -f "$LAUNCHER" "$DESKTOP_FILE" "$ICON_PNG" "$ICON_SVG" "$PIXMAP_PNG"
  refresh_caches
  echo "✓ RiceHub has been removed from $PREFIX."
  echo "  Your personal data was not touched. To remove it as well:"
  echo "    rm -rf \"\${XDG_DATA_HOME:-$HOME/.local/share}/ricehub\" \\"
  echo "           \"\${XDG_CONFIG_HOME:-$HOME/.config}/ricehub\" \\"
  echo "           \"\${XDG_CACHE_HOME:-$HOME/.cache}/ricehub\""
  exit 0
fi

for required in ricehub ui assets bin/ricehub ricehub.desktop; do
  if [ ! -e "$SCRIPT_DIR/$required" ]; then
    echo "Error: missing file in repository: $required" >&2
    exit 1
  fi
done

if [ "$SKIP_CHECKS" -eq 1 ]; then
  echo "• Dependency check skipped (--skip-checks)."
else
  check_dependencies
fi

if [ "$PREFIX" = "/usr" ] || [ "$PREFIX" = "/usr/local" ]; then
  echo "ℹ Installing into $PREFIX: administrator privileges may be required."
fi

echo "Installing RiceHub into $PREFIX…"
rm -rf "$LIB_DIR"
mkdir -p "$LIB_DIR" "$BIN_DIR" "$APPS_DIR" \
  "$(dirname "$ICON_PNG")" "$(dirname "$ICON_SVG")" "$(dirname "$PIXMAP_PNG")"

cp -R "$SCRIPT_DIR/ricehub" "$LIB_DIR/ricehub"
cp -R "$SCRIPT_DIR/ui" "$LIB_DIR/ui"
cp -R "$SCRIPT_DIR/assets" "$LIB_DIR/assets"
if [ -f "$SCRIPT_DIR/README.md" ]; then
  cp "$SCRIPT_DIR/README.md" "$LIB_DIR/README.md"
fi
# Clean Python caches and development files not needed at runtime.
find "$LIB_DIR" -type d -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
find "$LIB_DIR" -type f -name '*.pyc' -delete 2>/dev/null || true
chmod -R u+rwX,go+rX,go-w "$LIB_DIR"

install -m 0755 "$SCRIPT_DIR/bin/ricehub" "$LAUNCHER"
install -m 0644 "$SCRIPT_DIR/assets/icon.png" "$ICON_PNG"
install -m 0644 "$SCRIPT_DIR/assets/icon.svg" "$ICON_SVG"
install -m 0644 "$SCRIPT_DIR/assets/icon.png" "$PIXMAP_PNG"

# The shortcut points to the installed launcher, even if $PREFIX/bin is not in PATH.
sed "s|^Exec=ricehub\$|Exec=$LAUNCHER|" "$SCRIPT_DIR/ricehub.desktop" > "$DESKTOP_FILE"
chmod 0644 "$DESKTOP_FILE"
refresh_caches

echo
echo "✓ RiceHub is installed."
echo "  Launcher    : $LAUNCHER"
echo "  Application : $LIB_DIR"
echo "  Shortcut    : $DESKTOP_FILE"
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *)
    echo
    echo "ℹ $BIN_DIR is not in your PATH."
    echo "  Run the application with: $LAUNCHER"
    echo "  or add this line to your ~/.bashrc / ~/.zshrc:"
    echo "    export PATH=\"$BIN_DIR:\$PATH\""
    ;;
esac
echo
echo "First launch: the application downloads the catalog from GitHub (Liamoulee/RiceHub-Data)."
echo "Uninstall: $SCRIPT_DIR/install.sh --uninstall --prefix \"$PREFIX\""
