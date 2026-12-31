import json
from pathlib import Path

import pytest

from soyogi import config as config_module
from soyogi.config import Config, ConfigError, FanSettings


def test_data_is_stored_in_project_folder(monkeypatch):
    monkeypatch.delenv("SOYOGI_DATA", raising=False)
    project = Path(__file__).resolve().parents[1]
    assert (project / "pyproject.toml").exists()
    assert Config.load().path == project / "data" / "config.json"


@pytest.mark.parametrize(
    "text",
    [
        "{oops",
        "[]",
        '{"fans": null}',
        '{"fans": {"a": {"nome": "A"}}}',
        '{"fans": {"a": {"name": "A", "minimum": "low"}}}',
        '{"fans": {"a": {"name": "A", "minimum": 130}}}',
        '{"presets": {"A": {"a": "fast"}}}',
        '{"presets": {"A": {"a": {"curves": [{"temps": []}]}}}}',
        '{"last": {"a": {"curves": []}}}',
    ],
)
def test_broken_settings_are_reported_with_their_place(tmp_path, text):
    path = tmp_path / "config.json"
    path.write_text(text)
    with pytest.raises(ConfigError, match=r"config\.json"):
        Config.load(path)


def test_settings_edited_by_hand_are_read(tmp_path):
    path = tmp_path / "config.json"
    text = json.dumps({"fans": {"a": {"name": "ファン", "minimum": 35.0}}}, ensure_ascii=False)
    path.write_text(text, encoding="utf-8-sig")  # Some editors put a mark at the start
    assert Config.load(path).fans == {"a": FanSettings("ファン", minimum=35)}


def test_saving_waits_for_other_programs_to_close_the_file(tmp_path, monkeypatch):
    config = Config(tmp_path / "config.json")
    config.save()
    file = open(config.path, encoding="utf-8")
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            file.close()

    monkeypatch.setattr(config_module.time, "sleep", sleep)
    config.active, config.presets = "A", {"A": {}}
    config.save()
    assert len(waits) == 2 and Config.load(config.path).active == "A"

    with open(config.path, encoding="utf-8"), pytest.raises(OSError):  # Gives up in the end
        config.save()
    assert Config.load(config.path).active == "A"


def test_order_gathers_groups_at_their_first_fan(tmp_path):
    config = Config(tmp_path / "config.json", {k: FanSettings(k) for k in "abcd"})
    config.set_group(["b", "d"], "G")
    assert config.order() == ["a", "b", "d", "c"]
    config.move_fans(["c"], "b")
    assert config.order() == ["a", "c", "b", "d"]
    config.move_fans(config.group_ids("G"), None)
    config.move_fans(["a"], "a")  # Next to itself: stays
    assert config.order() == ["a", "c", "b", "d"]

    config.expanded = ["G"]
    config.rename_group("G", "H")
    assert (config.groups(), config.group_ids("H"), config.expanded) == (["H"], ["b", "d"], ["H"])
    config.set_group(["b"], None)
    assert config.expanded == ["H"]
    config.set_group(["d"], None)  # A group left empty disappears
    assert (config.groups(), config.expanded) == ([], [])
