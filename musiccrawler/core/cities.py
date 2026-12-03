"""
Städtenamen aus library.json: Kürzel für US-Bundesstaat oder kanadische Provinz abtrennen.

In library.json stehen US-Städte oft als "Chicago, IL". Gemeint ist die Stadt "Chicago", das Kürzel ist ein
Hinweis, welcher gleichnamige Ort gemeint ist (Portland, OR oder Portland, ME).

    split_city("Chicago, IL")          -> ("Chicago", "IL")
    split_city("Toronto, ON")          -> ("Toronto", "ON")
    split_city("Berlin, DE", "DE")     -> ("Berlin", "")     DE ist hier das Land des Albums, nicht Delaware
    split_city("Brooklyn, New York")   -> ("Brooklyn, New York", "")   nur gültige Kürzel werden abgetrennt

Abgetrennt wird nur ", " + ein gültiges Kürzel am Ende. Viele Kürzel sind zugleich Ländercodes (DE, IL, IN, ...):
Ist das Kürzel das Land des Albums (und das Land nicht US/CA), ist es das Land und kein Bundesstaat.

fix_library_cities() schreibt das Ergebnis für den Export in die Alben: "city" ohne Kürzel, dazu "state".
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

_SUFFIX = re.compile(r"^(.*\S)\s*,\s*([A-Z]{2})$")


def region_name(code: str) -> str:
    """'IL' -> 'Illinois', '' wenn unbekannt."""
    return REGIONS.get((code or "").upper(), "")


def region_country(code: str) -> str:
    """'IL' -> 'US', 'ON' -> 'CA', '' wenn unbekannt."""
    return "US" if code in US_STATES else "CA" if code in CA_PROVINCES else ""


def split_city(value: Any, country: str = "") -> Tuple[str, str]:
    """(Stadt, Kürzel) aus "Chicago, IL"; ohne gültiges Kürzel bleibt der Name, wie er ist."""
    text = str(value or "").strip()
    match = _SUFFIX.match(text)
    if not match:
        return text, ""
    name, code = match.group(1), match.group(2)
    country = (country or "").strip().upper()
    if code == country and country not in ("US", "CA"):
        return name, ""  # "Berlin, DE" bei einem deutschen Album: Land, nicht Delaware
    return (name, code) if code in REGIONS else (text, "")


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
