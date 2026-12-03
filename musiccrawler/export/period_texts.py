"""
KI-Texte zu Jahren und Jahrzehnten: welche Bedeutung der Zeitraum in der Musikgeschichte hat, mit Bezug auf die
Alben der eigenen Sammlung. Die Texte schreibt ein Claude-Modell (sources/claude.py), sie werden nicht gecrawlt.

Cache: ein JSON pro Zeitraum und Sprache im Crawler-Ordner (export.periods.texts.cache_dir, Standard
export/period-texts), z. B. export/period-texts/year/1979.de.json. Gefunden wird ein Text nur über Zeitraum und
Sprache. Ein vorhandener Text wird NIE von selbst neu geschrieben (jeder Text kostet Geld), auch nicht bei
geänderter Datenlage, anderem Modell oder anderen Listen in year.json/decade.json. Neu geschrieben wird nur, was
fehlt, oder was ausdrücklich verlangt wird: --refresh-period-texts (alle) bzw. --refresh-period-texts 1979 1980s.
Der gespeicherte Fingerabdruck der Fakten im Prompt zeigt nur an, welche Texte veraltet sind.

In year.json/decade.json landen
    text        {"de": "..."} (eine Sprache pro Eintrag in export.periods.texts.languages)
    textSource  {"type": "ai", "model": "...", "generatedAt": "2026-12-02"}
"""

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from ..core import cancel
from ..sources.claude import ClaudeWriter, RateLimited
from .periods import favorite_albums

log = logging.getLogger(__name__)

PROMPT_VERSION = 3  # 2: Lieblingsalben, ohne "was fehlt"; 3: gängige Wortwahl, kein "Nebenweg"
MAX_FAILURES = 3  # so viele Fehler in Folge (z. B. falscher Key), dann keine weiteren Anfragen in diesem Lauf
LANGUAGES = {"de": "Deutsch", "en": "Englisch"}


@dataclass
class TextSettings:
    enabled: bool = True
    cache_dir: str = "export/period-texts"
    languages: List[str] = field(default_factory=lambda: ["de"])
    min_albums: int = 3  # Zeiträume mit weniger Alben bekommen keinen Text
    max_per_run: int = 0  # höchstens so viele neue Texte pro Lauf (0 = alle)
    prompt_albums_year: int = 25
    prompt_albums_decade: int = 40

    @classmethod
    def from_config(cls, cfg: Dict[str, Any]) -> "TextSettings":
        defaults = cls()
        values = {f: cfg.get(f, getattr(defaults, f)) for f in defaults.__dataclass_fields__}
        return cls(**values)


SYSTEM = (
    "Du bist Musikhistoriker und schreibst kurze, kundige Texte für die Website einer privaten Plattensammlung. "
    "Du schreibst sachlich, lebendig und konkret, ohne Werbesprache und ohne Floskeln. Du erfindest nichts: "
    "Wenn du dir bei einem Detail nicht sicher bist, lässt du es weg."
)


def _names(entries: List[Dict[str, Any]], key: str = "name", limit: int = 10) -> List[str]:
    return [e[key] for e in entries[:limit]]


def facts(kind: str, entry: Dict[str, Any], items: List[Dict[str, Any]], settings: TextSettings) -> Dict[str, Any]:
    """Was das Modell über die Sammlung erfährt. Genau das (ohne Zahlen) bildet den Fingerabdruck."""
    limit = settings.prompt_albums_year if kind == "year" else settings.prompt_albums_decade
    albums = [
        f"{', '.join(a['albumArtists'])} - {a['title']}" + (f" ({a['releaseYear']})" if kind == "decade" else "")
        for a in favorite_albums(items, limit)
    ]
    return {
        "period": entry[kind],
        "genres": _names(entry["genres"]),
        "styles": _names(entry["styles"]),
        "typicalStyles": _names(entry["typicalStyles"], limit=8),
        "countries": _names(entry["countries"], "code"),
        "cities": _names(entry["cities"], "key", 5),
        "artists": _names(entry["artists"]),
        "labels": _names(entry["labels"], limit=5),
        "albums": albums,
    }


