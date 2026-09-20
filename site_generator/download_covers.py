#!/usr/bin/env python3
"""
Album Cover Downloader
Parst eine HTML-Datei mit Musikalben (Format: Künstler, Album, Label, Land, Genre)
und lädt passende Album-Cover in Originalgröße herunter.
Zusätzlich wird eine auf 300px Breite skalierte Version im Unterordner 'thumbs/' gespeichert.

Quellen (in dieser Reihenfolge):
  1. MusicBrainz + Cover Art Archive (kostenlos, kein API-Key nötig)
  2. Last.fm API  (LAST_FM_API_KEY als Env-Variable oder in der Konfiguration setzen)
  3. iTunes Search API (kein Key nötig, aber nur 100px → hochskaliert)

Requirements für Thumbnails: pip install Pillow
"""

import os
import re
import sys
import time

# ── Architektur-Guard ────────────────────────────────────────────────────────
# Auf Apple-Silicon muss Python als arm64 laufen, damit Pillow korrekt lädt.
# Wird das Skript unter Rosetta (x86_64) gestartet, startet es sich selbst
# transparent als arm64 neu.
import platform as _platform, subprocess as _subprocess
if _platform.machine() == "x86_64" and sys.platform == "darwin":
    _result = _subprocess.run(
        ["arch", "-arm64", sys.executable] + sys.argv,
        env=os.environ,
    )
    sys.exit(_result.returncode)
del _platform, _subprocess
# ─────────────────────────────────────────────────────────────────────────────
import json
import html
import logging
import argparse
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path
from typing import Optional, List, Dict, Tuple
import shutil

# Fuzzy search
try:
    from thefuzz import fuzz, process
except ImportError:
    fuzz = None
    process = None

# ── Konfiguration ────────────────────────────────────────────────────────────

LAST_FM_API_KEY = os.environ.get("LAST_FM_API_KEY", "")   # optional
OUTPUT_DIR       = Path("covers")
LOCAL_SEARCH_DIR = Path("album_covers/local")
REPLACEMENTS_DIR = Path("album_covers/replacements")
PROCESSED_DIR    = Path("album_covers/processed")
THUMB_SIZE       = 400           # Breite der Thumbnail-Version in Pixel
MAX_ORIGINAL_WIDTH = 1400       # Maximale Breite für das "Original"-Cover
DELAY_BETWEEN   = 1.0           # Sekunden zwischen API-Anfragen (Rate-Limit)
INPUT_FILE      = Path("music.html")
LOG_DIR            = Path("log")
USER_AGENT      = "MusicCoverDownloader/1.0 (github.com/example)"

# New Structure
ALBUM_COVERS_ORG   = Path("album_covers/org")
ALBUM_COVERS_THUMB = Path("export/thumb")
LISTS_DIR          = Path("lists")
EXPORT_DIR         = Path("export")
FUZZY_THRESHOLD    = 90  # Tolerance for fuzzy search (0-100)
LEGACY_LOG_FILE    = Path("log/legacy/download_status.json")

# ── Logging ──────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ── Hilfsfunktionen ──────────────────────────────────────────────────────────

def http_get(url: str, headers: dict = None, timeout: int = 15) -> Optional[bytes]:
    """Einfacher HTTP-GET, gibt bytes oder None zurück."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        log.debug("HTTP %s für %s", e.code, url)
        return None
    except Exception as e:
        log.debug("Fehler bei %s: %s", url, e)
        return None


try:
    from .utils import sanitize_filename, get_cover_stem, get_cover_filename
except ImportError:
    from site_generator.utils import sanitize_filename, get_cover_stem, get_cover_filename


# ── Persistent Log ────────────────────────────────────────────────────────────

def get_log_path(tag_date: str) -> Path:
    """Gibt den Pfad zur Logdatei für ein bestimmtes Jahr zurück."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    return LOG_DIR / f"{tag_date}.json"

def load_log(tag_date: str) -> dict:
    log_file = get_log_path(tag_date)
    if log_file.exists():
        try:
            return json.loads(log_file.read_text(encoding="utf-8"))
        except:
            return {}
    return {}

def save_log(tag_date: str, data: dict):
    log_file = get_log_path(tag_date)
    log_file.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8")


# ── HTML-Parser ──────────────────────────────────────────────────────────────

