from __future__ import annotations

import json
from string import Formatter

import AstraKeys


def test_only_russian_and_english_languages_are_supported():
    assert AstraKeys.SUPPORTED_LANGS == ["ru", "en"]
    assert set(AstraKeys.LANG_LABELS) == {"ru", "en"}
    assert set(AstraKeys.LANGUAGES) == {"ru", "en"}


def test_russian_and_english_have_the_same_translation_keys_and_placeholders():
    russian = AstraKeys.LANGUAGES["ru"]
    english = AstraKeys.LANGUAGES["en"]

    assert set(russian) == set(english)
    for key in russian:
        ru_fields = {
            field for _, field, _, _ in Formatter().parse(russian[key]) if field
        }
        en_fields = {
            field for _, field, _, _ in Formatter().parse(english[key]) if field
        }
        assert ru_fields == en_fields, f"Placeholder mismatch for {key}"


def test_legacy_ukrainian_language_setting_falls_back_to_russian(tmp_path, monkeypatch):
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(json.dumps({"lang": "uk"}), encoding="utf-8")
    monkeypatch.setattr(AstraKeys, "SETTINGS_FILE", str(settings_file))

    translator = AstraKeys.Translator()

    assert translator.lang == "ru"
