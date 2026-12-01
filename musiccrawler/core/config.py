"""
Laden der config.json.

Alle Standardwerte stehen hier an einer Stelle. Werte aus der config.json
überschreiben sie; verschachtelte Abschnitte werden eine Ebene tief gemischt.
"""

import copy
import json
import logging
from pathlib import Path
from typing import Any, Dict

log = logging.getLogger(__name__)

DEFAULT_CONFIG: Dict[str, Any] = {
    "library_path": "lists/library.json",
    "website": {"enabled": True},  # HTML-Seiten in export/ bauen
    "workers": 4,  # so viele Alben/Künstler/Cover gleichzeitig; Limits pro Quelle gelten trotzdem (1 = nacheinander)
    "crawlOrder": "addedDate",  # Reihenfolge der Anreicherung: "addedDate" (neueste zuerst) oder "pages"
    "retryAfterDays": 45,  # erfolglose Suchen (Links, Cover, Texte, Künstler/Labels) erst nach so vielen Tagen wiederholen
    "albumTexts": {
        "enabled": True,
        "languages": ["en", "de"],
        "max_tracks": 40,
        "wikipedia": {"enabled": True, "full": False},
        "bandcamp": {"enabled": True, "full": False},
        "lyrics": {"enabled": False, "full": False},
        "reviews": {"enabled": True, "full": False},
    },
    "entities": {
        "enabled": True,
        "types": ["albumArtist", "publisher"],
        "languages": ["en", "de"],
        "max_images": 3,
        "max_albums": 200,
        "musicbrainz": {"enabled": True, "full": False},
        "discogs": {"enabled": True, "full": False},
        "wikidata": {"enabled": True, "full": False},
        "wikipedia": {"enabled": True, "full": False},
        "lastfm": {"enabled": True, "full": False},
        "bandcamp": {"enabled": True, "full": False},
        "images": {"enabled": True, "full": False},
    },
    "export": {  # export_enriched_library.py
        "resources_dir": "export/app",
        "library_file": "library.json",
        "years_file": "releaseYears.json",
        "cover_base_dir": "cover",
        "album_texts": {"enabled": True, "dir": "album-texts"},
        "album_artists": {"enabled": True, "file": "albumArtists.json"},
        "publishers": {"enabled": True, "file": "publisher.json"},
        "topics": {"enabled": True},
        "entities": {"enabled": True, "dir": "entities", "types": ["albumArtist", "publisher", "genre", "style", "country", "city"], "texts": "full", "images": True},
    },
    "characterReplacements": {},
    "naming": {
        "replacements_file": "replacements.json",
        "space_replacement": "_",
        "max_artist_length": 80,
        "max_album_length": 80,
    },
    "urlCrawler": {
        "musicbrainz": {"enabled": False, "missing_only": False, "full": False},
        "bandcamp": {"enabled": True, "missing_only": False},
    },
    "pages": {
        "currentYear": {"enabled": True, "include_hidden": False, "sort": "addedDate", "sort_direction": "desc"},
        "years": {"enabled": True, "include_hidden": False, "sort": "rating", "sort_direction": "desc"},
        "decades": {
            "enabled": True,
            "include_hidden": False,
            "minimum_rating": 7,
            "sort": "rating",
            "sort_direction": "desc",
        },
        "owned": {
            "enabled": True,
            "title": "Meine Platten",
            "filename": "meine-platten.html",
            "include_hidden": False,
            "sort": "releaseYear",
            "sort_direction": "desc",
        },
        "wishlist": {
            "enabled": True,
            "title": "Meine Wishlist",
            "filename": "meine-wishlist.html",
            "include_hidden": False,
            "sort": "releaseYear",
            "sort_direction": "desc",
        },
        "favorites": {
            "enabled": True,
            "title": "Meine Favoriten",
            "filename": "meine-favoriten.html",
            "include_hidden": False,
            "sort": "releaseYear",
            "sort_direction": "desc",
        },
        "samplers": {
            "enabled": True,
            "title": "Meine Sampler",
            "filename": "meine-sampler.html",
            "label": "Wunderliche Tapes",
            "include_hidden": True,
            "sort": "releaseYear",
            "sort_direction": "desc",
        },
    },
    "ratingHoverMesseges": {
        "1": "It hurts",
        "2": "There is more music in my farts",
        "3": "I feel sleepy",
        "4": "okay",
        "5": "good",
        "6": "great",
        "7": "Very good",
        "8": "Pretty Awesome",
        "9": "Insanely Awesome",
        "10": "I fell the universe bending",
    },
}


def load_config(config_path: Path = Path("config.json")) -> Dict[str, Any]:
    """Lädt die Konfigurationsdatei und ergänzt fehlende Werte aus DEFAULT_CONFIG."""
    config = copy.deepcopy(DEFAULT_CONFIG)
    if not config_path.exists():
        return config

    try:
        user_config = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning("Konnte %s nicht lesen (%s). Verwende Standard-Konfiguration.", config_path, exc)
        return config

    for key, value in user_config.items():
        if isinstance(value, dict) and isinstance(config.get(key), dict):
            config[key].update(value)
        else:
            config[key] = value
    return config
