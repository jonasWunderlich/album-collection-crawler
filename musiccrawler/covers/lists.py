"""
Alte Listenformate für den interaktiven Cover-Download (download_covers.py):
TAG-Textdateien (lists/*.txt) und HTML-Tabellen.
"""

import html
import logging
import re
from pathlib import Path
from typing import Dict, List

log = logging.getLogger(__name__)


def parse_music_html(filepath: Path) -> List[Dict[str, str]]:
    """Liest Alben aus einer HTML-Tabelle (mit oder ohne Cover-Spalte)."""
    if not filepath.exists():
        return []
    content = filepath.read_text(encoding="utf-8", errors="replace")

    tr_pattern = re.compile(r"<tr[^>]*>(.*?)</tr>", re.DOTALL | re.IGNORECASE)
    td_pattern = re.compile(r"(<td[^>]*>.*?</td>)", re.DOTALL | re.IGNORECASE)
    tag_pattern = re.compile(r"<[^>]+>")

    def clean(text: str) -> str:
        return " ".join(html.unescape(tag_pattern.sub("", text)).split())

    albums = []
    for row in tr_pattern.finditer(content):
        inner = row.group(1)
        if "<th" in inner.lower():
            continue
        cells = td_pattern.findall(inner)
        if len(cells) < 3:
            continue
        # Spalten: [cover,] rating, artist, album, label, ...
        offset = 1 if 'class="cover-cell"' in cells[0].lower() else 0
        artist = clean(cells[1 + offset]) if len(cells) > 1 + offset else ""
        album = clean(cells[2 + offset]) if len(cells) > 2 + offset else ""
        label = clean(cells[3 + offset]) if len(cells) > 3 + offset else ""
        if artist and album and artist != "?" and album != "?":
            albums.append({"artist": artist, "album": album, "label": label})

    log.info("Gefundene Alben in %s: %d", filepath.name, len(albums))
    return albums


def parse_tags(text: str) -> Dict[str, str]:
    """Liest alle TAG_KEY=VALUE-Paare aus einem Textblock."""
    matches = list(re.finditer(r"TAG_(\w+)=", text))
    data = {}
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        data[match.group(1)] = " ".join(text[match.end():end].strip().split())
    return data


def parse_music_txt(filepath: Path) -> List[Dict[str, str]]:
    """Liest Alben aus einer TAG-Textdatei (Einträge beginnen mit TAG_HIDDEN=)."""
    if not filepath.exists():
        return []
    content = filepath.read_text(encoding="utf-8", errors="replace")
    list_start = content.find("*** Liste")
    records = content[list_start:] if list_start != -1 else content

    albums = []
    for block in re.split(r"(?=TAG_HIDDEN=)", records):
        block = block.strip()
        if not block:
            continue
        tags = parse_tags(block)
        artist = tags.get("ALBUM_ARTIST") or tags.get("ARTIST")
        album = tags.get("ALBUM")
        if artist and album:
            albums.append({"artist": artist, "album": album, "label": tags.get("LABEL", ""), "date": tags.get("DATE", "0000")})

    log.info("Gefundene Alben in %s: %d", filepath.name, len(albums))
    return albums
