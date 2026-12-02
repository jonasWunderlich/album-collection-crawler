"""
Wikidata-Abfragen zu Orten (SPARQL): Musikszene eines Lands oder einer Stadt und Konzertorte mit Koordinaten.
Die allgemeinen Wikidata-Helfer (Suche, Entitäten, Claims) stehen in wikidata.py.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from .wikidata import qid, sparql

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


def _venue_filter(place_qid: str, center: Optional[Tuple[float, float]], radius_km: float) -> str:
    """
    Welche Einträge Konzertorte des Orts sind. Die Reihenfolge ist fest vorgegeben (optimizer "None"):
    erst die Konzertort-Klassen und ihre Unterklassen, dann deren Einträge (weltweit einige zehntausend),
    zuletzt der Ort. So bleibt die Abfrage für jede Stadt gleich günstig. Früher begann der Server
    teils beim Ort und ging alle Einträge durch, die (über Stadtteile) darin liegen: bei Großstädten
    hunderttausende, was in Timeouts endete.
    """
    classes = " ".join(f"wd:{c}" for c in VENUE_CLASSES)
    head = f"""      hint:Query hint:optimizer "None" .
      VALUES ?class {{ {classes} }}
      ?type wdt:P279* ?class .
      ?item wdt:P31 ?type ."""
    if center and None not in center:
        lat, lon = center
        return f"""{head}
      ?item wdt:P625 ?where .
      FILTER(geof:distance(?where, "Point({lon} {lat})"^^geo:wktLiteral) <= {radius_km})"""
    return f"""{head}
      {{ ?item wdt:P131+ wd:{place_qid} }} UNION {{ ?item wdt:P276 wd:{place_qid} }}"""


def venues(place_qid: str, center: Optional[Tuple[float, float]] = None, radius_km: float = 40,
           limit: int = 80) -> List[Dict[str, Any]]:
    """
    Konzertorte in einem Ort, nur mit Koordinaten, nach Bekanntheit:
    [{'id', 'label': {'en', 'de'}, 'lat', 'lon', 'opened': '1978', 'closed': '1997', 'sitelinks'}]
    "closed" ist leer, solange der Ort besteht.

    Mit center (lat, lon): alle Konzertorte im Umkreis von radius_km. Ohne: alle, die (auch über
    Stadtteile) im Ort liegen (P131) oder dort stehen (P276).
    """
    query = f"""
SELECT ?item ?en ?de ?coord ?opened ?closed ?links WHERE {{
  {{ SELECT DISTINCT ?item ?links WHERE {{
{_venue_filter(place_qid, center, radius_km)}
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
