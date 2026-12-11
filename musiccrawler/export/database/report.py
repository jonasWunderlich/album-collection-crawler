"""
Größenauswertung einer fertigen music.db: welche Tabellen und Spalten wie viel Platz brauchen, welche Alben am
größten sind und wie viel die langen Texte in den json-Spalten ausmachen. Nur lesen.
"""

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

from .schema import quote


@dataclass
class ColumnSize:
    table: str
    column: str
    kind: str
    total: int       # Bytes
    filled: int      # Zeilen mit Wert
    largest: int     # größter Einzelwert


def column_sizes(conn: sqlite3.Connection) -> List[ColumnSize]:
    result = []
    tables = [r[0] for r in conn.execute("SELECT DISTINCT tableName FROM columnInfo")]
    for table in tables:
        columns = conn.execute("SELECT columnName, kind FROM columnInfo WHERE tableName = ? ORDER BY position", (table,)).fetchall()
        parts = []
        for name, _ in columns:
            col = f"length(CAST({quote(name)} AS BLOB))"
            parts += [f"COALESCE(SUM({col}), 0)", f"COUNT({quote(name)})", f"COALESCE(MAX({col}), 0)"]
        row = conn.execute(f"SELECT {', '.join(parts)} FROM {quote(table)}").fetchone()
        for i, (name, kind) in enumerate(columns):
            result.append(ColumnSize(table, name, kind, row[3 * i], row[3 * i + 1], row[3 * i + 2]))
    return sorted(result, key=lambda c: c.total, reverse=True)


def largest_albums(conn: sqlite3.Connection, limit: int) -> List[Tuple[str, int, List[Tuple[str, int]]]]:
    """[(key, Bytes gesamt, [(Spalte, Bytes), …] größte zuerst)]"""
    columns = [r[0] for r in conn.execute("SELECT columnName FROM columnInfo WHERE tableName = 'album' ORDER BY position")]
    sizes = ", ".join(f"COALESCE(length(CAST({quote(c)} AS BLOB)), 0)" for c in columns)
    rows = conn.execute(f'SELECT "key", {sizes} FROM album').fetchall()
    ranked = sorted(((r[0], sum(r[1:]), sorted(zip(columns, r[1:]), key=lambda x: -x[1])) for r in rows), key=lambda x: -x[1])
    return ranked[:limit]


# Unterfelder der json-Spalten, die viel Text enthalten können: (Tabelle, Spalte, Unterfeld)
TEXT_PARTS = (
    ("album", "wikipedia", "text"), ("album", "wikipedia", "summary"),
    ("album", "reviews", "text"), ("album", "tracks", "credits"),
    ("artist", "about", "text"), ("label", "about", "text"),
    ("city", "about", "text"), ("country", "about", "text"), ("genre", "about", "text"), ("style", "about", "text"),
)


def text_parts(conn: sqlite3.Connection) -> List[Tuple[str, int]]:
    result = []
    for table, column, field in TEXT_PARTS:
        exists = conn.execute("SELECT 1 FROM columnInfo WHERE tableName = ? AND columnName = ? AND kind = 'json'", (table, column)).fetchone()
        if not exists:
            continue
        total = conn.execute(
            f"SELECT COALESCE(SUM(length(CAST(json_extract(j.value, '$.{field}') AS BLOB))), 0) "
            f"FROM {quote(table)} t, json_each(t.{quote(column)}) j WHERE json_valid(t.{quote(column)})"
        ).fetchone()[0]
        result.append((f"{table}.{column}[].{field}", total))
    return sorted(result, key=lambda x: -x[1])


def mb(value: float) -> str:
    return f"{value / 1024 / 1024:8.1f} MB"


def report(path: Path, top: int = 25, albums: int = 15) -> str:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    file_size = path.stat().st_size
    sizes = column_sizes(conn)
    data_total = sum(c.total for c in sizes) or 1
    lines = [f"Datenbank: {path} ({mb(file_size).strip()}, davon Inhalte {mb(data_total).strip()})", ""]

    lines.append("Tabellen:")
    tables = {}
    for c in sizes:
        tables[c.table] = tables.get(c.table, 0) + c.total
    for table, total in sorted(tables.items(), key=lambda x: -x[1]):
        count = conn.execute(f"SELECT COUNT(*) FROM {quote(table)}").fetchone()[0]
        lines.append(f"  {table:<12} {mb(total)}  {100 * total / data_total:5.1f} %   {count:>7} Zeilen")
    lines.append("")

    lines.append(f"Größte Spalten (Top {top}):")
    lines.append(f"  {'Spalte':<28} {'gesamt':>11}  {'Anteil':>6}  {'gefüllt':>8}  {'Ø pro Zeile':>11}  {'größter Wert':>12}")
    for c in sizes[:top]:
        avg = c.total / c.filled if c.filled else 0
        lines.append(f"  {c.table + '.' + c.column:<28} {mb(c.total)}  {100 * c.total / data_total:5.1f} %  {c.filled:>8}  "
                     f"{avg / 1024:8.1f} KB  {c.largest / 1024:9.1f} KB")
    lines.append("")

    parts = text_parts(conn)
    if parts:
        lines.append("Lange Texte in json-Spalten (Unterfelder):")
        for name, total in parts:
            lines.append(f"  {name:<28} {mb(total)}  {100 * total / data_total:5.1f} %")
        lines.append("")

    lines.append(f"Größte Alben (Top {albums}):")
    for key, total, columns in largest_albums(conn, albums):
        detail = ", ".join(f"{name} {size / 1024:.0f} KB" for name, size in columns[:4] if size)
        lines.append(f"  {total / 1024:8.0f} KB  {key}  ({detail})")
    conn.close()
    return "\n".join(lines)
