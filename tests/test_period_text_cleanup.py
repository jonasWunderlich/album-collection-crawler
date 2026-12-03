import json

from musiccrawler.export.period_text_cleanup import clean_cache, clean_text, sentences

TEXT = (
    "1979 war das Jahr des Post-Punk. Joy Division veröffentlichten Unknown Pleasures, z. B. mit Martin Hannett "
    "als Produzent im 20. Jahrhundert typisch.\n\n"
    "In dieser Sammlung ist Closer ein Nebenweg der Zeit. Auffällig fehlt dagegen der Disco-Boom, "
    "auch Talking Heads sucht man vergeblich. Die Sammlung zeigt eine klare Vorliebe.\n\n"
    "Was fehlt, ist Reggae."
)


def test_sentences_keep_abbreviations_and_ordinals():
    parts = sentences("Er spielte z. B. im 20. Jahrhundert. Dann kam 1979. Danach Ruhe.")
    assert parts == ["Er spielte z. B. im 20. Jahrhundert.", "Dann kam 1979.", "Danach Ruhe."]


def test_clean_text_removes_missing_and_replaces_word():
    cleaned, removed, replaced = clean_text(TEXT)
    assert len(removed) == 2 and replaced == 1
    assert "fehlt" not in cleaned and "vergeblich" not in cleaned
    assert "ein Sonderweg der Zeit" in cleaned
    assert cleaned.count("\n\n") == 1  # leerer letzter Absatz fällt weg
    assert cleaned.startswith("1979 war das Jahr des Post-Punk. Joy Division")


def test_clean_cache_dry_run_and_apply(tmp_path):
    path = tmp_path / "decade" / "1970.de.json"
    path.parent.mkdir()
    record = {"fingerprint": "abc", "model": "m", "generatedAt": "2026-12-02", "text": TEXT}
    path.write_text(json.dumps(record), encoding="utf-8")
    (tmp_path / "year").mkdir()
    (tmp_path / "year" / "1979.de.json").write_text(json.dumps({**record, "text": "Alles gut."}), encoding="utf-8")

    changes = clean_cache(tmp_path)
    assert [c.path for c in changes] == [path]
    assert json.loads(path.read_text())["text"] == TEXT  # ohne apply nichts geschrieben

    clean_cache(tmp_path, apply=True)
    saved = json.loads(path.read_text())
    assert "fehlt" not in saved["text"] and saved["fingerprint"] == "abc" and saved["cleanedAt"]
    assert clean_cache(tmp_path) == []
