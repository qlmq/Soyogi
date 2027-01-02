"""The graph of a fan's curves, or of its fixed speed, which can be edited with the mouse."""

from __future__ import annotations

from dataclasses import replace
from itertools import pairwise

from PySide6.QtCore import QLineF, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from soyogi import theme
from soyogi.config import Value
from soyogi.curve import Curve, CurveSet, Shape
from soyogi.i18n import tr

WIDTH, HEIGHT = 380, 220
TEMP_MIN, TEMP_MAX = 20, 100  # Horizontal axis
GRAB = 10  # Distance within which a point or line can be grabbed
MARGINS = (42, 12, 16, 24)  # Space around the plot (left, top, right, bottom)


class Graph(QWidget):
    """Curves, or a level line for a fixed speed. Only the selected curve can be edited."""

    started = Signal()  # A new operation begins; changes from here on are undone as one step
    edited = Signal()
    curve_selected = Signal()
    shape_requested = Signal(int, QPoint)  # To choose the shape after this point; where to ask

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(WIDTH, HEIGHT)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setMouseTracking(True)
        self.value: Value = None
        self.low, self.high = 0, 100
        self.index = 0  # The curve being edited
        self.live_temps: list[float | None] = []  # Current temperature of each curve
        self.live_percent: float | None = None
        self.auto_text = ""
        self.is_dragging = False
        self._selected: int | None = None  # The selected point
        self._hovered = False
        self._origin: Curve | None = None  # At the start of the drag
        self._marked: int | None = None  # The point after which the line is emphasized

    def set_value(self, value: Value) -> None:
        self.value = value
        if isinstance(value, CurveSet):
            self.index = min(self.index, len(value.curves) - 1)
            if self._selected is not None and self._selected >= len(self.curve.points):
                self._selected = None
        else:
            self._selected = None
        self.update()

    def mark(self, index: int | None) -> None:
        """Emphasize the line from this point to the next."""
        self._marked = index
        self.update()

    @property
    def curve(self) -> Curve:
        return self.value.curves[self.index]

    def with_curve(self, curve: Curve) -> CurveSet:
        """Replace the curve being edited."""
        curves = self.value.curves
        return CurveSet((*curves[: self.index], curve, *curves[self.index + 1 :]))

    def select_curve(self, index: int) -> None:
        if index != self.index:
            self.index = index
            self._selected = None
            self.curve_selected.emit()
            self.update()

    # --- Coordinates ---

    def _plot(self) -> QRectF:
        left, top, right, bottom = MARGINS
        return QRectF(self.rect()).adjusted(left, top, -right, -bottom)

    def _to_pixel(self, temp: float, percent: float) -> QPointF:
        plot = self._plot()
        x = (min(max(temp, TEMP_MIN), TEMP_MAX) - TEMP_MIN) / (TEMP_MAX - TEMP_MIN)
        y = percent / 100
        return QPointF(plot.left() + x * plot.width(), plot.bottom() - y * plot.height())

    def _temp_at(self, x: float) -> float:
        plot = self._plot()
        return TEMP_MIN + (x - plot.left()) / plot.width() * (TEMP_MAX - TEMP_MIN)

    def _to_value(self, position: QPointF) -> tuple[int, int]:
        plot = self._plot()
        percent = (plot.bottom() - position.y()) / plot.height() * 100
        return round(self._temp_at(position.x())), self._limited(round(percent))

    def _limited(self, percent: int) -> int:
        return min(self.high, max(self.low, percent))

    def _point_at(self, position: QPointF, curve: Curve | None = None) -> int | None:
        distances = [
            ((self._to_pixel(*point) - position).manhattanLength(), i)
            for i, point in enumerate((curve or self.curve).points)
        ]
        distance, index = min(distances)
        return index if distance <= GRAB else None

    def _curve_at(self, position: QPointF) -> int | None:
        """The curve at that position. Where they overlap, the one being edited comes first."""
        if not self._plot().contains(position):
            return None
        curves = self.value.curves
        for i in sorted(range(len(curves)), key=lambda i: i != self.index):
            if (
                _distance(position, self._line(curves[i])) <= GRAB
                or self._point_at(position, curves[i]) is not None
            ):
                return i
        return None

    def _section_at(self, position: QPointF) -> int | None:
        """The point after which the line passes that position."""
        distances = [
            (_distance(position, self._section(self.curve, i)), i)
            for i in range(len(self.curve.shapes))
        ]
        distance, index = min(distances, default=(GRAB + 1, 0))
        return index if distance <= GRAB else None

    def _section(self, curve: Curve, index: int) -> list[QPointF]:
        """The line from a point to the next."""
        (x0, y0), (x1, y1) = curve.points[index : index + 2]
        shape = curve.shapes[index]
        if shape is Shape.LINEAR:
            path = [(x0, y0)]
        elif shape is Shape.STEP:
            path = [(x0, y0), (x1, y0)]
        else:
            count = max(16, 2 * (x1 - x0))
            temps = [x0 + (x1 - x0) * i / count for i in range(count)]
            path = [(temp, curve.at(temp)) for temp in temps]
        return [self._to_pixel(*point) for point in [*path, (x1, y1)]]

    def _line(self, curve: Curve) -> list[QPointF]:
        start, end = curve.points[0], curve.points[-1]
        line = [self._to_pixel(TEMP_MIN, start[1]), self._to_pixel(*start)]
        for i in range(len(curve.shapes)):
            line += self._section(curve, i)[1:]
        return [*line, self._to_pixel(TEMP_MAX, end[1])]

    def _on_line(self, position: QPointF) -> bool:
        return abs(self._to_pixel(TEMP_MIN, self.value).y() - position.y()) <= GRAB

    # --- Editing ---

    def _set_points(self, points: list[tuple[int, int]], shapes: tuple[Shape, ...]) -> None:
        points = tuple((temp, self._limited(percent)) for temp, percent in points)
        curve = replace(self.curve, points=points, shapes=shapes)
        if curve != self.curve:
            self.value = self.with_curve(curve)
            self.edited.emit()
        self.update()

    def _move_point(self, index: int, temp: int, percent: int) -> None:
        """Stay between the neighbors, moving other points so that speed never falls with heat."""
        origin = self._origin.points
        first = origin[index - 1][0] + 1 if index > 0 else TEMP_MIN
        last = origin[index + 1][0] - 1 if index + 1 < len(origin) else TEMP_MAX
        percent = self._limited(percent)
        self._set_points(
            [(t, min(p, percent)) for t, p in origin[:index]]
            + [(min(last, max(first, temp)), percent)]
            + [(t, max(p, percent)) for t, p in origin[index + 1 :]],
            self._origin.shapes,
        )

    def _add_point(self, temp: int, percent: int) -> bool:
        points = list(self.curve.points)
        if not TEMP_MIN <= temp <= TEMP_MAX or temp in [t for t, _ in points]:
            return False
        self._selected = sum(t < temp for t, _ in points)
        points.insert(self._selected, (temp, percent))
        shapes = list(self.curve.shapes)
        if shapes:  # Both sides get the shape of the line that is divided or extended
            divided = min(max(self._selected - 1, 0), len(shapes) - 1)
            shapes.insert(divided, shapes[divided])
        self._origin = replace(self.curve, points=tuple(points), shapes=tuple(shapes))
        self._move_point(self._selected, temp, percent)
        return True

    def _remove_point(self, index: int) -> None:
        points, shapes = list(self.curve.points), list(self.curve.shapes)
        if len(points) > 2:
            self._selected = None
            self.is_dragging = False  # It may be the one being dragged
            del points[index]
            del shapes[min(index, len(shapes) - 1)]  # The line before the point keeps its shape
            self._set_points(points, tuple(shapes))

    def _set_level(self, percent: int) -> None:
        percent = self._limited(percent)
        if percent != self.value:
            self.value = percent
            self.edited.emit()
            self.update()

    def mousePressEvent(self, event) -> None:
        self.started.emit()
        position = event.position()
        if isinstance(self.value, CurveSet):
            if self._point_at(position) is None and (other := self._curve_at(position)) is not None:
                self.select_curve(other)
            index = self._point_at(position)
            if event.button() == Qt.MouseButton.RightButton:
                if index is not None:
                    self._remove_point(index)
                elif not self.is_dragging and (i := self._section_at(position)) is not None:
                    self.shape_requested.emit(i, event.globalPosition().toPoint())
            elif event.button() == Qt.MouseButton.LeftButton:
                self._selected = index
                self._origin = self.curve
                self.is_dragging = index is not None
                self.update()
        elif self.value is not None and event.button() == Qt.MouseButton.LeftButton:
            self.is_dragging = self._on_line(position)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not isinstance(self.value, CurveSet):
            return
        # On a point, a double-click is just a second press
        if self._point_at(event.position()) is not None:
            self.mousePressEvent(event)
        else:
            self.started.emit()
            self.is_dragging = self._add_point(*self._to_value(event.position()))

    def mouseMoveEvent(self, event) -> None:
        position = event.position()
        if self.is_dragging:
            temp, percent = self._to_value(position)
            if isinstance(self.value, CurveSet):
                self._move_point(self._selected, temp, percent)
            else:
                self._set_level(percent)
            return
        shape = Qt.CursorShape.ArrowCursor
        self._hovered = False
        if isinstance(self.value, CurveSet):
            if self._point_at(position) is not None or self._curve_at(position) not in (
                None,
                self.index,
            ):
                shape = Qt.CursorShape.PointingHandCursor
        elif self.value is not None and self._on_line(position):
            shape = Qt.CursorShape.SizeVerCursor
            self._hovered = True
        self.setCursor(shape)
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.is_dragging = False
            self.update()

    def leaveEvent(self, _event) -> None:
        self._hovered = False
        self.update()

    def keyPressEvent(self, event) -> None:
        if not event.isAutoRepeat():
            self.started.emit()
        step = 5 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        dx, dy = {
            Qt.Key.Key_Left: (-step, 0),
            Qt.Key.Key_Right: (step, 0),
            Qt.Key.Key_Up: (0, step),
            Qt.Key.Key_Down: (0, -step),
        }.get(event.key(), (0, 0))
        if isinstance(self.value, CurveSet) and self._selected is not None:
            if event.key() == Qt.Key.Key_Delete:
                self._remove_point(self._selected)
                return
            if dx or dy:
                self._origin = self.curve
                temp, percent = self.curve.points[self._selected]
                self._move_point(self._selected, temp + dx, percent + dy)
                return
        elif isinstance(self.value, int) and dy:
            self._set_level(self.value + dy)
            return
        super().keyPressEvent(event)

    # --- Painting ---

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        plot = self._plot()
        painter.fillRect(plot, QColor(theme.CHROME))
        if self.value is None:
            painter.setPen(QColor(theme.MUTED))
            text = tr("Running under {mode}").format(mode=self.auto_text)
            painter.drawText(plot, Qt.AlignmentFlag.AlignCenter, text)
            return
        self._paint_grid(painter, plot)
        if isinstance(self.value, CurveSet):
            self._paint_curves(painter, plot)
            return
        line = [self._to_pixel(temp, self.value) for temp in (TEMP_MIN, TEMP_MAX)]
        self._paint_line(painter, line, theme.ACCENT, 3 if self._hovered or self.is_dragging else 2)
        self._paint_tag(painter, self._to_pixel(60, self.value), f"{self.value}%")

    def _paint_line(
        self, painter: QPainter, line: list[QPointF], color: str, width: float, filled: bool = True
    ) -> None:
        if filled:
            plot = self._plot()
            fill = QColor(color)
            fill.setAlpha(40)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawPolygon(QPolygonF([plot.bottomLeft(), *line, plot.bottomRight()]))
        painter.setPen(QPen(QColor(color), width))
        painter.drawPolyline(QPolygonF(line))

    def _paint_curves(self, painter: QPainter, plot: QRectF) -> None:
        curves = self.value.curves
        for i, curve in enumerate(curves):
            if i != self.index:
                self._paint_line(painter, self._line(curve), theme.CURVES[i], 1.2, filled=False)
        color = theme.CURVES[self.index]
        self._paint_line(painter, self._line(self.curve), color, 2)
        if self._marked is not None and self._marked < len(self.curve.shapes):
            line = self._section(self.curve, self._marked)
            self._paint_line(painter, line, color, 5, filled=False)
        self._paint_live(painter, plot)
        for i, point in enumerate(self.curve.points):
            painter.setPen(QPen(QColor(theme.CHROME), 1.5))
            painter.setBrush(QColor("#ffffff" if i == self._selected else color))
            painter.drawEllipse(self._to_pixel(*point), 5.5, 5.5)
        if self._selected is not None:
            temp, percent = self.curve.points[self._selected]
            self._paint_tag(painter, self._to_pixel(temp, percent), f"{temp}° {percent}%")

    def _paint_grid(self, painter: QPainter, plot: QRectF) -> None:
        if self.low > 0:
            # The range blocked for safety
            top = self._to_pixel(TEMP_MIN, self.low).y()
            shade = QRectF(plot.left(), top, plot.width(), plot.bottom() - top)
            painter.fillRect(shade, QColor(255, 255, 255, 10))
        grid, label = QColor(255, 255, 255, 20), QColor(theme.MUTED)
        for percent in range(0, 101, 20):
            y = self._to_pixel(TEMP_MIN, percent).y()
            painter.setPen(grid)
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(label)
            box = QRectF(0, y - 10, plot.left() - 5, 20)
            painter.drawText(
                box, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{percent}%"
            )
        if not isinstance(self.value, CurveSet):
            return
        for temp in range(TEMP_MIN, TEMP_MAX + 1, 20):
            x = self._to_pixel(temp, 0).x()
            painter.setPen(grid)
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
            painter.setPen(label)
            box = QRectF(x - 20, plot.bottom() + 3, 40, 18)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, f"{temp}°")

    def _paint_live(self, painter: QPainter, plot: QRectF) -> None:
        """Lines for the current speed and temperature, dots for what each curve asks for."""
        color = QColor(theme.WARNING)
        painter.setPen(QPen(color, 1, Qt.PenStyle.DashLine))
        if self.live_percent is not None:
            y = self._to_pixel(TEMP_MIN, self.live_percent).y()
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        if len(self.live_temps) != len(self.value.curves):
            return
        if (temp := self.live_temps[self.index]) is not None:
            x = self._to_pixel(temp, 0).x()
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        for curve, temp in zip(self.value.curves, self.live_temps):
            if temp is not None:
                painter.drawEllipse(self._to_pixel(temp, curve.at(temp)), 3.5, 3.5)

    def _paint_tag(self, painter: QPainter, point: QPointF, text: str) -> None:
        width = self.fontMetrics().horizontalAdvance(text) + 12
        plot = self._plot()
        x = min(max(point.x() - width / 2, plot.left()), plot.right() - width)
        y = point.y() - 30 if point.y() - 30 >= plot.top() else point.y() + 10
        box = QRectF(x, y, width, 20)
        painter.setPen(QColor(theme.BORDER))
        painter.setBrush(QColor(theme.POPUP))
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(QColor(theme.TEXT))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


def _distance(position: QPointF, line: list[QPointF]) -> float:
    """To the nearest place on a line of several parts."""
    return min(_distance_to_part(position, start, end) for start, end in pairwise(line))


def _distance_to_part(position: QPointF, start: QPointF, end: QPointF) -> float:
    along, offset = end - start, position - start
    squared = QPointF.dotProduct(along, along)
    t = min(1, max(0, QPointF.dotProduct(offset, along) / squared)) if squared else 0
    return QLineF(start + along * t, position).length()
