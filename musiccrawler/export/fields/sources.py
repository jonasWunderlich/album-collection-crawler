"""
Quellen für die Album-Details: jede Quelle holt einen Rohwert aus dem Log-Eintrag (log/<jahr>.json) oder den
Album-Texten (album_texts/…) und bringt ihn in eine einfache, einheitliche Form (camelCase, keine Discogs-IDs).
Begrenzen und Weglassen machen danach die Regeln (rules.py), nicht die Quellen.

Jede Quelle gibt None zurück, wenn es nichts gibt.
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from ..album_artists import is_valid_url, portal_name


@dataclass
class Context:
    album: Dict[str, Any]                                   # Album aus library.json (angereichert)
    entry: Dict[str, Any] = field(default_factory=dict)     # Log-Eintrag
    texts: Dict[str, Any] = field(default_factory=dict)     # Album-Texte


def _found(value: Any) -> Optional[Dict[str, Any]]:
    """Ein Quellen-Block aus dem Log, None wenn er fehlt oder als nicht gefunden markiert ist."""
    return value if isinstance(value, dict) and value and not value.get("not_found") else None


def _discogs(ctx: Context) -> Dict[str, Any]:
    data = _found(ctx.entry.get("discogs")) or {}
    raw = data.get("raw_data")
    return raw if isinstance(raw, dict) else {}


def _musicbrainz(ctx: Context) -> Dict[str, Any]:
    return _found(ctx.entry.get("musicbrainz")) or {}


def _text(value: Any) -> Optional[str]:
    text = str(value or "").strip()
    return text or None


def _list(values: List[Any]) -> Optional[List[Any]]:
    values = [v for v in values if v not in (None, "", [], {})]
    return values or None


def _seconds_to_duration(value: Any) -> str:
    """125 -> '2:05'; Texte wie '2:05' bleiben."""
    if isinstance(value, (int, float)) and value > 0:
        minutes, seconds = divmod(int(round(value)), 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"
    return str(value or "").strip()


# ── MusicBrainz ──────────────────────────────────────────────────────────


def mb_primary_type(ctx: Context) -> Optional[str]:
    return _text(_musicbrainz(ctx).get("primary-type"))


def mb_secondary_types(ctx: Context) -> Optional[List[str]]:
    return _list(list(_musicbrainz(ctx).get("secondary-types") or []))


def mb_relations(ctx: Context) -> Optional[List[Dict[str, str]]]:
    """URL-Links der Release-Group: RateYourMusic, AllMusic, Wikidata, Discogs-Master …"""
    links = []
    for rel in _musicbrainz(ctx).get("relations") or []:
        url = str((rel.get("url") or {}).get("resource") or "").strip()
        if url and is_valid_url(url) and not rel.get("ended"):
            links.append(_link(url))
    return _list(links)


def mb_genres(ctx: Context) -> Optional[List[Dict[str, Any]]]:
    return _list([{"name": g.get("name"), "count": g.get("count")} for g in _musicbrainz(ctx).get("genres") or [] if g.get("name")])


def mb_annotation(ctx: Context) -> Optional[str]:
    return _text(_musicbrainz(ctx).get("annotation"))


# ── Discogs (die eingetragene Pressung) ──────────────────────────────────


def dc_country(ctx: Context) -> Optional[str]:
    return _text(_discogs(ctx).get("country"))


def dc_labels(ctx: Context) -> Optional[List[Dict[str, str]]]:
    return _list([{"name": l.get("name", ""), "catno": l.get("catno", "")} for l in _discogs(ctx).get("labels") or [] if l.get("name")])


def dc_formats(ctx: Context) -> Optional[List[Dict[str, Any]]]:
    formats = []
    for f in _discogs(ctx).get("formats") or []:
        if f.get("name"):
            formats.append({"name": f["name"], "qty": f.get("qty", ""), "descriptions": list(f.get("descriptions") or []), "text": f.get("text", "")})
    return _list(formats)


def _credit(person: Dict[str, Any]) -> Dict[str, str]:
    return {"name": str(person.get("name") or "").strip(), "role": str(person.get("role") or "").strip()}


def _track(item: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "position": str(item.get("position") or ""),
        "title": str(item.get("title") or ""),
        "duration": str(item.get("duration") or ""),
        "credits": [_credit(p) for p in item.get("extraartists") or [] if p.get("name")],
    }


def dc_tracklist(ctx: Context) -> Optional[List[Dict[str, Any]]]:
    """Tracks mit Position (A1 …), Titel, Dauer und Gastmusikern; Überschriften fallen weg, Index-Tracks werden aufgelöst."""
    tracks = []
    for item in _discogs(ctx).get("tracklist") or []:
        kind = item.get("type_", "track")
        if kind == "index":
            tracks += [_track(sub) for sub in item.get("sub_tracks") or []]
        elif kind == "track":
            tracks.append(_track(item))
    return _list([t for t in tracks if t["title"]])


def dc_extraartists(ctx: Context) -> Optional[List[Dict[str, str]]]:
    return _list([_credit(p) for p in _discogs(ctx).get("extraartists") or [] if p.get("name")])


def dc_notes(ctx: Context) -> Optional[str]:
    return _text(_discogs(ctx).get("notes"))


def dc_videos(ctx: Context) -> Optional[List[Dict[str, Any]]]:
    return _list([{"url": v.get("uri", ""), "title": v.get("title", ""), "duration": v.get("duration")}
                  for v in _discogs(ctx).get("videos") or [] if v.get("uri")])


def dc_companies(ctx: Context) -> Optional[List[Dict[str, str]]]:
    return _list([{"name": c.get("name", ""), "role": c.get("entity_type_name", "")} for c in _discogs(ctx).get("companies") or [] if c.get("name")])


# ── Album-Texte ──────────────────────────────────────────────────────────


def tx_wikipedia(ctx: Context) -> Optional[List[Dict[str, Any]]]:
    articles = ctx.texts.get("wikipedia")
    return _list([dict(a) for a in articles if isinstance(a, dict) and a.get("text")]) if isinstance(articles, list) else None


def tx_reviews(ctx: Context) -> Optional[List[Dict[str, Any]]]:
    reviews = ctx.texts.get("reviews")
    return _list([dict(r) for r in reviews if isinstance(r, dict)]) if isinstance(reviews, list) else None


def _bandcamp(ctx: Context) -> Dict[str, Any]:
    data = ctx.texts.get("bandcamp")
    return data if isinstance(data, dict) else {}


def tx_bandcamp(ctx: Context) -> Optional[Dict[str, Any]]:
    data = _bandcamp(ctx)
    result = {k: data.get(k) for k in ("about", "credits", "tags", "release_date", "url") if data.get(k)}
    if "release_date" in result:
        result["releaseDate"] = result.pop("release_date")
    # Bandcamp-ID für den Embedded Player: albumId (Albumseite) oder trackId (Track-Seite), fehlt sonst
    for key, name in (("album_id", "albumId"), ("track_id", "trackId")):
        if isinstance(data.get(key), int):
            result[name] = data[key]
    return result or None


def tx_bandcamp_credits(ctx: Context) -> Optional[str]:
    return _text(_bandcamp(ctx).get("credits"))


def tx_bandcamp_tags(ctx: Context) -> Optional[List[str]]:
    return _list(list(_bandcamp(ctx).get("tags") or []))


def tx_bandcamp_tracks(ctx: Context) -> Optional[List[Dict[str, Any]]]:
    tracks = [{"position": str(t.get("position") or ""), "title": t.get("title", ""), "duration": _seconds_to_duration(t.get("duration")), "credits": []}
              for t in _bandcamp(ctx).get("tracks") or [] if t.get("title")]
    return _list(tracks)


# ── bekannte IDs als Links ───────────────────────────────────────────────


def _link(url: str) -> Dict[str, str]:
    link = {"portal": portal_name(url), "url": url}
    if link["portal"] == "wikipedia":
        link["lang"] = url.split("//", 1)[-1].split(".", 1)[0]
    elif link["portal"] == "discogs" and "/master/" in url:
        link["portal"] = "discogsMaster"
    return link


def known_ids(ctx: Context) -> Optional[List[Dict[str, str]]]:
    """Links aus den IDs, die der Crawl schon kennt: Discogs-Release, MusicBrainz, Bandcamp, Wikipedia."""
    urls = []
    release_id = str(ctx.album.get("discogs_release_id") or (_found(ctx.entry.get("discogs")) or {}).get("id") or "").strip()
    if release_id:
        urls.append(f"https://www.discogs.com/release/{release_id}")
    master = str((_found(ctx.entry.get("discogs")) or {}).get("master_id") or "").strip()
    if master and master != "0":
        urls.append(f"https://www.discogs.com/master/{master}")
    if _musicbrainz(ctx).get("id"):
        urls.append(f"https://musicbrainz.org/release-group/{_musicbrainz(ctx)['id']}")
    for url in (ctx.album.get("urlAlbum"), ctx.album.get("urlWikipedia")):
        if url and is_valid_url(str(url)):
            urls.append(str(url))
    return _list([_link(u) for u in urls])


# Welche Form eine Quelle liefert (für den Spaltentyp in der Datenbank, unabhängig davon, ob es Daten gibt)
TEXT_SOURCES = {"musicbrainz.primary-type", "musicbrainz.annotation", "discogs.country", "discogs.notes",
                "albumTexts.bandcamp.credits"}


def source_kind(name: str) -> str:
    """'text' oder 'json'."""
    return "text" if name in TEXT_SOURCES else "json"


SOURCES: Dict[str, Callable[[Context], Any]] = {
    "musicbrainz.primary-type": mb_primary_type,
    "musicbrainz.secondary-types": mb_secondary_types,
    "musicbrainz.relations": mb_relations,
    "musicbrainz.genres": mb_genres,
    "musicbrainz.annotation": mb_annotation,
    "discogs.country": dc_country,
    "discogs.labels": dc_labels,
    "discogs.formats": dc_formats,
    "discogs.tracklist": dc_tracklist,
    "discogs.extraartists": dc_extraartists,
    "discogs.notes": dc_notes,
    "discogs.videos": dc_videos,
    "discogs.companies": dc_companies,
    "albumTexts.wikipedia": tx_wikipedia,
    "albumTexts.reviews": tx_reviews,
    "albumTexts.bandcamp": tx_bandcamp,
    "albumTexts.bandcamp.credits": tx_bandcamp_credits,
    "albumTexts.bandcamp.tags": tx_bandcamp_tags,
    "albumTexts.bandcamp.tracks": tx_bandcamp_tracks,
    "ids": known_ids,
}
