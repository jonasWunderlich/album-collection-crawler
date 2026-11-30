"""Wikidata (https://www.wikidata.org/w/api.php): Verknüpfungen zu Wikipedia-Artikeln."""

import logging
from typing import Dict

from .http import fetch_json

log = logging.getLogger(__name__)

API = "https://www.wikidata.org/w/api.php"


def wikipedia_url(wikidata_url: str) -> str:
    """
    Gibt den Wikipedia-Artikel zu einem Wikidata-Eintrag zurück.
    Bevorzugt Englisch, sonst Deutsch. '' wenn es keinen Artikel gibt.
    """
    if not wikidata_url:
        return ""
    qid = wikidata_url.rstrip("/").split("/")[-1]
    try:
        data = fetch_json(f"{API}?action=wbgetentities&ids={qid}&props=sitelinks/urls&format=json", timeout=10)
    except Exception as exc:
        log.warning("Wikipedia-Link über Wikidata (%s) fehlgeschlagen: %s", wikidata_url, exc)
        return ""

    sitelinks = data.get("entities", {}).get(qid, {}).get("sitelinks", {})
    for wiki in ("enwiki", "dewiki"):
        if wiki in sitelinks:
            return sitelinks[wiki].get("url", "")
    return ""


def wikipedia_urls(wikidata_url: str, languages=("en", "de")) -> Dict[str, str]:
    """
    Alle Wikipedia-Artikel zu einem Wikidata-Eintrag in den gewünschten Sprachen,
    z. B. {"en": "https://en.wikipedia.org/wiki/...", "de": "..."}.
    """
    if not wikidata_url:
        return {}
    qid = wikidata_url.rstrip("/").split("/")[-1]
    data = fetch_json(f"{API}?action=wbgetentities&ids={qid}&props=sitelinks/urls&format=json", timeout=10)
    sitelinks = data.get("entities", {}).get(qid, {}).get("sitelinks", {})
    return {lang: sitelinks[f"{lang}wiki"]["url"] for lang in languages if sitelinks.get(f"{lang}wiki", {}).get("url")}
