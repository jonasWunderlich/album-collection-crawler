"""
Städtenamen aus library.json: Teil nach dem Komma als Bundesstaat/Region (state) abtrennen.

Regel: Steht im Stadtfeld ein Komma, ist der Teil davor die Stadt und der Teil danach der state.

    split_city("Chicago, IL")              -> ("Chicago", "IL")
    split_city("London, Greater London")   -> ("London", "Greater London")
    split_city("Washington, D.C.")         -> ("Washington", "D.C.")
    split_city("Chicago")                  -> ("Chicago", "")

Ausnahme: Ein Ländercode nach dem Komma ist kein state. "Berlin, DE" bei einem deutschen Album oder
"London, UK" ergibt nur die Stadt. Gültige Kürzel von US-Bundesstaaten und kanadischen Provinzen bleiben state,
auch wenn sie zugleich Ländercodes sind (IL, IN, DE ...), außer das Kürzel ist das Land des Albums.

Der state ist ein Hinweis, welcher gleichnamige Ort gemeint ist (Portland, OR oder Portland, ME). Für bekannte
Kürzel kennt region_name() den ausgeschriebenen Namen ("IL" -> "Illinois").

fix_library_cities() schreibt das Ergebnis für den Export in die Alben: "city" ohne Zusatz, dazu "state".
"""

import re
from typing import Any, Dict, Iterable, Tuple

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia", "PR": "Puerto Rico",
}

CA_PROVINCES = {
    "AB": "Alberta", "BC": "British Columbia", "MB": "Manitoba", "NB": "New Brunswick",
    "NL": "Newfoundland and Labrador", "NS": "Nova Scotia", "NT": "Northwest Territories", "NU": "Nunavut",
    "ON": "Ontario", "PE": "Prince Edward Island", "QC": "Quebec", "SK": "Saskatchewan", "YT": "Yukon",
}

REGIONS = {**US_STATES, **CA_PROVINCES}

_CODE = re.compile(r"[A-Z]{2}")


def region_name(state: str) -> str:
    """'IL' -> 'Illinois', 'Greater London' -> 'Greater London': der Name, nach dem man suchen kann."""
    state = (state or "").strip()
    return REGIONS.get(state.upper(), "") if _CODE.fullmatch(state.upper()) and state.upper() in REGIONS else state


def region_country(code: str) -> str:
    """'IL' -> 'US', 'ON' -> 'CA', '' wenn unbekannt."""
    return "US" if code in US_STATES else "CA" if code in CA_PROVINCES else ""


def split_city(value: Any, country: str = "") -> Tuple[str, str]:
    """(Stadt, state): alles vor dem ersten Komma ist die Stadt, der Rest der state (außer Ländercodes)."""
    text = str(value or "").strip()
    if "," not in text:
        return text, ""
    name, rest = (part.strip() for part in text.split(",", 1))
    if not name:
        return text, ""
    country = (country or "").strip().upper()
    if _CODE.fullmatch(rest):
        if rest == country and country not in ("US", "CA"):
            return name, ""  # "Berlin, DE" bei einem deutschen Album: Land, nicht Delaware
        if rest not in REGIONS:
            return name, ""  # "London, UK": Ländercode, kein state
    return name, rest


def _first_country(album: Dict[str, Any]) -> str:
    country = album.get("country")
    if isinstance(country, list):
        country = country[0] if country else ""
    return str(country or "").split(",")[0].strip()


def fix_album_city(album: Dict[str, Any]) -> bool:
    """"city": "Chicago, IL" -> "city": "Chicago", "state": "IL". True, wenn sich etwas geändert hat."""
    city = album.get("city")
    if not isinstance(city, str):
        return False
    name, code = split_city(city, _first_country(album))
    if name == city.strip():
        return False
    album["city"] = name
    if code and not album.get("state"):
        album["state"] = code
    return True


def fix_library_cities(albums: Iterable[Dict[str, Any]]) -> int:
    """fix_album_city für alle Alben; gibt zurück, wie viele sich geändert haben."""
    return sum(1 for album in albums if fix_album_city(album))
