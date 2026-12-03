#!/usr/bin/env python3
"""
revise_period_texts.py - einzelne KI-Texte zu Jahren/Jahrzehnten mit Opus überarbeiten lassen (kostet Geld).

Fragt, welche Texte, zeigt die geschätzten Kosten und fragt vor dem Start noch einmal nach. Das Modell bekommt nur
den alten Text und eine kurze Anweisung (keine "was fehlt"-Aussagen, natürliche Wortwahl, optional eigene Wünsche).
Der alte Text bleibt in der Cache-Datei unter "previousTexts". Danach den Export laufen lassen.

    python revise_period_texts.py                    # Auswahl aus der Liste
    python revise_period_texts.py 1980s 1979         # diese Zeiträume, fragt trotzdem vor dem Start
    python revise_period_texts.py --model claude-sonnet-5-5
"""

import argparse
import sys
from pathlib import Path

from musiccrawler.core.config import load_config
from musiccrawler.export.period_text_revise import cached_texts, estimate_cost, revise
from musiccrawler.export.period_texts import TextSettings
from musiccrawler.sources.claude import ClaudeSettings, ClaudeUnavailable, ClaudeWriter


def preview(text: str, width: int = 70) -> str:
    first = " ".join(text.split())
    return first[:width] + ("…" if len(first) > width else "")


def main() -> None:
    parser = argparse.ArgumentParser(description="Vorhandene KI-Texte gezielt überarbeiten lassen.")
    parser.add_argument("periods", nargs="*", help="z. B. 1979 1980s (ohne Angabe: Auswahl aus der Liste)")
    parser.add_argument("--config", "-c", type=Path, default=Path("config.json"))
    parser.add_argument("--model", default=None, help="Modell (Standard: export.periods.texts.model)")
    args = parser.parse_args()

    try:
        import questionary
    except ImportError:
        sys.exit("questionary fehlt: pip install -r requirements.txt")

    texts_cfg = load_config(args.config).get("export", {}).get("periods", {}).get("texts", {})
    settings = ClaudeSettings(**{k: texts_cfg[k] for k in ClaudeSettings.__dataclass_fields__ if k in texts_cfg})
    if args.model:
        settings.model = args.model
    writer = ClaudeWriter(settings)
    if not writer.available():
        sys.exit(f"Kein API-Key in {settings.api_key_env} (.env).")

    texts = cached_texts(Path(TextSettings.from_config(texts_cfg).cache_dir))
    if not texts:
        sys.exit("Keine KI-Texte im Cache.")

    if args.periods:
        wanted = set(args.periods)
        chosen = [t for t in texts if (f"{t.period}s" if t.kind == "decade" else str(t.period)) in wanted]
    else:
        choices = [questionary.Choice(f"{t.label:>6} ({t.language})  {preview(t.text)}", value=t) for t in texts]
        chosen = questionary.checkbox("Welche Texte überarbeiten? (Leertaste wählt, Enter bestätigt)", choices=choices).ask() or []
    if not chosen:
        print("Nichts ausgewählt.")
        return

    extra = questionary.text("Zusätzlicher Wunsch an die Überarbeitung (leer = keiner):").ask() or ""
    cost = estimate_cost(chosen, settings.model, extra)
    print(f"\n{len(chosen)} Texte mit {settings.model}, geschätzt ca. {cost:.2f} $ (≈ {cost / len(chosen) * 100:.1f} Cent pro Text).")
    if not questionary.confirm("Jetzt überarbeiten?", default=False).ask():
        print("Abgebrochen, nichts ausgegeben.")
        return

    done = 0
    for item in chosen:
        print(f"\n== {item.label} ({item.language}) ...")
        try:
            new_text = revise(item, writer, extra)
        except ClaudeUnavailable as exc:
            print(f"   Fehler, Text bleibt unverändert: {exc}")
            continue
        done += 1
        print(new_text)
    print(f"\n{done} von {len(chosen)} Texten überarbeitet. Jetzt export_enriched_library.py laufen lassen.")


if __name__ == "__main__":
    main()
