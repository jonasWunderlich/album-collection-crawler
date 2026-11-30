"""
Deterministischer Ersatz für urllib.request.urlopen in Tests.

Beantwortet die Anfragen an Bandcamp, Discogs, MusicBrainz und Wikidata mit
festen Antworten, damit ein kompletter Lauf von generate_site.py ohne Netz
reproduzierbar ist. Jede Anfrage wird in CALLS protokolliert.
"""

import io
import json
import urllib.error
import urllib.parse
from email.message import Message
from typing import Any, Dict, List, Optional

CALLS: List[str] = []
_FAIL_ONCE = {"discogs-4444": True, "mb-bang": True}


class FakeResponse:
    def __init__(self, body: Any, headers: Optional[Dict[str, str]] = None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
        self._body = body.encode("utf-8") if isinstance(body, str) else body
        self.headers = Message()
        for key, value in (headers or {}).items():
            self.headers[key] = value

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _http_error(url: str, code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, f"HTTP {code}", Message(), io.BytesIO(b""))


def _bandcamp(req) -> FakeResponse:
    text = json.loads(req.data.decode("utf-8"))["search_text"]
    if text.startswith("Joy Division"):
        results = [{"item_url_path": "https://joydivision.bandcamp.com/album/unknown-pleasures?from=search"}]
    elif text.startswith("Björk Vulnicura"):
        results = [{"item_url_root": "https://bjork.bandcamp.com"}]
    else:
        results = []
    return FakeResponse({"auto": {"results": results}})


def _discogs(url: str) -> FakeResponse:
    release_id = url.rstrip("/").split("/")[-1]
    if release_id == "4444" and _FAIL_ONCE.pop("discogs-4444", False):
        raise _http_error(url, 429)
    if release_id == "1111":
        data = {
            "id": 1111, "master_id": 10, "master_url": "https://api.discogs.com/masters/10",
            "title": "Unknown Pleasures", "artists": [{"name": "Joy Division", "id": 1}],
            "labels": [{"name": "Factory", "id": 7}], "year": 1979, "country": "UK",
            "identifiers": [
                {"type": "Barcode", "value": "5 012345-678900"},
                {"type": "Cat#", "value": "FACT 10"},
            ],
            "genres": ["Rock"], "styles": ["Post-Punk"],
        }
        return FakeResponse(data, {"X-Discogs-Ratelimit-Remaining": "2"})
    if release_id == "4444":
        return FakeResponse({"id": 4444, "title": "Louden Up Now", "artists": [{"name": "!!!"}], "identifiers": []})
    raise _http_error(url, 404)


def _musicbrainz(url: str) -> FakeResponse:
    query = urllib.parse.unquote(url)
    if "/release/?query=barcode" in url:
        if "5012345678900" in query:
            return FakeResponse({"releases": [{"title": "Unknown Pleasures", "release-group": {"id": "rg-jd"}}]})
        return FakeResponse({"releases": []})
    if "/release-group/?query=" in url:
        if 'artist:"!!!"' in query and _FAIL_ONCE.pop("mb-bang", False):
            raise _http_error(url, 503)
        if 'artist:"The Fall"' in query:
            return FakeResponse({"release-groups": [{"id": "rg-fall"}]})
        return FakeResponse({"release-groups": []})
    if "/release-group/rg-jd" in url:
        return FakeResponse({
            "id": "rg-jd", "title": "Unknown Pleasures", "first-release-date": "1979-06-15",
            "relations": [{"type": "wikidata", "url": {"resource": "https://www.wikidata.org/wiki/Q1"}}],
        })
    if "/release-group/rg-fall" in url:
        return FakeResponse({"id": "rg-fall", "title": "Grotesque", "relations": []})
    raise _http_error(url, 404)


def _wikidata(url: str) -> FakeResponse:
    if "ids=Q1&" in url:
        links = {"enwiki": {"url": "https://en.wikipedia.org/wiki/Unknown_Pleasures"}}
        return FakeResponse({"entities": {"Q1": {"sitelinks": links}}})
    if "ids=Q5&" in url:
        links = {"dewiki": {"url": "https://de.wikipedia.org/wiki/Pink_Flag"}}
        return FakeResponse({"entities": {"Q5": {"sitelinks": links}}})
    return FakeResponse({"entities": {}})


def fake_urlopen(req, timeout=None, *args, **kwargs):
    url = req.full_url if hasattr(req, "full_url") else str(req)
    CALLS.append(url)
    if "bandcamp.com/api/bcsearch_public_api" in url:
        return _bandcamp(req)
    if "api.discogs.com/releases/" in url:
        return _discogs(url)
    if "musicbrainz.org/ws/2/" in url:
        return _musicbrainz(url)
    if "wikidata.org/w/api.php" in url:
        return _wikidata(url)
    raise _http_error(url, 404)
