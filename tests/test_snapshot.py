"""
End-to-End: generate_site.py mit festen Testdaten und simuliertem Netz.

Die erwarteten Dateien in fixtures/expected/ wurden mit dem Code vor dem Umbau
erzeugt. Solange dieser Test grün ist, erzeugt das Projekt dieselben HTML-Seiten
und Logs wie vorher.

Bei gewollten Änderungen am HTML die Erwartung neu erzeugen:
    SNAPSHOT_CRAWLER_MODE=missing python tests/snapshot/run_snapshot.py . /tmp/snap
    und export/ + log/*.json nach tests/fixtures/expected/missing/ kopieren.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXPECTED = Path(__file__).parent / "fixtures" / "expected"


def _files(base: Path):
    return sorted(p.relative_to(base) for p in base.rglob("*") if p.is_file() and p.suffix in (".html", ".json"))


@pytest.mark.parametrize(
    "name, mode, args",
    [("missing", "missing", []), ("nocrawl", "", ["--no-crawler"])],
)
def test_output_matches_snapshot(tmp_path, name, mode, args):
    env = {**os.environ, "SNAPSHOT_CRAWLER_MODE": mode}
    subprocess.run(
        [sys.executable, str(ROOT / "tests/snapshot/run_snapshot.py"), str(ROOT), str(tmp_path), *args],
        check=True,
        env=env,
        capture_output=True,
    )
    expected_dir = EXPECTED / name
    expected_files = _files(expected_dir)
    assert _files(tmp_path) == expected_files
    for rel in expected_files:
        assert (tmp_path / rel).read_text(encoding="utf-8") == (expected_dir / rel).read_text(encoding="utf-8"), rel


def test_without_website_collects_same_data(tmp_path):
    env = {**os.environ, "SNAPSHOT_CRAWLER_MODE": "missing"}
    subprocess.run(
        [sys.executable, str(ROOT / "tests/snapshot/run_snapshot.py"), str(ROOT), str(tmp_path), "--no-website"],
        check=True,
        env=env,
        capture_output=True,
    )
    assert not (tmp_path / "export").exists()
    expected_logs = EXPECTED / "missing" / "log"
    for log_file in expected_logs.glob("*.json"):
        assert (tmp_path / "log" / log_file.name).read_text(encoding="utf-8") == log_file.read_text(encoding="utf-8")
