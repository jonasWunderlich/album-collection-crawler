"""
ThumbHash: kurze Bildbeschreibung (ca. 25 Byte), aus der das Frontend sofort eine unscharfe Vorschau malt.

Python-Umsetzung des Encoders von Evan Wallace (https://evanw.github.io/thumbhash/, MIT-Lizenz),
Byte für Byte gleich zur JavaScript-Referenz (rgbaToThumbHash). Das Frontend dekodiert mit dem
npm-Paket `thumbhash`: thumbHashToDataURL(Uint8Array aus Base64).
"""

import base64
import math
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

MAX_SIZE = 100  # ThumbHash rechnet auf höchstens 100x100 Pixeln


def _round(value: float) -> int:
    """Wie Math.round in JavaScript (x.5 rundet auf), Pythons round() rundet x.5 zur geraden Zahl."""
    return math.floor(value + 0.5)


def _encode_channel(channel: Sequence[float], w: int, h: int, nx: int, ny: int) -> Tuple[float, List[float], float]:
    """DCT eines Kanals: konstanter Anteil (dc), normierte Wechselanteile (ac) und deren Skalierung."""
    # getrennt gerechnet: erst pro Spalte cx die Zeilensummen, dann über y; gleiche Koeffizienten
    # und Reihenfolge wie die Referenz, aber ein Vielfaches schneller in reinem Python
    rows = [channel[y * w:(y + 1) * w] for y in range(h)]
    row_sums: Dict[int, List[float]] = {}
    dc, ac, scale = 0.0, [], 0.0
    for cy in range(ny):
        fy = [math.cos(math.pi / h * cy * (y + 0.5)) for y in range(h)]
        cx = 0
        while cx * ny < nx * (ny - cy):
            if cx not in row_sums:
                fx = [math.cos(math.pi / w * cx * (x + 0.5)) for x in range(w)]
                row_sums[cx] = [sum(v * c for v, c in zip(row, fx)) for row in rows]
            f = sum(r * c for r, c in zip(row_sums[cx], fy)) / (w * h)
            if cx or cy:
                ac.append(f)
                scale = max(scale, abs(f))
            else:
                dc = f
            cx += 1
    if scale:
        ac = [0.5 + 0.5 / scale * value for value in ac]
    return dc, ac, scale


def rgba_to_thumb_hash(w: int, h: int, rgba: Sequence[int]) -> bytes:
    """ThumbHash aus RGBA-Pixeln (je 4 Byte, zeilenweise), höchstens 100x100."""
    if w > MAX_SIZE or h > MAX_SIZE:
        raise ValueError(f"{w}x{h} passt nicht in {MAX_SIZE}x{MAX_SIZE}")
    count = w * h

    # Durchschnittsfarbe
    avg_r = avg_g = avg_b = avg_a = 0.0
    for i in range(count):
        j = i * 4
        alpha = rgba[j + 3] / 255
        avg_r += alpha / 255 * rgba[j]
        avg_g += alpha / 255 * rgba[j + 1]
        avg_b += alpha / 255 * rgba[j + 2]
        avg_a += alpha
    if avg_a:
        avg_r /= avg_a
        avg_g /= avg_a
        avg_b /= avg_a

    has_alpha = avg_a < count
    l_limit = 5 if has_alpha else 7  # mit Transparenz weniger Bits für die Helligkeit
    lx = max(1, _round(l_limit * w / max(w, h)))
    ly = max(1, _round(l_limit * h / max(w, h)))

    # RGBA -> LPQA (Helligkeit, gelb-blau, rot-grün, Alpha), über die Durchschnittsfarbe gelegt
    l, p, q, a = [], [], [], []
    for i in range(count):
        j = i * 4
        alpha = rgba[j + 3] / 255
        r = avg_r * (1 - alpha) + alpha / 255 * rgba[j]
        g = avg_g * (1 - alpha) + alpha / 255 * rgba[j + 1]
        b = avg_b * (1 - alpha) + alpha / 255 * rgba[j + 2]
        l.append((r + g + b) / 3)
        p.append((r + g) / 2 - b)
        q.append(r - g)
        a.append(alpha)

    l_dc, l_ac, l_scale = _encode_channel(l, w, h, max(3, lx), max(3, ly))
    p_dc, p_ac, p_scale = _encode_channel(p, w, h, 3, 3)
    q_dc, q_ac, q_scale = _encode_channel(q, w, h, 3, 3)
    channels = [l_ac, p_ac, q_ac]
    if has_alpha:
        a_dc, a_ac, a_scale = _encode_channel(a, w, h, 5, 5)
        channels.append(a_ac)

    is_landscape = w > h
    header24 = (_round(63 * l_dc) | (_round(31.5 + 31.5 * p_dc) << 6) | (_round(31.5 + 31.5 * q_dc) << 12)
                | (_round(31 * l_scale) << 18) | (int(has_alpha) << 23))
    header16 = ((ly if is_landscape else lx) | (_round(63 * p_scale) << 3) | (_round(63 * q_scale) << 9)
                | (int(is_landscape) << 15))
    out = [header24 & 255, (header24 >> 8) & 255, header24 >> 16, header16 & 255, header16 >> 8]
    if has_alpha:
        out.append(_round(15 * a_dc) | (_round(15 * a_scale) << 4))

    ac_start = len(out)
    index = 0
    for ac in channels:
        for f in ac:
            pos = ac_start + (index >> 1)
            if pos == len(out):
                out.append(0)
            out[pos] |= _round(15 * f) << ((index & 1) << 2)
            index += 1
    return bytes(value & 255 for value in out)


def image_thumb_hash(path: Path) -> str:
    """ThumbHash einer Bilddatei als Base64-String (mit Padding, wie btoa im Browser)."""
    from PIL import Image  # erst hier importieren: wird nur für die Hashes gebraucht

    with Image.open(path) as image:
        image = image.convert("RGBA")
        image.thumbnail((MAX_SIZE, MAX_SIZE), Image.LANCZOS)  # Seitenverhältnis bleibt
        w, h = image.size
        rgba = image.tobytes()
    return base64.b64encode(rgba_to_thumb_hash(w, h, rgba)).decode("ascii")
