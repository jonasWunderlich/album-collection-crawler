"""
Architektur-Guard für macOS.

Auf Apple Silicon muss Python als arm64 laufen, damit Pillow korrekt lädt.
Wird ein Skript unter Rosetta (x86_64) gestartet, startet es sich selbst
transparent als arm64 neu.
"""

import os
import platform
import subprocess
import sys


def ensure_native_arch() -> None:
    """Startet den aktuellen Prozess unter macOS bei Bedarf als arm64 neu."""
    if platform.machine() == "x86_64" and sys.platform == "darwin":
        result = subprocess.run(["arch", "-arm64", sys.executable] + sys.argv, env=os.environ)
        sys.exit(result.returncode)
