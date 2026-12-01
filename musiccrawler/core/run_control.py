"""
Laufsteuerung für lange Crawling-Phasen.

Eine Phase (z. B. "Alben anreichern") kann während des Laufs gesteuert werden:

    s          aktuelle Phase nach dem laufenden Eintrag beenden, mit der nächsten weitermachen
    q          alles speichern und den ganzen Lauf beenden
    Strg+C     wie q; ein zweites Strg+C bricht sofort ab

Benutzung:

    with Phase("Alben anreichern", total=len(albums)) as phase:
        for album in albums:
            if phase.stopped:
                break
            phase.step(album["log_key"])
            ...

    if phase.quit_requested:
        ...  # speichern und Programm beenden

Tasten werden nur gelesen, wenn das Programm in einem Terminal läuft (macOS/Linux).
Ohne Terminal (z. B. in Cron-Jobs) funktioniert nur Strg+C.

Mehrere Einträge gleichzeitig (Worker) mit run_parallel():

    run_parallel(phase, albums, work=enrich_one, label=lambda a: a["log_key"], on_done=save_result)

work() läuft in den Worker-Threads, on_done() immer im Hauptthread (dort wird gespeichert).
Nach s/q/Strg+C startet kein neuer Eintrag mehr; die laufenden werden noch fertig und gespeichert.
Wie viele Worker: set_workers() (config.json "workers", Kommandozeile --workers), 1 = nacheinander wie früher.
Die Limits pro Quelle hält sources/http.py für alle Worker gemeinsam ein.

Im Terminal mit rich (core/console.py) zeigt jede Phase einen farbigen Fortschrittsbalken mit
Restzeit, dem aktuellen Eintrag und den Tasten. Sonst gibt es Fortschritts-Zeilen im Log wie bisher.
"""

import logging
import signal
import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import Any, Callable, Dict, Iterable, Optional, TypeVar

from .console import console, fancy_enabled, progress_display

log = logging.getLogger(__name__)

KEYS_HINT = "[key] s [/][hint] überspringen[/]  [key] q [/][hint] beenden[/]"

try:  # Tastatur-Steuerung gibt es nur auf Unix-Systemen
    import select
    import termios
    import tty
except ImportError:  # pragma: no cover - Windows
    termios = None


T = TypeVar("T")

DEFAULT_WORKERS = 4
MAX_WORKERS = 16
_workers = DEFAULT_WORKERS


def set_workers(count: Optional[int]) -> int:
    """Anzahl paralleler Worker für alle Phasen (1 bis MAX_WORKERS)."""
    global _workers
    if count is not None:
        _workers = max(1, min(int(count), MAX_WORKERS))
    return _workers


def workers() -> int:
    return _workers


