"""
Welche Seiten gebaut werden und welche Alben darauf stehen.

plan_pages() liefert eine Liste von PageSpec in der Reihenfolge, in der die
Seiten erzeugt werden: Jahre (höchstes zuerst), Dekaden (höchste zuerst),
dann die Sonderseiten. Die Album-Anreicherung arbeitet dieselbe Reihenfolge ab.
"""

import datetime
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from .navigation import get_nav_items_for_decade, get_nav_items_for_special, get_nav_items_for_year
from .records import (
    filter_by_decade,
    filter_by_year,
    filter_favorites,
    filter_owned,
    filter_samplers,
    filter_wishlist,
    sort_records,
)

Album = Dict[str, Any]


@dataclass
class PageSpec:
    """Eine zu erzeugende HTML-Seite."""

    page_type: str  # "year", "decade" oder "special"
    title: str
    filename: str
    records: List[Album]
    nav_items: List[Dict[str, str]]
    initial_sort: str
    initial_sort_direction: str
    show_release_year_sort: bool
    show_date_label: bool


@dataclass(frozen=True)
class SpecialPage:
    """Definition einer Sonderseite (config.json -> pages.<key>)."""

    key: str
    title: str
    filename: str
    select: Callable[[List[Album], Dict[str, Any], bool], List[Album]]
    include_hidden: bool = False


SPECIAL_PAGES = [
    SpecialPage("owned", "Meine Platten", "meine-platten.html", lambda albums, cfg, hidden: filter_owned(albums, include_hidden=hidden)),
    SpecialPage("favorites", "Meine Favoriten", "meine-favoriten.html", lambda albums, cfg, hidden: filter_favorites(albums, include_hidden=hidden)),
    SpecialPage(
        "samplers",
        "Meine Sampler",
        "meine-sampler.html",
        lambda albums, cfg, hidden: filter_samplers(albums, label_substring=cfg.get("label", "Wunderliche Tapes"), include_hidden=hidden),
        include_hidden=True,
    ),
    SpecialPage("wishlist", "Meine Wishlist", "meine-wishlist.html", lambda albums, cfg, hidden: filter_wishlist(albums, include_hidden=hidden)),
]


def collect_years(albums: List[Album]) -> List[int]:
    """Alle gültigen Erscheinungsjahre, aufsteigend."""
    years = {int(a["releaseYear"]) for a in albums if a["releaseYear"].isdigit() and len(a["releaseYear"]) == 4 and int(a["releaseYear"]) > 0}
    return sorted(years)


def collect_decades(years: List[int]) -> List[str]:
    """Dekaden wie '1970s', aufsteigend."""
    return sorted({f"{str(y)[:3]}0s" for y in years})


def build_menu_links(pages_cfg: Dict[str, Any], years: List[int], decades: List[str]) -> List[Dict[str, str]]:
    """Einträge des Hamburger-Menüs: Sonderseiten, Dekaden, Jahre."""
    links = []
    for page in SPECIAL_PAGES:
        cfg = pages_cfg.get(page.key, {})
        if cfg.get("enabled", True):
            links.append({"label": cfg.get("title", page.title), "url": cfg.get("filename", page.filename)})
    if pages_cfg.get("decades", {}).get("enabled", True):
        links += [{"label": dec, "url": f"{dec}.html"} for dec in decades]
    if pages_cfg.get("years", {}).get("enabled", True):
        links += [{"label": str(yr), "url": f"{yr}.html"} for yr in years]
    return links


def _year_pages(albums, pages_cfg, years, only_year) -> List[PageSpec]:
    years_cfg = pages_cfg.get("years", {})
    cur_year_cfg = pages_cfg.get("currentYear", {})
    current_calendar_year = datetime.date.today().year
    target_years = [int(only_year)] if only_year is not None else list(reversed(years))

    pages = []
    for year in target_years:
        is_current = year == current_calendar_year or year == 2026
        cfg = cur_year_cfg if is_current and cur_year_cfg.get("enabled", True) else years_cfg
        sort_key = cfg.get("sort", "addedDate" if is_current else "rating")
        sort_dir = cfg.get("sort_direction", "desc")
        records = filter_by_year(albums, year, include_hidden=cfg.get("include_hidden", False))
        pages.append(
            PageSpec(
                page_type="year",
                title=f"Records in {year}",
                filename=f"{year}.html",
                records=sort_records(records, sort_key=sort_key, sort_direction=sort_dir),
                nav_items=get_nav_items_for_year(year, years),
                initial_sort=sort_key,
                initial_sort_direction=sort_dir,
                show_release_year_sort=False,  # auf Jahres-Seiten nicht sinnvoll
                show_date_label=False,
            )
        )
    return pages


