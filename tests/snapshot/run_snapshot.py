#!/usr/bin/env python3
"""
Führt generate_site.py eines Repos mit festen Testdaten und simuliertem Netz aus
und schreibt alle erzeugten HTML-Seiten und Log-Dateien in einen Ausgabeordner.

Damit lässt sich prüfen, dass ein Umbau nichts am Ergebnis ändert:

    python tests/snapshot/run_snapshot.py <repo> <ausgabeordner>
"""

import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parent / "fixtures"


def _fix_today(date: str) -> None:
    """Setzt das Datum, das die Anreicherung als "heute" in die Logs schreibt (falls es die Funktion gibt)."""
    try:
        from musiccrawler.enrich import album, step_status
    except ImportError:
        return
    step_status.today = lambda: date
    if hasattr(album, "today"):
        album.today = lambda: date


def run(repo: Path, out_dir: Path, extra_args=()) -> None:
    sys.path.insert(0, str(HERE))
    import fake_network

    work = Path(tempfile.mkdtemp(prefix="snapshot-"))
    shutil.copy(FIXTURES / "library.json", work / "library.json")
    shutil.copytree(FIXTURES / "log", work / "log")
    shutil.copy(repo / "replacements.json", work / "replacements.json")
    config = json.loads((repo / "config.json").read_text(encoding="utf-8"))
    config["library_path"] = "library.json"
    config["website"] = {"enabled": True}
    config["crawlOrder"] = "pages"
    config["albumTexts"] = {"enabled": os.environ.get("SNAPSHOT_TEXTS") == "1"}
    config["entities"] = {"enabled": False}
    mode = os.environ.get("SNAPSHOT_CRAWLER_MODE", "")
    for source_cfg in config.get("urlCrawler", {}).values():
        if mode == "missing":
            source_cfg["missing_only"] = True
        elif mode == "full":
            source_cfg["full"] = True
    (work / "config.json").write_text(json.dumps(config), encoding="utf-8")

    urllib.request.urlopen = fake_network.fake_urlopen
    time.sleep = lambda *_: None
    os.environ["DISCOGS_TOKEN"] = ""

    os.chdir(work)
    sys.path.insert(0, str(repo))
    _fix_today("2026-01-01")  # Suchdaten im Log sollen bei jedem Lauf gleich sein
    sys.argv = ["generate_site.py", "--no-covers", *extra_args]
    import generate_site
    generate_site.main()

    out_dir.mkdir(parents=True, exist_ok=True)
    for sub in ("export", "log"):
        if (work / sub).exists():
            shutil.copytree(work / sub, out_dir / sub, dirs_exist_ok=True)
    (out_dir / "calls.txt").write_text("\n".join(sorted(fake_network.CALLS)) + "\n", encoding="utf-8")


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3:])
