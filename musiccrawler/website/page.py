"""
Rendert eine komplette HTML-Seite (Kopf, Suchleiste, Album-Kacheln, Navigation, Skript).

Das JavaScript der Seite liegt lesbar in page_script.js und wird beim Rendern eingefügt.
"""

import html
import logging
from pathlib import Path
from typing import Any, Dict, List

from ..core.album_log import AlbumLogStore
from ..covers.finder import find_cover_file
from ..covers.paths import ORIGINALS_DIR, THUMBS_DIR
from .album_card import cover_html, render_album_card
from .navigation import build_nav_html
from .page_plan import PageSpec

log = logging.getLogger(__name__)

PAGE_SCRIPT = (Path(__file__).parent / "page_script.js").read_text(encoding="utf-8")

# Sortierschlüssel aus config.json -> Sortierkriterium im JavaScript
JS_SORT_CRITERIA = {
    "rating": "rating",
    "artist": "artist",
    "addeddate": "added",
    "lastplayeddate": "played",
    "releaseyear": "year",
}


def _controls_row(show_release_year_sort: bool) -> str:
    """Suchfeld, Sortier-Buttons und Filter-Buttons."""
    year_button_html = (
        '            <button class="sort-button" onclick="sortPosters(\'year\', this)">Jahr</button>\n'
        if show_release_year_sort else ''
    )

    sort_ui = f"""
    <div class="sort-controls">
        <div class="sort-group">
            <!--<button class="sort-button" onclick="sortPosters('year', this)">Jahr</button>
            <button class="sort-button" onclick="sortPosters('artist', this)">Artist</button>-->
            <button class="sort-button" onclick="sortPosters('rating', this)">Bewertung</button>
            <button class="sort-button" onclick="sortPosters('added', this)">Hinzugefügt</button>
            <button class="sort-button" onclick="sortPosters('played', this)">Gehört</button>
{year_button_html}        </div>
        <div class="filter-group">
            <button class="filter-button" data-filter="tino" onclick="toggleFilter('tino', this)">Tino</button>
            <button class="filter-button" data-filter="wire" onclick="toggleFilter('wire', this)">Wire</button>
        </div>
    </div>
"""

    controls_row = f"""
    <div class="controls-row">
        <div class="search-container">
            <input type="text" id="myInput" onkeyup="searchPosters()" placeholder="Search & Filter Records ..">
            <span class="clear-icon" onclick="clearSearch()" title="Clear">✖</span>
        </div>
{sort_ui}
    </div>
"""
    return controls_row


def _header(page_title: str, nav_html_top: str, controls_row: str) -> str:
    header = f"""<!DOCTYPE html>
<html lang="de">
<head>
    <meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=yes">
    <meta http-equiv="Content-Type" content="text/html; charset=utf-8">
    <link rel="icon" type="image/ico" href="../fav.ico">
    <link rel="stylesheet" href="style-music.css">
    <title>{html.escape(page_title)}</title>
</head>
<body>
{nav_html_top}
{controls_row}
"""
    return header


def _footer(nav_html_bottom: str, initial_sort: str, initial_sort_direction: str) -> str:
    js_criteria = JS_SORT_CRITERIA.get(initial_sort.lower().strip(), "rating")
    js_direction = -1 if initial_sort_direction.lower() == "desc" else 1
    script = PAGE_SCRIPT.replace("__SORT_CRITERIA__", js_criteria).replace("__SORT_DIRECTION__", str(js_direction))
    footer = f"""
    </div> <!-- .poster-wall -->
{nav_html_bottom}
    <button class="scroll-top-btn" onclick="window.scrollTo({{top: 0, behavior: 'smooth'}})">↑</button>
    <script>
{script}    </script>
</body>
</html>
"""
    return footer


def render_page(
    spec: PageSpec,
    menu_links: List[Dict[str, str]],
    config: Dict[str, Any],
    album_log: AlbumLogStore,
    output_dir: Path,
) -> List[Dict[str, Any]]:
    """
    Schreibt die Seite nach output_dir/spec.filename.
    Gibt die Alben zurück, für die noch kein Cover vorhanden ist.
    """
    rating_messages = config.get("ratingHoverMesseges") or config.get("ratings") or {}
    custom_replacements = config.get("characterReplacements") or {}
    naming_config = config.get("naming") or {}

    cards: List[str] = []
    missing_covers: List[Dict[str, Any]] = []
    for album in spec.records:
        entry = album_log.year(album["releaseYear"]).get(album["log_key"], {})
        links = entry.get("links", {})

        cover_path, cover_found = find_cover_file(
            display_artist=album["display_artist"],
            raw_artist=album["artist"],
            album=album["title"],
            release_year=album["releaseYear"],
            thumb_dir=THUMBS_DIR,
            org_dir=ORIGINALS_DIR,
            naming_config=naming_config,
            custom_replacements=custom_replacements,
        )
        if not (cover_found and cover_path):
            missing_covers.append({**album, "album_link": (links.get("ALBUM_LINK") or "").strip()})

        cards.append(
            render_album_card(
                album,
                links=links,
                wiki_url=entry.get("wikipedia", ""),
                img_html=cover_html(album["title"], cover_path, cover_found),
                rating_tooltip=rating_messages.get(str(album["rating_int"]), ""),
                show_date_label=spec.show_date_label,
            )
        )

    page_html = (
        _header(spec.title, build_nav_html(spec.nav_items, menu_links, is_footer=False), _controls_row(spec.show_release_year_sort))
        + '    <div class="poster-wall">\n'
        + "\n".join(cards)
        + "\n"
        + _footer(build_nav_html(spec.nav_items, menu_links, is_footer=True), spec.initial_sort, spec.initial_sort_direction)
    )

    output_path = output_dir / spec.filename
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(page_html, encoding="utf-8")
    log.info("Seite generiert: %s (%d Alben)", output_path.name, len(cards))
    return missing_covers
