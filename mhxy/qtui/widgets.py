"""可换行工具栏、表单规范与有界的列表尺寸；只负责展示。"""

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QAbstractSpinBox, QBoxLayout, QComboBox, QDoubleSpinBox, QFormLayout, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QLayout, QLineEdit, QPushButton, QSizePolicy,
    QSpinBox, QTableView, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from . import theme as T
from .icons import svg_pixmap


FIELD_WIDTHS = {
    "number": (128, 144), "stepper": (208, 208), "short": (176, 208),
    "name": (220, 360), "path": (240, 640), "hotkey": (88, 104),
}


def set_field_width(widget, kind):
    minimum, maximum = FIELD_WIDTHS[kind]
    widget.setMinimumWidth(minimum)
    widget.setMaximumWidth(maximum)
    widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    widget.setProperty("fieldWidth", kind)
    return widget


def number_with_unit(edit, unit):
    """值仍由原 QLineEdit 保存，单位贴近数值且不参与编辑。"""
    set_field_width(edit, "number")
    if not unit:
        return edit
    field = QWidget()
    row = QHBoxLayout(field)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    row.addWidget(edit)
    row.addWidget(QLabel(unit, field))
    field.setMaximumWidth(208)
    field.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return field


class FlowLayout(QLayout):
    """宽度不足时整项换行，不挤压按钮的最小尺寸。"""

    def __init__(self, parent=None, spacing=8):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), False)

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def sizeHint(self):
        return self.minimumSize()

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, True)

    def _arrange(self, rect, apply):
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x, y, height = area.x(), area.y(), 0
        for item in self._items:
            if item.isEmpty():
                continue
            size = item.sizeHint().expandedTo(item.minimumSize())
            if x > area.x() and x + size.width() > area.right() + 1:
                x, y, height = area.x(), y + height + self.spacing(), 0
            if apply:
                item.setGeometry(QRect(x, y, size.width(), size.height()))
            x += size.width() + self.spacing()
            height = max(height, size.height())
        return y + height - rect.y() + margins.bottom()


class CollapsibleSection(QWidget):
    """内容随展开状态参与外层页面布局，不建立嵌套滚动区。"""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QVBoxLayout
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.toggle = QToolButton(self)
        self.toggle.setText(title)
        self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.toggle)
        self.content = QWidget(self)
        layout.addWidget(self.content)
        self.toggle.toggled.connect(self._apply_expanded)
        self._apply_expanded(False)

    def _apply_expanded(self, expanded):
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.content.setVisible(expanded)

    def set_expanded(self, expanded):
        self.toggle.setChecked(expanded)


def configure_form(form):
    form.setContentsMargins(0, 0, 0, 0)
    form.setHorizontalSpacing(16)
    form.setVerticalSpacing(12)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    form.setFormAlignment(Qt.AlignmentFlag.AlignTop)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)


def set_window_summary(label, labels, error=""):
    label.setText("窗口检测失败：" + error if error else
                  f"已连接 {len(labels)} 个窗口" if labels else "未连接目标窗口")
    label.setToolTip(error or "\n".join(labels))
    label.setWordWrap(True)


class FormLayout(QFormLayout):
    def __init__(self, parent=None, *, label_width=None):
        super().__init__(parent)
        self._label_width = label_width
        configure_form(self)

    def addRow(self, *args):
        if len(args) == 2 and isinstance(args[0], str):
            label = QLabel(args[0])
            label.setWordWrap(True)
            label.setMinimumWidth(self._label_width or min(190, label.fontMetrics().horizontalAdvance(args[0]) + 2))
            label.setMaximumWidth(self._label_width or 190)
            if hasattr(args[1], "setFocus"):
                label.setBuddy(args[1])
            if hasattr(args[1], "increase_button"):
                args[1].increase_button.setAccessibleName("增加" + args[0])
                args[1].decrease_button.setAccessibleName("减少" + args[0])
            if isinstance(args[1], QLineEdit) and not args[1].property("fieldWidth"):
                set_field_width(args[1], "path")
            args = (label, args[1])
        super().addRow(*args)


