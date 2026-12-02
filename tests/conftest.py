import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest


@pytest.fixture(autouse=True)
def _fresh_request_state():
    """Sicherungen und Abbruch-Signal gelten pro Lauf; zwischen Tests zurücksetzen."""
    from musiccrawler.core import cancel
    from musiccrawler.sources import breaker

    cancel.reset()
    breaker.reset()
    yield
    cancel.reset()
    breaker.reset()
