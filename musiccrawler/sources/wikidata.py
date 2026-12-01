"""Wikidata (https://www.wikidata.org/w/api.php): Wikipedia-Links und Fakten wie Gründungsjahr oder Bild."""

import logging
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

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


# ── Suche und Aussagen für Genres, Styles, Länder und Städte ─────────────

SPARQL = "https://query.wikidata.org/sparql"


def search(name: str, lang: str = "en", limit: int = 7) -> List[Dict[str, str]]:
    """Kandidaten für einen Namen: [{'id': 'Q...', 'label': ..., 'description': ...}]"""
    params = urllib.parse.urlencode(
        {"action": "wbsearchentities", "search": name, "language": lang, "uselang": lang, "type": "item", "limit": limit, "format": "json"}
    )
    return [
        {"id": r.get("id", ""), "label": r.get("label", ""), "description": r.get("description", "")}
        for r in fetch_json(f"{API}?{params}", timeout=10).get("search", [])
        if r.get("id")
    ]


def find_by_property(prop: str, value: str) -> str:
    """Eintrag mit einer bestimmten Aussage, z. B. ('P297', 'GB') -> 'Q145'. '' wenn es nicht genau einen gibt."""
    params = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": f'haswbstatement:"{prop}={value}"', "srlimit": 2, "format": "json"})
    hits = [h.get("title", "") for h in fetch_json(f"{API}?{params}", timeout=10).get("query", {}).get("search", [])]
    return hits[0] if len(hits) == 1 else ""


def fetch_entities(ids: List[str], props: str = "claims|labels|descriptions|sitelinks/urls") -> Dict[str, Dict[str, Any]]:
    """Mehrere Einträge auf einmal (höchstens 50 pro Abfrage)."""
    result: Dict[str, Dict[str, Any]] = {}
    ids = [i for i in dict.fromkeys(ids) if i]
    for start in range(0, len(ids), 50):
        params = urllib.parse.urlencode(
            {"action": "wbgetentities", "ids": "|".join(ids[start : start + 50]), "props": props, "languages": "en|de", "format": "json"}
        )
        result.update(fetch_json(f"{API}?{params}", timeout=15).get("entities", {}))
    return result


def claim_ids(entity: Dict[str, Any], prop: str) -> List[str]:
    """QIDs einer Aussage, z. B. claim_ids(post_punk, 'P279') -> ['Q3071', ...]"""
    result = []
    for claim in entity.get("claims", {}).get(prop, []):
        value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(value, dict) and value.get("id"):
            result.append(value["id"])
    return result


def claim_value(entity: Dict[str, Any], prop: str) -> str:
    """Erster einfacher Wert einer Aussage (Text, Datum)."""
    values = [v for v in (_claim_value(c) for c in entity.get("claims", {}).get(prop, [])) if v]
    return values[0] if values else ""


