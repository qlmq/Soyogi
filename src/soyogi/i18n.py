"""Translations. Free of Qt, to keep the CLI light.

The app is written in English; `tr(text)` returns the translation of an English
source string from the chosen language's JSON file, `translations/<code>.json`
(`{"_language": "<native name>", "<English>": "<translation>"}`), or the text
itself when there is none. Strings with values are translated as templates first
and filled in afterwards: `tr("Applied \"{name}\"").format(name=name)`.

English is the default. The language is chosen in the window's menu and applies
from the next start. `python -m soyogi.translation_check` reports strings a
translation lacks and entries no longer used.
"""

from __future__ import annotations

import json
from pathlib import Path

from soyogi.config import DEFAULT_LANGUAGE, data_dir

TRANSLATIONS_DIR = Path(__file__).with_name("translations")
LANGUAGE_KEY = "_language"

_strings: dict[str, str] = {}


def tr(text: str) -> str:
    return _strings.get(text, text)


def languages() -> dict[str, str]:
    """Language code -> native name, English first."""
    found = {DEFAULT_LANGUAGE: "English"}
    for path in sorted(TRANSLATIONS_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            found[path.stem] = str(data.get(LANGUAGE_KEY) or path.stem)
        except (OSError, ValueError, AttributeError):
            continue
    return found


def read_translation(code: str) -> dict[str, str]:
    data = json.loads((TRANSLATIONS_DIR / f"{code}.json").read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    return {k: v for k, v in data.items() if k != LANGUAGE_KEY and isinstance(v, str) and v}


def load(code: str) -> str | None:
    """Use a language. If it cannot be read, returns why, and the texts stay in English."""
    global _strings
    _strings = {}
    if code == DEFAULT_LANGUAGE:
        return None
    try:
        _strings = read_translation(code)
    except (OSError, ValueError) as error:
        return f"{code}: {error}"
    return None


def saved_language() -> str:
    """The language chosen in the app, for the CLI. English if the settings cannot be read."""
    try:
        data = json.loads((data_dir() / "config.json").read_text(encoding="utf-8-sig"))
        return data.get("language", DEFAULT_LANGUAGE)
    except (OSError, ValueError, AttributeError):
        return DEFAULT_LANGUAGE
