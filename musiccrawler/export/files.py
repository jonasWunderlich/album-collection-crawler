"""Schreiben und Kopieren nur, wenn sich etwas geändert hat (schont die Platte und das Git der App)."""

import json
import shutil
from pathlib import Path
from typing import Any


def write_json(path: Path, data: Any, indent: int = 2) -> bool:
    """Schreibt JSON, wenn sich der Inhalt geändert hat. True, wenn geschrieben wurde."""
    text = json.dumps(data, indent=indent, ensure_ascii=False)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


def copy_file(source: Path, target: Path) -> bool:
    """Kopiert eine Datei, wenn sie am Ziel fehlt oder eine andere Größe hat."""
    if target.exists() and target.stat().st_size == source.stat().st_size:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return True