def parse_music_html(filepath: Path) -> list[dict]:
    """
    Liest die HTML-Datei und extrahiert Alben.
    Unterstützt sowohl das ursprüngliche Format als auch das Format mit Cover-Spalte.
    """
    if not filepath.exists():
        return []
    content = filepath.read_text(encoding="utf-8", errors="replace")

    tr_pattern = re.compile(r"<tr[^>]*>(.*?)</tr>", re.DOTALL | re.IGNORECASE)
    td_pattern = re.compile(r"(<td[^>]*>.*?</td>)", re.DOTALL | re.IGNORECASE)
    tag_pattern = re.compile(r"<[^>]+>")

    albums = []
    for tr_match in tr_pattern.finditer(content):
        tr_inner = tr_match.group(1)
        # Skip header rows
        if "<th" in tr_inner.lower():
            continue
            
        tds = td_pattern.findall(tr_inner)
        if len(tds) < 3:
            continue

        def clean(text: str) -> str:
            text = tag_pattern.sub("", text)
            text = html.unescape(text)
            return " ".join(text.split())

        # Erkennung der Cover-Spalte anhand der Klasse im td-Tag
        has_cover_cell = 'class="cover-cell"' in tds[0].lower()
        
        if has_cover_cell:
            # 0: cover, 1: rating, 2: artist, 3: album, ...
            artist = clean(tds[2]) if len(tds) > 2 else ""
            album  = clean(tds[3]) if len(tds) > 3 else ""
            label  = clean(tds[4]) if len(tds) > 4 else ""
        else:
            # 0: rating, 1: artist, 2: album, ...
            artist = clean(tds[1]) if len(tds) > 1 else ""
            album  = clean(tds[2]) if len(tds) > 2 else ""
            label  = clean(tds[3]) if len(tds) > 3 else ""

        if artist and album and artist != "?" and album != "?":
            albums.append({"artist": artist, "album": album, "label": label})

    log.info("Gefundene Alben in %s: %d", filepath.name, len(albums))
    return albums


def parse_tags(text: str) -> Dict[str, str]:
    """Extracts all TAG_KEY=VALUE pairs from a text block."""
    matches = list(re.finditer(r'TAG_(\w+)=', text))
    data = {}
    for i in range(len(matches)):
        tag_name = matches[i].group(1)
        start_pos = matches[i].end()
        if i + 1 < len(matches):
            end_pos = matches[i+1].start()
        else:
            end_pos = len(text)
        value = text[start_pos:end_pos].strip()
        # Clean up possible trailing artifacts or newlines
        value = " ".join(value.split())
        data[tag_name] = value
    return data


def parse_music_txt(filepath: Path) -> List[Dict[str, str]]:
    """
    Liest eine .txt Datei im TAG-Format und extrahiert Alben.
    """
    if not filepath.exists():
        return []
    content = filepath.read_text(encoding="utf-8", errors="replace")
    
    # Identify records section (after *** Liste)
    list_start = content.find("*** Liste")
    if list_start != -1:
        records_raw = content[list_start:]
    else:
        records_raw = content

    record_blocks = re.split(r'(?=TAG_HIDDEN=)', records_raw)
    albums = []
    
    for block in record_blocks:
        block = block.strip()
        if not block: continue
        
        tags = parse_tags(block)
        artist = tags.get('ALBUM_ARTIST') or tags.get('ARTIST')
        album = tags.get('ALBUM')
        if artist and album:
            albums.append({
                "artist": artist,
                "album": album,
                "label": tags.get('LABEL', ''),
                "date": tags.get('DATE', '0000')
            })

    log.info("Gefundene Alben in %s: %d", filepath.name, len(albums))
    return albums


# ── Cover-Quellen ─────────────────────────────────────────────────────────────

