"""
Welche Alben ein Crawl-Lauf (generate_site.py) bearbeitet und in welcher Reihenfolge.

Die Auswahl stammt aus der früheren HTML-Website (dort eine Seite pro Gruppe) und wird über config.json -> pages gesteuert:
    years / currentYear  alle Alben eines Jahres (höchstes Jahr zuerst)
    decades              Alben eines Jahrzehnts ab minimum_rating
    owned, favorites, samplers, wishlist
                         Sonderauswahlen (eigene Platten, Favoriten, Sampler, Wunschliste)
Jede Gruppe hat include_hidden und eine Sortierung; select_albums() nimmt jedes Album einmal und merkt sich,
ob es über ein Jahr ausgewählt wurde (die Album-Phase behandelt diese Alben vollständiger).
"""

import datetime
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

Album = Dict[str, Any]

def filter_by_year(records: List[Dict[str, Any]], year: Any, include_hidden: bool = False) -> List[Dict[str, Any]]:
    """Filtert Alben nach einem bestimmten Erscheinungsjahr."""
    target_year = str(year).strip()
    return [
        r for r in records
        if r["releaseYear"] == target_year and (include_hidden or not r["hidden"])
    ]


def filter_by_decade(
    records: List[Dict[str, Any]],
    decade_str: str,
    minimum_rating: int = 7,
    include_hidden: bool = False
) -> List[Dict[str, Any]]:
    """Filtert Alben für ein Jahrzehnt (z.B. '2020s') mit Mindest-Rating."""
    prefix = decade_str[:3] if len(decade_str) >= 4 else ""
    return [
        r for r in records
        if len(r["releaseYear"]) == 4 and r["releaseYear"].startswith(prefix)
        and r["rating_int"] >= minimum_rating
        and (include_hidden or not r["hidden"])
    ]


def filter_owned(records: List[Dict[str, Any]], include_hidden: bool = False) -> List[Dict[str, Any]]:
    """Filtert Alben für 'Meine Platten' (owned == True)."""
    return [
        r for r in records
        if r["owned"] and (include_hidden or not r["hidden"])
    ]


def filter_favorites(records: List[Dict[str, Any]], include_hidden: bool = False) -> List[Dict[str, Any]]:
    """Filtert Alben für 'Meine Favoriten' (favorite == True)."""
    return [
        r for r in records
        if r["favorite"] and (include_hidden or not r["hidden"])
    ]


def filter_samplers(
    records: List[Dict[str, Any]],
    label_substring: str = "Wunderliche Tapes",
    include_hidden: bool = True
) -> List[Dict[str, Any]]:
    """Filtert Alben für 'Meine Sampler' (Label/Publisher enthält Substring, case-insensitive)."""
    needle = label_substring.lower()
    return [
        r for r in records
        if (needle in r["label"].lower() or any(needle in p.lower() for p in r["publisher"]))
        and (include_hidden or not r["hidden"])
    ]


def filter_wishlist(records: List[Dict[str, Any]], include_hidden: bool = False) -> List[Dict[str, Any]]:
    """Filtert Alben für 'Meine Wishlist' (wishlist == True)."""
    return [
        r for r in records
        if r["wishlist"] and (include_hidden or not r["hidden"])
    ]


def sort_records(
    records: List[Dict[str, Any]],
    sort_key: str = "rating",
    sort_direction: Optional[str] = None
) -> List[Dict[str, Any]]:
    """
    Sortiert die Liste von Alben nach dem angegebenen Kriterium.
    Kriterien:
      - 'rating': Nach Bewertung
      - 'addedDate' / 'added': Nach Hinzugefügt-Datum
      - 'lastPlayedDate': Nach Zuletzt gespielt-Datum
      - 'releaseYear' / 'year': Nach Erscheinungsjahr
      - 'artist': Nach Sortier-Künstler (erster albumArtist oder artist)
    """
    key = sort_key.lower().strip()
    direction = (sort_direction or "").lower().strip()

    if key == "rating":
        is_desc = direction != "asc"
        return sorted(
            records,
            key=lambda x: (
                -x["rating_int"] if is_desc else x["rating_int"],
                x["sort_artist"].lower(),
                x["title"].lower()
            )
        )

    if key in ["addeddate"]:
        is_desc = direction != "asc"
        return sorted(
            records,
            key=lambda x: x["addedDate"],
            reverse=is_desc
        )

    if key in ["lastplayeddate", "lastplayed"]:
        is_desc = direction != "asc"
        return sorted(
            records,
            key=lambda x: x["lastPlayedDate"],
            reverse=is_desc
        )

    if key in ["releaseyear", "year"]:
        is_desc = direction != "asc"
        def year_val(item):
            y = item["releaseYear"]
            return int(y) if str(y).isdigit() else 0

        return sorted(
            records,
            key=lambda x: (
                -year_val(x) if is_desc else year_val(x),
                x["sort_artist"].lower(),
                x["title"].lower()
            )
        )

    if key == "artist":
        is_desc = direction == "desc"
        return sorted(
            records,
            key=lambda x: (x["sort_artist"].lower(), x["title"].lower()),
            reverse=is_desc
        )

    # Fallback: unverändert zurückgeben
    return list(records)


@dataclass
class AlbumGroup:
    """Eine Auswahl (ein Jahr, ein Jahrzehnt oder eine Sonderauswahl), sortiert."""

    kind: str  # "year", "decade" oder "special"
    records: List[Album]


