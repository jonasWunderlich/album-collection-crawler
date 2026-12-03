"""
Welche Genres und Styles es in der Sammlung wirklich gibt, und wie sie dort geschrieben werden.

Fremde Quellen (MusicBrainz, Wikidata, Discogs-Abfragen, ...) liefern Genres und Styles, die in library.json
gar nicht vorkommen oder anders geschrieben sind ("Post Punk", "hip-hop"). Verlinkt werden dürfen in den
Exporten nur Werte aus diesem Pool, in der Schreibweise der Sammlung:

    pool = GenrePool.from_albums(albums)
    pool.match("post punk")      -> ("style", "Post-Punk")
    pool.match("Hip-Hop")        -> ("genre", "Hip Hop")    nur wenn Hip Hop in der Sammlung vorkommt
    pool.match("Shoegaze")       -> None                     kein Album hat diesen Style
    pool.sort(["rock", "post punk", "dream pop"])
                                 -> (["Rock"], ["Post-Punk"], ["dream pop"])   (Genres, Styles, nicht verifiziert)

Verglichen wird ohne Groß-/Kleinschreibung, Akzente, Leer- und Satzzeichen; "&", "+" und "'n'" zählen als
"and", ein angehängtes "music"/"Musik" wird ignoriert ("electronic music" -> Electronic). Genres sind dabei
immer nur die 15 Discogs-Hauptgenres (core/genres.py), auch wenn eine Quelle etwas anderes Genre nennt.
"""

import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .genres import main_genres, sort_genres

_SUFFIXES = ("music", "musik")


def pool_key(name: Any) -> str:
    """Vergleichsschlüssel: "Post Punk", "post-punk" und "Post-Punk" -> "postpunk", "Drum & Bass" -> "drumandbass"."""
    text = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"\s*(?:&|\+|\band\b|\bund\b|'n'|\bn\b|'n\b|\bn')\s*", " and ", text)
    return re.sub(r"[^a-z0-9]", "", text)


def _keys(name: Any) -> List[str]:
    """Schlüssel des Namens, dazu ohne angehängtes "music" ("electronic music" -> "electronicmusic", "electronic")."""
    key = pool_key(name)
    keys = [key] if key else []
    for suffix in _SUFFIXES:
        if key.endswith(suffix) and len(key) > len(suffix):
            keys.append(key[: -len(suffix)])
    return keys


def _spellings(counts: Dict[str, Counter]) -> Dict[str, str]:
    """Pro Schlüssel die häufigste Schreibweise der Sammlung."""
    return {key: spellings.most_common(1)[0][0] for key, spellings in counts.items()}


class GenrePool:
    """Genres und Styles der Sammlung (library.json), zum Prüfen und Normalisieren fremder Werte."""

    def __init__(self, genres: Iterable[str] = (), styles: Iterable[str] = ()):
        counts: Dict[str, Dict[str, Counter]] = {"genre": defaultdict(Counter), "style": defaultdict(Counter)}
        for kind, names in (("genre", genres), ("style", styles)):
            for name in names:
                name = str(name or "").strip()
                if name and pool_key(name):
                    counts[kind][pool_key(name)][name] += 1
        self._genres = _spellings(counts["genre"])
        self._styles = _spellings(counts["style"])

    @classmethod
    def from_albums(cls, albums: Iterable[Dict[str, Any]]) -> "GenrePool":
        """Pool aus den Alben (roh oder normalisiert), Genre/Style sortiert wie in core/genres.py."""
        genres: List[str] = []
        styles: List[str] = []
        for album in albums:
            raw = album.get("raw") or album
            album_genres, album_styles = sort_genres(raw.get("genre"), raw.get("style"))
            genres += album_genres
            styles += album_styles
        return cls(genres, styles)

    def __len__(self) -> int:
        return len(self._genres) + len(self._styles)

    def genre(self, name: Any) -> Optional[str]:
        """Schreibweise des Hauptgenres in der Sammlung, oder None (kein Hauptgenre oder nicht in der Sammlung)."""
        for genre in main_genres(name):
            found = self._genres.get(pool_key(genre))
            if found:
                return found
        return None

    def style(self, name: Any) -> Optional[str]:
        """Schreibweise des Styles in der Sammlung, oder None."""
        return next((self._styles[k] for k in _keys(name) if k in self._styles), None)

    def match(self, name: Any) -> Optional[Tuple[str, str]]:
        """("genre" | "style", Schreibweise der Sammlung) oder None, wenn der Wert nicht im Pool ist."""
        if main_genres(name):  # ein Hauptgenre ist nie ein Style, auch wenn es in der Sammlung fehlt
            genre = self.genre(name)
            return ("genre", genre) if genre else None
        for key in _keys(name):
            genre = self._genres.get(key)
            if genre:
                return "genre", genre
            if key in self._styles:
                return "style", self._styles[key]
        return None

    def sort(self, names: Iterable[Any]) -> Tuple[List[str], List[str], List[str]]:
        """Fremde Werte aufteilen: (Genres, Styles) in der Schreibweise der Sammlung, dazu der nicht verifizierte Rest."""
        genres: List[str] = []
        styles: List[str] = []
        rest: List[str] = []
        for name in names:
            text = str(name or "").strip()
            if not text:
                continue
            found = self.match(text)
            target, value = (genres if found[0] == "genre" else styles, found[1]) if found else (rest, text)
            if pool_key(value) not in {pool_key(v) for v in target}:
                target.append(value)
        return genres, styles, rest

    def verified(self, names: Iterable[Any]) -> Tuple[List[Dict[str, str]], List[str]]:
        """Fremde Werte als Links: ([{"type": "style", "name": "Post-Punk"}, ...], nicht verifizierte Namen)."""
        links: List[Dict[str, str]] = []
        rest: List[str] = []
        for name in names:
            text = str(name or "").strip()
            if not text:
                continue
            found = self.match(text)
            if not found:
                if text not in rest:
                    rest.append(text)
            elif {"type": found[0], "name": found[1]} not in links:
                links.append({"type": found[0], "name": found[1]})
        return links, rest