def try_bandcamp(artist: str, album: str, tag_date: str, album_link: Optional[str] = None) -> Optional[bytes]:
    if not album_link:
        log_file = get_log_path(tag_date)
        if not log_file.exists():
            return None
            
        try:
            links = json.loads(log_file.read_text(encoding="utf-8"))
            key = f"{artist} - {album}"
            album_link = links.get(key, {}).get("links", {}).get("ALBUM_LINK", "")
        except Exception as e:
            log.debug("Fehler beim Laden von links.json: %s", e)
            return None
        
    if not album_link or not album_link.startswith("http"):
        return None
        
    try:
        html_data = http_get(album_link)
        if not html_data: return None
        html_str = html_data.decode("utf-8", errors="ignore")
        
        # Try popupImage first (usually points to _10.jpg) or og:image
        img_match = re.search(r'<a class="popupImage" href="([^"]+)"', html_str)
        if not img_match:
            img_match = re.search(r'<meta property="og:image" content="([^"]+)"', html_str)
            
        if img_match:
            img_url = img_match.group(1)
            # Force _10.jpg for max resolution 1200x1200px
            img_url = re.sub(r'_\d+\.jpg$', '_10.jpg', img_url)
            
            cover = http_get(img_url)
            if cover and len(cover) > 5000:
                return cover
    except Exception as e:
        log.debug("Fehler bei Bandcamp Link Fetch: %s", e)
    return None

def try_coverartarchive(artist: str, album: str) -> Optional[bytes]:
    query = urllib.parse.quote(f'artist:"{artist}" AND release:"{album}"')
    url = f"https://musicbrainz.org/ws/2/release/?query={query}&limit=3&fmt=json"
    data = http_get(url)
    if not data: return None
    time.sleep(0.5)

    try:
        releases = json.loads(data).get("releases", [])
    except: return None

    for release in releases:
        mbid = release.get("id")
        if not mbid: continue
        caa_url = f"https://coverartarchive.org/release/{mbid}"
        caa_data = http_get(caa_url)
        if not caa_data: continue
        try:
            images = json.loads(caa_data).get("images", [])
            for img in images:
                if img.get("front", False) or not images:
                    thumbs = img.get("thumbnails", {})
                    img_url = thumbs.get("1200") or thumbs.get("large") or img.get("image")
                    if img_url:
                        cover = http_get(img_url)
                        if cover and len(cover) > 5000: return cover
        except: continue
    return None

def try_lastfm(artist: str, album: str) -> Optional[bytes]:
    if not LAST_FM_API_KEY: return None
    params = urllib.parse.urlencode({"method":"album.getinfo","api_key":LAST_FM_API_KEY,"artist":artist,"album":album,"format":"json","autocorrect":"1"})
    data = http_get(f"https://ws.audioscrobbler.com/2.0/?{params}")
    if not data: return None
    try:
        images = json.loads(data).get("album", {}).get("image", [])
        for img in reversed(images):
            url = img.get("#text", "")
            if url:
                cover = http_get(url)
                if cover and len(cover) > 5000: return cover
    except: pass
    return None

def try_itunes(artist: str, album: str) -> Optional[bytes]:
    params = urllib.parse.urlencode({"term": f"{artist} {album}", "media": "music", "entity": "album", "limit": "5"})
    data = http_get(f"https://itunes.apple.com/search?{params}")
    if not data: return None
    try:
        results = json.loads(data).get("results", [])
        for res in results:
            url = res.get("artworkUrl100", "")
            if url:
                hq_url = re.sub(r"\d+x\d+bb", f"{MAX_ORIGINAL_WIDTH}x{MAX_ORIGINAL_WIDTH}bb", url)
                cover = http_get(hq_url)
                if cover and len(cover) > 5000: return cover
    except: pass
    return None


# ── Hauptlogik ────────────────────────────────────────────────────────────────

def move_to_processed(source_path: Path, processed_dir: Path = PROCESSED_DIR) -> Path:
    """Verschiebt eine erfolgreich verarbeitete Bilddatei in den processed-Ordner."""
    processed_dir.mkdir(parents=True, exist_ok=True)
    target_path = processed_dir / source_path.name
    if target_path.exists():
        stem = source_path.stem
        suffix = source_path.suffix
        timestamp = int(time.time())
        target_path = processed_dir / f"{stem}_{timestamp}{suffix}"
    shutil.move(str(source_path), str(target_path))
    log.info("  → Datei nach %s verschoben", target_path)
    return target_path


