import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
import os
from typing import Any, Dict
from dotenv import load_dotenv

load_dotenv()

DISCOGS_TOKEN = os.getenv("DISCOGS_TOKEN", "")
USER_AGENT = os.getenv(
    "USER_AGENT", 
    "MusicCrawler/1.0 (+https://github.com/jonasWunderlich/music_crawler)"
)

if not DISCOGS_TOKEN:
    print("Meldung: Keinen DISCOGS_TOKEN in den Umgebungsvariablen oder der .env gefunden.")

# --- LOGGING SETUP ---
# Erstellt einen separaten Logger, der die kompletten JSON-Antworten in eine Datei schreibt
raw_logger = logging.getLogger("discogs_raw")
raw_logger.setLevel(logging.INFO)

file_handler = logging.FileHandler("log/discogs_responses.log", encoding="utf-8")
file_handler.setFormatter(logging.Formatter("%(asctime)s | %(message)s"))
raw_logger.addHandler(file_handler)


def fetch_discogs_release(release_id: int | str, retries: int = 3) -> Dict[str, Any]:
    """
    Fragt die Discogs Release API ab, sichert die vollständige JSON-Antwort
    in der Log-Datei und gibt die aufbereiteten Daten zurück.
    """
    clean_id = str(release_id).strip()
    url = f"https://api.discogs.com/releases/{clean_id}"
    
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.discogs.v2.plaintext+json"
    }
    
    # Falls Token vorhanden, zur Autorisierung anhängen (erhöht Limit auf 60 Req/Min)
    if DISCOGS_TOKEN and DISCOGS_TOKEN != "DEIN_DISCOGS_TOKEN_HIER":
        headers["Authorization"] = f"Discogs token={DISCOGS_TOKEN}"

    for attempt in range(retries):
        try:
            # 1.1s Sicherheits-Delay für Rate-Limits (unter 60 req/min)
            time.sleep(1.1)

            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=12) as response:
                
                # Dynamic Rate Limit Check über Response-Header
                remaining = response.headers.get("X-Discogs-Ratelimit-Remaining")
                if remaining and int(remaining) < 3:
                    print(f" -> Discogs Rate Limit fast erreicht ({remaining} verbleibend). Pausiere 5s...")
                    time.sleep(5)

                raw_body = response.read().decode("utf-8")
                data = json.loads(raw_body)

                # --- SPERRUNG/DOKUMENTATION DER VOLLSTÄNDIGEN ROHDATEN ---
                raw_logger.info(f"RELEASE_ID: {clean_id} | RAW_JSON: {json.dumps(data, ensure_ascii=False)}")

                # Parset die wichtigsten Zieldaten heraus
                return _parse_release_data(data)

        except urllib.error.HTTPError as err:
            if err.code == 429: # Too Many Requests
                wait_time = (attempt + 1) * 5
                print(f" -> Discogs HTTP 429 Rate Limit. Warte {wait_time}s...")
                time.sleep(wait_time)
            elif err.code == 404:
                print(f" -> Discogs Release ID {clean_id} nicht gefunden (404).")
                return {}
            else:
                if attempt == retries - 1:
                    raise err
                time.sleep(2)

        except Exception as exc:
            if attempt == retries - 1:
                print(f" -> Fehler bei Discogs Request {clean_id}: {exc}")
                return {}
            time.sleep(2)

    return {}


def _parse_release_data(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Extrahiert gezielt Barcodes, Master ID und Metadaten aus dem JSON-Body.
    """
    if not data:
        return {}

    # Barcodes & Katalognummern aus dem 'identifiers'-Array extrahieren
    barcodes = []
    catnos = []
    
    for identifier in data.get("identifiers", []):
        id_type = identifier.get("type")
        val = identifier.get("value", "").strip()
        
        if id_type == "Barcode" and val:
            # Entferne Leerzeichen/Bindestriche aus Barcodes zur besseren Durchsuchbarkeit
            clean_bc = val.replace(" ", "").replace("-", "")
            if clean_bc not in barcodes:
                barcodes.append(clean_bc)
        elif id_type in ("Cat#", "Catalog Number") and val:
            if val not in catnos:
                catnos.append(val)

    # Zusammenfassung wichtiger Felder bei gleichzeitiger Bereitstellung der Rohdaten
    return {
        "id": data.get("id"),
        "master_id": data.get("master_id"),              # ID des Master-Releases
        "master_url": data.get("master_url"),
        "title": data.get("title"),
        "artists": [a.get("name") for a in data.get("artists", []) if "name" in a],
        "year": data.get("year"),
        "country": data.get("country"),
        "barcodes": barcodes,                            # Liste aller gefundenen Barcodes
        "catnos": catnos,                                # Liste aller Katalognummern
        "genres": data.get("genres", []),
        "styles": data.get("styles", []),
        "raw_data": data                                 # Sämtliche Informationen im Zugriff
    }