"""Bilder als webp speichern (für Künstler- und Label-Bilder)."""

import io
import logging
import re
import urllib.parse
from pathlib import Path

log = logging.getLogger(__name__)


# Dateien auf upload.wikimedia.org, die Pillow nicht lesen kann: über Special:FilePath als PNG gerendert laden
_WIKIMEDIA_FILE = re.compile(r"^https?://upload\.wikimedia\.org/wikipedia/([^/]+)/[0-9a-f]/[0-9a-f]{2}/([^/?#]+)", re.I)
_VECTOR_EXTENSIONS = (".svg", ".svgz", ".tif", ".tiff", ".pdf", ".djvu", ".xcf")


def image_download_url(url: str, width: int = 1200) -> str:
    """
    URL, unter der ein Bild als Rasterbild (JPEG/PNG) zu bekommen ist.

    Wikimedia liefert Logos oft als SVG (oder TIFF, PDF), die Pillow nicht öffnen kann.
    Für die gibt Special:FilePath?width=... ein gerendertes PNG zurück.
    """
    if "Special:FilePath" in url:
        return url if "width=" in url else url + ("&" if "?" in url else "?") + f"width={width}"
    match = _WIKIMEDIA_FILE.match(url)
    if match and urllib.parse.unquote(match.group(2)).lower().endswith(_VECTOR_EXTENSIONS):
        wiki = "commons.wikimedia.org" if match.group(1) == "commons" else f"{match.group(1)}.wikipedia.org"
        return f"https://{wiki}/wiki/Special:FilePath/{match.group(2)}?width={width}"
    return url


def _describe(data: bytes) -> str:
    """Was statt eines Bildes kam, für die Log-Meldung."""
    head = data[:512].lstrip().lower()
    if head.startswith(b"<?xml") or b"<svg" in head:
        return "SVG statt Rasterbild"
    if head.startswith(b"<!doctype html") or head.startswith(b"<html"):
        return "HTML-Seite statt Bild"
    return "kein lesbares Bildformat"


def save_webp(data: bytes, path: Path, max_width: int = 1200, source_url: str = "") -> bool:
    """
    Speichert ein Bild als webp, höchstens max_width breit. False, wenn es kein lesbares Bild ist.

    Fehlt Pillow, wird ein Fehler geworfen statt False zurückgegeben: sonst gälte das Bild
    als "nicht gefunden" und würde erst nach Wochen erneut versucht.
    """
    try:
        from PIL import Image  # erst hier importieren: wird nur beim Speichern gebraucht
    except ImportError as exc:
        raise RuntimeError("Pillow fehlt, bitte im venv 'pip install -r requirements.txt' ausführen") from exc

    try:
        image = Image.open(io.BytesIO(data))
        image = image.convert("RGBA" if image.mode in ("RGBA", "LA", "P") else "RGB")
        if image.width > max_width:
            image = image.resize((max_width, round(image.height * max_width / image.width)), Image.LANCZOS)
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path, "WEBP", quality=85)
        return True
    except Exception as exc:
        log.info("  Bild nicht gespeichert (%s): %s", _describe(data), source_url or path.name)
        log.debug("  %s", exc)
        return False
