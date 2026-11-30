"""
Namen und Dateinamen.

Erzeugt aus Künstler- und Albumnamen saubere, dateisystemtaugliche Slugs
(z. B. für Cover-Dateien 'cover/1979/germs--gi.webp'). Sonderfälle stehen in
replacements.json, Standard-Ersetzungen weiter unten in DEFAULT_CHAR_REPLACEMENTS.
"""

import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, Optional

log = logging.getLogger(__name__)

REPLACEMENTS_FILE = Path("replacements.json")

# Fallback-Tabelle falls replacements.json nicht vorhanden ist
DEFAULT_CHAR_REPLACEMENTS: Dict[str, str] = {
    # Symbole
    "&": "and",
    "+": "plus",
    "@": "at",
    "%": "percent",
    "$": "s",
    "€": "eur",
    "=": "equals",
    "#": "number",

    # Deutsche Umlaute & Eszett
    "ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss",
    "Ä": "ae", "Ö": "oe", "Ü": "ue",

    # Ligaturen & Spezialbuchstaben
    "æ": "ae", "Æ": "ae",
    "œ": "oe", "Œ": "oe",
    "ø": "oe", "Ø": "oe",
    "ð": "d", "Ð": "d",
    "þ": "th", "Þ": "th",
    "ł": "l", "Ł": "l",
    "đ": "d", "Đ": "d",

    # Kyrillisch
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu",
    "я": "ya",
    "А": "a", "Б": "b", "В": "v", "Г": "g", "Д": "d", "Е": "e", "Ё": "yo", "Ж": "zh",
    "З": "z", "И": "i", "Й": "y", "К": "k", "Л": "l", "М": "m", "Н": "n", "О": "o",
    "П": "p", "Р": "r", "С": "s", "Т": "t", "У": "u", "Ф": "f", "Х": "kh", "Ц": "ts",
    "Ч": "ch", "Ш": "sh", "Щ": "shch", "Ъ": "", "Ы": "y", "Ь": "", "Э": "e", "Ю": "yu",
    "Я": "ya",
    "і": "i", "І": "i", "ї": "yi", "Ї": "yi", "є": "ye", "Є": "ye",

    # Griechisch
    "α": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "i", "θ": "th",
    "ι": "i", "κ": "k", "λ": "l", "μ": "m", "ν": "n", "ξ": "x", "ο": "o", "π": "p",
    "ρ": "r", "σ": "s", "ς": "s", "τ": "t", "υ": "y", "φ": "f", "χ": "ch", "ψ": "ps",
    "ω": "o",
    "Α": "a", "Β": "v", "Γ": "g", "Δ": "d", "Ε": "e", "Ζ": "z", "Η": "i", "Θ": "th",
    "Ι": "i", "Κ": "k", "Λ": "l", "Μ": "m", "Ν": "n", "Ξ": "x", "Ο": "o", "Π": "p",
    "Ρ": "r", "Σ": "s", "Τ": "t", "Υ": "y", "Φ": "f", "Χ": "ch", "Ψ": "ps", "Ω": "o"
}

_REPLACEMENTS_CACHE: Optional[Dict[str, Any]] = None


def load_replacements(path: Path = REPLACEMENTS_FILE) -> Dict[str, Any]:
    """Lädt die Ersetzungstabellen aus replacements.json mit In-Memory-Caching."""
    global _REPLACEMENTS_CACHE
    if _REPLACEMENTS_CACHE is not None:
        return _REPLACEMENTS_CACHE

    data: Dict[str, Any] = {
        "artists": {},
        "albums": {},
        "characters": dict(DEFAULT_CHAR_REPLACEMENTS)
    }

    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                data["artists"].update(loaded.get("artists", {}))
                data["albums"].update(loaded.get("albums", {}))
                data["characters"].update(loaded.get("characters", {}))
        except Exception as e:
            log.warning("Konnte %s nicht laden (%s). Verwende Standard-Ersetzungen.", path, e)

    _REPLACEMENTS_CACHE = data
    return _REPLACEMENTS_CACHE