def _decade_pages(albums, pages_cfg, decades, only_decade) -> List[PageSpec]:
    cfg = pages_cfg.get("decades", {})
    min_rating = cfg.get("minimum_rating", 7)
    sort_key = cfg.get("sort", "rating")
    sort_dir = cfg.get("sort_direction", "desc")
    target_decades = [only_decade] if only_decade is not None else list(reversed(decades))

    pages = []
    for decade in target_decades:
        records = filter_by_decade(albums, decade, minimum_rating=min_rating, include_hidden=cfg.get("include_hidden", False))
        pages.append(
            PageSpec(
                page_type="decade",
                title=f"{decade} (Rating >= {min_rating})",
                filename=f"{decade}.html",
                records=sort_records(records, sort_key=sort_key, sort_direction=sort_dir),
                nav_items=get_nav_items_for_decade(decade, decades),
                initial_sort=sort_key,
                initial_sort_direction=sort_dir,
                show_release_year_sort=True,
                show_date_label=True,
            )
        )
    return pages


def _special_pages(albums, pages_cfg) -> List[PageSpec]:
    pages = []
    for page in SPECIAL_PAGES:
        cfg = pages_cfg.get(page.key, {})
        if not cfg.get("enabled", True):
            continue
        title = cfg.get("title", page.title)
        sort_key = cfg.get("sort", "releaseYear")
        sort_dir = cfg.get("sort_direction", "desc")
        records = page.select(albums, cfg, cfg.get("include_hidden", page.include_hidden))
        pages.append(
            PageSpec(
                page_type="special",
                title=title,
                filename=cfg.get("filename", page.filename),
                records=sort_records(records, sort_key=sort_key, sort_direction=sort_dir),
                nav_items=get_nav_items_for_special(title),
                initial_sort=sort_key,
                initial_sort_direction=sort_dir,
                show_release_year_sort=True,
                show_date_label=True,
            )
        )
    return pages


def plan_pages(
    albums: List[Album],
    pages_cfg: Dict[str, Any],
    only_year: Optional[str] = None,
    only_decade: Optional[str] = None,
    specials_only: bool = False,
) -> List[PageSpec]:
    """Alle zu erzeugenden Seiten in Erzeugungsreihenfolge."""
    years = collect_years(albums)
    decades = collect_decades(years)
    pages: List[PageSpec] = []

    if not specials_only and only_decade is None and (pages_cfg.get("years", {}).get("enabled", True) or only_year is not None):
        pages += _year_pages(albums, pages_cfg, years, only_year)
    if not specials_only and only_year is None and (pages_cfg.get("decades", {}).get("enabled", True) or only_decade is not None):
        pages += _decade_pages(albums, pages_cfg, decades, only_decade)
    if only_year is None and only_decade is None:
        pages += _special_pages(albums, pages_cfg)
    return pages


def albums_to_enrich(pages: List[PageSpec], order: str = "pages") -> List[tuple]:
    """
    Alle Alben der Seiten, jedes nur einmal, als (Album, steht_auf_jahres_seite).

    order: "pages"      in Seitenreihenfolge (Jahre absteigend, innerhalb nach Seiten-Sortierung)
           "addedDate"  zuletzt hinzugefügte Alben zuerst
    """
    seen: Dict[int, int] = {}
    result: List[list] = []
    for page in pages:
        for album in page.records:
            index = seen.get(id(album))
            if index is None:
                seen[id(album)] = len(result)
                result.append([album, page.page_type == "year"])
            elif page.page_type == "year":
                result[index][1] = True
    if order == "addedDate":
        result.sort(key=lambda item: item[0]["addedDate"], reverse=True)
    return [tuple(item) for item in result]