def fuzzy_local_search(artist: str, album: str, search_dirs: List[Path], threshold: int) -> Optional[Path]:
    """Sucht fuzzy nach einer Bilddatei in den angegebenen Ordnern."""
    if not fuzz:
        log.warning("thefuzz ist nicht installiert. Fuzzy search deaktiviert.")
        return None

    target_name = get_cover_stem(artist, album)
    best_match = None
    best_score = 0
    
    # Unterstützte Bildformate
    extensions = [".jpg", ".jpeg", ".png", ".webp"]
    
    for sdir in search_dirs:
        if not sdir.exists():
            continue
            
        files = list(sdir.glob("*"))
        for f in files:
            if f.suffix.lower() not in extensions:
                continue
                
            # Sowohl Query als auch Dateiname normalisieren für den Vergleich
            clean_stem = sanitize_filename(f.stem)
            norm_target = re.sub(r'[\s_\-]+', ' ', target_name.lower()).strip()
            norm_clean = re.sub(r'[\s_\-]+', ' ', clean_stem.lower()).strip()
            score = max(fuzz.ratio(target_name, clean_stem), fuzz.ratio(norm_target, norm_clean))
            if score > best_score:
                best_score = score
                best_match = f
                
    if best_score >= threshold:
        log.info("  ✓ Fuzzy Treffer (%d%%): %s", best_score, best_match.name)
        return best_match
    
    return None

def download_cover(album_info: dict, output_dir: Path, log_data: Optional[dict] = None) -> tuple[bool, Optional[str], Optional[str]]:
    """Gibt (Erfolg, Quelle/Grund, Dateiname) zurück."""
    artist = album_info["artist"]
    album  = album_info["album"]
    tag_date = album_info.get("date", "0000")
    
    filename = get_cover_filename(artist, album, extension="jpg")
    
    # Neuer Zielpfad
    dest_dir = ALBUM_COVERS_ORG / tag_date
    dest_path = dest_dir / filename
    
    # 0. Replacements Search (ersetzt auch bereits vorhandene Cover)
    if REPLACEMENTS_DIR.exists():
        found_replacement = fuzzy_local_search(artist, album, [REPLACEMENTS_DIR], FUZZY_THRESHOLD)
        if found_replacement:
            log.info("  ✓ Replacement-Cover gefunden: %s", found_replacement.name)
            data = found_replacement.read_bytes()
            save_cover_to_new_structure(data, filename, tag_date)
            move_to_processed(found_replacement, PROCESSED_DIR)
            return True, f"Replacement ({found_replacement.name})", filename

    # 1. Check ob bereits am Zielort vorhanden (Original UND Thumbnail)
    thumb_path = ALBUM_COVERS_THUMB / tag_date / (Path(filename).stem + ".webp")
    if dest_path.exists() and thumb_path.exists():
        return True, "Bereits vorhanden", filename
    
    # 1b. Falls Original existiert aber Thumb fehlt: Thumb generieren
    if dest_path.exists() and not thumb_path.exists():
        log.info("  → Original vorhanden, generiere fehlendes Thumbnail...")
        data = dest_path.read_bytes()
        save_cover_to_new_structure(data, filename, tag_date)
        return True, "Thumbnail nachgeneriert", filename

    log.info("Suche Cover: %s – %s (%s)", artist, album, tag_date)
    
    # 2. Lokale Suche in album_covers/local (nach Verarbeitung nach processed verschieben)
    if LOCAL_SEARCH_DIR.exists():
        found_local = fuzzy_local_search(artist, album, [LOCAL_SEARCH_DIR], FUZZY_THRESHOLD)
        if found_local:
            data = found_local.read_bytes()
            save_cover_to_new_structure(data, filename, tag_date)
            move_to_processed(found_local, PROCESSED_DIR)
            return True, f"Local ({found_local.name})", filename

    # ALBUM_LINK prüfen: Bandcamp-Cover-Suche hängt davon ab, ob ein ALBUM_LINK gefunden wurde / vorhanden ist
    album_link = (album_info.get("album_link") or "").strip()
    if not album_link:
        key = f"{artist} - {album}"
        if log_data and key in log_data:
            album_link = (log_data[key].get("links", {}).get("ALBUM_LINK") or "").strip()
        else:
            log_file = get_log_path(tag_date)
            if log_file.exists():
                try:
                    data_json = json.loads(log_file.read_text(encoding="utf-8"))
                    album_link = (data_json.get(key, {}).get("links", {}).get("ALBUM_LINK") or "").strip()
                except Exception:
                    pass
    has_album_link = album_link.startswith("http")

    # 3. API Suche (Bestands-Logik)
    def try_all_apis(search_artist: str, search_album: str) -> Optional[tuple[bytes, str]]:
        # Bandcamp: nur suchen, wenn ein ALBUM_LINK gefunden wurde / vorhanden ist
        if has_album_link:
            data = try_bandcamp(search_artist, search_album, tag_date, album_link=album_link)
            if data: return data, "Bandcamp"
        # MusicBrainz
        data = try_coverartarchive(search_artist, search_album)
        if data: return data, "Cover Art Archive"
        # Last.fm
        data = try_lastfm(search_artist, search_album)
        if data: return data, "Last.fm"
        # iTunes
        data = try_itunes(search_artist, search_album)
        if data: return data, "iTunes"
        return None

    result = try_all_apis(artist, album)
    
    # Fallback (nur vor dem Komma)
    if not result and "," in artist:
        cleaned_artist = artist.split(",")[0].strip()
        log.info("  → Kein Treffer. Versuche Fallback: %s", cleaned_artist)
        result = try_all_apis(cleaned_artist, album)

    if result:
        data, source = result
        save_cover_to_new_structure(data, filename, tag_date)
        log.info("  ✓ Gefunden via %s", source)
        return True, source, filename

    log.warning("  ✗ Kein Cover gefunden für: %s - %s", artist, album)
    return False, "Not found", None

