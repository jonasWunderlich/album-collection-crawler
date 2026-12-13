import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_generate_site_still_starts_crawl():
    """Alter Name für bestehende Aufrufe: generate_site.py startet crawl.py mit denselben Argumenten."""
    result = subprocess.run([sys.executable, str(ROOT / "generate_site.py"), "--help"], capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 0
    assert "usage: crawl.py" in result.stdout and "crawl.py" in result.stderr
