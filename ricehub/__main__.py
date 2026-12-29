"""Command-line entry point: ``python3 -m ricehub``."""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ricehub",
        description="RiceHub — gestionnaire de rices Linux (catalogue GitHub, téléchargement et application).",
    )
    parser.add_argument("--version", action="version", version=f"RiceHub {__version__}")
    parser.add_argument(
        "--debug",
        action="store_true",
        help="active les journaux détaillés et l'inspecteur WebKit",
    )
    parser.add_argument(
        "--print-dirs",
        action="store_true",
        help="affiche les dossiers utilisés par RiceHub puis quitte",
    )
    args = parser.parse_args(argv)

    if args.debug:
        os.environ["RICEHUB_DEBUG"] = "1"

    from . import config

    if args.print_dirs:
        print(f"data   : {config.data_dir()}")
        print(f"config : {config.config_dir()}")
        print(f"cache  : {config.cache_dir()}")
        print(f"cible  : {config.target_home()}")
        return 0

    from .app import run

    return run(debug=args.debug or None)


if __name__ == "__main__":
    sys.exit(main())