def save_cover_to_new_structure(data: bytes, filename: str, tag_date: str):
    """Speichert das Cover und Thumbnail in der neuen Struktur."""
    try:
        from PIL import Image
        import io
        img = Image.open(io.BytesIO(data)).convert("RGB")
        
        # Original speichern
        dest_dir = ALBUM_COVERS_ORG / tag_date
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / filename
        
        if img.width > MAX_ORIGINAL_WIDTH:
            new_h = round(img.height * MAX_ORIGINAL_WIDTH / img.width)
            img_resized = img.resize((MAX_ORIGINAL_WIDTH, new_h), Image.LANCZOS)
            img_resized.save(dest_path, "JPEG", quality=95)
        else:
            dest_path.write_bytes(data)
        
        # Thumbnail speichern (WebP)
        thumb_dir = ALBUM_COVERS_THUMB / tag_date
        thumb_dir.mkdir(parents=True, exist_ok=True)
        new_h_thumb = round(img.height * THUMB_SIZE / img.width)
        thumb = img.resize((THUMB_SIZE, new_h_thumb), Image.LANCZOS)
        thumb_filename = Path(filename).stem + ".webp"
        thumb.save(thumb_dir / thumb_filename, "WEBP", quality=85)
        
        log.info("  → Gespeichert in: %s", dest_path)
    except Exception as e:
        log.error("! Fehler beim Speichern: %s", e)