def build_prompt(kind: str, entry: Dict[str, Any], data: Dict[str, Any], language: str) -> str:
    period = f"das Jahr {data['period']}" if kind == "year" else f"die {data['period']}er-Jahre"
    share = entry["totals"]["share"]
    weight = "einen großen" if share >= 0.05 else "einen mittleren" if share >= 0.02 else "einen kleinen"
    lines = [
        f"Schreibe einen Text über {period} in der Musikgeschichte.",
        "",
        "1. Was hat diesen Zeitraum musikalisch geprägt: wichtige Entwicklungen, neue Genres und Szenen, Technik,",
        "   Gesellschaft, Schlüsselalben und -künstler weltweit. Geh hier ruhig in die Tiefe.",
        "2. Wie spiegelt sich das in dieser Sammlung? Beziehe dich namentlich auf mehrere der unten genannten",
        "   Lieblingsalben und ordne sie ausführlich ein: Was ist typisch für die Zeit, was geht eigene Wege,",
        "   welche Verbindungen gibt es zwischen ihnen und zu den Entwicklungen aus Punkt 1?",
        "",
        "Regeln:",
        f"- Sprache: {LANGUAGES.get(language, language)}.",
        "- 200 bis 320 Wörter, 2 bis 4 Absätze Fließtext, getrennt durch eine Leerzeile.",
        "- Keine Überschrift, keine Aufzählung, kein Markdown.",
        "- Natürliche, gängige Wortwahl; keine ungewöhnlichen oder gestelzten Begriffe.",
        "- Nenne keine Zahlen über die Sammlung (keine Albenzahlen, Anteile oder Bewertungen).",
        "- Du siehst nur einen Ausschnitt der Sammlung. Schreibe deshalb nie, dass etwas in der Sammlung fehlt",
        "  oder nicht vorkommt.",
        "- Erwähne aus der Sammlung nur Alben und Künstler, die unten stehen. Weitere Werke außerhalb der Sammlung",
        "  darfst du als Musikgeschichte nennen, aber nicht so, als stünden sie in der Sammlung.",
        "",
        f"Die Sammlung (dieser Zeitraum macht {weight} Teil davon aus):",
        "- Genres: " + ", ".join(data["genres"]),
        "- Häufigste Styles: " + ", ".join(data["styles"]),
    ]
    if data["typicalStyles"]:
        lines.append("- Hier häufiger als in der übrigen Sammlung: " + ", ".join(data["typicalStyles"]))
    lines += [
        "- Länder: " + ", ".join(data["countries"]),
        "- Städte: " + ", ".join(data["cities"]),
        "- Häufigste Künstler: " + ", ".join(data["artists"]),
        "- Häufigste Labels: " + ", ".join(data["labels"]),
        "- Lieblingsalben (am besten selbst bewertet, beste zuerst):",
        *[f"  - {album}" for album in data["albums"]],
    ]
    return "\n".join(lines)


def fingerprint(kind: str, data: Dict[str, Any], language: str, model: str) -> str:
    payload = {"v": PROMPT_VERSION, "kind": kind, "language": language, "model": model, "facts": data}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


