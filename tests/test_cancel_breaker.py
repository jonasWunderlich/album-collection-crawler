import io
import threading
import time
import urllib.error
from email.message import Message

import pytest

from musiccrawler.core import cancel, workers
from musiccrawler.core.run_control import Phase
from musiccrawler.sources import breaker, http, rate_limit

SPARQL = "https://query.wikidata.org/sparql?query=x"


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(http, "_wait", lambda s: None)
    monkeypatch.setattr(rate_limit, "_next_slot", {})
    monkeypatch.setattr(rate_limit, "_slots", {})
    monkeypatch.setitem(rate_limit.HOST_MIN_INTERVAL, "query.wikidata.org", 0)


def test_breaker_stops_asking_after_repeated_failures(monkeypatch):
    calls = []

    def urlopen(req, timeout=None):
        calls.append(req.full_url)
        raise TimeoutError("The read operation timed out")

    monkeypatch.setattr(http.urllib.request, "urlopen", urlopen)
    for _ in range(3):
        with pytest.raises(TimeoutError):
            http.fetch(SPARQL)
    with pytest.raises(breaker.SourceUnavailable):
        http.fetch(SPARQL)
    assert len(calls) == 3  # die vierte Anfrage geht gar nicht mehr raus


def test_breaker_counts_5xx_and_resets_on_success(monkeypatch):
    answers = [urllib.error.HTTPError("u", 502, "x", Message(), io.BytesIO()),
               urllib.error.HTTPError("u", 502, "x", Message(), io.BytesIO())]

    class Ok:
        headers = Message()
        def read(self): return b"{}"
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def urlopen(req, timeout=None):
        if answers:
            raise answers.pop(0)
        return Ok()

    monkeypatch.setattr(http.urllib.request, "urlopen", urlopen)
    for _ in range(2):
        with pytest.raises(urllib.error.HTTPError):
            http.fetch(SPARQL)
    http.fetch(SPARQL)  # Erfolg: Zähler zurück
    breaker.failure(SPARQL)
    breaker.failure(SPARQL)
    breaker.check(SPARQL)  # noch nicht gesperrt


def test_other_hosts_have_no_breaker():
    for _ in range(10):
        breaker.failure("https://api.discogs.com/x")
    breaker.check("https://api.discogs.com/x")


def test_stop_request_cancels_requests_and_waiting(monkeypatch):
    monkeypatch.setattr(http.urllib.request, "urlopen", lambda req, timeout=None: pytest.fail("keine Anfrage nach Abbruch"))
    cancel.request_stop()
    with pytest.raises(cancel.Cancelled):
        http.fetch(SPARQL)
    with pytest.raises(cancel.Cancelled):
        cancel.sleep(60)


def test_waiting_for_busy_host_ends_on_stop(monkeypatch):
    monkeypatch.setitem(rate_limit.HOST_MAX_PARALLEL, "query.wikidata.org", 1)
    result = []
    with rate_limit.slot(SPARQL):  # ein anderer Worker hält den einzigen Platz
        thread = threading.Thread(target=lambda: result.append(_try_slot()))
        thread.start()
        time.sleep(0.1)
        cancel.request_stop()
        thread.join(timeout=2)
    assert result == ["cancelled"]


def _try_slot():
    try:
        with rate_limit.slot(SPARQL):
            return "got slot"
    except cancel.Cancelled:
        return "cancelled"


def test_entry_deadline(monkeypatch):
    with cancel.entry_deadline(0.01):
        time.sleep(0.02)
        with pytest.raises(cancel.Cancelled):
            cancel.check()
    cancel.check()  # außerhalb des Eintrags wieder frei


def test_worker_entry_gets_deadline(monkeypatch):
    monkeypatch.setattr(workers, "ENTRY_DEADLINE_SECONDS", 0.01)
    seen = []

    def work(item):
        time.sleep(0.02)
        try:
            cancel.check()
            seen.append("ok")
        except cancel.Cancelled:
            seen.append("cancelled")

    with Phase("test", total=2) as phase:
        workers.run_parallel(phase, [1, 2], work=work, label=str, count=2)
    assert seen == ["cancelled", "cancelled"]


def test_phase_start_clears_stop():
    cancel.request_stop()
    with Phase("neu", total=0):
        cancel.check()
