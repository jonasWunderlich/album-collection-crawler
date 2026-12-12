"""
Hochaufgelöste Cover für die Detailansicht: album_covers/org/<jahr>/<stem>.jpg -> export/cover-hd/<jahr>/<stem>.avif.

- Quelle bleibt unverändert (JPG, höchstens MAX_ORIGINAL_WIDTH breit); die Auflösung wird nicht verkleinert.
- Vorhandene AVIFs werden nicht neu gerechnet. Ausnahme: die Quelle ist neuer als das AVIF (Cover ersetzt)
  oder es wird ausdrücklich `force` gesetzt (z. B. nach einer geänderten Qualität).
- Encoder: Pillow (AVIF im Wheel), sonst avifenc aus libavif (macOS: brew install libavif).
- Gerechnet wird auf allen CPU-Kernen (workers, 0 = alle), als Phase mit Fortschrittsbalken (s/q wie überall).
- Geschrieben wird erst in <stem>.avif.part und dann umbenannt: ein Abbruch hinterlässt keine halben Dateien.
"""

import logging
import os
import shutil
import subprocess
import tempfile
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
    """None, wenn Pillow wirklich AVIF schreiben kann (Probebild), sonst der Grund."""
    try:
        import io

        from PIL import Image

        Image.new("RGB", (8, 8)).save(io.BytesIO(), "AVIF", quality=50)
        return None
    except Exception as exc:  # auch Importfehler von PIL._imaging / PIL._avif (z. B. Python-Alpha)
        return f"{type(exc).__name__}: {exc}"


def avif_supported() -> bool:
    return avif_problem() is None


def avifenc_path() -> Optional[str]:
    """Kommandozeilen-Encoder aus libavif (macOS: brew install libavif), Ausweichweg ohne Pillow-AVIF."""
    return shutil.which("avifenc")


def choose_encoder() -> str:
    """'pillow' oder 'avifenc'; RuntimeError mit Reparaturhinweis, wenn keiner geht."""
    problem = avif_problem()
    if problem is None:
        return "pillow"
    if avifenc_path():
        log.info("   Pillow ohne AVIF (%s), nehme avifenc.", problem)
        return "avifenc"
    import PIL

    raise RuntimeError(
        f"Pillow {PIL.__version__} kann kein AVIF schreiben ({problem}) und avifenc fehlt. "
        "Am einfachsten: brew install libavif (bringt avifenc mit). Alternativ ein Pillow-Wheel, "
        "das zur Python-Version passt: python -m pip install --force-reinstall --no-cache-dir --only-binary :all: Pillow"
    )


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


def convert(source: Path, target: Path, quality: int, speed: int, encoder: str = "pillow") -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if encoder == "avifenc":
        _convert_avifenc(source, target, quality, speed)
        return
    part = target.with_name(target.name + ".part")
    try:
        from PIL import Image

        with Image.open(source) as image:
            image.convert("RGB").save(part, "AVIF", quality=quality, speed=speed)
    except Exception:
        part.unlink(missing_ok=True)
        if not avifenc_path():
            raise
        _convert_avifenc(source, target, quality, speed)  # Ausweichweg, z. B. Bild, das Pillow nicht lesen kann
        return
    os.replace(part, target)


def _sniff(path: Path) -> str:
    """Echtes Format nach den ersten Bytes (die Endung lügt manchmal: .jpg, das eigentlich WebP/PNG/GIF ist)."""
    with open(path, "rb") as handle:
        head = handle.read(12)
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(b"\x89PNG"):
        return "png"
    return "other"


def _pillow_to_png(source: Path, dest: Path) -> None:
    from PIL import Image

    with Image.open(source) as image:
        image.convert("RGB").save(dest, "PNG")


def _to_png(source: Path, dest: Path) -> None:
    """Bild als PNG für avifenc: erst Pillow, sonst macOS `sips` (kann WebP, GIF, CMYK-JPG, HEIC …)."""
    try:
        _pillow_to_png(source, dest)
        return
    except Exception as exc:  # Pillow fehlt/kaputt (z. B. "unknown slot ID 85") oder kann das Bild nicht lesen
        pillow_error = f"{type(exc).__name__}: {exc}"
    sips = shutil.which("sips")
    if not sips:
        raise RuntimeError(f"nach PNG nicht möglich (Pillow: {pillow_error}; sips fehlt)")
    result = subprocess.run([sips, "-s", "format", "png", str(source), "--out", str(dest)], capture_output=True, text=True)
    if result.returncode != 0 or not dest.is_file():
        lines = (result.stderr or result.stdout or "").strip().splitlines()
        raise RuntimeError(f"nach PNG nicht möglich (Pillow: {pillow_error}; sips: {lines[-1] if lines else result.returncode})")


