import json
import sqlite3

import pytest

from musiccrawler.export.database import writer
from musiccrawler.export.database.rows import infer_columns
from musiccrawler.export.database.schema import SCHEMA_VERSION
from musiccrawler.export.database.tables import album_rows, overview_rows, period_text_rows
from musiccrawler.export.fields.config import parse_fields

ALBUMS = [
    {"albumArtist": ["Germs"], "artist": "Germs", "title": "(GI)", "releaseYear": "1979", "owned": True,
     "popularity": 93, "genre": ["Rock"], "urlTexts": "album-texts/1979/g/germs--gi.json"},
    {"albumArtist": ["Germs"], "artist": "Germs", "title": "(GI)", "releaseYear": "1979", "owned": False, "popularity": None},
]


def build(tmp_path, **extra):
    data = {
        "album": album_rows(ALBUMS, {}, []),
        "artist": [{"name": "Germs", "albums": 2, "about": [{"portal": "wikipedia", "text": "…"}], "myRating": 8.5}],
        "city": [{"key": "Los Angeles, US", "name": "Los Angeles", "lat": 34.05}],
        "periodText": period_text_rows([{"year": 1979, "text": {"de": "1979 …"}, "textSource": {"type": "ai", "model": "m", "generatedAt": "2026-12-02"}}],
                                       [{"decade": 1970, "totals": {}}]),
        "overview": overview_rows({"totals": {"albums": 2}}),
        **extra,
    }
    path = tmp_path / "data" / "music.db"
    counts = writer.build(path, data, extra_columns={"album": {"tracks": "json"}}, expected_counts={"album": len(ALBUMS)})
    return path, counts


def test_build_tables_and_types(tmp_path):
    path, counts = build(tmp_path)
    assert counts["album"] == 2 and counts["genre"] == 0
    conn = sqlite3.connect(path)
    keys = [r[0] for r in conn.execute("SELECT key FROM album ORDER BY key")]
    assert keys == ["1979/germs--gi", "1979/germs--gi-2"]  # doppelter Schlüssel bekommt -2
    kinds = dict(conn.execute("SELECT columnName, kind FROM columnInfo WHERE tableName = 'album'"))
    assert kinds["albumArtist"] == "json" and kinds["owned"] == "boolean" and kinds["popularity"] == "integer"
    assert kinds["tracks"] == "json"  # Detail-Spalte gibt es auch ohne Daten
    assert "urlTexts" not in kinds
    row = conn.execute("SELECT albumArtist, owned FROM album WHERE key = '1979/germs--gi'").fetchone()
    assert json.loads(row[0]) == ["Germs"] and row[1] == 1
    by_name = conn.execute("SELECT a.key FROM album a, json_each(a.albumArtist) n WHERE n.value = 'Germs'").fetchall()
    assert len(by_name) == 2
    assert conn.execute("SELECT text FROM periodText WHERE kind = 'year' AND period = 1979 AND lang = 'de'").fetchone()[0] == "1979 …"
    assert json.loads(conn.execute("SELECT content FROM overview WHERE name = 'world'").fetchone()[0]) == {"totals": {"albums": 2}}
    meta = dict(conn.execute("SELECT key, value FROM meta"))
    assert meta["schemaVersion"] == str(SCHEMA_VERSION) and meta["albumCount"] == "2"
    assert not (tmp_path / "data" / "music.db.tmp").exists()


def test_rebuild_gives_same_content(tmp_path):
    path, _ = build(tmp_path)
    first = sqlite3.connect(path).execute("SELECT * FROM album ORDER BY key").fetchall()
    path, _ = build(tmp_path)
    assert sqlite3.connect(path).execute("SELECT * FROM album ORDER BY key").fetchall() == first


def test_failed_check_keeps_old_file(tmp_path):
    path, _ = build(tmp_path)
    before = path.read_bytes()
    with pytest.raises(writer.DatabaseError):
        writer.build(path, {"album": album_rows(ALBUMS, {}, [])}, expected_counts={"album": 99})
    assert path.read_bytes() == before
    assert not path.with_name("music.db.tmp").exists()


def test_infer_columns_mixed_values():
    columns = {c.name: c.kind for c in infer_columns([{"a": 1, "b": "x", "c": None}, {"a": 1.5, "b": [1], "d": True}])}
    assert columns == {"a": "real", "b": "json", "c": "text", "d": "boolean"}


def test_album_details_columns_from_config(tmp_path):
    specs = parse_fields({"album": {"type": {"source": "musicbrainz.primary-type"},
                                    "labels": {"enabled": False, "source": "discogs.labels"}}})
    entry = {"musicbrainz": {"primary-type": "Album"}}
    rows = album_rows(ALBUMS[:1], {"germs___gi": entry}, specs, texts_dir=tmp_path)
    assert rows[0]["type"] == "Album" and rows[0]["labels"] is None


def _run_export(tmp_path, *args):
    import shutil
    import subprocess
    import sys
    from pathlib import Path
    repo = Path(__file__).resolve().parent.parent
    shutil.copytree(repo / "tests" / "fixtures" / "log", tmp_path / "log")
    shutil.copy(repo / "tests" / "fixtures" / "library.json", tmp_path / "library.json")
    shutil.copy(repo / "export_fields.json", tmp_path / "export_fields.json")
    (tmp_path / "config.json").write_text(json.dumps({"library_path": "library.json", "export": {
        "database": {"file": str(tmp_path / "app" / "data" / "music.db")}, "thumb_hash": {"enabled": False},
        "entities": {"enabled": False}, "periods": {"texts": {"enabled": False}}}}))
    (tmp_path / "app" / "data").mkdir(parents=True)
    env = {"PYTHONPATH": str(repo), "PATH": "/usr/bin:/bin"}
    result = subprocess.run([sys.executable, str(repo / "export_enriched_library.py"), *args], cwd=tmp_path, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return tmp_path / "app"


def test_export_script_writes_only_database(tmp_path):
    app = _run_export(tmp_path)
    db = app / "data" / "music.db"
    assert db.exists()
    assert [p.name for p in app.iterdir()] == ["data"]  # keine JSON-Dateien
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM album").fetchone()[0] == 5
    assert conn.execute("SELECT COUNT(*) FROM artist").fetchone()[0] > 0


def test_export_script_database_out(tmp_path):
    target = tmp_path / "other.db"
    _run_export(tmp_path, "--database-out", str(target))
    assert target.exists() and not (tmp_path / "app" / "data" / "music.db").exists()


def test_size_report(tmp_path):
    from musiccrawler.export.database.report import report
    path, _ = build(tmp_path)
    text = report(path, top=5, albums=2)
    assert "Größte Spalten" in text and "artist.about[].text" in text and "1979/germs--gi" in text
