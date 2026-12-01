"""
Moderne Konsolenausgabe mit rich: farbige Log-Meldungen und Fortschrittsbalken pro Phase.

Wird nur benutzt, wenn
  - rich installiert ist (requirements.txt),
  - die Ausgabe in ein Terminal geht (nicht in eine Datei, eine Pipe oder einen Cron-Job) und
  - weder NO_COLOR noch MUSICCRAWLER_PLAIN gesetzt ist.

Sonst bleibt alles bei der schlichten Ausgabe "Uhrzeit  LEVEL  Meldung".
"""

import os
import sys
from typing import Any, Optional

try:
    from rich.console import Console
    from rich.table import Column
    from rich.progress import BarColumn, MofNCompleteColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn, TimeRemainingColumn
    from rich.theme import Theme
except ImportError:  # rich fehlt: schlichte Ausgabe
    Console = None

THEME = {
    "phase": "bold cyan",
    "label": "dim",
    "key": "bold black on yellow",
    "hint": "yellow",
    "ok": "bold green",
    "warn": "bold yellow",
    "logging.level.info": "cyan",
    "logging.level.warning": "bold yellow",
    "logging.level.error": "bold red",
    "logging.level.critical": "bold white on red",
    "log.time": "dim",
}

_console: Optional[Any] = None


def fancy_enabled() -> bool:
    """Soll die moderne Ausgabe benutzt werden?"""
    if Console is None or os.getenv("NO_COLOR") or os.getenv("MUSICCRAWLER_PLAIN"):
        return False
    return sys.stderr.isatty()


def console() -> Any:
    """Die gemeinsame rich-Konsole (stderr, wie das Logging)."""
    global _console
    if _console is None:
        _console = Console(stderr=True, theme=Theme(THEME), highlight=False)
    return _console


class ProgressDisplay:
    """
    Ein gemeinsamer Fortschrittsbereich für alle Phasen eines Laufs.
    Log-Meldungen erscheinen darüber, die Balken bleiben unten stehen.
    """

    def __init__(self):
        self._progress = None
        self._users = 0

    def open(self) -> Any:
        if self._progress is None:
            self._progress = Progress(
                SpinnerColumn(style="cyan"),
                TextColumn("[phase]{task.fields[name]}"),
                BarColumn(bar_width=None, complete_style="green", finished_style="bold green"),
                MofNCompleteColumn(),
                TaskProgressColumn(),
                TextColumn("[dim]noch[/]"),
                TimeRemainingColumn(),
                TextColumn("[label]{task.fields[label]}", table_column=Column(max_width=28, no_wrap=True, overflow="ellipsis")),
                TextColumn("{task.fields[status]}", table_column=Column(no_wrap=True)),
                console=console(),
                transient=False,
                expand=True,
                redirect_stdout=True,
                redirect_stderr=False,
            )
            self._progress.start()
        self._users += 1
        return self._progress

    def close(self) -> None:
        self._users -= 1
        if self._users <= 0 and self._progress is not None:
            self._progress.stop()
            self._progress = None
            self._users = 0


progress_display = ProgressDisplay()
