"""
Wikidata-Abfragen zu Orten (SPARQL): Musikszene eines Lands oder einer Stadt.
Die allgemeinen Wikidata-Helfer (Suche, Entitäten, Claims) stehen in wikidata.py.
Konzertorte mit Koordinaten kommen aus OpenStreetMap (overpass.py); die Abfrage hier lief zu oft in Timeouts.
"""

from typing import Any, Dict, List

from .wikidata import qid, sparql

# Was einen Ort musikalisch ausmacht. {place} wird durch die QID ersetzt, Ergebnis nach Bekanntheit (Sitelinks).
# Die Reihenfolge ist fest (optimizer "None", siehe scene()): zuerst die kleinere Menge. Bei Städten sind das die
# Einträge des Orts, bei Ländern die Klasse und ihre Unterklassen; die Klasse prüft dann nur noch ihre Einträge.
# Sonst geht der Server z. B. alle Einträge mit Herkunftsland USA durch (Millionen, Filme usw.) und läuft in den Timeout.
SCENE_QUERIES = {
    # Bands und Musiker, die hier gegründet wurden bzw. herkommen
    "artists_city": "?item wdt:P740 wd:{place} . ?item wdt:P31/wdt:P279* wd:Q215380 .",
    "artists_country": "?type wdt:P279* wd:Q215380 . ?item wdt:P31 ?type . ?item wdt:P495 wd:{place} .",
    # Genres und Szenen, die hier entstanden sind
    "genres_city": "?type wdt:P279* wd:Q188451 . ?item wdt:P31 ?type . { ?item wdt:P276 wd:{place} } UNION { ?item wdt:P131 wd:{place} } UNION { ?item wdt:P495 wd:{place} }",
    "genres_country": "?type wdt:P279* wd:Q188451 . ?item wdt:P31 ?type . ?item wdt:P495 wd:{place} .",
    # Plattenlabels mit Sitz hier
    "labels_city": "?item wdt:P159 wd:{place} . ?item wdt:P31/wdt:P279* wd:Q18127 .",
    "labels_country": "?type wdt:P279* wd:Q18127 . ?item wdt:P31 ?type . ?item wdt:P17 wd:{place} .",
    # Konzertorte und Clubs
    "venues_city": "?type wdt:P279* wd:Q8719053 . ?item wdt:P31 ?type . ?item wdt:P131 wd:{place} .",
}

def scene(place_qid: str, query_name: str, limit: int = 15) -> List[Dict[str, Any]]:
    """Die bekanntesten Einträge einer SCENE_QUERIES-Abfrage: [{'id', 'label': {'en', 'de'}, 'sitelinks'}]"""
    where = SCENE_QUERIES[query_name].replace("{place}", place_qid)
    query = f"""
SELECT ?item ?en ?de ?links WHERE {{
  {{ SELECT DISTINCT ?item ?links WHERE {{
      hint:Query hint:optimizer "None" .
      {where}
      ?item wikibase:sitelinks ?links .
  }} ORDER BY DESC(?links) LIMIT {limit} }}
  OPTIONAL {{ ?item rdfs:label ?en FILTER(LANG(?en) = "en") }}
  OPTIONAL {{ ?item rdfs:label ?de FILTER(LANG(?de) = "de") }}
}} ORDER BY DESC(?links)"""
    result = []
    for row in sparql(query):
        label = {lang: row[lang] for lang in ("en", "de") if row.get(lang)}
        if label:
            result.append({"id": qid(row.get("item", "")), "label": label, "sitelinks": int(row.get("links") or 0)})
    return result
