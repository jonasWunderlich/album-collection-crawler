"""Bilder als webp speichern (für Künstler- und Label-Bilder)."""

import io
import logging
from pathlib import Path

log = logging.getLogger(__name__)


def save_webp(data: bytes, path: Path, max_width: int = 1200) -> bool:
    """Speichert ein Bild als webp, höchstens max_width breit. False, wenn es kein lesbares Bild ist."""
    try:
        from PIL import Image  # erst hier importieren: wird nur beim Speichern gebraucht

        image = Image.open(io.BytesIO(data))
        image = image.convert("RGBA" if image.mode in ("RGBA", "LA", "P") else "RGB")
        if image.width > max_width:
            image = image.resize((max_width, round(image.height * max_width / image.width)), Image.LANCZOS)
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path, "WEBP", quality=85)
        return True
    except Exception as exc:
        log.info("Bild %s nicht gespeichert: %s", path.name, exc)
        return False
