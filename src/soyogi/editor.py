"""The edit pane on the right: how the chosen fan is controlled, its temperatures and curves."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import replace

from PySide6.QtCore import QEvent, QPoint, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QSpinBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from soyogi import texts, theme
from soyogi.config import Value
from soyogi.controller import Controller
from soyogi.curve import CurveSet, Shape
from soyogi.graph import WIDTH, Graph
from soyogi.i18n import tr

APPLY_DELAY_MS = 150  # Combines the writes during a drag
HOLDS = (10, 30, 60, 120, 180, 300, 600, 900, 1800)  # Hold times to choose from (seconds)
AUTO = type(None)  # Kind of value of a fan that is left to the BIOS or driver


def hint_text(value: Value) -> str:
    if isinstance(value, CurveSet):
        return tr("Double-click: add a point, right-click: delete it or reshape a line")
    return "" if value is None else tr("Drag the line up or down, or enter a number")


class CheckMenu(QMenu):
    """A menu that stays open when a check mark is toggled, to choose several in a row."""

    def mouseReleaseEvent(self, event) -> None:
        action = self.actionAt(event.position().toPoint())
        if action is not None and action.isEnabled() and action.isCheckable():
            action.trigger()
        else:
            super().mouseReleaseEvent(event)


class CurveButton(QToolButton):
    """Selects a curve; the arrow on its right opens the menu of temperatures to follow."""

    def __init__(self, index: int) -> None:
        super().__init__()
        self.setObjectName("source")
        self.setCheckable(True)
        self.setIcon(theme.dot_icon(theme.CURVES[index]))
        self.setIconSize(QSize(8, 8))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.sources = CheckMenu(self)
        self.setMenu(self.sources)

    def contextMenuEvent(self, event) -> None:
        self.sources.popup(event.globalPos())


class Editor(QWidget):
    """Hands changes to the controller after a short delay. For a group, they apply to all fans."""

    restored = Signal(object)  # Fans whose settings were changed by undo or redo
    temps_requested = Signal()  # More temperatures to choose from are wanted

    def __init__(self, controller: Controller) -> None:
        super().__init__()
        self._controller = controller
        self.fan_ids: list[str] = []
        self._shown_id = ""  # The fan shown on behalf of the group
        self._full_name = ""
        self._merge = False  # Treat the next change as a continuation of the last one
        self._timer = QTimer(self, singleShot=True, interval=APPLY_DELAY_MS)
        self._timer.timeout.connect(self._apply)
        self.setFixedWidth(WIDTH)

        self.graph = Graph()
        self.graph.started.connect(self._start_edit)
        self.graph.edited.connect(self._on_graph)
        self.graph.curve_selected.connect(self.show_reading)
        self.graph.shape_requested.connect(self._ask_shape)
        self.shape_menu = QMenu(self)
        self.shape_menu.aboutToHide.connect(lambda: self.graph.mark(None))
        self.all_shapes_menu = QMenu(tr("Whole curve"), self.shape_menu)
        self.hint = QLabel()
        self.hint.setObjectName("hint")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addLayout(self._make_header())
        layout.addWidget(self._make_options())
        layout.addWidget(self.graph)
        layout.addLayout(self._make_footer())
        layout.addWidget(self.hint)
        layout.addStretch()

        for key, action in (
            (QKeySequence.StandardKey.Undo, self.undo),
            (QKeySequence.StandardKey.Redo, self.redo),
        ):
            shortcut = QShortcut(key, self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(action)
        self.spin.installEventFilter(self)
        controller.targets_replaced.connect(self.cancel)

    def _make_header(self) -> QLayout:
        """The name, and how the fan is controlled."""
        self.name = QLabel()
        self.name.setObjectName("editorName")
        self.modes: dict[type, QToolButton] = {}
        modes = QHBoxLayout()
        modes.setSpacing(2)
        group = QButtonGroup(self)
        for kind, text in (
            (int, tr("Fixed")),
            (CurveSet, tr("Curve")),
            (AUTO, texts.auto(False)),
        ):
            button = QToolButton()
            button.setObjectName("mode")
            button.setText(text)
            button.setCheckable(True)
            button.setFixedHeight(24)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda _=False, k=kind: self._set_mode(k))
            group.addButton(button)
            modes.addWidget(button)
            self.modes[kind] = button
        self.modes[AUTO].setToolTip(tr("Soyogi does not control the fan"))
        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(self.name, 1)
        header.addLayout(modes)
        return header

    def _make_options(self) -> QWidget:
        """The number of a fixed speed, or the buttons of the curves."""
        self.spin = QSpinBox()
        self.spin.setSuffix("%")
        self.spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.spin.setFixedWidth(56)
        self.spin.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.spin.setKeyboardTracking(False)
        self.spin.valueChanged.connect(self._on_spin)

        self.curve_buttons = [CurveButton(i) for i in range(len(theme.CURVES))]
        self.add_curve = _small_button("addCurve", "add", self._add_curve)
        self.add_curve.setToolTip(tr("Add a curve. The one that gives the highest speed is used"))
        curves = QWidget()
        layout = QHBoxLayout(curves)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        for i, button in enumerate(self.curve_buttons):
            button.clicked.connect(lambda _=False, i=i: self._select_curve(i))
            button.sources.aboutToShow.connect(lambda i=i: self._fill_sources(i))
            layout.addWidget(button)
        layout.addWidget(self.add_curve)

        self.options = QStackedWidget()
        self.options.setFixedHeight(28)
        self._pages: dict[type, int] = {}
        for kind, text, widget in (
            (int, tr("Speed"), self.spin),
            (CurveSet, tr("Follow"), curves),
            (AUTO, "", None),
        ):
            page = QWidget()
            row = QHBoxLayout(page)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            label = QLabel(text)
            label.setObjectName("hint")
            row.addWidget(label)
            if widget is not None:
                row.addWidget(widget)
            row.addStretch()
            self._pages[kind] = self.options.addWidget(page)
        return self.options

    def _make_footer(self) -> QLayout:
        """How long to hold the speed before lowering it, and undo, redo and revert."""
        self.hold = QToolButton()
        self.hold.setObjectName("hold")
        self.hold.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.hold.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hold.setToolTip(
            tr("How long to keep the speed after the temperature falls (for the selected curve)")
        )
        self.hold_menu = QMenu(self.hold)
        self.hold_menu.aboutToShow.connect(self._fill_holds)
        self.hold.setMenu(self.hold_menu)
        self.holding = QLabel()
        self.holding.setObjectName("holding")
        label = QLabel(tr("Hold speed for"))
        label.setObjectName("hint")
        self.hold_row = QWidget()
        policy = self.hold_row.sizePolicy()
        policy.setRetainSizeWhenHidden(True)  # Keep the height the same for every kind
        self.hold_row.setSizePolicy(policy)
        row = QHBoxLayout(self.hold_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        for widget in (label, self.hold, self.holding):
            row.addWidget(widget)
        row.addStretch()

        self.undo_button = _small_button("history", "undo", self.undo)
        self.undo_button.setToolTip(tr("Undo (Ctrl+Z)"))
        self.redo_button = _small_button("history", "redo", self.redo)
        self.redo_button.setToolTip(tr("Redo (Ctrl+Y)"))
        self.revert_button = _small_button("history", "revert", self.revert)
        footer = QHBoxLayout()
        footer.setSpacing(2)
        footer.addWidget(self.hold_row, 1)
        for button in (self.undo_button, self.redo_button, self.revert_button):
            footer.addWidget(button)
        return footer

    def eventFilter(self, _watched, event) -> bool:
        # The number field has an undo of its own, so make these take priority
        if event.type() == QEvent.Type.ShortcutOverride and (
            event.matches(QKeySequence.StandardKey.Undo)
            or event.matches(QKeySequence.StandardKey.Redo)
        ):
            event.ignore()
            return True
        return False

    # --- Display ---

    def edit(self, name: str, fan_ids: list[str]) -> None:
        """Change the fans being edited. With none, nothing is selected."""
        if fan_ids != self.fan_ids:
            self.flush()
            self.graph.is_dragging = False
            self.graph.select_curve(0)
        self.fan_ids = fan_ids
        self._full_name = name
        self.setEnabled(bool(fan_ids))
        self.name.setToolTip(name)
        self.name.setText(name)
        if not fan_ids:
            return
        controller = self._controller
        limits = {fan_id: controller.limits(fan_id) for fan_id in fan_ids}
        # Minimums differ between fans, so allow going down to the lowest one
        self._shown_id = min(fan_ids, key=lambda fan_id: limits[fan_id][0])
        self.graph.low = min(low for low, _ in limits.values())
        self.graph.high = max(high for _, high in limits.values())
        with QSignalBlocker(self.spin):
            self.spin.setRange(self.graph.low, self.graph.high)
        text = texts.auto(all(controller.fans[fan_id].is_gpu for fan_id in fan_ids))
        self.modes[AUTO].setText(text)
        self.graph.auto_text = text
        used = sum(button.sizeHint().width() + 2 for button in self.modes.values())
        self.name.setText(_elided(self.name, name, WIDTH - used - 10))
        self.show_target()

    def show_history(self) -> None:
        """Enable the undo, redo and revert buttons only when they can do something."""
        controller = self._controller
        is_pending = self._timer.isActive()
        self.undo_button.setEnabled(controller.history.can_undo or is_pending)
        self.redo_button.setEnabled(controller.history.can_redo and not is_pending)
        self.revert_button.setEnabled(bool(controller.unsaved(self.fan_ids)) or is_pending)
        preset = controller.config.active
        self.revert_button.setToolTip(
            tr("No preset is selected")
            if preset is None
            else tr("Return {name} to the settings saved in \"{preset}\"").format(
                name=self._full_name, preset=preset
            )
        )

    def show_target(self) -> None:
        self.show_history()
        if not self.fan_ids or self._timer.isActive() or self.graph.is_dragging:
            return  # Do not overwrite the value being edited
        value = self._controller.targets.get(self._shown_id)
        self.modes[type(value)].setChecked(True)
        self.options.setCurrentIndex(self._pages[type(value)])
        self.graph.set_value(value)
        self._show_number()
        self.show_reading()

    def _show_number(self) -> None:
        if isinstance(self.graph.value, int):
            with QSignalBlocker(self.spin):
                self.spin.setValue(self.graph.value)

    def show_reading(self) -> None:
        if not self.fan_ids:
            return
        controller, value = self._controller, self.graph.value
        is_blind = False
        self.hold_row.setVisible(isinstance(value, CurveSet))
        if isinstance(value, CurveSet):
            readings = [controller.snapshot.fans.get(fan_id) for fan_id in self.fan_ids]
            percents = [r.percent for r in readings if r is not None and r.percent is not None]
            self.graph.live_percent = max(percents, default=None)
            self.graph.live_temps = [controller.curve_temp(curve) for curve in value.curves]
            self._show_curves(value)
            self._show_hold()
            is_blind = not controller.blind.isdisjoint(self.fan_ids)
        self.hint.setText(
            tr("⚠ Cannot read a temperature: at the curve's highest speed")
            if is_blind
            else hint_text(value)
        )
        theme.set_property(self.hint, "warning", is_blind)
        self.graph.update()

    def _show_curves(self, value: CurveSet) -> None:
        count = len(value.curves)
        # When space is tight, names matter more than the temperatures
        has_temps = count < len(self.curve_buttons)
        room = (WIDTH - 64) // count - (62 if has_temps else 34)  # Width available for the name
        for i, button in enumerate(self.curve_buttons):
            button.setVisible(i < count)
            if i >= count:
                continue
            button.setChecked(i == self.graph.index)
            labels = [self._controller.temp_label(temp_id) for temp_id in value.curves[i].temps]
            names = " / ".join(labels) or tr("None selected")
            temp = self.graph.live_temps[i]
            text = texts.escaped(_elided(button, names, room))
            button.setText(text if temp is None or not has_temps else f"{text} {temp:.0f}°")
            how = tr("Click the arrow or right-click to change the temperatures to follow")
            button.setToolTip(f"{names}\n{how}")
        self.add_curve.setVisible(count < len(self.curve_buttons))

    def _show_hold(self) -> None:
        self.hold.setText(texts.duration(self.graph.curve.hold))
        seconds = self._controller.holding.get(self._shown_id, [])
        # Right after the number of curves changes, the times are missing until the next reading
        left = seconds[self.graph.index] if self.graph.index < len(seconds) else None
        self.holding.setText(
            "" if left is None else tr("{time} left").format(time=texts.duration(round(left)))
        )

    # --- Handing over changes ---

    def _on_spin(self, percent: int) -> None:
        if not self._timer.isActive():
            self._merge = False
        self.graph.set_value(percent)
        self._timer.start()
        self.show_history()

    def _on_graph(self) -> None:
        self._show_number()
        self._timer.start()
        self.show_history()

    def _start_edit(self) -> None:
        """Changes from here on are undone separately from the earlier ones."""
        self.flush()
        self._merge = False

    def _apply(self) -> None:
        merge, self._merge = self._merge, True
        self._controller.edit_targets(dict.fromkeys(self.fan_ids, self.graph.value), merge)
        self.show_history()

    def flush(self) -> None:
        """Hand over a change right away if it is still waiting."""
        self.spin.interpretText()  # A number may have been typed without pressing Enter
        if self._timer.isActive():
            self._timer.stop()
            self._apply()

    def cancel(self) -> None:
        """Drop a change that is still waiting, as the settings were replaced meanwhile."""
        self._timer.stop()
        self.shape_menu.close()
        self.graph.is_dragging = False
        with QSignalBlocker(self.spin):
            self.spin.interpretText()  # A typed number would be handed over on losing the focus

    # --- Actions ---

    def _set_mode(self, kind: type) -> None:
        targets = self._controller.targets
        if all(type(targets.get(fan_id)) is kind for fan_id in self.fan_ids):
            return
        self._start_edit()
        if kind is AUTO:
            value = None
        elif type(self.graph.value) is kind:
            value = self.graph.value  # The fans of the group differ, so even them out
        else:
            value = self._controller.last_value(self._shown_id, kind)
        self._controller.edit_targets(dict.fromkeys(self.fan_ids, value))

    def _select_curve(self, index: int) -> None:
        self.graph.select_curve(index)
        self.show_reading()

    def _set_curves(self, value: CurveSet, index: int | None = None) -> None:
        self._start_edit()
        self.graph.set_value(value)
        if index is not None:
            self.graph.select_curve(index)
        self._apply()

    def _add_curve(self) -> None:
        value = self.graph.value
        curves = CurveSet((*value.curves, self._controller.another_curve(value)))
        self._set_curves(curves, len(value.curves))

    def _remove_curve(self) -> None:
        curves, index = self.graph.value.curves, self.graph.index
        self._set_curves(CurveSet(curves[:index] + curves[index + 1 :]), max(0, index - 1))

    def _fill_holds(self) -> None:
        self.hold_menu.clear()
        current = self.graph.curve.hold
        for seconds in sorted({*HOLDS, current}):
            action = self.hold_menu.addAction(texts.duration(seconds))
            action.setCheckable(True)
            action.setChecked(seconds == current)
            action.triggered.connect(lambda _=False, s=seconds: self._set_hold(s))

    def _set_hold(self, seconds: int) -> None:
        self._set_curves(self.graph.with_curve(replace(self.graph.curve, hold=seconds)))

    def _ask_shape(self, index: int, position: QPoint) -> None:
        """Offer the shapes for the line from a point to the next, and for all of them."""
        self.shape_menu.clear()
        self._add_shapes(self.shape_menu, {index})
        everything = range(len(self.graph.curve.shapes))
        if len(everything) > 1:
            self.all_shapes_menu.clear()
            self._add_shapes(self.all_shapes_menu, everything)
            self.shape_menu.addSeparator()
            self.shape_menu.addMenu(self.all_shapes_menu)
        self.graph.mark(index)
        self.shape_menu.popup(position)

    def _add_shapes(self, menu: QMenu, indexes: Collection[int]) -> None:
        current = {self.graph.curve.shapes[i] for i in indexes}
        for shape in Shape:
            action = menu.addAction(theme.icon(shape), texts.shape(shape))
            action.setCheckable(True)
            action.setChecked(current == {shape})
            action.triggered.connect(lambda _=False, s=shape: self._set_shape(indexes, s))

    def _set_shape(self, indexes: Collection[int], shape: Shape) -> None:
        curve = self.graph.curve
        shapes = tuple(shape if i in indexes else old for i, old in enumerate(curve.shapes))
        self._set_curves(self.graph.with_curve(replace(curve, shapes=shapes)))

    def _fill_sources(self, index: int) -> None:
        self._select_curve(index)
        menu = self.curve_buttons[index].sources
        menu.clear()
        controller, curve = self._controller, self.graph.curve
        shown = [t.id for t in controller.config.temps or ()]
        for temp_id in dict.fromkeys([*shown, *curve.temps]):
            value = controller.snapshot.temps.get(temp_id)
            text = texts.escaped(controller.temp_label(temp_id))
            action = menu.addAction(text if value is None else f"{text}  {value:.0f}°")
            action.setCheckable(True)
            action.setChecked(temp_id in curve.temps)
            action.setData(temp_id)
            action.triggered.connect(lambda _=False, m=menu, a=action: self._on_source(m, a))
        menu.addSeparator()
        menu.addAction(tr("Add other temperatures..."), self.temps_requested.emit)
        remove = menu.addAction(tr("Delete this curve"), self._remove_curve)
        remove.setEnabled(len(self.graph.value.curves) > 1)

    def _on_source(self, menu: QMenu, action: QAction) -> None:
        temps = tuple(a.data() for a in menu.actions() if a.isChecked())
        if not temps:
            action.setChecked(True)  # The last one stays, as something has to be followed
            return
        self._set_curves(self.graph.with_curve(replace(self.graph.curve, temps=temps)))

    def undo(self) -> None:
        self._step(self._controller.undo, lambda: self._controller.history.can_undo)

    def redo(self) -> None:
        self._step(self._controller.redo, lambda: self._controller.history.can_redo)

    def _step(self, action: Callable[[], list[str]], is_possible: Callable[[], bool]) -> None:
        if self.graph.is_dragging:
            return
        self._start_edit()
        if is_possible():
            self.restored.emit(action())

    def revert(self) -> None:
        """Return just the fans being edited to the settings saved in the preset."""
        self._start_edit()
        self._controller.revert(self.fan_ids)


def _small_button(name: str, icon: str, action: Callable[[], None]) -> QToolButton:
    button = QToolButton()
    button.setObjectName(name)
    button.setIcon(theme.icon(icon))
    button.setFixedSize(24, 24)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.clicked.connect(lambda: action())
    return button


def _elided(widget: QWidget, text: str, width: int) -> str:
    return widget.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, width)
