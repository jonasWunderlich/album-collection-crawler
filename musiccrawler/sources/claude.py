"""
Texte über die Claude API (Anthropic) erzeugen.

Nur ein dünner Aufruf: Prompt rein, Text raus. Was gefragt wird und wann (Cache), entscheidet der Aufrufer
(export/period_texts.py). Der API-Key kommt aus einer Umgebungsvariable (Standard ANTHROPIC_API_KEY, auch aus .env);
welche, steht in config.json -> export.periods.texts.api_key_env.

Damit die API nie blockt: Anfragen laufen nacheinander, das SDK wiederholt 429/5xx selbst mit Backoff
(max_retries). Kommt danach immer noch ein Rate-Limit, meldet generate() das als RateLimited und der Aufrufer hört
für diesen Lauf auf.
"""

import logging
import os
from dataclasses import dataclass
from typing import Optional

log = logging.getLogger(__name__)

try:  # .env wie bei den anderen Quellen
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # python-dotenv ist optional
    pass

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_KEY_ENV = "ANTHROPIC_API_KEY"
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ClaudeUnavailable(Exception):
    """SDK fehlt, kein API-Key oder die Anfrage wurde abgelehnt."""


class RateLimited(ClaudeUnavailable):
    """Rate-Limit trotz Wiederholungen: für diesen Lauf aufhören."""


@dataclass
class ClaudeSettings:
    model: str = DEFAULT_MODEL
    effort: str = "medium"  # low, medium, high, xhigh, max
    max_tokens: int = 4000
    api_key_env: str = DEFAULT_KEY_ENV
    max_retries: int = 4
    timeout: float = 300.0


class ClaudeWriter:
    """Schreibt Texte mit einem Modell; der Client wird erst beim ersten Text gebaut."""

    def __init__(self, settings: Optional[ClaudeSettings] = None):
        self.settings = settings or ClaudeSettings()
        self._client = None

    @property
    def model(self) -> str:
        return self.settings.model

    def available(self) -> bool:
        return bool(os.environ.get(self.settings.api_key_env))

    def _get_client(self):
        if self._client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise ClaudeUnavailable("Paket 'anthropic' fehlt (pip install anthropic)") from exc
            key = os.environ.get(self.settings.api_key_env)
            if not key:
                raise ClaudeUnavailable(f"kein API-Key in {self.settings.api_key_env}")
            self._client = anthropic.Anthropic(api_key=key, max_retries=self.settings.max_retries,
                                               timeout=self.settings.timeout)
        return self._client

    def generate(self, system: str, prompt: str) -> str:
        """Ein Text; leere Antwort oder Ablehnung -> ClaudeUnavailable."""
        import anthropic

        client = self._get_client()
        try:
            response = client.beta.messages.create(
                model=self.settings.model,
                max_tokens=self.settings.max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": self.settings.effort},
                # lehnt das Modell ab, springt serverseitig ein anderes ein
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.RateLimitError as exc:
            raise RateLimited(str(exc)) from exc
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as exc:
            raise ClaudeUnavailable(str(exc)) from exc
        if response.stop_reason == "refusal":
            raise ClaudeUnavailable("Anfrage abgelehnt")
        text = "".join(block.text for block in response.content if block.type == "text").strip()
        if not text:
            raise ClaudeUnavailable(f"leere Antwort (stop_reason={response.stop_reason})")
        if response.stop_reason == "max_tokens":
            log.warning("Text bei max_tokens abgeschnitten, export.periods.texts.max_tokens erhöhen")
        return text
