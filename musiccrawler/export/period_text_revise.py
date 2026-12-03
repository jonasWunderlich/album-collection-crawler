"""
Einzelne vorhandene KI-Texte (export/period-texts) gezielt mit einem Modell überarbeiten lassen.

Das Modell bekommt nur den alten Text und eine kurze Anweisung (keine Albenlisten), deshalb ist das deutlich
günstiger als neu schreiben. Der alte Text bleibt im Cache unter "previousTexts" erhalten.
Bedienung: revise_period_texts.py (fragt, welche Texte, zeigt die Kosten und fragt vor jedem API-Aufruf nach).
"""

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..sources.claude import ClaudeWriter

# grobe Preise pro 1 Mio. Tokens (Eingabe, Ausgabe) in US-Dollar, nur für die Kostenschätzung
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.1, 0.5)}
CHARS_PER_TOKEN = 3.5
THINKING_FACTOR = 1.5  # Ausgabe inkl. Nachdenken, grob

SYSTEM = (
    "Du bist Lektor für Texte über Musikgeschichte auf der Website einer privaten Plattensammlung. "
    "Du überarbeitest behutsam: Inhalt, Länge, Ton und Absatzstruktur bleiben, so weit es geht, erhalten."
)

RULES = [
    "Entferne oder ersetze jede Aussage, dass etwas in der Sammlung fehle, nicht vorkomme oder vermisst werde. "
    "Der Text kennt nur einen Ausschnitt der Sammlung. Fülle die Lücke mit einer passenden Einordnung der "
    "genannten Alben oder der Musikgeschichte, ohne neue Alben der Sammlung zu erfinden.",
    "Ersetze ungewöhnliche oder gestelzte Wörter (zum Beispiel „Nebenweg“) durch natürliche, gängige Wortwahl.",
    "Keine Überschrift, keine Aufzählung, kein Markdown. Absätze durch eine Leerzeile trennen.",
    "Gib nur den überarbeiteten Text zurück, ohne Kommentar.",
]


@dataclass
class CachedText:
    kind: str  # year / decade
    period: int
    language: str
    path: Path
    record: Dict[str, Any]

    @property
    def label(self) -> str:
        return f"{self.period}er" if self.kind == "decade" else str(self.period)

    @property
    def text(self) -> str:
        return self.record.get("text") or ""


def cached_texts(cache_dir: Path) -> List[CachedText]:
    """Alle Texte im Cache: erst Jahrzehnte, dann Jahre, jeweils aufsteigend."""
    result = []
    for kind in ("decade", "year"):
        for path in sorted((Path(cache_dir) / kind).glob("*.json")):
            period, _, language = path.stem.partition(".")
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if period.isdigit() and record.get("text"):
                result.append(CachedText(kind, int(period), language, path, record))
    return sorted(result, key=lambda t: (t.kind != "decade", t.period, t.language))


def build_prompt(text: str, extra: str = "") -> str:
    rules = RULES + ([extra.strip()] if extra.strip() else [])
    lines = ["Überarbeite diesen Text nach diesen Regeln:", *[f"- {rule}" for rule in rules], "", "Text:", "", text]
    return "\n".join(lines)


def estimate_cost(texts: List[CachedText], model: str, extra: str = "") -> float:
    """Geschätzte Kosten in US-Dollar für die Überarbeitung dieser Texte."""
    price_in, price_out = PRICES.get(model, PRICES["claude-opus-5-5"])
    total = 0.0
    for item in texts:
        tokens_in = (len(SYSTEM) + len(build_prompt(item.text, extra))) / CHARS_PER_TOKEN
        tokens_out = len(item.text) / CHARS_PER_TOKEN * THINKING_FACTOR
        total += (tokens_in * price_in + tokens_out * price_out) / 1_000_000
    return total


def revise(item: CachedText, writer: ClaudeWriter, extra: str = "", today: Optional[str] = None) -> str:
    """Überarbeitet einen Text und speichert ihn; der alte Text wandert nach previousTexts."""
    new_text = writer.generate(SYSTEM, build_prompt(item.text, extra))
    record = dict(item.record)
    previous = list(record.get("previousTexts") or [])
    previous.append({"text": item.text, "model": record.get("model"), "generatedAt": record.get("generatedAt")})
    record.update({"text": new_text, "previousTexts": previous, "revisedBy": writer.model,
                   "revisedAt": today or date.today().isoformat()})
    item.path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    item.record = record
    return new_text