class Phase:
    """Eine überspringbare Phase mit Fortschrittsanzeige."""

    def __init__(self, name: str, total: int, progress_seconds: float = 0):
        """progress_seconds: Fortschritt höchstens so oft anzeigen (0 = bei jedem Eintrag)."""
        self.name = name
        self.total = total
        self.progress_seconds = progress_seconds
        self._last_progress = float("-inf")
        self.done = 0
        self.skip_requested = False
        self.quit_requested = False
        self._started = 0.0
        self._interrupts = 0
        self._key_thread: Optional[threading.Thread] = None
        self._stop_keys = threading.Event()
        self._old_term = None
        self._old_sigint = None
        self._progress: Any = None  # rich-Fortschrittsbalken, nur im Terminal
        self._task: Any = None
        self._keys = False

    # ── Status ────────────────────────────────────────────────────────────

    @property
    def stopped(self) -> bool:
        """True, sobald die Phase übersprungen oder der Lauf beendet werden soll."""
        return self.skip_requested or self.quit_requested

    def step(self, label: str, display: Optional[str] = None) -> None:
        """Meldet den nächsten Eintrag und zeigt den Fortschritt an (display: was gerade läuft, sonst label)."""
        self.done += 1
        self.show(display or label)
        if self._progress is not None:
            return
        now = time.monotonic()
        if self.done == self.total or now - self._last_progress >= self.progress_seconds:
            self._last_progress = now
            log.info("[%s %d/%d%s] %s", self.name, self.done, self.total, self._eta(), label)

    def show(self, label: str) -> None:
        """Ändert nur die Anzeige des laufenden Eintrags."""
        if self._progress is not None:
            self._progress.update(self._task, completed=self.done, label=label)

    def _eta(self) -> str:
        elapsed = time.monotonic() - self._started
        if self.done < 2 or elapsed < 5:
            return ""
        remaining = (self.total - self.done) * elapsed / self.done
        if remaining >= 3600:
            return f" · noch ca. {remaining / 3600:.1f} h"
        return f" · noch ca. {max(1, round(remaining / 60))} min"

    # ── Kontextmanager ────────────────────────────────────────────────────

    def __enter__(self) -> "Phase":
        self._started = time.monotonic()
        self._keys = self._start_key_listener()
        if fancy_enabled():
            self._open_progress()
        else:
            hint = " · [s] überspringen [q] beenden" if self._keys else ""
            log.info("── Phase: %s (%d Einträge)%s", self.name, self.total, hint)
        self._install_sigint_handler()
        return self

    def __exit__(self, *exc) -> bool:
        self._stop_key_listener()
        self._restore_sigint_handler()
        if self._progress is not None:
            self._close_progress()
        elif self.quit_requested:
            log.info("── Phase %s abgebrochen nach %d/%d Einträgen.", self.name, self.done, self.total)
        elif self.skip_requested:
            log.info("── Phase %s übersprungen nach %d/%d Einträgen.", self.name, self.done, self.total)
        return False

    # ── Fortschrittsbalken (rich) ─────────────────────────────────────────

    def _open_progress(self) -> None:
        out = console()
        keys = "[dim]Tasten im Balken unten · [/][hint]Strg+C[/] [dim]speichert und beendet, 2× bricht sofort ab[/]" if self._keys else "[hint]Strg+C[/] [dim]speichert und beendet, 2× bricht sofort ab[/]"
        out.rule(f"[phase]{self.name}[/] [dim]· {self.total} Einträge · [/]{keys}", style="cyan", align="left")
        self._progress = progress_display.open()
        status = KEYS_HINT if self._keys else ""
        self._task = self._progress.add_task(self.name, total=self.total or None, name=self.name, label="", status=status)

    def _set_status(self, status: str) -> None:
        if self._progress is not None:
            self._progress.update(self._task, status=status)

    def _close_progress(self) -> None:
        minutes, seconds = divmod(int(time.monotonic() - self._started), 60)
        took = f"{minutes}:{seconds:02d} min"
        if self.quit_requested:
            status = f"[warn]■ abgebrochen nach {self.done}/{self.total}[/]"
        elif self.skip_requested:
            status = f"[warn]⏭ übersprungen nach {self.done}/{self.total}[/]"
        else:
            status = f"[ok]✓ fertig[/] [dim]in {took}[/]"
        self._progress.update(self._task, status=status, label="")
        self._progress.stop_task(self._task)
        progress_display.close()
        self._progress = None

    # ── Strg+C ────────────────────────────────────────────────────────────

    def _install_sigint_handler(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return
        self._old_sigint = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, self._on_sigint)

    def _restore_sigint_handler(self) -> None:
        if self._old_sigint is not None:
            signal.signal(signal.SIGINT, self._old_sigint)
            self._old_sigint = None

    def _on_sigint(self, signum, frame) -> None:
        self._interrupts += 1
        if self._interrupts > 1:
            raise KeyboardInterrupt
        self.quit_requested = True
        self._set_status("[warn]■ beende nach den laufenden Einträgen …[/]")
        log.warning("Beende nach dem aktuellen Eintrag und speichere. Nochmal Strg+C bricht sofort ab.")

    # ── Tastatur ──────────────────────────────────────────────────────────

    def _start_key_listener(self) -> bool:
        if termios is None or not sys.stdin.isatty():
            return False
        try:
            fd = sys.stdin.fileno()
            self._old_term = termios.tcgetattr(fd)
            tty.setcbreak(fd)
        except Exception:
            self._old_term = None
            return False
        self._key_thread = threading.Thread(target=self._read_keys, daemon=True)
        self._key_thread.start()
        return True

    def _stop_key_listener(self) -> None:
        self._stop_keys.set()
        if self._key_thread is not None:
            self._key_thread.join(timeout=1)
        if self._old_term is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._old_term)
            self._old_term = None

    def _read_keys(self) -> None:
        while not self._stop_keys.is_set():
            ready, _, _ = select.select([sys.stdin], [], [], 0.2)
            if not ready:
                continue
            key = sys.stdin.read(1).lower()
            if key == "s" and not self.skip_requested:
                self.skip_requested = True
                self._set_status("[warn]⏭ überspringe nach den laufenden Einträgen …[/]")
                log.warning("Überspringe Phase %s nach dem aktuellen Eintrag ...", self.name)
            elif key == "q" and not self.quit_requested:
                self.quit_requested = True
                self._set_status("[warn]■ beende nach den laufenden Einträgen …[/]")
                log.warning("Beende den Lauf nach dem aktuellen Eintrag und speichere ...")


_END = object()


def run_parallel(
    phase: Phase,
    items: Iterable[T],
    work: Callable[[T], Any],
    label: Callable[[T], str],
    on_done: Optional[Callable[[T, Any], None]] = None,
    count: Optional[int] = None,
) -> None:
    """
    Führt work(item) für alle Einträge aus, mit `count` Workern (Standard: workers()).

    items wird im Hauptthread durchlaufen (ein Generator darf also Zustand verändern), on_done(item, ergebnis)
    läuft ebenfalls im Hauptthread. Ein Fehler in work() wird geloggt, die anderen Einträge laufen weiter.
    """
    count = workers() if count is None else max(1, count)
    if count == 1:
        for item in items:
            if phase.stopped:
                break
            phase.step(label(item))
            result = _run_one(work, item, label)
            if on_done and result is not _END:
                on_done(item, result)
        return

    iterator = iter(items)
    running: Dict[Future, Any] = {}
    pool = ThreadPoolExecutor(max_workers=count, thread_name_prefix="worker")
    try:
        while True:
            while len(running) < count and not phase.stopped:
                item = next(iterator, _END)
                if item is _END:
                    break
                running[pool.submit(_run_one, work, item, label)] = item
                phase.step(label(item), _running_label(running, label))
            if not running:
                break
            finished, _ = wait(list(running), timeout=0.5, return_when=FIRST_COMPLETED)
            for future in finished:
                item = running.pop(future)
                result = future.result()
                if on_done and result is not _END:
                    on_done(item, result)
            if finished and running:
                phase.show(_running_label(running, label))
    finally:
        pool.shutdown(wait=not phase.quit_requested or not running, cancel_futures=True)


def _run_one(work: Callable[[T], Any], item: T, label: Callable[[T], str]) -> Any:
    try:
        return work(item)
    except Exception as exc:
        log.exception("Fehler bei %s: %s", label(item), exc)
        return _END


def _running_label(running: Dict[Future, Any], label: Callable[[Any], str]) -> str:
    names = [label(item) for item in running.values()]
    return names[0] if len(names) == 1 else f"{names[0]} (+{len(names) - 1})"