class TextCache:
    """Ein JSON pro Zeitraum und Sprache: {fingerprint, model, generatedAt, text}."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def path(self, kind: str, period: int, language: str) -> Path:
        return self.root / kind / f"{period}.{language}.json"

    def load(self, kind: str, period: int, language: str) -> Optional[Dict[str, Any]]:
        path = self.path(kind, period, language)
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def save(self, kind: str, period: int, language: str, record: Dict[str, Any]) -> None:
        path = self.path(kind, period, language)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")


def wants_refresh(refresh: Optional[Iterable[str]], kind: str, period: int) -> bool:
    """refresh: None = nie; leer = alle; sonst Zeiträume wie "1979" (Jahr) oder "1980s" (Jahrzehnt)."""
    if refresh is None:
        return False
    wanted = set(refresh)
    return not wanted or (f"{period}s" if kind == "decade" else str(period)) in wanted


def add_period_texts(kind: str, entries: List[Dict[str, Any]], items: Dict[int, List[Dict[str, Any]]],
                     writer: Optional[ClaudeWriter], settings: TextSettings, cache: TextCache,
                     budget: Optional[List[int]] = None, phase: Optional[Any] = None,
                     refresh: Optional[Iterable[str]] = None) -> Dict[str, int]:
    """
    Hängt text/textSource an die Einträge (kind "year" oder "decade").

    Ein Text, der schon im Cache liegt, wird immer benutzt und nie von selbst neu geschrieben, auch wenn sich die
    Datenlage geändert hat (zählt dann nur als "outdated"). Neu angefragt werden nur fehlende Texte und, mit
    refresh (--refresh-period-texts), ausdrücklich gewünschte Zeiträume. budget ist ein geteilter Zähler
    [verbleibend] für max_per_run.

    phase (core/run_control.Phase): Fortschritt und Tasten s/q. Danach werden keine neuen Texte mehr angefragt,
    die Texte aus dem Cache kommen trotzdem in die Einträge.
    """
    counts = {"cached": 0, "outdated": 0, "generated": 0, "missing": 0}
    model = writer.model if writer else ""
    stopped = writer is None
    failures = 0
    for entry in entries:
        if entry["totals"]["albums"] < int(settings.min_albums or 0):
            continue
        period = entry[kind]
        if phase is not None and not stopped:
            if phase.stopped:
                stopped = True
            else:
                phase.step(f"{kind} {period}")
        data = facts(kind, entry, items.get(period, []), settings)
        texts, source = {}, None
        for language in settings.languages:
            cached = cache.load(kind, period, language)
            if cached and cached.get("text") and not wants_refresh(refresh, kind, period):
                record = cached
                counts["cached"] += 1
                if cached.get("fingerprint") != fingerprint(kind, data, language, cached.get("model", "")):
                    counts["outdated"] += 1  # nur zur Info: neu nur mit --refresh-period-texts
            elif not stopped and (budget is None or budget[0] != 0):
                stamp = fingerprint(kind, data, language, model)
                try:
                    log.info("KI-Text für %s %s (%s)...", kind, period, language)
                    text = writer.generate(SYSTEM, build_prompt(kind, entry, data, language))
                except cancel.Cancelled:
                    stopped, record = True, cached  # s/q gedrückt: Phase vorbei
                except RateLimited as exc:
                    log.warning("Claude API: Rate-Limit (%s), keine weiteren Texte in diesem Lauf.", exc)
                    stopped, record = True, cached
                except Exception as exc:  # ClaudeUnavailable und alles Unerwartete: Text auslassen, Export läuft weiter
                    log.warning("Claude API: kein Text für %s %s (%s): %s", kind, period, language, exc)
                    record = cached
                    failures += 1
                    if failures >= MAX_FAILURES:
                        log.warning("Claude API: %d Fehler in Folge, keine weiteren Texte in diesem Lauf.", failures)
                        stopped = True
                else:
                    failures = 0
                    record = {"fingerprint": stamp, "model": model, "generatedAt": date.today().isoformat(),
                              "text": text}
                    try:
                        cache.save(kind, period, language, record)
                    except OSError as exc:
                        log.warning("KI-Text für %s %s nicht im Cache gespeichert: %s", kind, period, exc)
                    counts["generated"] += 1
                    if budget is not None and budget[0] > 0:
                        budget[0] -= 1
                if record is cached:
                    counts["cached" if cached else "missing"] += 1
            else:
                record = cached  # beim Neuschreiben gestoppt: alter Text bleibt stehen
                counts["cached" if cached else "missing"] += 1
            if record and record.get("text"):
                texts[language] = record["text"]
                source = source or {"type": "ai", "model": record.get("model"), "generatedAt": record.get("generatedAt")}
        if texts:
            entry["text"] = texts
            entry["textSource"] = source
    return counts
