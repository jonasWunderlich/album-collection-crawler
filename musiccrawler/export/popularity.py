"""
Popularität pro Album für die library.json: "popularity" von 0 bis 100.

Aus Daten, die schon in den Album-Logs und Album-Texten liegen:

    Discogs have + want       log10(1 + x) * 1.0     (wie viele den Release besitzen oder suchen)
    Discogs-Stimmen           log10(1 + x) * 0.5
    MusicBrainz-Stimmen       log10(1 + x) * 0.5     (Release-Group)
    Wikipedia-Artikel         + 0.5, dazu + 0.1 je Sprache
    Kritiken                  + 0.3 je gefundener Kritik

Die Summe wird zum Rang innerhalb der Bibliothek (Perzentil): 90 heißt "populärer als 90 % der Alben".
Alben ohne Discogs- und MusicBrainz-Daten bekommen null (unbekannt, nicht unpopulär).

Hinweis: Die Discogs-Werte gelten für den konkreten Release (die Pressung), nicht für das ganze Album.
"""

import bisect
import math
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.album_texts import DEFAULT_TEXTS_DIR, load_texts
from ..core.library import normalize_album
from .library import make_match_key

WEIGHTS = {"collection": 1.0, "discogsVotes": 0.5, "musicbrainzVotes": 0.5, "wikipedia": 0.5, "wikipediaLang": 0.1, "review": 0.3}


def _count(value: Any) -> int:
    try:
        return max(int(value or 0), 0)
    except (TypeError, ValueError):
        return 0


def _log(value: int) -> float:
    return math.log10(1 + value)


def raw_score(crawl_info: Dict[str, Any], texts: Dict[str, Any]) -> Optional[float]:
    """Ungewichtete Summe der Signale eines Albums; None, wenn weder Discogs- noch MusicBrainz-Daten vorliegen."""
    discogs = crawl_info.get("discogs")
    raw = (discogs.get("raw_data") or {}) if isinstance(discogs, dict) and not discogs.get("not_found") else {}
    musicbrainz = crawl_info.get("musicbrainz")
    musicbrainz = musicbrainz if isinstance(musicbrainz, dict) and not musicbrainz.get("not_found") else {}
    if not raw and not musicbrainz:
        return None

    community = raw.get("community") or {}
    wikipedia = texts.get("wikipedia") if isinstance(texts.get("wikipedia"), list) else []
    reviews = texts.get("reviews") if isinstance(texts.get("reviews"), list) else []
    has_wikipedia = bool(wikipedia) or bool(str(crawl_info.get("wikipedia") or "").startswith("http"))

    score = WEIGHTS["collection"] * _log(_count(community.get("have")) + _count(community.get("want")))
    score += WEIGHTS["discogsVotes"] * _log(_count((community.get("rating") or {}).get("count")))
    score += WEIGHTS["musicbrainzVotes"] * _log(_count((musicbrainz.get("rating") or {}).get("votes-count")))
    score += WEIGHTS["wikipedia"] * has_wikipedia + WEIGHTS["wikipediaLang"] * len(wikipedia)
    score += WEIGHTS["review"] * len(reviews)
    return score


def percentiles(scores: List[Optional[float]]) -> List[Optional[int]]:
    """Rang jedes Werts unter allen bekannten Werten, 0-100 (gleiche Werte, gleicher Rang)."""
    known = sorted(s for s in scores if s is not None)
    if not known:
        return [None] * len(scores)
    top = len(known) - 1
    if not top:
        return [None if s is None else 100 for s in scores]
    return [None if s is None else round(100 * bisect.bisect_left(known, s) / top) for s in scores]


def add_popularity(
    albums: List[Dict[str, Any]],
    crawl_lookup: Dict[str, Dict[str, Any]],
    texts_dir: Path = DEFAULT_TEXTS_DIR,
    texts_loader: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
) -> int:
    """Setzt "popularity" bei allen Alben. Gibt zurück, wie viele einen Wert bekommen haben."""
    loader = texts_loader or (lambda item: load_texts(normalize_album(item), texts_dir))
    scores = []
    for item in albums:
        key = make_match_key(item.get("albumArtist") or item.get("artist"), item.get("title") or item.get("album"))
        crawl_info = crawl_lookup.get(key) or {}
        scores.append(raw_score(crawl_info, loader(item) if crawl_info else {}))
    for item, value in zip(albums, percentiles(scores)):
        item["popularity"] = value
    return sum(1 for s in scores if s is not None)
