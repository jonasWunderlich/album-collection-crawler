import io
import time
import urllib.error
from email.message import Message

import pytest

from musiccrawler.sources import http


class Response:
    headers = Message()

    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)


def test_retries_on_configured_status(monkeypatch):
    answers = [urllib.error.HTTPError("u", 503, "x", Message(), io.BytesIO()), Response(b'{"ok": true}')]

    def urlopen(req, timeout=None):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(http.urllib.request, "urlopen", urlopen)
    policy = http.RetryPolicy(attempts=2, retry_status=lambda s: s == 503)
    assert http.fetch_json("https://example.org/x", retry=policy) == {"ok": True}


def test_does_not_retry_other_status(monkeypatch):
    calls = []

    def urlopen(req, timeout=None):
        calls.append(req.full_url)
        raise urllib.error.HTTPError("u", 404, "x", Message(), io.BytesIO())

    monkeypatch.setattr(http.urllib.request, "urlopen", urlopen)
    with pytest.raises(urllib.error.HTTPError):
        http.fetch("https://example.org/x", retry=http.RetryPolicy(attempts=3, retry_status=lambda s: s == 503))
    assert len(calls) == 1


def test_fetch_bytes_or_none_swallows_errors(monkeypatch):
    def urlopen(req, timeout=None):
        raise OSError("offline")

    monkeypatch.setattr(http.urllib.request, "urlopen", urlopen)
    assert http.fetch_bytes_or_none("https://example.org/cover.jpg") is None


def test_timeout_is_retried_with_growing_wait(monkeypatch):
    waits = []
    monkeypatch.setattr(http, "_wait", waits.append)
    answers = [TimeoutError("The read operation timed out"), TimeoutError("The read operation timed out"), Response(b'{"ok": true}')]

    def urlopen(req, timeout=None):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(http.urllib.request, "urlopen", urlopen)
    policy = http.RetryPolicy(attempts=3, error_wait=lambda attempt: 20 * 3**attempt)
    assert http.fetch_json("https://example.org/x", retry=policy) == {"ok": True}
    assert waits == [20, 60]
