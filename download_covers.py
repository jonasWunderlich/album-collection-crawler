#!/usr/bin/env python3
"""
download_covers.py - Interaktiver Cover-Download für Listen in lists/*.txt.

    python download_covers.py
    python download_covers.py --replacements
"""

from musiccrawler.core.platform_guard import ensure_native_arch

ensure_native_arch()

from musiccrawler.core.logging_setup import setup_logging  # noqa: E402
from musiccrawler.covers.cli import main  # noqa: E402

if __name__ == "__main__":
    setup_logging()
    main()