def process_replacements(library_file: Path = Path("library.json")) -> int:
    """
    Durchsucht album_covers/replacements und ersetzt passende Cover in der Library.
    Verschiebt ersetzte Dateien nach album_covers/processed.
    """
    if not REPLACEMENTS_DIR.exists():
        return 0

    extensions = [".jpg", ".jpeg", ".png", ".webp"]
    rep_files = [f for f in REPLACEMENTS_DIR.glob("*") if f.suffix.lower() in extensions]
    if not rep_files:
        return 0

    log.info("Verarbeite Replacements: %d Dateien in %s gefunden.", len(rep_files), REPLACEMENTS_DIR)
    if not library_file.exists():
        log.warning("Library-Datei %s nicht gefunden für Replacements-Verarbeitung.", library_file)
        return 0

    try:
        with open(library_file, "r", encoding="utf-8") as f:
            library = json.load(f)
    except Exception as e:
        log.error("Fehler beim Laden von %s: %s", library_file, e)
        return 0

    albums = library if isinstance(library, list) else library.get("albums", [])
    replaced_count = 0
    log_cache = {}

    for rep_file in list(rep_files):
        file_stem = rep_file.stem
        if " - " in file_stem:
            a_part, alb_part = file_stem.split(" - ", 1)
        elif "--" in file_stem:
            a_part, alb_part = file_stem.split("--", 1)
        else:
            a_part, alb_part = file_stem, ""

        target_stem = get_cover_stem(a_part, alb_part)
        matched_album = None

        # 1. Exakter Match auf get_cover_stem
        for item in albums:
            art = item.get("album_artists") or item.get("artist_raw")
            alb = item.get("title") or item.get("album")
            if get_cover_stem(art, alb) == target_stem:
                matched_album = item
                break

        # 2. Fuzzy Match falls kein exakter Treffer
        if not matched_album and fuzz:
            best_score = 0
            norm_target = re.sub(r'[\s_\-]+', ' ', target_stem.lower()).strip()
            for item in albums:
                art = item.get("album_artists") or item.get("artist_raw")
                alb = item.get("title") or item.get("album")
                stem = get_cover_stem(art, alb)
                norm_stem = re.sub(r'[\s_\-]+', ' ', stem.lower()).strip()
                score = max(fuzz.ratio(target_stem, stem), fuzz.ratio(norm_target, norm_stem))
                if score > best_score:
                    best_score = score
                    if score >= FUZZY_THRESHOLD:
                        matched_album = item
                        if score == 100:
                            break

        if matched_album:
            art = matched_album.get("album_artists") or matched_album.get("artist_raw")
            alb = matched_album.get("title") or matched_album.get("album")
            tag_date = str(matched_album.get("releaseYear") or matched_album.get("year") or "0000").strip()
            filename = get_cover_filename(art, alb, extension="jpg")

            data = rep_file.read_bytes()
            save_cover_to_new_structure(data, filename, tag_date)
            move_to_processed(rep_file, PROCESSED_DIR)
            replaced_count += 1

            # Log für das Jahr aktualisieren
            if tag_date not in log_cache:
                log_cache[tag_date] = load_log(tag_date)
            log_data = log_cache[tag_date]
            key = f"{art} - {alb}"
            if key not in log_data:
                log_data[key] = {}
            log_data[key]["album_art"] = {
                "status": "success",
                "timestamp": time.ctime(),
                "source": f"Replacement ({rep_file.name})"
            }
            save_log(tag_date, log_data)
            log.info("  ✓ [%d/%d] Replacement angewendet: %s -> %s/%s", replaced_count, len(rep_files), rep_file.name, tag_date, filename)
        else:
            log.warning("  ✗ Kein passendes Album in Library gefunden für: %s", rep_file.name)

    log.info("Replacements abgeschlossen: %d von %d Dateien ersetzt und nach %s verschoben.", replaced_count, len(rep_files), PROCESSED_DIR)
    return replaced_count

def update_html_with_covers(input_path: Path, output_path: Path, output_dir: Path) -> None:
    content = input_path.read_text(encoding="utf-8")
    thumb_dir = output_dir / "thumbs"
    
    tr_pattern = re.compile(r"<tr[^>]*>.*?</tr>", re.DOTALL | re.IGNORECASE)
    td_pattern = re.compile(r"(<td[^>]*>.*?</td>)", re.DOTALL | re.IGNORECASE)
    tag_pattern = re.compile(r"<[^>]+>")
    img_cleanup_pattern = re.compile(r"<img[^>]*class=['\"]cover-thumb['\"][^>]*>\s*", re.IGNORECASE)

    placeholder_style = (
        "width:50px;height:50px;background:#eee;border:1px solid #ccc;"
        "display:flex;align-items:center;justify-content:center;"
        "font-size:8px;color:#999;text-align:center;line-height:1;margin:0 auto;"
    )

    def process_tr(m: re.Match) -> str:
        tr_html = m.group(0)
        if "<th" in tr_html.lower():
            if 'class="cover-header"' not in tr_html:
                return re.sub(r"(<tr[^>]*>)\s*(<th)", r'\1<th class="cover-header" style="width:60px;">Cover</th>\2', tr_html, count=1, flags=re.IGNORECASE)
            return tr_html

        tds = td_pattern.findall(tr_html)
        if len(tds) < 3: return tr_html

        def td_text(td: str) -> str:
            return " ".join(tag_pattern.sub("", html.unescape(td)).split())

        has_cover_cell = 'class="cover-cell"' in tds[0].lower()
        if has_cover_cell:
            if len(tds) < 4: return tr_html
            artist = td_text(tds[2]); album = td_text(tds[3])
        else:
            artist = td_text(tds[1]); album = td_text(tds[2])

        thumb_name = get_cover_filename(artist, album, extension="webp")
        thumb_path = thumb_dir / thumb_name
        
        if thumb_path.exists():
            rel = thumb_path.relative_to(input_path.parent)
            content_html = f'<img src="{rel.as_posix()}" class="cover-thumb" style="width:50px;height:auto;display:block;margin:0 auto;">'
        else:
            content_html = f'<div class="cover-placeholder" style="{placeholder_style}">NO<br>COVER</div>'

        new_td = f'<td class="cover-cell" style="width:60px;text-align:center;vertical-align:middle;">{content_html}</td>'
        
        temp_tr = tr_html
        if has_cover_cell:
            for old_td in tds[1:]:
                clean_td = img_cleanup_pattern.sub("", old_td)
                temp_tr = temp_tr.replace(old_td, clean_td, 1)
            return temp_tr.replace(tds[0], new_td, 1)
        else:
            for old_td in tds:
                clean_td = img_cleanup_pattern.sub("", old_td)
                temp_tr = temp_tr.replace(old_td, clean_td, 1)
            return re.sub(r"(<tr[^>]*>)", rf"\1\n        {new_td}", temp_tr, count=1, flags=re.IGNORECASE)

    updated = tr_pattern.sub(process_tr, content)
    output_path.write_text(updated, encoding="utf-8")
    log.info("HTML gespeichert: %s", output_path.name)

