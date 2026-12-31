"""Undo and redo for changes of the fans' settings. Free of Qt."""

from __future__ import annotations

from dataclasses import dataclass

from soyogi.config import Value

LIMIT = 100


@dataclass(frozen=True)
class Edit:
    """One step. Has only the fans whose settings change."""

    before: dict[str, Value]
    after: dict[str, Value]


class History:
    def __init__(self) -> None:
        self._undo: list[Edit] = []
        self._redo: list[Edit] = []
        self._current: Edit | None = None  # The step that further changes are added to

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def begin(self) -> None:
        """Make the next change a step of its own."""
        self._current = None

    def record(self, before: dict[str, Value], after: dict[str, Value]) -> None:
        """Add a change to the current step, so that a drag, for example, is undone as a whole."""
        if self._current is not None:
            if self._undo and self._undo[-1] is self._current:
                self._undo.pop()
            before, after = before | self._current.before, self._current.after | after
        changed = [k for k in after if before[k] != after[k]]
        self._current = Edit({k: before[k] for k in changed}, {k: after[k] for k in changed})
        if changed:  # Dragging back to the start leaves nothing to undo
            self._undo = [*self._undo, self._current][-LIMIT:]
        self._redo.clear()

    def undo(self) -> dict[str, Value]:
        """Returns the settings to go back to."""
        self.begin()
        self._redo.append(self._undo.pop())
        return self._redo[-1].before

    def redo(self) -> dict[str, Value]:
        self.begin()
        self._undo.append(self._redo.pop())
        return self._undo[-1].after

    def clear(self) -> None:
        self.begin()
        self._undo.clear()
        self._redo.clear()
