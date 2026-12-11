"""
Tabellen der Datenbank.

Grundregel: eine Tabelle pro früherer JSON-Datei, eine Zeile pro Eintrag, eine Spalte pro Feld, Spaltennamen wie
die JSON-Felder (camelCase). Die bekannten Spalten stehen unten in COLUMNS mit festem Typ, damit Quarkus sich auf
sie verlassen kann, auch wenn ein Export keine Daten dafür hat. Felder, die ein Exporter neu liefert und die hier
noch fehlen, bekommen trotzdem eine Spalte (Typ aus den Werten), damit nichts still verloren geht; welcher Typ eine
Spalte hat, steht in der Tabelle columnInfo.

Verknüpft wird wie in den JSON-Dateien über Namen (albumArtist -> artist.name, publisher -> label.name, …),
es gibt keine ID-Verknüpfungen zwischen den Tabellen.
"""

from dataclasses import dataclass
from typing import Dict, Tuple

# Erhöhen, wenn sich etwas ändert, auf das sich Quarkus verlässt (Tabellen, Schlüssel, Bedeutung von Spalten).
# Neue Spalten allein brauchen keine neue Version.
SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Table:
    name: str
    key: Tuple[str, ...]          # Primärschlüssel
    source: str                   # woher die Einträge kommen (nur zur Doku)
    indexes: Tuple[str, ...] = ()


TABLES = (
    Table("album", ("key",), "library.json + Album-Details (export_fields.json)", ("releaseYear",)),
    Table("artist", ("name",), "albumArtists.json"),
    Table("label", ("name",), "publisher.json"),
    Table("genre", ("name",), "genres.json"),
    Table("style", ("name",), "styles.json"),
    Table("country", ("code",), "countries.json"),
    Table("city", ("key",), "cities.json"),
    Table("periodText", ("kind", "period", "lang"), "KI-Texte aus year.json/decade.json"),
    Table("overview", ("name",), "world.json (ganze Datei in content)"),
)

TABLE_BY_NAME = {t.name: t for t in TABLES}

# Spaltentypen in columnInfo.kind
KINDS = ("text", "integer", "real", "boolean", "json")


def _kinds(text: str, integer: str = "", real: str = "", boolean: str = "", json: str = "") -> Dict[str, str]:
    result: Dict[str, str] = {}
    for kind, names in (("text", text), ("integer", integer), ("real", real), ("boolean", boolean), ("json", json)):
        result.update({name: kind for name in names.split()})
    return result


_TOPIC = dict(
    text="name image imageUrl firstYear lastYear",
    integer="lastfmReach discogsReleases albums artists popularity",
    real="myRating",
    json="description about links origin parentGenres otherParentGenres subgenres otherSubgenres decades topArtists topLabels countries cities",
)

# Bekannte Spalten und ihre Typen (Reihenfolge = Reihenfolge in der Tabelle)
COLUMNS: Dict[str, Dict[str, str]] = {
    "album": _kinds(
        text="key artist title releaseYear releaseDate firstReleaseDate releaseDateSource country city state rating addedDate "
             "lastPlayedDate video urlCover thumbHash urlWikipedia urlArtist urlAlbum urlVideo discogs_artist_id discogs_release_id",
        integer="popularity",
        boolean="owned wishlist favorite fan reissue tino wire",
        json="albumArtist genre style publisher",
    ),
    "artist": _kinds(
        text="name type disambiguation realname country area foundedIn founded dissolved born died website bandcamp image imageUrl",
        integer="discogsId myRatedAlbums communityVotes albums",
        real="myRating communityRating",
        json="description members memberOf city genres styles tags aliases links about",
    ),
    "label": _kinds(
        text="name type disambiguation labelCode country area founded dissolved parentLabel website bandcamp image imageUrl firstYear lastYear",
        integer="discogsId myRatedAlbums communityVotes",
        real="myRating communityRating",
        json="description city sublabels genres styles tags aliases links about",
    ),
    "genre": _kinds(**{**_TOPIC, "json": _TOPIC["json"] + " styles typicalStyles"}),
    "style": _kinds(**{**_TOPIC, "json": _TOPIC["json"] + " genres relatedStyles"}),
    "country": _kinds(
        text="code iso flag image imageUrl firstYear lastYear boundsSource",
        integer="albums artists popularity",
        real="lat lon myRating",
        json="name description about links scene decades topArtists topLabels genres styles typicalStyles cities bounds outline",
    ),
    "city": _kinds(
        text="key name country countryIso state image imageUrl firstYear lastYear boundsSource",
        integer="albums artists popularity",
        real="lat lon share myRating",
        json="raw region description about links scene venues bounds outline decades topArtists topLabels genres styles typicalStyles",
    ),
    "periodText": _kinds(text="kind lang text source model generatedAt", integer="period"),
    "overview": _kinds(text="name", json="content"),
}


def quote(identifier: str) -> str:
    """Spaltennamen immer in Anführungszeichen (camelCase, Wörter wie key)."""
    return '"' + identifier.replace('"', '""') + '"'
