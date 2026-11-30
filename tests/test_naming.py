from musiccrawler.core.naming import generate_cover_url, get_cover_stem, sanitize_name


def test_sanitize_replaces_umlauts_and_symbols():
    assert sanitize_name("Björk & Arca") == "bjoerk_and_arca"


def test_sanitize_uses_artist_replacements():
    assert sanitize_name("!!!", is_artist=True, replacements_data={"artists": {"!!!": "chk_chk_chk"}}) == "chk_chk_chk"


def test_cover_stem_and_url():
    assert get_cover_stem("Germs", "(GI)") == "germs--gi"
    assert generate_cover_url("1979", "Germs", "(GI)") == "cover/1979/germs--gi.webp"


def test_cover_url_needs_all_parts():
    assert generate_cover_url("", "Germs", "(GI)") is None