def with_custom_replacements(
    replacements: Dict[str, Any],
    custom_replacements: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Gibt die Ersetzungstabellen zurück, ergänzt um zusätzliche Zeichen-Ersetzungen (ohne das Original zu ändern)."""
    if not custom_replacements:
        return replacements
    merged = {
        "artists": dict(replacements.get("artists", {})),
        "albums": dict(replacements.get("albums", {})),
        "characters": dict(replacements.get("characters", {})),
    }
    merged["characters"].update(custom_replacements)
    return merged


def sanitize_name(
    text: Any,
    is_artist: bool = False,
    is_album: bool = False,
    max_length: int = 80,
    space_replacement: str = "_",
    replacements_data: Optional[Dict[str, Any]] = None
) -> str:
    """
    Bereinigt einen Künstler- oder Albumnamen nach der neuen Benennungslogik:
    1. Prüfung exakter Band-/Albumnamen in der Ersetzungstabelle
    2. Ersetzung von Sonderzeichen/Symbolen/Umlauten/Alphabeten
    3. Unicode-NFKD-Zerlegung für verbleibende Akzente
    4. Ersetzung von Leerzeichen durch space_replacement (Standard: '_')
    5. Kürzung auf max_length
    6. Kleinbuchstaben
    """
    if not text:
        return "unknown"

    if isinstance(text, (list, tuple)):
        text = ", ".join(str(item).strip() for item in text if item)

    rep = replacements_data or load_replacements()
    artist_map = rep.get("artists", {})
    album_map = rep.get("albums", {})
    char_map = rep.get("characters", {})

    t = str(text).strip()

    # 1. Spezifische Künstlernamen / Albumnamen
    if is_artist:
        for k, v in artist_map.items():
            if k.strip().lower() == t.lower():
                return v[:max_length].strip(f"-{space_replacement}")

    if is_album:
        for k, v in album_map.items():
            if k.strip().lower() == t.lower():
                return v[:max_length].strip(f"-{space_replacement}")

    # 2. Zeichenersetzungen aus Tabelle
    for src, dst in char_map.items():
        if src in t:
            t = t.replace(src, dst)

    # 3. Unicode NFKD-Zerlegung für verbleibende diakritische Zeichen (Akzente etc.)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))

    # 4. Leerzeichen und unzulässige Zeichen durch space_replacement bzw. Bindestrich
    # Erlaube a-z, A-Z, 0-9 sowie Bindestriche und Unterstriche
    t = re.sub(r"[^a-zA-Z0-9_\-]+", space_replacement, t)

    # Mehrfache Unterstriche und Bindestriche normalisieren
    sep = re.escape(space_replacement)
    t = re.sub(rf"{sep}+", space_replacement, t)
    t = re.sub(r"-+", "-", t)

    # Ränder säubern und in Kleinbuchstaben
    t = t.strip(f"-{space_replacement}").lower()

    # 5. Auf Maximallänge kürzen
    if len(t) > max_length:
        t = t[:max_length].rstrip(f"-{space_replacement}")

    return t or "unknown"


def sanitize_filename(
    name: Any,
    custom_replacements: Optional[Dict[str, str]] = None,
    is_artist: bool = False,
    is_album: bool = False,
    max_length: int = 80,
    space_replacement: str = "_"
) -> str:
    """
    Allgemeine Sanitize-Funktion, kompatibel mit alten Aufrufen.
    """
    rep = with_custom_replacements(load_replacements(), custom_replacements)
    return sanitize_name(
        name,
        is_artist=is_artist,
        is_album=is_album,
        max_length=max_length,
        space_replacement=space_replacement,
        replacements_data=rep
    )


def get_cover_stem(
    artist: Any,
    album: Any,
    naming_config: Optional[Dict[str, Any]] = None,
    custom_replacements: Optional[Dict[str, str]] = None,
    replacements_data: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Erzeugt den kanonischen Cover-Dateinamen-Stamm (ohne Endung) im Format:
    '{artist_slug}--{album_slug}'
    unter Berücksichtigung von replacements.json und Konfiguration.
    """
    n_cfg = naming_config or {}
    max_artist = n_cfg.get("max_artist_length", 80)
    max_album = n_cfg.get("max_album_length", 80)
    space_char = n_cfg.get("space_replacement", "_")

    rep = with_custom_replacements(replacements_data or load_replacements(), custom_replacements)

    artist_slug = sanitize_name(
        artist,
        is_artist=True,
        max_length=max_artist,
        space_replacement=space_char,
        replacements_data=rep,
    )
    album_slug = sanitize_name(
        album,
        is_album=True,
        max_length=max_album,
        space_replacement=space_char,
        replacements_data=rep,
    )
    return f"{artist_slug}--{album_slug}"


def get_cover_filename(
    artist: Any,
    album: Any,
    extension: str = "webp",
    naming_config: Optional[Dict[str, Any]] = None,
    custom_replacements: Optional[Dict[str, str]] = None,
    replacements_data: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Erzeugt den vollständigen Cover-Dateinamen mit Dateiendung (z.B. 'artist--album.webp').
    """
    stem = get_cover_stem(
        artist=artist,
        album=album,
        naming_config=naming_config,
        custom_replacements=custom_replacements,
        replacements_data=replacements_data,
    )
    ext = extension.lstrip(".")
    return f"{stem}.{ext}" if ext else stem


def generate_cover_url(
    release_year: Any,
    artist: Any,
    album_title: Any,
    base_dir: str = "cover",
    extension: str = "webp",
    naming_config: Optional[Dict[str, Any]] = None,
    custom_replacements: Optional[Dict[str, str]] = None,
    replacements_data: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """
    Generiert den relativen Cover-Pfad / URL für eine Veröffentlichung
    (z.B. 'cover/1972/artist--album.webp').
    Gibt None zurück, falls release_year, artist oder album_title leer sind.
    """
    if not release_year or not artist or not album_title:
        return None

    clean_year = str(release_year).strip()
    if not clean_year or clean_year == "None":
        clean_year = "0000"

    filename = get_cover_filename(
        artist=artist,
        album=album_title,
        extension=extension,
        naming_config=naming_config,
        custom_replacements=custom_replacements,
        replacements_data=replacements_data,
    )

    clean_base = base_dir.strip("/")
    if clean_base:
        return f"{clean_base}/{clean_year}/{filename}"
    return f"{clean_year}/{filename}"
