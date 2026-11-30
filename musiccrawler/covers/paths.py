"""Ordner und Größen für Cover."""

from pathlib import Path

ORIGINALS_DIR = Path("album_covers/org")  # Originale als JPG: <jahr>/<stem>.jpg
THUMBS_DIR = Path("export/thumb")  # Thumbnails als webp für die Webseite: <jahr>/<stem>.webp
LOCAL_DIR = Path("album_covers/local")  # hier abgelegte Bilder werden per Fuzzy-Suche zugeordnet
REPLACEMENTS_DIR = Path("album_covers/replacements")  # ersetzen vorhandene Cover
PROCESSED_DIR = Path("album_covers/processed")  # verarbeitete lokale Bilder landen hier

THUMB_WIDTH = 400
MAX_ORIGINAL_WIDTH = 1400
FUZZY_THRESHOLD = 90  # Mindest-Ähnlichkeit (0-100) für die Zuordnung lokaler Bilder
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
