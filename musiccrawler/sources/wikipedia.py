"""
Wikipedia (MediaWiki API): kompletter Artikeltext als reiner Text.

Ein Request pro Artikel liefert Titel, URL, Volltext und Hauptbild. Die
Einleitung (summary) ist der Text vor der ersten Zwischenüberschrift.
Texte stehen unter CC BY-SA 4.0 und brauchen eine Quellenangabe.
"""

import re
import urllib.parse
from typing import Any, Dict, Optional, Tuple

from .http import fetch_json

LICENSE = "CC BY-SA 4.0"


def parse_url(url: str) -> Optional[Tuple[str, str]]:
    """'https://en.wikipedia.org/wiki/GI_(album)' -> ('en', 'GI (album)')."""
    match = re.match(r"https?://([a-z\-]+)\.(?:m\.)?wikipedia\.org/wiki/(.+)", url or "")
    if not match:
        return None
    return match.group(1), urllib.parse.unquote(match.group(2)).replace("_", " ")


def split_sections(text: str) -> Dict[str, str]:
    """
    Zerlegt den Klartext in Abschnitte: {"": Einleitung, "Critical reception": "...", ...}.
    Überschriften stehen im Klartext als '== Titel ==' (Unterabschnitte mit mehr '=').
    """
    sections: Dict[str, str] = {}
    current = ""
    lines = []
    for line in text.splitlines():
        heading = re.match(r"^(={2,})\s*(.*?)\s*\1\s*$", line)
        if heading and len(heading.group(1)) == 2:
            sections[current] = "\n".join(lines).strip()
            current, lines = heading.group(2), []
        else:
            lines.append(line)
    sections[current] = "\n".join(lines).strip()
    return sections


def fetch_article(lang: str, title: str) -> Optional[Dict[str, Any]]:
    """
    Lädt einen Artikel. Gibt None zurück, wenn es ihn nicht gibt.

    Ergebnis: {lang, title, url, summary, text, image, license}
    """
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "redirects": "1",
            "titles": title,
            "prop": "extracts|info|pageimages",
            "explaintext": "1",
            "inprop": "url",
            "piprop": "thumbnail|original",
            "pithumbsize": "1200",  # Vorschaubild: auch SVG-Logos kommen so als PNG
        }
    )
    data = fetch_json(f"https://{lang}.wikipedia.org/w/api.php?{params}")
    pages = data.get("query", {}).get("pages", [])
    if not pages or pages[0].get("missing") or not pages[0].get("extract"):
        return None
    page = pages[0]
    text = page["extract"].strip()
    return {
        "lang": lang,
        "title": page.get("title", title),
        "url": page.get("fullurl", ""),
        "summary": split_sections(text).get("", ""),
        "text": text,
        "image": (page.get("thumbnail") or {}).get("source") or (page.get("original") or {}).get("source", ""),
        "license": LICENSE,
    }
