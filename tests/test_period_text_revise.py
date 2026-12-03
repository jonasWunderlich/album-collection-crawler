import json

from musiccrawler.export.period_text_revise import build_prompt, cached_texts, estimate_cost, revise


class FakeWriter:
    model = "claude-opus-5-5"

    def __init__(self):
        self.prompts = []

    def generate(self, system, prompt):
        self.prompts.append(prompt)
        return "Neuer Text."


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"fingerprint": "f", "model": "claude-opus-5-5", "generatedAt": "2026-12-02", "text": text}),
                    encoding="utf-8")


def test_list_estimate_and_revise(tmp_path):
    _write(tmp_path / "year" / "1979.de.json", "Alter Text 1979. Was fehlt, ist Reggae.")
    _write(tmp_path / "decade" / "1970.de.json", "Alter Text 70er. " * 100)
    texts = cached_texts(tmp_path)
    assert [t.label for t in texts] == ["1970er", "1979"]

    cost = estimate_cost(texts, "claude-opus-5-5")
    assert 0 < cost < 0.2
    assert estimate_cost(texts, "claude-haiku-5-5") < cost / 20

    prompt = build_prompt(texts[1].text, "Kürzer bitte.")
    assert "Nebenweg" in prompt and "Kürzer bitte." in prompt and prompt.endswith("Was fehlt, ist Reggae.")

    writer = FakeWriter()
    assert revise(texts[1], writer, today="2026-12-03") == "Neuer Text."
    saved = json.loads((tmp_path / "year" / "1979.de.json").read_text())
    assert saved["text"] == "Neuer Text." and saved["fingerprint"] == "f"
    assert saved["previousTexts"][0]["text"].startswith("Alter Text 1979")
    assert saved["revisedBy"] == "claude-opus-5-5" and saved["revisedAt"] == "2026-12-03"

    revise(cached_texts(tmp_path)[1], writer)
    assert len(json.loads((tmp_path / "year" / "1979.de.json").read_text())["previousTexts"]) == 2
