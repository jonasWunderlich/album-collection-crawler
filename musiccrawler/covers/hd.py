"""
Hochaufgelöste Cover für die Detailansicht: album_covers/org/<jahr>/<stem>.jpg -> export/cover-hd/<jahr>/<stem>.avif.

- Quelle bleibt unverändert (JPG, höchstens MAX_ORIGINAL_WIDTH breit); die Auflösung wird nicht verkleinert.
- Vorhandene AVIFs werden nicht neu gerechnet. Ausnahme: die Quelle ist neuer als das AVIF (Cover ersetzt)
  oder es wird ausdrücklich `force` gesetzt (z. B. nach einer geänderten Qualität).
- Gerechnet wird auf allen CPU-Kernen (workers, 0 = alle), als Phase mit Fortschrittsbalken (s/q wie überall).
- Geschrieben wird erst in <stem>.avif.part und dann umbenannt: ein Abbruch hinterlässt keine halben Dateien.
"""

import logging
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..core.run_control import Phase
from .paths import IMAGE_EXTENSIONS, ORIGINALS_DIR

log = logging.getLogger(__name__)

DEFAULT_OUT_DIR = "export/cover-hd"
HD_EXTENSION = ".avif"


@dataclass
class CoverHdSettings:
    enabled: bool = True
    source_dir: str = str(ORIGINALS_DIR)
    out_dir: str = DEFAULT_OUT_DIR
    quality: int = 65  # AVIF-Qualität 0-100 (Test 2026-12-12: q65 ≈ 38 % der JPG-Größe)
    speed: int = 6  # libavif-Encoder 0 (langsam, etwas kleiner) bis 10 (schnell)
    workers: int = 0  # Prozesse, 0 = alle CPU-Kerne

    @classmethod
    def from_config(cls, cfg: Optional[Dict[str, Any]]) -> "CoverHdSettings":
        cfg = cfg or {}
        return cls(**{k: cfg[k] for k in cls.__dataclass_fields__ if k in cfg})


def avif_problem() -> Optional[str]:
    """None, wenn Pillow AVIF schreiben kann, sonst der Grund (z. B. der Importfehler von PIL._avif)."""
    try:
        from PIL import _avif  # noqa: F401  (fehlt, wenn Pillow ohne libavif aus dem Quellcode gebaut wurde)

        return None
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


def avif_supported() -> bool:
    return avif_problem() is None


def target_for(source: Path, settings: CoverHdSettings) -> Path:
    """album_covers/org/1979/germs--gi.jpg -> export/cover-hd/1979/germs--gi.avif"""
    relative = source.relative_to(settings.source_dir)
    return Path(settings.out_dir) / relative.parent / (source.stem + HD_EXTENSION)


def find_sources(settings: CoverHdSettings) -> List[Path]:
    """Alle Bilder <jahr>/<stem>.<ext> im Quellordner (keine .DS_Store, .zip usw.)."""
    root = Path(settings.source_dir)
    if not root.is_dir():
        return []
    return sorted(
        path for path in root.glob("*/*")
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS and not path.name.startswith(".")
    )


def needs_update(source: Path, target: Path, force: bool = False) -> bool:
    if force or not target.is_file():
        return True
    return source.stat().st_mtime > target.stat().st_mtime


def convert(source: Path, target: Path, quality: int, speed: int) -> None:
    from PIL import Image

    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    with Image.open(source) as image:
        image.convert("RGB").save(part, "AVIF", quality=quality, speed=speed)
    os.replace(part, target)


def _convert_job(job: Tuple[str, str, int, int]) -> Tuple[int, str]:
    """Im Worker-Prozess: (Bytes, "") oder (0, Fehlermeldung)."""
    source, target, quality, speed = job
    try:
        convert(Path(source), Path(target), quality, speed)
        return Path(target).stat().st_size, ""
    except Exception as exc:  # ein kaputtes Bild soll die anderen nicht aufhalten
        Path(target + ".part").unlink(missing_ok=True)
        return 0, str(exc) or type(exc).__name__


def build_cover_hd(settings: CoverHdSettings, force: bool = False) -> Dict[str, int]:
    """Wandelt alle neuen/geänderten Cover um. Gibt Zähler zurück."""
    counts = {"sources": 0, "converted": 0, "existing": 0, "failed": 0, "skipped": 0, "bytes_in": 0, "bytes_out": 0}
    sources = find_sources(settings)
    counts["sources"] = len(sources)
    todo = [(source, target_for(source, settings)) for source in sources]
    todo = [(s, t) for s, t in todo if needs_update(s, t, force)]
    counts["existing"] = len(sources) - len(todo)
    if not todo:
        return counts
    problem = avif_problem()
    if problem:
        import PIL

        raise RuntimeError(
            f"Pillow {PIL.__version__} kann kein AVIF schreiben ({problem}). Meist wurde Pillow ohne libavif "
            "aus dem Quellcode gebaut; das fertige Wheel bringt AVIF mit: "
            "python -m pip install --force-reinstall --no-cache-dir --only-binary :all: Pillow"
        )

    workers = min(max(1, int(settings.workers or 0) or os.cpu_count() or 1), len(todo))
    jobs = [(str(s), str(t), int(settings.quality), int(settings.speed)) for s, t in todo]
    with Phase("Hochaufgelöste Cover (AVIF)", total=len(jobs), progress_seconds=10) as phase:
        log.info("   %d Cover umwandeln (Qualität %d), mit %d Prozessen.", len(jobs), settings.quality, workers)
        executor = ProcessPoolExecutor(max_workers=workers) if workers > 1 else None
        try:
            results = executor.map(_convert_job, jobs, chunksize=8) if executor else map(_convert_job, jobs)
            for (source, target), (size, error) in zip(todo, results):
                phase.step(f"{source.parent.name}/{source.stem}")
                if error:
                    log.info("  Cover nicht umgewandelt (%s): %s", source, error)
                    counts["failed"] += 1
                else:
                    counts["converted"] += 1
                    counts["bytes_in"] += source.stat().st_size
                    counts["bytes_out"] += size
                if phase.stopped:
                    break
        finally:
            if executor:
                executor.shutdown(wait=True, cancel_futures=True)
    counts["skipped"] = len(jobs) - counts["converted"] - counts["failed"]
    return counts