def download_missing_covers(missing_covers: list, output_dir: Path = ALBUM_COVERS_ORG) -> None:
    """Lädt Cover für eine Liste von Alben herunter und aktualisiert die Logs."""
    # 0. Replacements vorab verarbeiten, falls vorhanden
    if REPLACEMENTS_DIR.exists():
        process_replacements()

    log_cache = {}
    legacy_log = {}
    legacy_dirty = False
    if LEGACY_LOG_FILE.exists():
        try:
            legacy_log = json.loads(LEGACY_LOG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass

    for item in missing_covers:
        tag_date = str(item.get("releaseYear") or item.get("date") or "0000")
        artist = item.get("display_artist") or item.get("artist") or item.get("ALBUM_ARTIST")
        album = item.get("title") or item.get("album") or item.get("ALBUM")
        label = item.get("label") or item.get("LABEL") or ""

        album_link = item.get("album_link") or ""

        album_info = {
            "artist": artist,
            "album": album,
            "label": label,
            "date": tag_date,
            "album_link": album_link
        }
        key = f"{artist} - {album}"
        print(f"Processing cover: {key}")

        if tag_date not in log_cache:
            log_cache[tag_date] = load_log(tag_date)
        log_data = log_cache[tag_date]

        ok, source, _ = download_cover(album_info, output_dir, log_data=log_data)

        if key in legacy_log:
            del legacy_log[key]
            legacy_dirty = True

        if key not in log_data:
            log_data[key] = {}
        log_data[key]["album_art"] = {
            "status": "success" if ok else "failed",
            "timestamp": time.ctime()
        }
        if ok:
            log_data[key]["album_art"]["source"] = source
        else:
            log_data[key]["album_art"]["reason"] = source
        save_log(tag_date, log_data)

    if legacy_dirty:
        LEGACY_LOG_FILE.write_text(json.dumps(legacy_log, indent=2, ensure_ascii=False), encoding="utf-8")

def main():
    parser = argparse.ArgumentParser(description="Cover Downloader & Manager")
    parser.add_argument("--replacements", action="store_true", help="Cover aus album_covers/replacements verarbeiten und nach processed verschieben")
    args, unknown = parser.parse_known_args()

    if args.replacements:
        process_replacements()
        return

    # Falls Replacements vorhanden sind, diese direkt verarbeiten
    if REPLACEMENTS_DIR.exists():
        rep_files = [f for f in REPLACEMENTS_DIR.glob("*") if f.suffix.lower() in [".jpg", ".jpeg", ".png", ".webp"]]
        if rep_files:
            log.info("Es wurden %d Replacement-Cover in %s gefunden. Verarbeite diese...", len(rep_files), REPLACEMENTS_DIR)
            process_replacements()

    try:
        import questionary
    except ImportError:
        log.warning("questionary ist nicht installiert. Für interaktive Listenauswahl: pip install questionary")
        return

    # 1. Dateien suchen (*.txt) in lists/
    LISTS_DIR.mkdir(exist_ok=True)
    source_files = sorted(
        list(LISTS_DIR.glob("*.txt"))
    )
    if not source_files:
        log.info("Keine Dateien mit Format *.txt in %s gefunden.", LISTS_DIR)
        return

    file_map = {f.stem: f for f in source_files}
    choices = sorted(list(file_map.keys()), reverse=True)

    selected_name = questionary.autocomplete(
        "Welche Datei soll verarbeitet werden? (Suche durch Tippen)",
        choices=choices
    ).ask()

    if not selected_name:
        sys.exit(0)

    input_file = file_map[selected_name]
    is_txt = input_file.suffix.lower() == ".txt"
    
    # Ziel-Datei im Export-Verzeichnis
    EXPORT_DIR.mkdir(exist_ok=True)
    output_file_name = f"{input_file.stem}.html"
    output_file = EXPORT_DIR / output_file_name

    # 2. Limit abfragen
    limit_choice = questionary.select(
        "Maximale Anzahl an Downloads?",
        choices=["10", "50", "100", "Alle"]
    ).ask()

    if not limit_choice:
        sys.exit(0)

    limit = 0 if limit_choice == "Alle" else int(limit_choice)

    # 3. Download-Optionen
    retry_choice = questionary.confirm("Fehlgeschlagene Alben erneut versuchen?", default=False).ask()

    # Logik ausführen
    if is_txt:
        albums = parse_music_txt(input_file)
    else:
        albums = parse_music_html(input_file)
        
    processed_count = 0
    success = 0; failed = 0
    log_cache = {}  # Cache für geladene Logs pro Jahr
    
    # Legacy Log laden
    legacy_log = {}
    legacy_dirty = False
    if LEGACY_LOG_FILE.exists():
        try:
            legacy_log = json.loads(LEGACY_LOG_FILE.read_text(encoding="utf-8"))
        except:
            pass
    
    for i, album_info in enumerate(albums, 1):
        if limit > 0 and processed_count >= limit:
            log.info("Limit von %d Verarbeitungen erreicht. Breche ab.", limit)
            break
            
        artist = album_info["artist"]
        album  = album_info["album"]
        tag_date = album_info.get("date", "0000")
        key = f"{artist} - {album}"

        # Log für das Jahr laden
        if tag_date not in log_cache:
            log_cache[tag_date] = load_log(tag_date)
        log_data = log_cache[tag_date]
        
        # Überspringe fehlgeschlagene, wenn retry_choice False ist
        if not retry_choice and log_data.get(key, {}).get("album_art", {}).get("status") == "failed":
            continue
        
        # Jetzt zählen wir dieses Album als verarbeitet
        processed_count += 1
        log.info("[%d] Verarbeite: %s (%s)", processed_count, key, tag_date)
        
        ok, source, _ = download_cover(album_info, ALBUM_COVERS_ORG, log_data=log_data)
        
        # Falls im Legacy-Log, übernehmen wir evtl. Infos oder löschen ihn einfach (da er nun im neuen Log ist)
        if key in legacy_log:
            del legacy_log[key]
            legacy_dirty = True

        if key not in log_data: log_data[key] = {}
        log_data[key]["album_art"] = {
            "status": "success" if ok else "failed",
            "timestamp": time.ctime()
        }
        if ok:
            log_data[key]["album_art"]["source"] = source
            success += 1
        else:
            log_data[key]["album_art"]["reason"] = source
            failed += 1
        
        save_log(tag_date, log_data)
    
    if legacy_dirty:
        LEGACY_LOG_FILE.write_text(json.dumps(legacy_log, indent=2, ensure_ascii=False), encoding="utf-8")

    log.info("─" * 50)
    log.info("Fertig!  Echte Verarbeitungen: %d | Erfolgreich: %d | Fehlgeschlagen: %d", processed_count, success, failed)
    
    # HTML mit Cover-Vorschauen aktualisieren (Original -> Neu)
    log.info("Erstelle neue HTML-Datei: %s ...", output_file.name)
    # Beachte: update_html_with_covers nutzt noch die alte Logik. 
    # Falls das HTML aktualisiert werden soll, müssten wir hier Pfade anpassen.
    # Aber die Priorität liegt auf dem Download/Fuzzy Search.
    # update_html_with_covers(input_file, output_file, ALBUM_COVERS_ORG)

if __name__ == "__main__":
    main()
