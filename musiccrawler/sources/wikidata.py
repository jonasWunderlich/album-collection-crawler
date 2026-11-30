"""Wikidata (https://www.wikidata.org/w/api.php): Wikipedia-Links und Fakten wie Gründungsjahr oder Bild."""

import logging
import urllib.parse
from typing import Any, Dict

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
    entity_id = qid(wikidata_url)
    try:
        data = fetch_json(f"{API}?action=wbgetentities&ids={entity_id}&props=sitelinks/urls&format=json", timeout=10)
    except Exception as exc:
        log.warning("Wikipedia-Link über Wikidata (%s) fehlgeschlagen: %s", wikidata_url, exc)
        return ""

    sitelinks = data.get("entities", {}).get(entity_id, {}).get("sitelinks", {})
    for wiki in ("enwiki", "dewiki"):
        if wiki in sitelinks:
            return sitelinks[wiki].get("url", "")
    return ""


def qid(wikidata_url: str) -> str:
    """'https://www.wikidata.org/wiki/Q1' -> 'Q1'"""
    return (wikidata_url or "").rstrip("/").split("/")[-1]


def fetch_entity(entity_id: str, props: str = "claims|sitelinks/urls|descriptions") -> Dict[str, Any]:
    """Lädt einen Wikidata-Eintrag (Aussagen, Wikipedia-Links, Kurzbeschreibungen in en/de)."""
    params = urllib.parse.urlencode({"action": "wbgetentities", "ids": entity_id, "props": props, "languages": "en|de", "format": "json"})
    return fetch_json(f"{API}?{params}", timeout=10).get("entities", {}).get(entity_id, {})


def sitelink_urls(entity: Dict[str, Any], languages=("en", "de")) -> Dict[str, str]:
    """{'en': 'https://en.wikipedia.org/wiki/...', 'de': ...} für die gewünschten Sprachen."""
    sitelinks = entity.get("sitelinks", {})
    return {lang: sitelinks[f"{lang}wiki"]["url"] for lang in languages if sitelinks.get(f"{lang}wiki", {}).get("url")}


def wikipedia_urls(wikidata_url: str, languages=("en", "de")) -> Dict[str, str]:
    """
    Alle Wikipedia-Artikel zu einem Wikidata-Eintrag in den gewünschten Sprachen,
    z. B. {"en": "https://en.wikipedia.org/wiki/...", "de": "..."}.
    """
    if not wikidata_url:
        return {}
    return sitelink_urls(fetch_entity(qid(wikidata_url), props="sitelinks/urls"), languages)


# Aussagen, die für Künstler und Labels übernommen werden (Wikidata-Property -> Name)
FACT_PROPERTIES = {
    "P571": "inception",  # gegründet
    "P576": "dissolved",  # aufgelöst
    "P569": "born",
    "P570": "died",
    "P856": "website",
    "P18": "image",
    "P154": "logo",
}

COMMONS_FILE = "https://commons.wikimedia.org/wiki/Special:FilePath/"


def _claim_value(claim: Dict[str, Any]) -> str:
    value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
    if isinstance(value, dict) and "time" in value:  # '+1977-00-00T00:00:00Z', Genauigkeit 9=Jahr, 10=Monat, 11=Tag
        length = {9: 4, 10: 7}.get(value.get("precision"), 10)
        return value["time"].lstrip("+")[:length]
    return value if isinstance(value, str) else ""


def facts(entity: Dict[str, Any]) -> Dict[str, Any]:
    """
    Die wichtigsten Aussagen eines Eintrags, z. B.
    {'inception': '1977', 'dissolved': '1980', 'image': 'https://commons...', 'description': {'en': 'American punk band'}}
    """
    result: Dict[str, Any] = {}
    claims = entity.get("claims", {})
    for prop, name in FACT_PROPERTIES.items():
        values = [v for v in (_claim_value(c) for c in claims.get(prop, [])) if v]
        if values:
            value = values[0]
            if name in ("image", "logo"):
                value = COMMONS_FILE + urllib.parse.quote(value.replace(" ", "_"))
            result[name] = value
    descriptions = {lang: d.get("value", "") for lang, d in entity.get("descriptions", {}).items() if d.get("value")}
    if descriptions:
        result["description"] = descriptions
    return result
