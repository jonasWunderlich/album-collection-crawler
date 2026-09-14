#!/usr/bin/env python3
"""
summarize_missing_metadata.py - Analyse der Log-Dateien auf fehlende/leere Discogs- und MusicBrainz-Daten.
Erstellt Zusammenfassungen in discogs_missing.json (und discogs_mission.json) sowie musicbrainz_missing.json.
"""

import datetime
import json
from pathlib import Path
from typing import Any, Dict, Tuple


def is_discogs_missing(entry: Any) -> Tuple[bool, str]:
    if not isinstance(entry, dict):
        return True, "invalid_entry"
    if "discogs" not in entry:
        return True, "key_missing"
    dc = entry["discogs"]
    if dc is None or dc == {}:
        return True, "empty_data"
    if isinstance(dc, dict) and dc.get("not_found", False):
        return True, "not_found"
    return False, "present"


def is_musicbrainz_missing(entry: Any) -> Tuple[bool, str]:
    if not isinstance(entry, dict):
        return True, "invalid_entry"
    if "musicbrainz" not in entry:
        return True, "key_missing"
    mb = entry["musicbrainz"]
    if mb is None or mb == {}:
        return True, "empty_data"
    if isinstance(mb, dict) and mb.get("not_found", False):
        return True, "not_found"
    return False, "present"


def generate_missing_summaries(log_dir: Path = Path("log"), base_dir: Path = Path(".")):
    json_files = sorted([
        f for f in log_dir.glob("*.json")
        if not f.name.endswith(("_missing.json", "_mission.json"))
    ])

    total_albums = 0
    now_iso = datetime.datetime.now().astimezone().isoformat()

    dc_reasons: Dict[str, int] = {}
    mb_reasons: Dict[str, int] = {}

    dc_by_year_summary: Dict[str, Dict[str, Any]] = {}
    mb_by_year_summary: Dict[str, Dict[str, Any]] = {}

    dc_missing_by_year: Dict[str, list] = {}
    mb_missing_by_year: Dict[str, list] = {}

    for f in json_files:
        yr = f.stem
        try:
            with open(f, "r", encoding="utf-8") as fp:
                data = json.load(fp)
        except Exception as e:
            print(f"Warnung: Konnte {f} nicht lesen: {e}")
            continue

        yr_count = len(data)
        total_albums += yr_count

        dc_missing_list = []
        mb_missing_list = []

        for key, entry in data.items():
            dc_miss, dc_reason = is_discogs_missing(entry)
            if dc_miss:
                dc_reasons[dc_reason] = dc_reasons.get(dc_reason, 0) + 1
                dc_missing_list.append(key)

            mb_miss, mb_reason = is_musicbrainz_missing(entry)
            if mb_miss:
                mb_reasons[mb_reason] = mb_reasons.get(mb_reason, 0) + 1
                mb_missing_list.append(key)

        dc_pct = round((len(dc_missing_list) / yr_count * 100), 2) if yr_count > 0 else 0.0
        mb_pct = round((len(mb_missing_list) / yr_count * 100), 2) if yr_count > 0 else 0.0

        dc_by_year_summary[yr] = {
            "total_albums": yr_count,
            "missing_count": len(dc_missing_list),
            "missing_percentage": dc_pct,
        }
        mb_by_year_summary[yr] = {
            "total_albums": yr_count,
            "missing_count": len(mb_missing_list),
            "missing_percentage": mb_pct,
        }

        if dc_missing_list:
            dc_missing_by_year[yr] = dc_missing_list
        if mb_missing_list:
            mb_missing_by_year[yr] = mb_missing_list

    dc_total_missing = sum(s["missing_count"] for s in dc_by_year_summary.values())
    mb_total_missing = sum(s["missing_count"] for s in mb_by_year_summary.values())

    dc_report = {
        "source": "Discogs",
        "generated_at": now_iso,
        "summary": {
            "total_albums": total_albums,
            "missing_count": dc_total_missing,
            "missing_percentage": round(dc_total_missing / total_albums * 100, 2) if total_albums else 0,
            "present_count": total_albums - dc_total_missing,
            "present_percentage": round((total_albums - dc_total_missing) / total_albums * 100, 2) if total_albums else 0,
            "breakdown_by_reason": dc_reasons,
        },
        "by_year_summary": dc_by_year_summary,
        "missing_albums_by_year": dc_missing_by_year,
    }

    mb_report = {
        "source": "MusicBrainz",
        "generated_at": now_iso,
        "summary": {
            "total_albums": total_albums,
            "missing_count": mb_total_missing,
            "missing_percentage": round(mb_total_missing / total_albums * 100, 2) if total_albums else 0,
            "present_count": total_albums - mb_total_missing,
            "present_percentage": round((total_albums - mb_total_missing) / total_albums * 100, 2) if total_albums else 0,
            "breakdown_by_reason": mb_reasons,
        },
        "by_year_summary": mb_by_year_summary,
        "missing_albums_by_year": mb_missing_by_year,
    }

    # Write target files in both log/ and root for convenience
    paths_dc = [
        log_dir / "discogs_mission.json",
    ]
    paths_mb = [
        log_dir / "musicbrainz_missing.json",
    ]

    dc_json_str = json.dumps(dc_report, indent=2, ensure_ascii=False)
    for p in paths_dc:
        p.write_text(dc_json_str, encoding="utf-8")
        print(f"Gespeichert: {p}")

    mb_json_str = json.dumps(mb_report, indent=2, ensure_ascii=False)
    for p in paths_mb:
        p.write_text(mb_json_str, encoding="utf-8")
        print(f"Gespeichert: {p}")

    return dc_report, mb_report


if __name__ == "__main__":
    generate_missing_summaries()
