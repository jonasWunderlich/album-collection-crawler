"""
Laufsteuerung für lange Crawling-Phasen.

Eine Phase (z. B. "Alben anreichern") kann während des Laufs gesteuert werden:

    s          aktuelle Phase beenden, mit der nächsten weitermachen; laufende Anfragen werden abgebrochen
               (core/cancel.py), die laufenden Einträge mit dem bisher Gefundenen gespeichert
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

Mehrere Einträge gleichzeitig: core/workers.py (run_parallel) mit derselben Phase.

Tasten werden nur gelesen, wenn das Programm in einem Terminal läuft (macOS/Linux).
Ohne Terminal (z. B. in Cron-Jobs) funktioniert nur Strg+C.

Im Terminal mit rich (core/console.py) zeigt jede Phase einen farbigen Fortschrittsbalken mit
Restzeit, dem aktuellen Eintrag und den Tasten. Sonst gibt es Fortschritts-Zeilen im Log wie bisher.
"""

import logging
import signal
import sys
import threading
import time
from typing import Any, Dict, Optional

from . import cancel
from .console import console, fancy_enabled, progress_display

log = logging.getLogger(__name__)

KEYS_HINT = "[key] s [/][hint] überspringen[/]  [key] q [/][hint] beenden[/]"

try:  # Tastatur-Steuerung gibt es nur auf Unix-Systemen
    import select
    import termios
    import tty
except ImportError:  # pragma: no cover - Windows
    termios = None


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
        self.worker_count = 1
        self._worker_labels: Dict[int, str] = {}
        self._worker_tasks: Dict[int, Any] = {}

    # ── Status ────────────────────────────────────────────────────────────

    @property
    def stopped(self) -> bool:
        """True, sobald die Phase übersprungen oder der Lauf beendet werden soll."""
        return self.skip_requested or self.quit_requested

    def step(self, label: str) -> None:
        """Meldet den nächsten Eintrag und zeigt den Fortschritt an."""
        self.done += 1
        if self._progress is not None:
            shown = f"{len([w for w in self._worker_labels.values() if w]) + 1} laufen" if self.worker_count > 1 else label
            self._progress.update(self._task, completed=self.done, label=shown)
            return
        now = time.monotonic()
        if self.done == self.total or now - self._last_progress >= self.progress_seconds:
            self._last_progress = now
            running = [w for w in self._worker_labels.values() if w]
            if self.worker_count > 1 and running:
                log.info("[%s %d/%d%s · %d Worker] %s", self.name, self.done, self.total, self._eta(), self.worker_count,
                         " | ".join(running[: self.worker_count - 1] + [label]))
            else:
                log.info("[%s %d/%d%s] %s", self.name, self.done, self.total, self._eta(), label)

    # ── Worker (core/workers.py) ──────────────────────────────────────────

    def start_workers(self, count: int) -> None:
        """Ab jetzt laufen `count` Einträge gleichzeitig; im Terminal bekommt jeder Worker eine eigene Zeile."""
        self.worker_count = count
        if self._progress is None:
            log.info("   %s läuft mit %d Workern gleichzeitig.", self.name, count)
            return
        self._progress.update(self._task, workers=f"[dim]{count}×[/]")
        for slot in range(count):
            self._worker_tasks[slot] = self._progress.add_task("", total=None, name="", label="", status="", worker=True)

    def worker(self, slot: int, label: str) -> None:
        """Was Worker `slot` gerade bearbeitet ("" = frei)."""
        self._worker_labels[slot] = label
        task = self._worker_tasks.get(slot)
        if task is not None and self._progress is not None:
            text = f"[dim]  └ [{slot + 1}][/] {label}" if label else f"[dim]  └ [{slot + 1}]  frei[/]"
            self._progress.update(task, name=text)

    def stop_workers(self) -> None:
        if self._progress is not None:
            for task in self._worker_tasks.values():
                self._progress.remove_task(task)
        self._worker_tasks.clear()
        self._worker_labels.clear()

    def _rate(self) -> str:
        minutes = (time.monotonic() - self._started) / 60
        if self.done < 2 or minutes < 0.05:
            return ""
        workers = f", {self.worker_count} Worker" if self.worker_count > 1 else ""
        return f" · {self.done / minutes:.0f}/min{workers}"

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
        cancel.reset()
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
        elif not self.stopped:
            minutes, seconds = divmod(int(time.monotonic() - self._started), 60)
            log.info("── Phase %s fertig: %d Einträge in %d:%02d min%s", self.name, self.done, minutes, seconds, self._rate())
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
        self._task = self._progress.add_task(self.name, total=self.total or None, name=f"[phase]{self.name}[/]", label="", status=status, workers="")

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
            status = f"[ok]✓ fertig[/] [dim]in {took}{self._rate()}[/]"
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
        cancel.request_stop()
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
                cancel.request_stop()
                self._set_status("[warn]⏭ überspringe nach den laufenden Einträgen …[/]")
                log.warning("Überspringe Phase %s nach dem aktuellen Eintrag ...", self.name)
            elif key == "q" and not self.quit_requested:
                self.quit_requested = True
                cancel.request_stop()
                self._set_status("[warn]■ beende nach den laufenden Einträgen …[/]")
                log.warning("Beende den Lauf nach dem aktuellen Eintrag und speichere ...")