@dataclass(frozen=True)
class SpecialGroup:
    """Sonderauswahl (config.json -> pages.<key>)."""

    key: str
    select: Callable[[List[Album], Dict[str, Any], bool], List[Album]]
    include_hidden: bool = False


SPECIAL_GROUPS = [
    SpecialGroup("owned", lambda albums, cfg, hidden: filter_owned(albums, include_hidden=hidden)),
    SpecialGroup("favorites", lambda albums, cfg, hidden: filter_favorites(albums, include_hidden=hidden)),
    SpecialGroup(
        "samplers",
        lambda albums, cfg, hidden: filter_samplers(albums, label_substring=cfg.get("label", "Wunderliche Tapes"), include_hidden=hidden),
        include_hidden=True,
    ),
    SpecialGroup("wishlist", lambda albums, cfg, hidden: filter_wishlist(albums, include_hidden=hidden)),
]


def collect_years(albums: List[Album]) -> List[int]:
    """Alle gültigen Erscheinungsjahre, aufsteigend."""
    years = {int(a["releaseYear"]) for a in albums if a["releaseYear"].isdigit() and len(a["releaseYear"]) == 4 and int(a["releaseYear"]) > 0}
    return sorted(years)


def collect_decades(years: List[int]) -> List[str]:
    """Dekaden wie '1970s', aufsteigend."""
    return sorted({f"{str(y)[:3]}0s" for y in years})


def _year_groups(albums, pages_cfg, years, only_year) -> List[AlbumGroup]:
    years_cfg = pages_cfg.get("years", {})
    cur_year_cfg = pages_cfg.get("currentYear", {})
    current_calendar_year = datetime.date.today().year
    target_years = [int(only_year)] if only_year is not None else list(reversed(years))

    groups = []
    for year in target_years:
        is_current = year == current_calendar_year or year == 2026
        cfg = cur_year_cfg if is_current and cur_year_cfg.get("enabled", True) else years_cfg
        sort_key = cfg.get("sort", "addedDate" if is_current else "rating")
        records = filter_by_year(albums, year, include_hidden=cfg.get("include_hidden", False))
        groups.append(AlbumGroup("year", sort_records(records, sort_key=sort_key, sort_direction=cfg.get("sort_direction", "desc"))))
    return groups


def _decade_groups(albums, pages_cfg, decades, only_decade) -> List[AlbumGroup]:
    cfg = pages_cfg.get("decades", {})
    min_rating = cfg.get("minimum_rating", 7)
    target_decades = [only_decade] if only_decade is not None else list(reversed(decades))
    return [
        AlbumGroup("decade", sort_records(
            filter_by_decade(albums, decade, minimum_rating=min_rating, include_hidden=cfg.get("include_hidden", False)),
            sort_key=cfg.get("sort", "rating"), sort_direction=cfg.get("sort_direction", "desc")))
        for decade in target_decades
    ]


def _special_groups(albums, pages_cfg) -> List[AlbumGroup]:
    groups = []
    for special in SPECIAL_GROUPS:
        cfg = pages_cfg.get(special.key, {})
        if not cfg.get("enabled", True):
            continue
        records = special.select(albums, cfg, cfg.get("include_hidden", special.include_hidden))
        groups.append(AlbumGroup("special", sort_records(records, sort_key=cfg.get("sort", "releaseYear"),
                                                         sort_direction=cfg.get("sort_direction", "desc"))))
    return groups


def plan_groups(
    albums: List[Album],
    pages_cfg: Dict[str, Any],
    only_year: Optional[str] = None,
    only_decade: Optional[str] = None,
    specials_only: bool = False,
) -> List[AlbumGroup]:
    """Alle Auswahlgruppen: Jahre (höchstes zuerst), Jahrzehnte (höchstes zuerst), dann die Sonderauswahlen."""
    years = collect_years(albums)
    decades = collect_decades(years)
    groups: List[AlbumGroup] = []

    if not specials_only and only_decade is None and (pages_cfg.get("years", {}).get("enabled", True) or only_year is not None):
        groups += _year_groups(albums, pages_cfg, years, only_year)
    if not specials_only and only_year is None and (pages_cfg.get("decades", {}).get("enabled", True) or only_decade is not None):
        groups += _decade_groups(albums, pages_cfg, decades, only_decade)
    if only_year is None and only_decade is None:
        groups += _special_groups(albums, pages_cfg)
    return groups


def albums_to_enrich(groups: List[AlbumGroup], order: str = "pages") -> List[tuple]:
    """
    Alle Alben der Gruppen, jedes nur einmal, als (Album, über_ein_jahr_gewählt).

    order: "pages"      in Gruppenreihenfolge (Jahre absteigend, innerhalb nach Gruppen-Sortierung)
           "addedDate"  zuletzt hinzugefügte Alben zuerst
    """
    seen: Dict[int, int] = {}
    result: List[list] = []
    for group in groups:
        for album in group.records:
            index = seen.get(id(album))
            if index is None:
                seen[id(album)] = len(result)
                result.append([album, group.kind == "year"])
            elif group.kind == "year":
                result[index][1] = True
    if order == "addedDate":
        result.sort(key=lambda item: item[0]["addedDate"], reverse=True)
    return [tuple(item) for item in result]
