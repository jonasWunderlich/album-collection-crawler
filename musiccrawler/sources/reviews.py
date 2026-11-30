"""
Kritiken von Review-Seiten (Pitchfork, AllMusic, Musikexpress, ...).

Die Links kommen aus den MusicBrainz-Relationen eines Albums. Gelesen wird
zuerst das strukturierte schema.org-Review (ld+json), das viele Magazine
mitliefern; sonst der Fließtext im <article>-Element der Seite.
"""

import html as html_lib
import json
import re
import urllib.parse
from typing import Any, Dict, Iterable, List, Optional

from .http import fetch

# MusicBrainz-Relationstypen, hinter denen eine Kritik steht
REVIEW_RELATION_TYPES = ("review",)


def review_links(release_group: Dict[str, Any]) -> List[str]:
    """Alle Review-URLs aus den Relationen einer MusicBrainz-Release-Group."""
    links = []
    for rel in (release_group or {}).get("relations", []):
        url = (rel.get("url") or {}).get("resource", "")
        if rel.get("type") in REVIEW_RELATION_TYPES and url and url not in links:
            links.append(url)
    return links


def source_name(url: str) -> str:
    """'https://pitchfork.com/reviews/...' -> 'pitchfork.com'"""
    host = urllib.parse.urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _iter_ld_json(page: str) -> Iterable[Dict[str, Any]]:
    for block in re.findall(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', page, re.DOTALL):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
        for item in items:
            if isinstance(item, dict):
                yield item


def _clean(text: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", text, flags=re.DOTALL)
    text = re.sub(r"<br\s*/?>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"[ \t]+", " ", html_lib.unescape(text)).strip()


def _author(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(filter(None, (_author(v) for v in value)))
    if isinstance(value, dict):
        return value.get("name", "")
    return str(value or "")


def _article_text(page: str) -> str:
    """Alle Absätze innerhalb von <article> (Fallback, wenn kein reviewBody vorhanden ist)."""
    article = re.search(r"<article[^>]*>(.*?)</article>", page, re.DOTALL)
    paragraphs = re.findall(r"<p[^>]*>(.*?)</p>", article.group(1) if article else page, re.DOTALL)
    texts = [_clean(p) for p in paragraphs]
    return "\n\n".join(t for t in texts if len(t) > 40)


def parse_review_page(page: str, url: str) -> Optional[Dict[str, Any]]:
    """Liest Autor, Datum, Wertung, Titel und Text einer Review-Seite."""
    review: Dict[str, Any] = {}
    for item in _iter_ld_json(page):
        types = item.get("@type")
        types = types if isinstance(types, list) else [types]
        if "Review" in types or item.get("reviewRating") or item.get("reviewBody"):
            review = item
            break

    rating = review.get("reviewRating") or {}
    text = _clean(review.get("reviewBody", "")) or _article_text(page)
    if not text:
        return None

    title_match = re.search(r'<meta property="og:title" content="([^"]*)"', page)
    return {
        "source": source_name(url),
        "url": url,
        "title": html_lib.unescape(review.get("name") or (title_match.group(1) if title_match else "")),
        "author": _author(review.get("author")),
        "date": review.get("datePublished", ""),
        "rating": rating.get("ratingValue", ""),
        "rating_max": rating.get("bestRating", ""),
        "text": text,
    }


def fetch_review(url: str) -> Optional[Dict[str, Any]]:
    """Lädt eine Review-Seite. None, wenn kein Text gefunden wurde."""
    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}
    page = fetch(url, headers=headers, timeout=15).body.decode("utf-8", errors="ignore")
    return parse_review_page(page, url)
