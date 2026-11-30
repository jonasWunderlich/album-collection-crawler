"""Speichert heruntergeladene Cover als Original (JPG) und Thumbnail (webp)."""

import io
import logging
import shutil
import time
from pathlib import Path

from .paths import MAX_ORIGINAL_WIDTH, ORIGINALS_DIR, PROCESSED_DIR, THUMB_WIDTH, THUMBS_DIR

log = logging.getLogger(__name__)


def save_cover(data: bytes, filename: str, year: str) -> None:
    """
    Speichert ein Cover:
      - Original nach album_covers/org/<jahr>/<filename> (auf MAX_ORIGINAL_WIDTH verkleinert)
      - Thumbnail nach export/thumb/<jahr>/<stem>.webp (THUMB_WIDTH breit)
    """
    try:
        from PIL import Image  # erst hier importieren: wird nur beim Speichern gebraucht

        image = Image.open(io.BytesIO(data)).convert("RGB")

        dest_dir = ORIGINALS_DIR / year
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / filename
        if image.width > MAX_ORIGINAL_WIDTH:
            height = round(image.height * MAX_ORIGINAL_WIDTH / image.width)
            image.resize((MAX_ORIGINAL_WIDTH, height), Image.LANCZOS).save(dest_path, "JPEG", quality=95)
        else:
            dest_path.write_bytes(data)

        thumb_dir = THUMBS_DIR / year
        thumb_dir.mkdir(parents=True, exist_ok=True)
        thumb_height = round(image.height * THUMB_WIDTH / image.width)
        thumb = image.resize((THUMB_WIDTH, thumb_height), Image.LANCZOS)
        thumb.save(thumb_dir / (Path(filename).stem + ".webp"), "WEBP", quality=85)

        log.info("  → Gespeichert in: %s", dest_path)
    except Exception as exc:
        log.error("! Fehler beim Speichern: %s", exc)


def move_to_processed(source_path: Path, processed_dir: Path = PROCESSED_DIR) -> Path:
    """Verschiebt ein verarbeitetes lokales Bild nach album_covers/processed (ohne zu überschreiben)."""
    processed_dir.mkdir(parents=True, exist_ok=True)
    target = processed_dir / source_path.name
    if target.exists():
        target = processed_dir / f"{source_path.stem}_{int(time.time())}{source_path.suffix}"
    shutil.move(str(source_path), str(target))
    log.info("  → Datei nach %s verschoben", target)
    return target
