import json
import time
import urllib.parse
import urllib.request
import os
from dotenv import load_dotenv

load_dotenv()

USER_AGENT = os.getenv(
    "USER_AGENT", 
    "MusicCrawler/1.0 (+https://github.com/jonasWunderlich/music_crawler)"
)

if not USER_AGENT:
    print("Meldung: Keinen DISCOGS_TOKEN in den Umgebungsvariablen oder der .env gefunden.")


def make_mb_request(url, retries=4, backoff_factor=2):
    """
    Führt einen HTTP-Request aus und fängt 503/429/502-Fehler mit Exponential Backoff ab.
    """
    headers = {"User-Agent": USER_AGENT}
    
    for attempt in range(retries):
        try:
            # Sicherheitsabstand einhalten (MusicBrainz verlangt max 1 req/sec)
            time.sleep(1.2)
            
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=12) as response:
                return json.loads(response.read().decode("utf-8"))

        except urllib.error.HTTPError as err:
            if err.code in (503, 429, 502) and attempt < retries - 1:
                wait_time = backoff_factor ** attempt + 1  # 2s, 3s, 5s, ...
                print(f" -> MusicBrainz Rate-Limit/503 (Attempt {attempt + 1}/{retries}). Warte {wait_time}s...")
                time.sleep(wait_time)
            else:
                raise err
        except Exception as exc:
            if attempt < retries - 1:
                time.sleep(2)
            else:
                raise exc
                
    return {}


def fetch_musicbrainz_data(artist: str, album: str, barcodes: list = None) -> dict:
    # 1. Primäre Suche über Barcode(s) aus Discogs-Daten
    if barcodes:
        for bc in barcodes:
            clean_bc = str(bc).strip().replace(" ", "").replace("-", "")
            if not clean_bc:
                continue
            try:
                barcode_query = urllib.parse.quote(f'barcode:"{clean_bc}"')
                barcode_url = f"https://musicbrainz.org/ws/2/release/?query={barcode_query}&limit=3&fmt=json"
                bc_data = make_mb_request(barcode_url)
                releases = bc_data.get("releases", [])
                for rel in releases:
                    group = rel.get("release-group")
                    group_id = group.get("id") if group else None
                    if group_id:
                        print(f" -> MusicBrainz: Treffer via Barcode {clean_bc} ({rel.get('title', album)})")
                        detail_url = (
                            f"https://musicbrainz.org/ws/2/release-group/{group_id}"
                            "?fmt=json&inc=url-rels+ratings+genres+annotation"
                        )
                        result = make_mb_request(detail_url)
                        if result:
                            return result
            except Exception as exc:
                print(f"Warning: Failed to fetch MusicBrainz data by barcode {clean_bc} for {artist} - {album}: {exc}")

    # 2. Fallback: Suche nach Artist & Album-Name
    safe_artist = artist.replace('"', '\\"')
    safe_album = album.replace('"', '\\"')
    
    query = urllib.parse.quote(f'artist:"{safe_artist}" AND releasegroup:"{safe_album}"')
    search_url = f"https://musicbrainz.org/ws/2/release-group/?query={query}&limit=1&fmt=json"

    try:
        data = make_mb_request(search_url)
        groups = data.get("release-groups", [])

        if groups:
            group_id = groups[0].get("id")
            if group_id:
                detail_url = (
                    f"https://musicbrainz.org/ws/2/release-group/{group_id}"
                    "?fmt=json&inc=url-rels+ratings+genres+annotation"
                )
                return make_mb_request(detail_url)

    except Exception as exc:
        print(f"Warning: Failed to fetch MusicBrainz data for {artist} - {album}: {exc}")

    return {}