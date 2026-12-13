#!/usr/bin/env python3
"""
generate_site.py - alter Name von crawl.py, nur noch für bestehende Aufrufe (z. B. ältere Pipeline-Skripte).

Startet crawl.py mit denselben Argumenten. Kann entfernt werden, sobald nichts mehr generate_site.py aufruft.
"""

import logging
import runpy
from pathlib import Path

if __name__ == "__main__":
    logging.getLogger("crawl").warning("generate_site.py heißt jetzt crawl.py; bitte den Aufruf umstellen.")
    runpy.run_path(str(Path(__file__).with_name("crawl.py")), run_name="__main__")