class ComboBox(QComboBox):
    """闭合时有界增长，展开时按最长选项显示，且不超出所在屏幕。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumContentsLength(12)
        set_field_width(self, "name")
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

    def wheelEvent(self, event):
        # 包括已获得焦点的闭合下拉框；忽略后交给上层滚动区域。
        event.ignore()

    def showPopup(self):
        text_width = max((self.fontMetrics().horizontalAdvance(self.itemText(i))
                          for i in range(self.count())), default=0)
        available = self.screen().availableGeometry().width() - 24
        self.view().setMinimumWidth(min(max(self.width(), text_width + 56), available))
        super().showPopup()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        group = QPalette.ColorGroup.Active if self.isEnabled() else QPalette.ColorGroup.Disabled
        painter.setPen(QPen(self.palette().color(group, QPalette.ColorRole.Text), 1.8,
                            Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        x, y = self.width() - 16, self.height() / 2
        path = QPainterPath()
        path.moveTo(x - 4, y - 2)
        path.lineTo(x, y + 2)
        path.lineTo(x + 4, y - 2)
        painter.drawPath(path)


class _HorizontalStepper:
    """保留原生数值/校验/键盘接口，用左右按钮替代狭窄的上下箭头。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setProperty("horizontalStepper", True)
        set_field_width(self, "stepper")
        self.decrease_button = QToolButton(self)
        self.increase_button = QToolButton(self)
        for button, text, label, direction in (
            (self.decrease_button, "−", "减少", -1),
            (self.increase_button, "+", "增加", 1),
        ):
            button.setText(text)
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.setProperty("role", "stepButton")
            button.setAutoRepeat(True)
            button.setAutoRepeatDelay(400)
            button.setAutoRepeatInterval(100)
            button.clicked.connect(lambda checked=False, step=direction: self._step_from_button(step))
        self.valueChanged.connect(self._update_step_buttons)
        self._update_step_buttons()

    def _step_from_button(self, direction):
        previous = self.value()
        self.stepBy(direction)
        if self.value() != previous:
            # 任务页沿用 editingFinished 保存，不等待用户再点击其它控件。
            self.editingFinished.emit()

    def _update_step_buttons(self, *_):
        flags = self.stepEnabled()
        enabled = self.isEnabled() and not self.isReadOnly()
        self.decrease_button.setEnabled(enabled and bool(flags & QAbstractSpinBox.StepEnabledFlag.StepDownEnabled))
        self.increase_button.setEnabled(enabled and bool(flags & QAbstractSpinBox.StepEnabledFlag.StepUpEnabled))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_stepper()

    def _layout_stepper(self):
        self.decrease_button.setGeometry(1, 1, 36, self.height() - 2)
        self.increase_button.setGeometry(self.width() - 37, 1, 36, self.height() - 2)
        self.lineEdit().setGeometry(44, 1, max(1, self.width() - 88), self.height() - 2)

    def showEvent(self, event):
        super().showEvent(event)
        self._layout_stepper()
        self._update_step_buttons()

    def changeEvent(self, event):
        super().changeEvent(event)
        if (hasattr(self, "decrease_button")
                and event.type() in (QEvent.Type.EnabledChange, QEvent.Type.ReadOnlyChange,
                                     QEvent.Type.StyleChange, QEvent.Type.FontChange)):
            self._layout_stepper()
            self._update_step_buttons()

    def setReadOnly(self, read_only):
        super().setReadOnly(read_only)
        self._update_step_buttons()

    def wheelEvent(self, event):
        # 明确禁止滚轮修改数值，即使输入框已获得焦点。
        event.ignore()


class SpinBox(_HorizontalStepper, QSpinBox):
    pass


class DoubleSpinBox(_HorizontalStepper, QDoubleSpinBox):
    pass