def _run_avifenc(src: Path, out: Path, quality: int, speed: int) -> str:
    """'' bei Erfolg, sonst die letzte Zeile der Fehlermeldung."""
    result = subprocess.run(
        [avifenc_path() or "avifenc", "-q", str(quality), "-s", str(speed), "-y", "420", "-j", "1", str(src), str(out)],
        capture_output=True,
        text=True,
    )
    if result.returncode == 0 and out.is_file():
        return ""
    lines = (result.stderr or result.stdout or "").strip().splitlines()
    return lines[-1] if lines else f"avifenc exit {result.returncode}"


def _convert_avifenc(source: Path, target: Path, quality: int, speed: int) -> None:
    """
    avifenc liest nur JPG/PNG, und manche JPGs auch nicht (z. B. CMYK: "Couldn't read unknown file").
    Dann geht das Bild erst nach PNG (Pillow oder sips) und noch einmal durch avifenc. Geschrieben wird im Temp-Ordner.
    """
    with tempfile.TemporaryDirectory(prefix="cover-hd-") as tmp:
        out = Path(tmp) / "out.avif"
        error = "kein JPG/PNG"
        if _sniff(source) != "other":
            error = _run_avifenc(source, out, quality, speed)
            if not error:
                shutil.move(str(out), str(target))
                return
        png = Path(tmp) / "source.png"
        _to_png(source, png)
        retry = _run_avifenc(png, out, quality, speed)
        if retry:
            raise RuntimeError(f"{error}; über PNG: {retry}")
        shutil.move(str(out), str(target))


def _convert_job(job: Tuple[str, str, int, int, str]) -> Tuple[int, str]:
    """Im Worker-Prozess: (Bytes, "") oder (0, Fehlermeldung)."""
    source, target, quality, speed, encoder = job
    try:
        convert(Path(source), Path(target), quality, speed, encoder)
        return Path(target).stat().st_size, ""
    except Exception as exc:  # ein kaputtes Bild soll die anderen nicht aufhalten
        Path(target + ".part").unlink(missing_ok=True)
        return 0, str(exc) or type(exc).__name__


def build_cover_hd(settings: CoverHdSettings, force: bool = False) -> Dict[str, int]:
    """Wandelt alle neuen/geänderten Cover um. Gibt Zähler zurück."""
    failed: List[str] = []
    counts = {"sources": 0, "converted": 0, "existing": 0, "failed": 0, "skipped": 0, "bytes_in": 0, "bytes_out": 0}
    sources = find_sources(settings)
    counts["sources"] = len(sources)
    todo = [(source, target_for(source, settings)) for source in sources]
    todo = [(s, t) for s, t in todo if needs_update(s, t, force)]
    counts["existing"] = len(sources) - len(todo)
    if not todo:
        return counts
    encoder = choose_encoder()

    workers = min(max(1, int(settings.workers or 0) or os.cpu_count() or 1), len(todo))
    jobs = [(str(s), str(t), int(settings.quality), int(settings.speed), encoder) for s, t in todo]
    with Phase("Hochaufgelöste Cover (AVIF)", total=len(jobs), progress_seconds=10) as phase:
        log.info("   %d Cover umwandeln (Qualität %d, %s), mit %d Prozessen.", len(jobs), settings.quality, encoder, workers)
        executor = ProcessPoolExecutor(max_workers=workers) if workers > 1 else None
        try:
            results = executor.map(_convert_job, jobs, chunksize=8) if executor else map(_convert_job, jobs)
            for (source, target), (size, error) in zip(todo, results):
                phase.step(f"{source.parent.name}/{source.stem}")
                if error:
                    log.info("  Cover nicht umgewandelt (%s): %s", source, error)
                    counts["failed"] += 1
                    failed.append(f"{source}\t{error}")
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
    _write_failed(settings, failed)
    return counts


def failed_list_file(settings: CoverHdSettings) -> Path:
    """export/cover-hd-fehler.txt: neben dem Zielordner, wird also nicht hochgeladen."""
    out = Path(settings.out_dir)
    return out.with_name(out.name + "-fehler.txt")


def _write_failed(settings: CoverHdSettings, failed: List[str]) -> None:
    path = failed_list_file(settings)
    if failed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(failed) + "\n", encoding="utf-8")
    elif path.exists():
        path.unlink()
