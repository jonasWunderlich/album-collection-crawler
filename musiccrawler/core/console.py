"""
Moderne Konsolenausgabe mit rich: farbige Log-Meldungen und Fortschrittsbalken pro Phase.

Wird benutzt, wenn
  - rich installiert ist (pip install -r requirements.txt),
  - die Ausgabe in ein Terminal geht (nicht in eine Datei, eine Pipe oder einen Cron-Job) und
  - weder NO_COLOR noch MUSICCRAWLER_PLAIN gesetzt ist.
MUSICCRAWLER_FANCY=1 (oder FORCE_COLOR=1) erzwingt sie, z. B. wenn ein Start-Skript die Ausgabe weiterreicht.

Sonst bleibt alles bei der schlichten Ausgabe "Uhrzeit  LEVEL  Meldung"; plain_reason() sagt, warum.
"""

import os
import sys
from typing import Any, Optional

try:
    from rich.console import Console
    from rich.table import Column
    from rich.progress import BarColumn, MofNCompleteColumn, Progress, ProgressColumn, SpinnerColumn, TaskProgressColumn, TextColumn, TimeRemainingColumn
    from rich.text import Text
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


def _forced() -> bool:
    return bool(os.getenv("MUSICCRAWLER_FANCY") or os.getenv("FORCE_COLOR"))


def plain_reason() -> str:
    """Warum die schlichte Ausgabe benutzt wird ("" = moderne Ausgabe)."""
    if os.getenv("NO_COLOR") or os.getenv("MUSICCRAWLER_PLAIN"):
        return "NO_COLOR/MUSICCRAWLER_PLAIN ist gesetzt"
    if Console is None:
        return "rich ist nicht installiert (pip install -r requirements.txt)"
    if not _forced() and not sys.stderr.isatty():
        return "die Ausgabe geht nicht direkt in ein Terminal (MUSICCRAWLER_FANCY=1 erzwingt Farben und Balken)"
    return ""


def fancy_enabled() -> bool:
    """Soll die moderne Ausgabe benutzt werden?"""
    return not plain_reason()


def console() -> Any:
    """Die gemeinsame rich-Konsole (stderr, wie das Logging)."""
    global _console
    if _console is None:
        _console = Console(stderr=True, theme=Theme(THEME), highlight=False, force_terminal=True if _forced() else None)
    return _console


if Console is not None:

    class MainOnly(ProgressColumn):
        """Eine Spalte, die nur in der Zeile der Phase erscheint, nicht in den Zeilen der Worker."""

        def __init__(self, column: Any):
            self.column = column
            super().__init__(table_column=column.get_table_column())

        def render(self, task: Any) -> Any:
            return Text("") if task.fields.get("worker") else self.column.render(task)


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
                TextColumn("{task.fields[name]}", table_column=Column(max_width=60, no_wrap=True, overflow="ellipsis")),
                MainOnly(TextColumn("{task.fields[workers]}")),
                MainOnly(BarColumn(bar_width=None, complete_style="green", finished_style="bold green")),
                MainOnly(MofNCompleteColumn()),
                MainOnly(TaskProgressColumn()),
                MainOnly(TextColumn("[dim]noch[/]")),
                MainOnly(TimeRemainingColumn()),
                MainOnly(TextColumn("[label]{task.fields[label]}", table_column=Column(max_width=28, no_wrap=True, overflow="ellipsis"))),
                MainOnly(TextColumn("{task.fields[status]}", table_column=Column(no_wrap=True))),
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