class TableView(QTableView):
    """名称获得剩余空间；缩略图、状态、路径保持有界宽度。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._column_widths = ()
        self.setMinimumHeight(180)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(T.ROW_HEIGHT)
        self.horizontalHeader().setMinimumSectionSize(64)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.horizontalHeader().setStretchLastSection(False)

    def set_column_widths(self, widths):
        """首列为名称；后续列指定期望宽度，窗口不足时详情列可横向滚动。"""
        self._column_widths = tuple(widths)
        self._fit_columns()

    def _fit_columns(self):
        if not self._column_widths:
            return
        for index, width in enumerate(self._column_widths, 1):
            self.setColumnWidth(index, width)
        self.setColumnWidth(0, max(200, self.viewport().width() - sum(self._column_widths)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_columns()


# ==============================================================================
# UI 4.0 抗锯齿自绘原子控件与视图清理工具
# ==============================================================================
def clear_layout_widgets(layout: QLayout) -> None:
    """销毁旧视图前同步 hide + setParent(None) 再 deleteLater，杜绝切页残影。"""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout_widgets(item.layout())


class ToggleSwitch(QAbstractButton):
    """抗锯齿圆角胶囊 Switch（36×20）。"""

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(36, 20)
        self._pal = T.current_palette()
        T.events().changed.connect(self._sync_palette)

    def _sync_palette(self):
        self._pal = T.current_palette()
        self.update()

    def set_palette_dict(self, pal: dict):
        self._pal = pal
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(36, 20)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.45)
        track = QColor(self._pal["ACCENT"] if self.isChecked() else self._pal["SW_OFF"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 0, 36, 20), 10, 10)
        knob_x = 18.0 if self.isChecked() else 2.0
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(knob_x, 2.0, 16.0, 16.0))
        p.end()


class StatusDot(QWidget):
    """带柔和光晕的状态圆点。"""

    def __init__(self, size: int = 8, color: str = "#10B981", parent=None):
        super().__init__(parent)
        self._size = size
        self._color = color
        self.setFixedSize(size + 4, size + 4)

    def set_color(self, color: str):
        if self._color != color:
            self._color = color
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QColor(self._color)
        halo = QColor(c)
        halo.setAlpha(48)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QRectF(0, 0, self._size + 4, self._size + 4))
        p.setBrush(c)
        p.drawEllipse(QRectF(2, 2, self._size, self._size))
        p.end()


def update_badge(lbl: QLabel, text: str, tone: str = "neutral") -> QLabel:
    """更新圆角状态胶囊文案与语义色，随双主题 QSS 自动重绘。"""
    valid_tone = tone if tone in ("ok", "warn", "err", "info", "neutral") else "neutral"
    lbl.setText(text)
    if lbl.property("role") != "badge" or lbl.property("badgeTone") != valid_tone:
        lbl.setProperty("role", "badge")
        lbl.setProperty("badgeTone", valid_tone)
        lbl.style().unpolish(lbl)
        lbl.style().polish(lbl)
        lbl.update()
    return lbl


def make_badge(text: str, tone: str = "neutral", pal: dict | None = None) -> QLabel:
    """圆角状态胶囊标签。"""
    lbl = QLabel(text)
    lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return update_badge(lbl, text, tone)


class ModeSegment(QFrame):
    """演练（琥珀）/ 实战（翡翠）双态分段拨杆。"""

    mode_changed = Signal(bool)  # True = dry_run, False = live

    def __init__(self, compact: bool = False, parent=None):
        super().__init__(parent)
        self.compact = compact
        self._is_dry = True
        self._pal = T.current_palette()
        self._state_key = None
        self.setObjectName("modeSeg")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.btn_dry = QPushButton("演练" if compact else "演练（仅识别）", self)
        self.btn_live = QPushButton("实战" if compact else "实战（真操作）", self)
        for b in (self.btn_dry, self.btn_live):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFlat(True)
            b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_dry.clicked.connect(lambda: self._emit(True))
        self.btn_live.clicked.connect(lambda: self._emit(False))
        lay.addWidget(self.btn_dry)
        lay.addWidget(self.btn_live)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.update_state(True, self._pal, True)
        T.events().changed.connect(self._on_theme_changed)

    def _on_theme_changed(self):
        self.update_state(self._is_dry, T.current_palette(), self.isEnabled())

    def _emit(self, dry: bool):
        if self.isEnabled() and dry != self._is_dry:
            self.mode_changed.emit(dry)

    def update_state(self, is_dry: bool, pal: dict | None = None, enabled: bool = True):
        is_dry = bool(is_dry)
        enabled = bool(enabled)
        p = pal if pal is not None else T.current_palette()
        state_key = (is_dry, enabled, p["BG_SUB"], p["BORDER"], p["WARN_SOLID"], p["OK_SOLID"], p["TEXT_DIM"])
        if state_key == self._state_key:
            return
        self._state_key = state_key
        self._is_dry = is_dry
        self._pal = p
        self.setEnabled(enabled)
        self.setStyleSheet(
            f"QFrame#modeSeg {{ background:{p['BG_SUB']}; border:1px solid {p['BORDER']}; border-radius:8px; }}"
        )
        pad = "3px 10px" if self.compact else "5px 12px"
        base = f"border:none; border-radius:6px; padding:{pad}; min-height:20px; font-size:12px; font-weight:600;"
        if self._is_dry:
            self.btn_dry.setStyleSheet(f"{base} background:{p['WARN_SOLID']}; color:#FFFFFF;")
            self.btn_live.setStyleSheet(f"{base} background:transparent; color:{p['TEXT_DIM']};")
        else:
            self.btn_dry.setStyleSheet(f"{base} background:transparent; color:{p['TEXT_DIM']};")
            self.btn_live.setStyleSheet(f"{base} background:{p['OK_SOLID']}; color:#FFFFFF;")


class RoleCheckBox(QWidget):
    """自绘抗锯齿圆角勾选框。"""

    def __init__(self, checked: bool = False, pal: dict | None = None, parent=None):
        super().__init__(parent)
        self._checked = bool(checked)
        self._pal = pal if pal is not None else T.current_palette()
        self.setFixedSize(18, 18)

    def isChecked(self) -> bool:
        return self._checked

    def set_state(self, checked: bool, pal: dict | None = None):
        self._checked = bool(checked)
        if pal is not None:
            self._pal = pal
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 1, 16, 16)
        if self._checked:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self._pal["ACCENT"]))
            p.drawRoundedRect(r, 4, 4)
            pen = QPen(QColor(self._pal["ON_ACCENT"]), 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            path = QPainterPath(QPointF(4.6, 9.2))
            path.lineTo(7.6, 12.2)
            path.lineTo(13.4, 5.8)
            p.drawPath(path)
        else:
            p.setPen(QPen(QColor(self._pal["BORDER"]), 1.5))
            p.setBrush(QColor(self._pal["BG_CARD"]))
            p.drawRoundedRect(r, 4, 4)
        p.end()


class Card(QFrame):
    """统一圆角卡片容器（标题条 + 内容体），窄窗下自动折行放置右上角操作区。

    `extra_widget` 容器应使用 `QHBoxLayout` 或单个控件，不要使用 `FlowLayout`
    （其 `sizeHint()` 仅返回单个最宽子项宽度，会导致标题栏按钮竖排堆叠），
    且窄窗下按钮总宽应控制在安全范围内。
    """

    def __init__(self, title: str, icon_name: str, pal: dict | None = None,
                 extra_widget: QWidget | None = None, parent=None):
        super().__init__(parent)
        p = pal if pal is not None else T.current_palette()
        self._icon_name = icon_name
        self._extra_widget = extra_widget
        self.setObjectName("protoCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        hdr = QFrame(self)
        hdr.setObjectName("cardHdr")
        self._hdr_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, hdr)
        self._hdr_layout.setContentsMargins(14, 10, 14, 10)
        self._hdr_layout.setSpacing(8)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)
        self._icon_label = QLabel(hdr)
        self._icon_label.setPixmap(svg_pixmap(icon_name, p["ACCENT"], 16))
        self._icon_label.setFixedSize(16, 16)
        self._icon_label.setStyleSheet("border:none; background:transparent;")
        self.title_label = QLabel(title, hdr)
        self.title_label.setObjectName("cardTitle")
        self.title_label.setWordWrap(True)
        title_row.addWidget(self._icon_label)
        title_row.addWidget(self.title_label, 1)
        self._hdr_layout.addLayout(title_row, 1)
        if extra_widget is not None:
            extra_wrap = QHBoxLayout()
            extra_wrap.setContentsMargins(0, 0, 0, 0)
            extra_wrap.setSpacing(6)
            extra_wrap.addWidget(extra_widget)
            extra_wrap.addStretch(0)
            self._extra_wrap = extra_wrap
            self._hdr_layout.addLayout(extra_wrap, 0)
        else:
            self._extra_wrap = None
        root.addWidget(hdr)

        body_host = QWidget(self)
        body_host.setObjectName("cardBody")
        self.body = QVBoxLayout(body_host)
        self.body.setContentsMargins(14, 12, 14, 12)
        self.body.setSpacing(10)
        root.addWidget(body_host)
        T.events().changed.connect(self._on_theme_changed)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._extra_wrap is not None:
            stacked = event.size().width() < 420
            direction = QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight
            if self._hdr_layout.direction() != direction:
                self._hdr_layout.setDirection(direction)
                self._hdr_layout.invalidate()
                self.updateGeometry()

    def _on_theme_changed(self):
        self._icon_label.setPixmap(svg_pixmap(self._icon_name, T.current_palette()["ACCENT"], 16))


class CollapsibleCard(QFrame):
    """可折叠 UI 4.0 圆角卡片，兼容 CollapsibleSection 的 toggle/content/set_expanded 接口。"""

    def __init__(self, title: str, icon_name: str, pal: dict | None = None,
                 extra_widget: QWidget | None = None, parent=None):
        super().__init__(parent)
        p = pal if pal is not None else T.current_palette()
        self._icon_name = icon_name
        self._extra_widget = extra_widget
        self.setObjectName("protoCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._hdr = QFrame(self)
        self._hdr.setObjectName("cardHdr")
        self._hdr_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, self._hdr)
        self._hdr_layout.setContentsMargins(12, 8, 14, 8)
        self._hdr_layout.setSpacing(8)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(6)
        self._icon_label = QLabel(self._hdr)
        self._icon_label.setPixmap(svg_pixmap(icon_name, p["ACCENT"], 16))
        self._icon_label.setFixedSize(16, 16)
        self._icon_label.setStyleSheet("border:none; background:transparent;")
        self.toggle = QToolButton(self._hdr)
        self.toggle.setObjectName("cardFoldBtn")
        self.toggle.setText(title)
        self.toggle.setCheckable(True)
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        title_row.addWidget(self._icon_label)
        title_row.addWidget(self.toggle, 1)
        self._hdr_layout.addLayout(title_row, 1)
        if extra_widget is not None:
            extra_wrap = QHBoxLayout()
            extra_wrap.setContentsMargins(0, 0, 0, 0)
            extra_wrap.setSpacing(6)
            extra_wrap.addWidget(extra_widget)
            extra_wrap.addStretch(0)
            self._extra_wrap = extra_wrap
            self._hdr_layout.addLayout(extra_wrap, 0)
        else:
            self._extra_wrap = None
        root.addWidget(self._hdr)

        self.content = QWidget(self)
        self.content.setObjectName("cardBody")
        root.addWidget(self.content)

        self.toggle.toggled.connect(self._apply_expanded)
        self._apply_expanded(False)
        T.events().changed.connect(self._on_theme_changed)

    def _apply_expanded(self, expanded: bool) -> None:
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.content.setVisible(expanded)
        self._hdr.setProperty("folded", "false" if expanded else "true")
        self._hdr.style().unpolish(self._hdr)
        self._hdr.style().polish(self._hdr)
        self._hdr.update()

    def set_expanded(self, expanded: bool) -> None:
        self.toggle.setChecked(bool(expanded))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._extra_wrap is not None:
            stacked = event.size().width() < 420
            direction = QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight
            if self._hdr_layout.direction() != direction:
                self._hdr_layout.setDirection(direction)
                self._hdr_layout.invalidate()
                self.updateGeometry()

    def _on_theme_changed(self):
        self._icon_label.setPixmap(svg_pixmap(self._icon_name, T.current_palette()["ACCENT"], 16))


class _FieldRow(QFrame):
    """标准卡片内表单行；宽屏左右排布，窄窗自动折为上下排布。"""

    def __init__(self, title: str, desc: str, control: QWidget, with_divider: bool = True, parent=None):
        super().__init__(parent)
        self.setObjectName("fieldRow")
        self.setProperty("last", "false" if with_divider else "true")
        self._layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._layout.setContentsMargins(0, 6, 0, 10 if with_divider else 4)
        self._layout.setSpacing(8)
        left = QVBoxLayout()
        left.setSpacing(2)
        t = QLabel(title, self)
        t.setObjectName("fieldTitle")
        t.setWordWrap(True)
        if hasattr(control, "setFocus"):
            t.setBuddy(control)
        if hasattr(control, "increase_button") and hasattr(control, "decrease_button"):
            control.increase_button.setAccessibleName("增加" + title)
            control.decrease_button.setAccessibleName("减少" + title)
        d = QLabel(desc, self)
        d.setObjectName("fieldDesc")
        d.setWordWrap(True)
        left.addWidget(t)
        left.addWidget(d)
        self._layout.addLayout(left, 1)
        ctrl_wrap = QHBoxLayout()
        ctrl_wrap.setContentsMargins(0, 0, 0, 0)
        ctrl_wrap.addWidget(control)
        ctrl_wrap.addStretch(0)
        self._layout.addLayout(ctrl_wrap, 0)
        self.title_label = t
        self.desc_label = d

    def resizeEvent(self, event):
        super().resizeEvent(event)
        stacked = event.size().width() < 380
        direction = QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight
        if self._layout.direction() != direction:
            self._layout.setDirection(direction)
            self._layout.invalidate()
            self.updateGeometry()


def field_row(title: str, desc: str, control: QWidget,
              pal: dict | None = None, with_divider: bool = True) -> QFrame:
    """标准卡片内表单行（标题 + 说明 + 右侧控件）。"""
    return _FieldRow(title, desc, control, with_divider=with_divider)


class CheckTable(QTableWidget):
    """卡片内结构化自检表格：首列弹性伸展、无嵌套竖向滚动条。"""

    ROW_HEIGHT = 38

    def __init__(self, headers: list[str], parent=None):
        super().__init__(0, len(headers), parent)
        self.setObjectName("checkTable")
        self.setHorizontalHeaderLabels(headers)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(self.ROW_HEIGHT)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        header = self.horizontalHeader()
        header.setMinimumSectionSize(64)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if headers:
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            for col in range(1, len(headers)):
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self._fit_height()

    def _fit_height(self):
        hdr_h = max(32, self.horizontalHeader().height() or 32)
        total = hdr_h + max(1, self.rowCount()) * self.ROW_HEIGHT + 4
        self.setMinimumHeight(total)
        self.setMaximumHeight(total)

    def set_rows(self, rows: list[list]) -> None:
        for r_idx in range(self.rowCount()):
            for c_idx in range(self.columnCount()):
                old = self.cellWidget(r_idx, c_idx)
                if old is not None:
                    self.removeCellWidget(r_idx, c_idx)
                    old.hide()
                    old.setParent(None)
                    old.deleteLater()
        self.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            for c_idx, val in enumerate(row):
                if isinstance(val, QWidget):
                    wrap = QWidget(self)
                    wrap.setObjectName("cellWrap")
                    wl = QHBoxLayout(wrap)
                    wl.setContentsMargins(6, 2, 6, 2)
                    wl.addWidget(val)
                    wl.addStretch()
                    self.setCellWidget(r_idx, c_idx, wrap)
                else:
                    text = str(val)
                    item = QTableWidgetItem(text)
                    item.setToolTip(text)
                    self.setItem(r_idx, c_idx, item)
        self._fit_height()


class TaskNavItem(QFrame):
    """醒目纵向作战任务行（4px 选中竖条 + 30×30 图标盒 + 标题 + 摘要副标 + 就绪灯）。"""

    clicked = Signal(str)

    def __init__(self, key: str, title: str, subtitle: str = "", parent=None):
        super().__init__(parent)
        self.key = key
        self.title = title
        self.default_sub = subtitle
        self._active = False
        self._active_prop = None
        self._view_state = None
        self._icon_theme = None
        self._sub_state = None
        self.setObjectName("taskNavItem")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(52)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 10, 0)
        outer.setSpacing(7)

        self.indicator = QFrame(self)
        self.indicator.setFixedWidth(4)
        outer.addWidget(self.indicator)

        self.icon_box = QLabel(self)
        self.icon_box.setFixedSize(28, 28)
        self.icon_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(self.icon_box)

        txt = QVBoxLayout()
        txt.setContentsMargins(0, 0, 0, 0)
        txt.setSpacing(1)
        self.title_lbl = QLabel(title, self)
        self.sub_lbl = QLabel(subtitle, self)
        txt.addWidget(self.title_lbl)
        txt.addWidget(self.sub_lbl)
        outer.addLayout(txt, 1)

        self.dot = StatusDot(7, parent=self)
        outer.addWidget(self.dot)
        for lbl in (self.icon_box, self.title_lbl, self.sub_lbl, self.dot):
            lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def isChecked(self) -> bool:
        return self._active

    def setChecked(self, active: bool) -> None:
        self._active = bool(active)
        self._active_prop = self._active
        self._view_state = None
        self.setProperty("active", "true" if self._active else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def click(self) -> None:
        if self.isEnabled():
            self.clicked.emit(self.key)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self.clicked.emit(self.key)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if self.isEnabled() and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit(self.key)
            event.accept()
            return
        super().keyPressEvent(event)

    def update_view(self, active: bool, sub_text: str, dot_tone: str,
                    locked: bool, pal: dict | None = None, theme: str | None = None):
        p = pal if pal is not None else T.current_palette()
        th = theme if theme in T.TASK_ICON_TONES else T.current_appearance()
        active = bool(active)
        locked = bool(locked)
        state = (active, sub_text, dot_tone, locked, th)
        if state == self._view_state:
            return
        prev = self._view_state
        self._view_state = state
        self._active = active
        enabled = not locked or active
        if self.isEnabled() != enabled:
            self.setEnabled(enabled)
        active_changed = self._active_prop != active
        theme_changed = self._icon_theme != th
        if active_changed:
            self._active_prop = active
            self.setProperty("active", "true" if active else "false")
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()
        if active_changed or theme_changed:
            self.indicator.setStyleSheet(
                f"background:{p['ACCENT'] if active else 'transparent'}; border-radius:2px; border:none;"
            )
            self.title_lbl.setStyleSheet(
                f"color:{p['ACCENT'] if active else p['TEXT']}; font-size:13px; "
                f"font-weight:{'700' if active else '600'}; border:none; background:transparent;"
            )
        if theme_changed:
            self._icon_theme = th
            ink, fill = T.TASK_ICON_TONES[th].get(self.key, (p["ACCENT"], p["ACCENT_SOFT"]))
            self.icon_box.setPixmap(svg_pixmap(self.key, ink, 15))
            self.icon_box.setStyleSheet(f"background:{fill}; border-radius:7px; border:none;")
        sub_state = (sub_text, dot_tone, th)
        if prev is None or sub_state != self._sub_state:
            self._sub_state = sub_state
            sub_color = (
                p["OK_FG"] if dot_tone == "live"
                else p["WARN_FG"] if dot_tone == "warn"
                else p["ERR_FG"] if dot_tone == "err"
                else p["TEXT_DIM"]
            )
            self.sub_lbl.setText(sub_text)
            self.sub_lbl.setStyleSheet(
                f"color:{sub_color}; font-size:12px; font-weight:500; border:none; background:transparent;"
            )
            dot_hex = {
                "ok": p["OK_DOT"], "live": p["OK_DOT"],
                "warn": p["WARN_DOT"], "err": p["ERR_DOT"],
            }.get(dot_tone, p["TEXT_SUBTLE"])
            self.dot.set_color(dot_hex)
            self.setAccessibleName(f"{self.title}，{sub_text}")
            self.setToolTip(f"{self.title} · {sub_text}")
