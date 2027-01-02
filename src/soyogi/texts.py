"""Texts that are shown in more than one place. Free of Qt, as the CLI uses them too."""

from __future__ import annotations

from collections.abc import Iterable

from soyogi.curve import Shape
from soyogi.i18n import tr


def number(value: float | None) -> str:
    return "--" if value is None else f"{value:.0f}"


def span(values: Iterable[float]) -> str:
    """One number, or the lowest and the highest if they differ."""
    texts = list(dict.fromkeys(number(value) for value in sorted(values)))
    if not texts:
        return number(None)
    return texts[0] if len(texts) == 1 else f"{texts[0]}–{texts[-1]}"


def duration(seconds: int) -> str:
    minutes, rest = divmod(seconds, 60)
    if minutes and rest:
        return tr("{minutes} min {seconds} s").format(minutes=minutes, seconds=rest)
    if minutes:
        return tr("{minutes} min").format(minutes=minutes)
    return tr("{seconds} s").format(seconds=rest)


def auto(is_gpu: bool) -> str:
    return tr("Driver control") if is_gpu else tr("BIOS control")


def shape(shape: Shape) -> str:
    return {
        Shape.LINEAR: tr("Linear"),
        Shape.STEP: tr("Step"),
        Shape.SLOW_ENDS: tr("Slow start and end"),
        Shape.FAST_START: tr("Fast start"),
        Shape.FAST_END: tr("Fast end"),
        Shape.SMOOTH: tr("Smooth"),
    }[shape]


def escaped(name: str) -> str:
    """For buttons and menus, where a single & marks a shortcut key instead of being shown."""
    return name.replace("&", "&&")
