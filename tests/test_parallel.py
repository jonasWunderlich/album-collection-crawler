"""Worker-Pool und gemeinsame Rate-Limits über mehrere Threads."""

import email.message
import logging
import io
import threading
import time
import urllib.error

import pytest

from musiccrawler.core import workers
from musiccrawler.core.run_control import Phase
from musiccrawler.core.workers import run_parallel
from musiccrawler.sources import http, rate_limit


@pytest.fixture(autouse=True)
def fresh_limits(monkeypatch):
    monkeypatch.setattr(rate_limit, "_next_slot", {})
    monkeypatch.setattr(rate_limit, "_paused_until", {})
    monkeypatch.setattr(rate_limit, "_slots", {})


class FakeResponse:
    def __init__(self, body=b"{}", headers=None):
        self.body, self.headers = body, headers or {}

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_rate_limit_is_shared_between_threads(monkeypatch):
    monkeypatch.setitem(rate_limit.HOST_MIN_INTERVAL, "slow.example", 0.1)
    monkeypatch.setitem(rate_limit.HOST_MAX_PARALLEL, "slow.example", 4)
    starts = []
    monkeypatch.setattr(http.urllib.request, "urlopen", lambda req, timeout: starts.append(time.monotonic()) or FakeResponse())
    threads = [threading.Thread(target=http.fetch, args=("https://slow.example/x",)) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    starts.sort()
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    assert len(starts) == 5 and min(gaps) >= 0.09  # nie schneller als das Limit, auch mit 5 Threads


def test_max_parallel_per_host(monkeypatch):
    monkeypatch.setitem(rate_limit.HOST_MAX_PARALLEL, "one.example", 1)
    active, peak, lock = [0], [0], threading.Lock()

    def urlopen(req, timeout):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.03)
        with lock:
            active[0] -= 1
        return FakeResponse()

    monkeypatch.setattr(http.urllib.request, "urlopen", urlopen)
    threads = [threading.Thread(target=http.fetch, args=("https://api.one.example/x",)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == 1


def _http_error(url, code, headers):
    msg = email.message.Message()
    for k, v in headers.items():
        msg[k] = v
    return urllib.error.HTTPError(url, code, "Too Many Requests", msg, io.BytesIO(b""))


def test_429_pauses_host_with_retry_after(monkeypatch):
    calls, pauses = [], []
    monkeypatch.setattr(rate_limit, "pause_host", lambda url, seconds, reason="": pauses.append(seconds))

    def urlopen(req, timeout):
        calls.append(req.full_url)
        if len(calls) == 1:
            raise _http_error(req.full_url, 429, {"Retry-After": "7"})
        return FakeResponse(b'{"ok": true}')

    monkeypatch.setattr(http.urllib.request, "urlopen", urlopen)
    assert http.fetch_json("https://api.discogs.com/x") == {"ok": True}  # ohne eigene RetryPolicy
    assert pauses == [8.0] and len(calls) == 2


def test_429_gives_up_after_throttle_attempts(monkeypatch):
    monkeypatch.setattr(rate_limit, "pause_host", lambda *a, **k: None)
    calls = []
    monkeypatch.setattr(http.urllib.request, "urlopen", lambda req, timeout: calls.append(1) or (_ for _ in ()).throw(_http_error(req.full_url, 429, {})))
    with pytest.raises(urllib.error.HTTPError):
        http.fetch("https://x.example/")
    assert len(calls) == rate_limit.THROTTLE_ATTEMPTS + 1


def test_503_without_retry_after_is_not_throttled(monkeypatch):
    monkeypatch.setattr(rate_limit, "pause_host", lambda *a, **k: pytest.fail("keine Pause"))
    monkeypatch.setattr(http.urllib.request, "urlopen", lambda req, timeout: (_ for _ in ()).throw(_http_error(req.full_url, 503, {})))
    with pytest.raises(urllib.error.HTTPError):
        http.fetch("https://bandcamp.com/x")


def test_discogs_quota_header_pauses(monkeypatch):
    pauses = []
    monkeypatch.setattr(rate_limit, "pause_host", lambda url, seconds, reason="": pauses.append(seconds))
    monkeypatch.setattr(http.urllib.request, "urlopen", lambda req, timeout: FakeResponse(headers={"X-Discogs-Ratelimit-Remaining": "1"}))
    http.fetch("https://api.discogs.com/releases/1")
    assert pauses == [30]


def test_pause_blocks_next_request(monkeypatch):
    rate_limit.pause_host("https://p.example/", 0.15)
    monkeypatch.setattr(http.urllib.request, "urlopen", lambda req, timeout: FakeResponse())
    start = time.monotonic()
    http.fetch("https://p.example/a")
    assert time.monotonic() - start >= 0.14


def test_run_parallel_results_in_main_thread():
    main = threading.current_thread()
    seen, threads = [], set()

    def work(n):
        threads.add(threading.current_thread().name)
        time.sleep(0.01)
        if n == 3:
            raise ValueError("kaputt")
        return n * 10

    def done(n, result):
        assert threading.current_thread() is main
        seen.append((n, result))

    with Phase("Test", total=8) as phase:
        run_parallel(phase, range(8), work, label=str, on_done=done, count=4)
    assert sorted(seen) == [(n, n * 10) for n in range(8) if n != 3]  # Fehler bei 3 stoppt die anderen nicht
    assert len(threads) > 1 and phase.done == 8


def test_run_parallel_stops_starting_after_skip():
    started = []

    def work(n):
        started.append(n)
        if n == 1:
            phase.skip_requested = True
        time.sleep(0.02)
        return n

    with Phase("Test", total=50) as phase:
        run_parallel(phase, range(50), work, label=str, count=2)
    assert len(started) < 10


def test_set_workers_bounds():
    old = workers.workers()
    try:
        assert workers.set_workers(0) == 1
        assert workers.set_workers(99) == workers.MAX_WORKERS
    finally:
        workers.set_workers(old)


def test_worker_prefix_and_slots():
    seen = []

    class Grab(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())

    handler = Grab()
    handler.addFilter(workers.WorkerPrefix())
    logger = logging.getLogger("test.worker")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        with Phase("Test", total=4) as phase:
            run_parallel(phase, range(4), lambda n: logger.info("arbeite %s", n), label=str, count=2)
            assert phase.worker_count == 2
        logger.info("außerhalb")
    finally:
        logger.removeHandler(handler)
    assert all(m.startswith(("[1] ", "[2] ")) for m in seen[:-1]) and seen[-1] == "außerhalb"


def test_plain_reason(monkeypatch):
    from musiccrawler.core import console
    monkeypatch.setenv("MUSICCRAWLER_PLAIN", "1")
    assert "MUSICCRAWLER_PLAIN" in console.plain_reason()
    monkeypatch.delenv("MUSICCRAWLER_PLAIN")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("MUSICCRAWLER_FANCY", "1")
    assert console.plain_reason() == ""  # rich ist installiert, erzwungen
