"""Prüfungen der fertigen Temp-Datenbank, bevor sie die alte Datei ersetzt."""

import sqlite3
from typing import Dict, List


def check(conn: sqlite3.Connection, expected_counts: Dict[str, int]) -> List[str]:
    """Liste der Probleme, leer wenn alles stimmt."""
    problems = []
    result = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        problems.append(f"integrity_check: {result}")
    for table, expected in expected_counts.items():
        count = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        if count != expected:
            problems.append(f"Tabelle {table}: {count} Zeilen statt {expected}")
    for table, column in conn.execute("SELECT tableName, columnName FROM columnInfo WHERE kind = 'json'").fetchall():
        bad = conn.execute(f'SELECT COUNT(*) FROM "{table}" WHERE "{column}" IS NOT NULL AND json_valid("{column}") = 0').fetchone()[0]
        if bad:
            problems.append(f"{table}.{column}: {bad} Werte sind kein gültiges JSON")
    return problems
