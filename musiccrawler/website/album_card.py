"""HTML einer einzelnen Album-Kachel."""

import html
from typing import Any, Dict


def _flag(value: bool) -> int:
    return 1 if value else 0


def cover_html(title: str, cover_path: str, cover_found: bool) -> str:
    """Das Cover-Bild oder ein Platzhalter, wenn es (noch) keins gibt."""
    if cover_found and cover_path:
        return f'<img src="{cover_path}" alt="{html.escape(title)}" loading="lazy">'
    return '<div class="no-cover">NO COVER</div>'


def render_album_card(
    album: Dict[str, Any],
    links: Dict[str, str],
    wiki_url: str,
    img_html: str,
    rating_tooltip: str,
    show_date_label: bool,
) -> str:
    """
    Rendert die Kachel eines Albums.

    album:      normalisiertes Album (core.library)
    links:      links aus dem Album-Log (ALBUM_LINK, VIDEO_LINK, ...)
    wiki_url:   Wikipedia-Link aus dem Album-Log
    img_html:   Cover-HTML aus cover_html()
    """
    tag_date = album["releaseYear"]
    display_artist = album["display_artist"]
    sort_artist = album["sort_artist"]
    artist_raw = album["artist"]
    title = album["title"]
    rating_int = album["rating_int"]
    label = album["label"]
    country = album["country"]
    city = album["city"]
    genre = album["genre"]
    style = album["style"]
    hidden = _flag(album["hidden"])
    reissue = _flag(album["reissue"])
    own = _flag(album["owned"])
    fan = _flag(album["fan"])
    favorite = _flag(album["favorite"])
    tino = _flag(album["tino"])
    wire = _flag(album["wire"])
    added = album["addedDate"]
    played = album["lastPlayedDate"]
    search_text = album["search_text"]

    album_link = (links.get("ALBUM_LINK") or "").strip()
    video_link = album["video"] or links.get("VIDEO_LINK", "")

    rating_circle_html = (
        f'<div class="rating-circle" title="{html.escape(rating_tooltip)}">{rating_int}</div>'
        if rating_int > 0 else ''
    )
    video_icon_html = (
        f'<a href="{html.escape(video_link)}" target="_blank" class="video-icon" title="Watch Video"></a>'
        if video_link and video_link.startswith('http') else ''
    )
    wiki_icon_html = (
        f'<a href="{html.escape(wiki_url)}" target="_blank" class="wikipedia-icon" title="Wikipedia Article"></a>'
        if wiki_url and wiki_url.startswith('http') else ''
    )

    return f"""
        <div class="album-poster" 
             data-search="{html.escape(search_text)}" 
             data-hidden="{hidden}"
             data-artist="{html.escape(sort_artist)}"
             data-artist-raw="{html.escape(artist_raw)}"
             data-album="{html.escape(title)}"
             data-rating="{rating_int}"
             data-genre="{html.escape(genre)}"
             data-style="{html.escape(style)}"
             data-country="{html.escape(country)}"
             data-city="{html.escape(city)}"
             data-reissue="{reissue}"
             data-own="{own}"
             data-fan="{fan}"
             data-favorite="{favorite}"
             data-tino="{tino}"
             data-wire="{wire}"
             data-added="{html.escape(added)}"
             data-played="{html.escape(played)}"
             data-year="{html.escape(tag_date)}">
            {img_html}
            {f'<div class="vinyl-overlay" title="Owned (Vinyl)"></div>' if own else ''}
            <div class="top-left-icons">
                {video_icon_html}
                {wiki_icon_html}
            </div>
            <div class="top-right-icons">
                {rating_circle_html}
            </div>
            <div class="album-overlay">
                <div class="overlay-bookmarks">
                    {f'<div class="bookmark-tino" title="Tino\'s Tip"></div>' if tino else ''}
                    {f'<div class="bookmark-wire" title="The Wire"></div>' if wire else ''}
                </div>
                <div class="album-artist" title="{html.escape(display_artist)}">
                    <div class="album-artist" title="{html.escape(display_artist)}">{html.escape(display_artist)}</div>
                    {f'<span class="inline-icon" title="Fan/Favorite">❤️</span>' if (fan or favorite) else ''}
                </div>
                <div class="album-title" title="{html.escape(title)}">
                    {f'<a href="{html.escape(album_link)}" target="_blank">{html.escape(title)}</a>' if album_link and album_link != "not_found" else html.escape(title)}
                    {f'<span class="date-label">({html.escape(tag_date)})</span>' if show_date_label and tag_date else ''}
                    {f'<span class="inline-icon" title="Reissue">↻</span>' if reissue else ''}
                </div>
                <div class="album-label" title="{html.escape(label)}">{html.escape(label)}</div>
                <div class="album-meta">
                    <div class="location">
                        <div class="album-country" title="{html.escape(country)}">{html.escape(country)}</div>
                        <div class="album-city" title="{html.escape(city)}">{html.escape(city)}</div>
                    </div>
                    <div class="genre">
                        <div class="album-genre" title="{html.escape(genre)}">{html.escape(genre)}</div>
                        <div class="album-style" title="{html.escape(style)}">{html.escape(style)}</div>
                    </div>
                </div>
            </div>
        </div>"""
