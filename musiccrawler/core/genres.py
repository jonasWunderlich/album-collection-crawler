"""
Genre oder Style? Als Genre gelten nur die 15 Hauptgenres von Discogs, alles andere ist ein Style.

    sort_genres(["Rock", "pop", "Deutscher Indie"], ["Punk"])
        -> (["Rock", "Pop"], ["Punk", "Deutscher Indie"])

Schreibweisen werden auf die Discogs-Form gebracht ("hip-hop" -> "Hip Hop",
"folk, World, & Country" -> "Folk, World, & Country"). Kombinationen wie "Jazz/Pop"
werden in ihre Hauptgenres zerlegt, wenn jeder Teil eines ist.

Gebraucht beim Laden der Bibliothek (core/library.py), vom Crawler (enrich/topic_ids.py)
und vom Export (export/library.py, albumArtists.json, publisher.json).
"""

import re
from collections.abc import Iterable
from typing import Any

DISCOGS_GENRES = (
    "Blues",
    "Brass & Military",
    "Children's",
    "Classical",
    "Electronic",
    "Folk, World, & Country",
    "Funk / Soul",
    "Hip Hop",
    "Jazz",
    "Latin",
    "Non-Music",
    "Pop",
    "Reggae",
    "Rock",
    "Stage & Screen",
)


def _key(name: str) -> str:
    """Vergleichsschlüssel: nur Kleinbuchstaben und Ziffern ("Folk, World, & Country" -> "folkworldcountry")."""
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


_BY_KEY = {_key(g): g for g in DISCOGS_GENRES}


def main_genre(name: Any) -> str | None:
    """Discogs-Schreibweise des Hauptgenres, oder None, wenn der Name keins ist."""
    return _BY_KEY.get(_key(name))


def main_genres(name: Any) -> list[str]:
    """Hauptgenres hinter einem Wert: "rock" -> ["Rock"], "Jazz/Pop" -> ["Jazz", "Pop"], "Post-Punk" -> []."""
    genre = main_genre(name)
    if genre:
        return [genre]
    parts = [p for p in re.split(r"\s*/\s*", str(name or "")) if p.strip()]
    found = [main_genre(p) for p in parts]
    return [g for g in found if g] if len(parts) > 1 and all(found) else []


def _values(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if v and str(v).strip()]
    value = str(value or "").strip()
    if not value:
        return []
    if main_genre(value):  # "Folk, World, & Country" als Text nicht am Komma zerlegen
        return [value]
    return [v.strip() for v in value.split(",") if v.strip()]


def _add(target: list[str], value: str) -> None:
    if value and _key(value) not in {_key(v) for v in target}:
        target.append(value)


def sort_genres(genres: Any, styles: Any = None) -> tuple[list[str], list[str]]:
    """
    Teilt Genre- und Style-Werte neu auf: Hauptgenres nach genres (Discogs-Schreibweise),
    alles andere aus dem Genre-Feld hinten an die Styles. Doppelte fallen weg, die Reihenfolge bleibt.
    """
    clean_genres: list[str] = []
    clean_styles: list[str] = []
    for style in _values(styles):
        _add(clean_styles, style)
    for value in _values(genres):
        found = main_genres(value)
        for genre in found:
            _add(clean_genres, genre)
        if not found:
            _add(clean_styles, value)
    return clean_genres, clean_styles


def fix_album_genres(album: dict) -> bool:
    """Sortiert genre/style eines Albums (Rohdaten aus library.json) in place um. True, wenn sich etwas geändert hat."""
    if "genre" not in album and "style" not in album:
        return False
    genres, styles = sort_genres(album.get("genre"), album.get("style"))
    as_list = isinstance(album.get("genre"), list) or isinstance(album.get("style"), list)
    new_genre: Any = genres if as_list else ", ".join(genres)
    new_style: Any = styles if as_list else ", ".join(styles)
    changed = album.get("genre", new_genre) != new_genre or album.get("style", new_style) != new_style
    if changed:
        album["genre"] = new_genre
        album["style"] = new_style
    return changed


def fix_library_genres(albums: Iterable[dict]) -> int:
    """fix_album_genres für alle Alben; gibt zurück, wie viele sich geändert haben."""
    return sum(1 for album in albums if fix_album_genres(album))


def split_tags(names: Iterable[Any]) -> tuple[list[str], list[str]]:
    """Genres einer fremden Quelle (z. B. MusicBrainz): (Hauptgenres, Rest). Der Rest gehört zu den Tags."""
    genres: list[str] = []
    rest: list[str] = []
    for name in names:
        found = main_genres(name)
        for genre in found:
            _add(genres, genre)
        if not found and str(name or "").strip():
            _add(rest, str(name).strip())
    return genres, rest
