"""Einheitliche Konsolenausgabe für alle Skripte."""

import logging


def setup_logging(verbose: bool = False) -> None:
    """Richtet das Logging einmalig ein: Uhrzeit, Level, Meldung."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
    )
