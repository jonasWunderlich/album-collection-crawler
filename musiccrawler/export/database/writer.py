"""
Baut die Datenbank bei jedem Export komplett neu: in eine Temp-Datei neben dem Ziel, dann Prüfungen, dann
os.replace auf das Ziel. Schlägt etwas fehl, bleibt die alte Datei unverändert. Kein Upsert, keine Migrationen.
"""

import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import checks
from .rows import SQL_TYPES, Column, infer_columns, to_rows
from .schema import COLUMNS, SCHEMA_VERSION, TABLE_BY_NAME, TABLES, Table, quote

log = logging.getLogger(__name__)


class DatabaseError(RuntimeError):
    pass


def _unique(table: Table, entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Doppelte Schlüssel: der erste Eintrag gewinnt (mit Warnung), Einträge ohne Schlüssel fallen weg."""
    seen = set()
    result = []
    for entry in entries:
        key = tuple(entry.get(k) for k in table.key)
        if any(part in (None, "") for part in key):
            log.warning("Datenbank: Eintrag ohne Schlüssel %s in Tabelle %s übersprungen.", table.key, table.name)
            continue
        if key in seen:
            log.warning("Datenbank: Schlüssel %s doppelt in Tabelle %s, nur der erste Eintrag bleibt.", key, table.name)
            continue
        seen.add(key)
        result.append(entry)
    return result


def _create(conn: sqlite3.Connection, table: Table, columns: List[Column]) -> None:
    cols = ", ".join(f"{quote(c.name)} {SQL_TYPES[c.kind]}" for c in columns)
    key = ", ".join(quote(k) for k in table.key)
    conn.execute(f"CREATE TABLE {quote(table.name)} ({cols}, PRIMARY KEY ({key}))")
    for column in table.indexes:
        conn.execute(f"CREATE INDEX {quote(table.name + '_' + column)} ON {quote(table.name)} ({quote(column)})")


def build(path: Path, data: Dict[str, List[Dict[str, Any]]], extra_columns: Optional[Dict[str, Dict[str, str]]] = None,
          meta: Optional[Dict[str, Any]] = None, expected_counts: Optional[Dict[str, int]] = None) -> Dict[str, int]:
    """
    data:           Tabellenname -> Einträge (Tabellen siehe schema.TABLES; fehlende Tabellen bleiben leer)
    extra_columns:  Tabelle -> {Spalte: Typ}: gibt es immer mit diesem Typ (z. B. Album-Details, auch ausgeschaltete)
    meta:           zusätzliche Werte für die Tabelle meta
    expected_counts: so viele Zeilen muss eine Tabelle am Ende haben (z. B. album = Zahl der exportierten Alben)
    Gibt die Zeilenzahl pro Tabelle zurück.
    """
    unknown = set(data) - set(TABLE_BY_NAME)
    if unknown:
        raise DatabaseError(f"Unbekannte Tabellen: {sorted(unknown)}")
    extra_columns = extra_columns or {}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    if tmp.exists():
        tmp.unlink()

    counts: Dict[str, int] = {}
    conn = sqlite3.connect(tmp)
    try:
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA synchronous = OFF")
        conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("CREATE TABLE columnInfo (tableName TEXT, columnName TEXT, kind TEXT, position INTEGER, "
                     "PRIMARY KEY (tableName, columnName))")
        with conn:
            for table in TABLES:
                entries = _unique(table, data.get(table.name) or [])
                columns = infer_columns(entries, first=table.key, extra={**COLUMNS.get(table.name, {}), **(extra_columns.get(table.name) or {})})
                _create(conn, table, columns)
                placeholders = ", ".join("?" for _ in columns)
                names = ", ".join(quote(c.name) for c in columns)
                conn.executemany(f"INSERT INTO {quote(table.name)} ({names}) VALUES ({placeholders})", to_rows(entries, columns))
                conn.executemany("INSERT INTO columnInfo VALUES (?, ?, ?, ?)",
                                 [(table.name, c.name, c.kind, i) for i, c in enumerate(columns)])
                counts[table.name] = len(entries)
            values = {
                "schemaVersion": SCHEMA_VERSION,
                "exportedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                **{f"{name}Count": count for name, count in counts.items()},
                **(meta or {}),
            }
            conn.executemany("INSERT INTO meta VALUES (?, ?)", [(k, str(v)) for k, v in values.items()])
        conn.execute("ANALYZE")
        problems = checks.check(conn, expected_counts or {})
        if problems:
            raise DatabaseError("Prüfung fehlgeschlagen: " + "; ".join(problems))
    except Exception:
        conn.close()
        tmp.unlink(missing_ok=True)
        raise
    conn.close()
    os.replace(tmp, path)
    return counts
