from soyogi import i18n
from soyogi.translation_check import problems


def test_translation_files_are_complete():
    assert problems() == []


def test_added_file_becomes_a_language_and_bad_ones_do_not_break(
    tmp_path, monkeypatch, english_afterwards
):
    monkeypatch.setattr(i18n, "TRANSLATIONS_DIR", tmp_path)
    (tmp_path / "xx.json").write_text('{"_language": "Xx", "Menu": "X"}')
    (tmp_path / "bad.json").write_text("{oops")
    (tmp_path / "list.json").write_text("[]")
    assert i18n.languages() == {"en": "English", "xx": "Xx"}
    assert i18n.load("xx") is None
    assert (i18n.tr("Menu"), i18n.tr("not translated")) == ("X", "not translated")
    for code in ("bad", "list", "missing"):
        assert i18n.load(code)
        assert i18n.tr("Menu") == "Menu"
