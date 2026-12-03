"""
Texte über die Claude API (Anthropic) erzeugen.

Nur ein dünner Aufruf: Prompt rein, Text raus. Was gefragt wird und wann (Cache), entscheidet der Aufrufer
(export/period_texts.py). Der API-Key kommt aus einer Umgebungsvariable (Standard ANTHROPIC_API_KEY, auch aus .env);
welche, steht in config.json -> export.periods.texts.api_key_env.

Direkt per HTTP über sources/http.py statt mit dem anthropic-SDK: keine zusätzliche Abhängigkeit, kein natives
pydantic_core (lädt z. B. unter neuen Python-Versionen nicht), und dieselben Regeln wie bei allen Quellen.

Damit die API nie blockt: Anfragen laufen nacheinander; 429 pausiert den Host (Retry-After), 5xx/529 werden mit
wachsender Wartezeit wiederholt. Bleibt es beim Rate-Limit oder ist der Host gesperrt, meldet generate() das als
RateLimited und der Aufrufer hört für diesen Lauf auf.
"""

import json
import logging
import os
import urllib.error
from dataclasses import dataclass
from typing import Any, Dict, Optional

from ..core import cancel
from . import breaker, http

log = logging.getLogger(__name__)

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_KEY_ENV = "ANTHROPIC_API_KEY"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

RETRY = http.RetryPolicy(
    attempts=4,
    retry_status=lambda status: status >= 500,  # 500, 502, 503, 529 (überlastet)
    status_wait=lambda status, attempt: min(10.0 * 2 ** attempt, 120.0),
    error_wait=lambda attempt: min(10.0 * 2 ** attempt, 120.0),
)


class ClaudeUnavailable(Exception):
    """Kein API-Key, Fehler der API oder die Anfrage wurde abgelehnt."""


class RateLimited(ClaudeUnavailable):
    """Rate-Limit trotz Pausen oder Host gesperrt: für diesen Lauf aufhören."""


@dataclass
class ClaudeSettings:
    model: str = DEFAULT_MODEL
    effort: str = "medium"  # low, medium, high, xhigh, max
    max_tokens: int = 4000
    api_key_env: str = DEFAULT_KEY_ENV
    timeout: float = 300.0


def _error_message(err: urllib.error.HTTPError) -> str:
    try:
        body = json.loads(err.read().decode("utf-8"))
        return f"HTTP {err.code}: {body['error']['message']}"
    except Exception:
        return f"HTTP {err.code}"


class ClaudeWriter:
    """Schreibt Texte mit einem Modell."""

    def __init__(self, settings: Optional[ClaudeSettings] = None):
        self.settings = settings or ClaudeSettings()

    @property
    def model(self) -> str:
        return self.settings.model

    def available(self) -> bool:
        return bool(os.environ.get(self.settings.api_key_env))

    def request_body(self, system: str, prompt: str) -> Dict[str, Any]:
        return {
            "model": self.settings.model,
            "max_tokens": self.settings.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "output_config": {"effort": self.settings.effort},
            "fallbacks": "default",  # lehnt das Modell ab, springt serverseitig ein anderes ein
        }

    def generate(self, system: str, prompt: str) -> str:
        """Ein Text; Fehler, leere Antwort oder Ablehnung -> ClaudeUnavailable."""
        key = os.environ.get(self.settings.api_key_env)
        if not key:
            raise ClaudeUnavailable(f"kein API-Key in {self.settings.api_key_env}")
        headers = {
            "Content-Type": "application/json",
            "x-api-key": key,
            "anthropic-version": API_VERSION,
            "anthropic-beta": FALLBACK_BETA,
        }
        data = json.dumps(self.request_body(system, prompt), ensure_ascii=False).encode("utf-8")
        try:
            response = http.fetch(API_URL, data=data, headers=headers, method="POST",
                                  timeout=self.settings.timeout, retry=RETRY).json()
        except breaker.SourceUnavailable as exc:  # Host nach Fehlern vorübergehend gesperrt
            raise RateLimited(str(exc) or "Host gesperrt") from exc
        except cancel.Cancelled:  # s/q: Phase überspringen bzw. Lauf beenden, der Aufrufer hört auf
            raise
        except urllib.error.HTTPError as err:
            message = _error_message(err)
            if err.code == 429:
                raise RateLimited(message) from err
            raise ClaudeUnavailable(message) from err
        except Exception as exc:  # Netzwerk, Timeout, kaputtes JSON
            raise ClaudeUnavailable(f"{type(exc).__name__}: {exc}") from exc

        stop_reason = response.get("stop_reason")
        if stop_reason == "refusal":
            raise ClaudeUnavailable("Anfrage abgelehnt")
        text = "".join(block.get("text", "") for block in response.get("content") or []
                       if block.get("type") == "text").strip()
        if not text:
            raise ClaudeUnavailable(f"leere Antwort (stop_reason={stop_reason})")
        if stop_reason == "max_tokens":
            log.warning("Text bei max_tokens abgeschnitten, export.periods.texts.max_tokens erhöhen")
        return text
