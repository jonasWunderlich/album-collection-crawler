"""Einheitliche Konsolenausgabe für alle Skripte."""

import logging

from .console import console, fancy_enabled


def setup_logging(verbose: bool = False) -> None:
    """
    Richtet das Logging einmalig ein.

    Im Terminal mit rich: farbige Level, Uhrzeit, Fortschrittsbalken bleiben unten stehen.
    Sonst (Datei, Pipe, Cron, NO_COLOR): "Uhrzeit  LEVEL  Meldung" wie bisher.
    """
    level = logging.DEBUG if verbose else logging.INFO
    if fancy_enabled():
        from rich.logging import RichHandler

        handler = RichHandler(
            console=console(),
            show_path=False,
            markup=False,
            rich_tracebacks=True,
            log_time_format="%H:%M:%S",
            omit_repeated_times=False,
        )
        logging.basicConfig(level=level, format="%(message)s", handlers=[handler])
    else:
        logging.basicConfig(level=level, format="%(asctime)s  %(levelname)-8s  %(message)s", datefmt="%H:%M:%S")