def coordinates(entity: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    """(Breite, Länge) aus P625."""
    for claim in entity.get("claims", {}).get("P625", []):
        value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(value, dict) and "latitude" in value:
            return round(float(value["latitude"]), 4), round(float(value["longitude"]), 4)
    return None


def labels(entity: Dict[str, Any]) -> Dict[str, str]:
    return {lang: v.get("value", "") for lang, v in entity.get("labels", {}).items() if v.get("value")}


def descriptions(entity: Dict[str, Any]) -> Dict[str, str]:
    return {lang: d.get("value", "") for lang, d in entity.get("descriptions", {}).items() if d.get("value")}


def commons_url(entity: Dict[str, Any], prop: str = "P18") -> str:
    value = claim_value(entity, prop)
    return COMMONS_FILE + urllib.parse.quote(value.replace(" ", "_")) if value else ""


def subclasses(entity_id: str, limit: int = 50) -> List[str]:
    """Einträge, die 'Unterklasse von' (P279) diesem sind, z. B. Untergenres."""
    query = f"SELECT ?item WHERE {{ ?item wdt:P279 wd:{entity_id} . }} LIMIT {limit}"
    params = urllib.parse.urlencode({"query": query, "format": "json"})
    data = fetch_json(f"{SPARQL}?{params}", headers={"Accept": "application/sparql-results+json"}, timeout=20)
    return [qid(b["item"]["value"]) for b in data.get("results", {}).get("bindings", []) if b.get("item", {}).get("value")]


def sparql(query: str) -> List[Dict[str, str]]:
    """Führt eine SPARQL-Abfrage aus: eine Zeile pro Ergebnis, {variable: wert}."""
    params = urllib.parse.urlencode({"query": query, "format": "json"})
    data = fetch_json(f"{SPARQL}?{params}", headers={"Accept": "application/sparql-results+json"}, timeout=30)
    return [{k: v.get("value", "") for k, v in row.items()} for row in data.get("results", {}).get("bindings", [])]


# Was einen Ort musikalisch ausmacht. {place} wird durch die QID ersetzt, Ergebnis nach Bekanntheit (Sitelinks)
SCENE_QUERIES = {
    # Bands und Musiker, die hier gegründet wurden bzw. herkommen
    "artists_city": "?item wdt:P740 wd:{place} . ?item wdt:P31/wdt:P279* wd:Q215380 .",
    "artists_country": "?item wdt:P495 wd:{place} . ?item wdt:P31/wdt:P279* wd:Q215380 .",
    # Genres und Szenen, die hier entstanden sind
    "genres_city": "?item wdt:P31/wdt:P279* wd:Q188451 . { ?item wdt:P276 wd:{place} } UNION { ?item wdt:P131 wd:{place} } UNION { ?item wdt:P495 wd:{place} }",
    "genres_country": "?item wdt:P31/wdt:P279* wd:Q188451 . ?item wdt:P495 wd:{place} .",
    # Plattenlabels mit Sitz hier
    "labels_city": "?item wdt:P31/wdt:P279* wd:Q18127 . ?item wdt:P159 wd:{place} .",
    "labels_country": "?item wdt:P31/wdt:P279* wd:Q18127 . ?item wdt:P17 wd:{place} .",
    # Konzertorte und Clubs
    "venues_city": "?item wdt:P31/wdt:P279* wd:Q8719053 . ?item wdt:P131 wd:{place} .",
}

# Konzertorte: Musikspielstätte, Nachtclub, Konzerthalle, Opernhaus, Arena
VENUE_CLASSES = ("Q8719053", "Q622425", "Q1060829", "Q153562", "Q641226")


def _point(wkt: str) -> Optional[Tuple[float, float]]:
    """'Point(-2.2426 53.4808)' -> (53.4808, -2.2426)"""
    match = re.match(r"\s*Point\(\s*([-\d.eE]+)\s+([-\d.eE]+)\s*\)", wkt or "")
    return (round(float(match.group(2)), 5), round(float(match.group(1)), 5)) if match else None


def venues(place_qid: str, limit: int = 80) -> List[Dict[str, Any]]:
    """
    Konzertorte in einem Ort (auch in Stadtteilen), nur mit Koordinaten, nach Bekanntheit:
    [{'id', 'label': {'en', 'de'}, 'lat', 'lon', 'opened': '1978', 'closed': '1997', 'sitelinks'}]
    "closed" ist leer, solange der Ort besteht.
    """
    classes = " ".join(f"wd:{c}" for c in VENUE_CLASSES)
    query = f"""
SELECT ?item ?en ?de ?coord ?opened ?closed ?links WHERE {{
  {{ SELECT DISTINCT ?item ?links WHERE {{
      VALUES ?class {{ {classes} }}
      ?item wdt:P31/wdt:P279* ?class .
      {{ ?item wdt:P131+ wd:{place_qid} }} UNION {{ ?item wdt:P276 wd:{place_qid} }}
      ?item wikibase:sitelinks ?links .
  }} ORDER BY DESC(?links) LIMIT {limit} }}
  ?item wdt:P625 ?coord .
  OPTIONAL {{ ?item wdt:P1619|wdt:P571 ?opened }}
  OPTIONAL {{ ?item wdt:P3999|wdt:P576 ?closed }}
  OPTIONAL {{ ?item rdfs:label ?en FILTER(LANG(?en) = "en") }}
  OPTIONAL {{ ?item rdfs:label ?de FILTER(LANG(?de) = "de") }}
}} ORDER BY DESC(?links)"""
    found: Dict[str, Dict[str, Any]] = {}
    for row in sparql(query):
        item_id = qid(row.get("item", ""))
        point = _point(row.get("coord", ""))
        if not item_id or not point:
            continue
        entry = found.setdefault(item_id, {"id": item_id, "label": {}, "lat": point[0], "lon": point[1], "opened": "", "closed": "",
                                           "sitelinks": int(row.get("links") or 0)})
        for lang in ("en", "de"):
            if row.get(lang):
                entry["label"].setdefault(lang, row[lang])
        for key in ("opened", "closed"):
            year = (row.get(key) or "")[:4]
            if year.isdigit() and (not entry[key] or year < entry[key]):
                entry[key] = year
    return [v for v in found.values() if v["label"]]


def scene(place_qid: str, query_name: str, limit: int = 15) -> List[Dict[str, Any]]:
    """Die bekanntesten Einträge einer SCENE_QUERIES-Abfrage: [{'id', 'label': {'en', 'de'}, 'sitelinks'}]"""
    where = SCENE_QUERIES[query_name].replace("{place}", place_qid)
    query = f"""
SELECT ?item ?en ?de ?links WHERE {{
  {{ SELECT DISTINCT ?item ?links WHERE {{ {where} ?item wikibase:sitelinks ?links . }} ORDER BY DESC(?links) LIMIT {limit} }}
  OPTIONAL {{ ?item rdfs:label ?en FILTER(LANG(?en) = "en") }}
  OPTIONAL {{ ?item rdfs:label ?de FILTER(LANG(?de) = "de") }}
}} ORDER BY DESC(?links)"""
    result = []
    for row in sparql(query):
        label = {lang: row[lang] for lang in ("en", "de") if row.get(lang)}
        if label:
            result.append({"id": qid(row.get("item", "")), "label": label, "sitelinks": int(row.get("links") or 0)})
    return result
