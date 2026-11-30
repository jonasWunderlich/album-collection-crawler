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
"""

import logging
import signal
import sys
import threading
import time
from typing import Optional

log = logging.getLogger(__name__)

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

    # ── Status ────────────────────────────────────────────────────────────

    @property
    def stopped(self) -> bool:
        """True, sobald die Phase übersprungen oder der Lauf beendet werden soll."""
        return self.skip_requested or self.quit_requested

    def step(self, label: str) -> None:
        """Meldet den nächsten Eintrag und zeigt den Fortschritt an."""
        self.done += 1
        now = time.monotonic()
        if self.done == self.total or now - self._last_progress >= self.progress_seconds:
            self._last_progress = now
            log.info("[%s %d/%d%s] %s", self.name, self.done, self.total, self._eta(), label)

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
        hint = " · [s] überspringen [q] beenden" if self._start_key_listener() else ""
        log.info("── Phase: %s (%d Einträge)%s", self.name, self.total, hint)
        self._install_sigint_handler()
        return self

    def __exit__(self, *exc) -> bool:
        self._stop_key_listener()
        self._restore_sigint_handler()
        if self.quit_requested:
            log.info("── Phase %s abgebrochen nach %d/%d Einträgen.", self.name, self.done, self.total)
        elif self.skip_requested:
            log.info("── Phase %s übersprungen nach %d/%d Einträgen.", self.name, self.done, self.total)
        return False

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
                log.warning("Überspringe Phase %s nach dem aktuellen Eintrag ...", self.name)
            elif key == "q" and not self.quit_requested:
                self.quit_requested = True
                log.warning("Beende den Lauf nach dem aktuellen Eintrag und speichere ...")
