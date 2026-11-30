"""
Welche Künstler und Labels es gibt und welche IDs wir für sie schon kennen.

Grundlage sind library.json und die Album-Logs. Dort stehen aus der
Album-Anreicherung bereits viele IDs, die eine Namenssuche überflüssig machen:

    albumArtist  Discogs: discogs.raw_data.artists[].id, library -> discogs_artist_id
                 MusicBrainz: musicbrainz.artist-credit[].artist.id
    publisher    Discogs: discogs.raw_data.labels[].id

Die Reihenfolge der Alben bestimmt die Reihenfolge der Entitäten: wer auf dem
neuesten Album vorkommt, kommt zuerst dran.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..sources.discogs import strip_number_suffix
from ..sources.musicbrainz import credited_artists

# Sammelnamen, hinter denen kein einzelner Künstler steht
IGNORED_NAMES = {"various", "various artists", "unknown artist", "unbekannt", "not on label", "self-released"}


@dataclass
class EntityRef:
    """Ein Künstler oder Label mit allem, was wir vor dem Crawlen schon wissen."""

    type: str  # Album-Attribut: "albumArtist" oder "publisher"
    name: str  # exakt wie in library.json
    albums: List[str] = field(default_factory=list)  # log_keys, neueste zuerst
    discogs_ids: List[int] = field(default_factory=list)
    musicbrainz_ids: List[str] = field(default_factory=list)
    release_groups: List[str] = field(default_factory=list)  # MusicBrainz-Release-Groups der Alben

    @property
    def kind(self) -> str:
        """Name der Art bei MusicBrainz und Discogs: 'artist' oder 'label'."""
        return "artist" if self.type == "albumArtist" else "label"


def _ignored(name: str) -> bool:
    """Sammelnamen wie 'Various' oder Discogs' 'Not On Label (Germs Self-released)'."""
    clean = strip_number_suffix(name).strip().lower()
    return not clean or clean in IGNORED_NAMES or clean.startswith("not on label")


def normalize(name: str) -> str:
    """Für Namensvergleiche: 'The Germs (2)' -> 'germs'"""
    name = strip_number_suffix(name).lower()
    name = re.sub(r"^the\s+", "", name)
    return "".join(c for c in name if c.isalnum())


def _add(items: list, value: Any) -> None:
    if value and value not in items:
        items.append(value)


def _match(names: List[str], candidates: List[Tuple[str, Any]]) -> Dict[str, List[Any]]:
    """
    Ordnet Kandidaten (Name, ID) den Namen zu: über gleichen Namen oder,
    wenn es nur einen Namen und einen Kandidaten gibt, direkt.
    """
    result: Dict[str, List[Any]] = {name: [] for name in names}
    candidates = [c for c in candidates if not _ignored(c[0])]
    if len(names) == 1 and len(candidates) == 1:
        result[names[0]].append(candidates[0][1])
        return result
    by_norm = {normalize(name): name for name in names}
    for cand_name, cand_id in candidates:
        name = by_norm.get(normalize(cand_name))
        if name:
            _add(result[name], cand_id)
    return result


def _artist_names(album: Dict[str, Any]) -> List[str]:
    return album["albumArtist"] or ([album["artist"]] if album["artist"] else [])


def collect_entities(
    albums: Iterable[Tuple[Dict[str, Any], Dict[str, Any]]],
    types: Iterable[str] = ("albumArtist", "publisher"),
    names: Optional[Iterable[str]] = None,
) -> List[EntityRef]:
    """
    Alle Entitäten der Alben, jede nur einmal.

    albums:  (normalisiertes Album, Log-Eintrag) in gewünschter Reihenfolge
    types:   welche Attribute
    names:   nur diese Namen (exakt wie in library.json)
    """
    wanted_types = set(types)
    wanted_names = set(names) if names else None
    refs: Dict[Tuple[str, str], EntityRef] = {}

    def ref(entity_type: str, name: str) -> Optional[EntityRef]:
        if entity_type not in wanted_types or _ignored(name):
            return None
        if wanted_names is not None and name not in wanted_names:
            return None
        return refs.setdefault((entity_type, name), EntityRef(entity_type, name))

    for album, entry in albums:
        discogs_raw = (entry.get("discogs") or {}).get("raw_data") or {}
        release_group = entry.get("musicbrainz") or {}

        artists = _artist_names(album)
        discogs_artists = _match(artists, [(a.get("name", ""), a.get("id")) for a in discogs_raw.get("artists", []) if a.get("id")])
        mb_artists = _match(artists, [(c["name"], c["id"]) for c in credited_artists(release_group)])
        for name in artists:
            item = ref("albumArtist", name)
            if not item:
                continue
            _add(item.albums, album["log_key"])
            for discogs_id in discogs_artists[name]:
                _add(item.discogs_ids, discogs_id)
            if len(artists) == 1 and str(album.get("discogs_artist_id") or "").isdigit():
                _add(item.discogs_ids, int(album["discogs_artist_id"]))
            for mbid in mb_artists[name]:
                _add(item.musicbrainz_ids, mbid)
            _add(item.release_groups, release_group.get("id"))

        labels = album["publisher"]
        discogs_labels = _match(labels, [(lbl.get("name", ""), lbl.get("id")) for lbl in discogs_raw.get("labels", []) if lbl.get("id")])
        for name in labels:
            item = ref("publisher", name)
            if not item:
                continue
            _add(item.albums, album["log_key"])
            for discogs_id in discogs_labels[name]:
                _add(item.discogs_ids, discogs_id)

    return list(refs.values())
