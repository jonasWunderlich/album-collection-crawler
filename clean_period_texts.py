#!/usr/bin/env python3
"""
clean_period_texts.py - vorhandene KI-Texte zu Jahren/Jahrzehnten nachbessern, ohne neue API-Aufrufe (kostenlos).

Entfernt Sätze, die behaupten, etwas fehle in der Sammlung, und ersetzt "Nebenweg" durch "Sonderweg".
Ohne --apply wird nur angezeigt, was sich ändern würde.

    python clean_period_texts.py            # prüfen
    python clean_period_texts.py --apply    # schreiben, danach den Export laufen lassen
"""

import argparse
from pathlib import Path

from musiccrawler.core.config import load_config
from musiccrawler.export.period_text_cleanup import clean_cache
from musiccrawler.export.period_texts import TextSettings


def main() -> None:
    parser = argparse.ArgumentParser(description="KI-Texte im Cache nachbessern (ohne API).")
    parser.add_argument("--config", "-c", type=Path, default=Path("config.json"))
    parser.add_argument("--cache-dir", type=Path, default=None, help="statt export.periods.texts.cache_dir")
    parser.add_argument("--apply", action="store_true", help="Änderungen schreiben (sonst nur anzeigen)")
    args = parser.parse_args()

    texts_cfg = load_config(args.config).get("export", {}).get("periods", {}).get("texts", {})
    cache_dir = args.cache_dir or Path(TextSettings.from_config(texts_cfg).cache_dir)
    changes = clean_cache(cache_dir, apply=args.apply)
    for change in changes:
        print(f"\n== {change.path}")
        for sentence in change.removed:
            print(f"   - entfernt: {sentence}")
        if change.replaced:
            print(f"   ~ {change.replaced}x Nebenweg -> Sonderweg")
    removed = sum(len(c.removed) for c in changes)
    print(f"\n{len(changes)} Texte betroffen, {removed} Sätze entfernt, "
          f"{sum(c.replaced for c in changes)} Wörter ersetzt in {cache_dir}.")
    if changes and not args.apply:
        print("Nichts geschrieben. Mit --apply übernehmen, danach export_enriched_library.py laufen lassen.")


if __name__ == "__main__":
    main()
