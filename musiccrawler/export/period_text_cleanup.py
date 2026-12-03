"""
Vorhandene KI-Texte (export/period-texts) lokal nachbessern, ohne neue API-Aufrufe.

    Sätze, die behaupten, etwas fehle in der Sammlung, werden entfernt (der alte Prompt fragte "was fehlt
    auffällig?", das Modell sah aber nur einen Ausschnitt). Leere Absätze fallen weg.
    "Nebenweg" wird zu "Sonderweg" (gleiche Endungen: -weg, -wege, -wegen, -wegs).

Erst prüfen (zeigt die Änderungen), dann schreiben: clean_period_texts.py bzw. clean_period_texts.py --apply.
Ein bearbeiteter Text behält Fingerabdruck, Modell und Datum und bekommt "cleanedAt".
"""

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterator, List, Tuple

# Aussagen über Fehlendes in der Sammlung
MISSING = re.compile(
    r"\b(fehl(t|en|te|ten|end\w*)|vermiss\w*|nicht vertreten|nicht vorhanden|Lücke\w*|Leerstelle\w*|"
    r"sucht man (hier )?vergeblich|bleib\w* außen vor|kommt nicht vor|kommen nicht vor|abwesend\w*|"
    r"Abwesenheit)\b",
    re.IGNORECASE,
)
WORDS = [(re.compile(r"\bNebenweg"), "Sonderweg"), (re.compile(r"\bnebenweg"), "sonderweg")]

# kein Satzende nach Abkürzungen und Ordnungszahlen ("z. B.", "20. Jahrhundert"); Jahreszahlen ("1979.") schon
ABBREVIATIONS = re.compile(r"(\b(z|u|d|o|s|v|Chr|bzw|etc|ca|Nr|St|Dr|vgl|sog|usw|inkl|bspw)|(?<!\d)\d{1,2})\.$")


@dataclass
class Change:
    path: Path
    removed: List[str] = field(default_factory=list)
    replaced: int = 0
    text: str = ""


def sentences(paragraph: str) -> List[str]:
    parts = re.split(r"(?<=[.!?…])\s+(?=[„\"»(A-ZÄÖÜ])", paragraph.strip())
    result: List[str] = []
    for part in parts:
        if result and ABBREVIATIONS.search(result[-1]):
            result[-1] += " " + part  # war kein Satzende
        else:
            result.append(part)
    return [s for s in result if s]


def clean_text(text: str) -> Tuple[str, List[str], int]:
    """(neuer Text, entfernte Sätze, Anzahl ersetzter Wörter)"""
    removed: List[str] = []
    paragraphs = []
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        kept = []
        for sentence in sentences(paragraph):
            if MISSING.search(sentence):
                removed.append(sentence)
            else:
                kept.append(sentence)
        if kept:
            paragraphs.append(" ".join(kept))
    cleaned = "\n\n".join(paragraphs)
    replaced = 0
    for pattern, word in WORDS:
        cleaned, n = pattern.subn(word, cleaned)
        replaced += n
    return cleaned, removed, replaced


def cache_files(cache_dir: Path) -> Iterator[Path]:
    for kind in ("decade", "year"):
        yield from sorted((Path(cache_dir) / kind).glob("*.json"))


def clean_cache(cache_dir: Path, apply: bool = False) -> List[Change]:
    """Alle Texte im Cache prüfen; mit apply=True geänderte Dateien schreiben."""
    changes = []
    for path in cache_files(cache_dir):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        text = record.get("text") or ""
        cleaned, removed, replaced = clean_text(text)
        if not removed and not replaced:
            continue
        changes.append(Change(path, removed, replaced, cleaned))
        if apply:
            record["text"] = cleaned
            record["cleanedAt"] = date.today().isoformat()
            path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    return changes
