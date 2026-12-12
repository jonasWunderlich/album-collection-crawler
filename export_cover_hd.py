#!/usr/bin/env python3
"""
export_cover_hd.py - Hochaufgelöste Cover für die Detailansicht als AVIF.

    python export_cover_hd.py                 # nur neue/ersetzte Cover umwandeln
    python export_cover_hd.py --force         # alle neu rechnen (z. B. nach geänderter Qualität)
    python export_cover_hd.py --quality 70

Quelle: album_covers/org/<jahr>/<stem>.jpg (bleibt unverändert)
Ziel:   export/cover-hd/<jahr>/<stem>.avif  -> config.json -> export.cover_hd
Auf dem Server liegen sie unter cover/hd/ (pipeline_server.py --covers-hd); das Frontend lädt
/cover/hd/<album key>.avif in der Detailansicht.
"""

import argparse
import logging
import sys
from pathlib import Path

from musiccrawler.core.platform_guard import ensure_native_arch

ensure_native_arch()

from musiccrawler.core.config import load_config  # noqa: E402
from musiccrawler.core.logging_setup import setup_logging  # noqa: E402
from musiccrawler.covers.hd import CoverHdSettings, build_cover_hd, failed_list_file  # noqa: E402

log = logging.getLogger("cover-hd")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Wandelt die hochaufgelösten Cover (album_covers/org) in AVIF um.")
    parser.add_argument("--config", "-c", type=Path, default=Path("config.json"), help="Pfad zur config.json")
    parser.add_argument("--out", "-o", type=Path, default=None, help="Zielordner (statt export.cover_hd.out_dir)")
    parser.add_argument("--quality", "-q", type=int, default=None, help="AVIF-Qualität 0-100 (statt export.cover_hd.quality)")
    parser.add_argument("--workers", type=int, default=None, help="Prozesse (0 = alle Kerne, statt export.cover_hd.workers)")
    parser.add_argument("--force", action="store_true", help="Auch vorhandene AVIFs neu rechnen")
    parser.add_argument("--verbose", "-v", action="store_true", help="Ausführliche Ausgabe")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    setup_logging(args.verbose)
    config = load_config(args.config)
    settings = CoverHdSettings.from_config(config.get("export", {}).get("cover_hd"))
    if args.out is not None:
        settings.out_dir = str(args.out)
    if args.quality is not None:
        settings.quality = args.quality
    if args.workers is not None:
        settings.workers = args.workers
    if not settings.enabled:
        log.info("export.cover_hd.enabled ist false, nichts zu tun.")
        return

    log.info("Hochaufgelöste Cover: %s -> %s", settings.source_dir, settings.out_dir)
    try:
        counts = build_cover_hd(settings, force=args.force)
    except RuntimeError as exc:
        log.error("%s", exc)
        sys.exit(1)
    log.info("-> %d Cover gefunden, %d schon vorhanden, %d umgewandelt, %d Fehler, %d übersprungen.",
             counts["sources"], counts["existing"], counts["converted"], counts["failed"], counts["skipped"])
    if counts["bytes_in"]:
        log.info("-> %.1f MB JPG -> %.1f MB AVIF (%d %%).", counts["bytes_in"] / 1e6, counts["bytes_out"] / 1e6,
                 round(100 * counts["bytes_out"] / counts["bytes_in"]))
    if counts["failed"]:
        # Einzelne kaputte Cover sollen den Upload nicht verhindern; nur wenn gar kein AVIF da ist, abbrechen
        log.warning("-> %d Cover nicht umgewandelt, Liste: %s (beim nächsten Lauf wird es erneut versucht).",
                    counts["failed"], failed_list_file(settings))
        if not counts["converted"] and not counts["existing"]:  # gar keine AVIFs da: dann lohnt kein Upload
            sys.exit(2)


if __name__ == "__main__":
    main()
