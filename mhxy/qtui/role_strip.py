"""UI 4.0 纵向常驻角色编队舱；按 HWND 复用角色卡，支持分辨率一致性告警与互斥队长。"""

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from . import theme as T
from .widgets import StatusDot


@dataclass(frozen=True)
class WindowState:
    hwnd: int
    label: str
    status: str = "pending"
    minimized: bool = False
    size: tuple[int, int] | None = None


STATUS_NAMES = {"ready": "可用", "pending": "身份未确认", "failed": "检测失败"}
CARD_WIDTH = 204
CARD_HEIGHT = 58
CARD_GAP = 6


class _ElidedLabel(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.full_text = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def set_full_text(self, text):
        self.full_text = text
        self.setToolTip(text)
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(self.full_text, Qt.TextElideMode.ElideRight, max(0, self.width())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()


class RoleItem(QFrame):
    """列 1 常驻双行角色编队卡片。"""

    selection_toggled = Signal()
    captain_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("roleCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(CARD_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._interactive = None
        self._value = None

        root = QVBoxLayout(self)
        root.setContentsMargins(9, 8, 9, 8)
        root.setSpacing(4)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        self.selected_box = QCheckBox(self)
        self.selected_box.setMinimumHeight(20)
        self.selected_box.setMaximumWidth(22)
        self.selected_box.setStyleSheet("QCheckBox { min-height: 20px; spacing: 0px; padding: 0; border: none; }")
        self.selected_box.clicked.connect(self.selection_toggled.emit)
        self.dot = StatusDot(7, parent=self)
        self.light = QLabel("●", self)
        self.light.hide()
        self.name = _ElidedLabel(self)
        self.name.setMinimumHeight(self.fontMetrics().height() + 2)
        self.captain = QPushButton("设队长", self)
        self.captain.setCheckable(True)
        self.captain.setCursor(Qt.CursorShape.PointingHandCursor)
        self.captain.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.captain.clicked.connect(self._on_captain_clicked)
        top.addWidget(self.selected_box)
        top.addWidget(self.dot)
        top.addWidget(self.name, 1)
        top.addWidget(self.captain)
        root.addLayout(top)

        sub = QHBoxLayout()
        sub.setContentsMargins(24, 0, 0, 0)
        sub.setSpacing(6)
        self.activity = _ElidedLabel(self)
        self.activity.set_full_text("空闲")
        self.activity.setMinimumHeight(self.fontMetrics().height() + 4)
        self.size_label = QLabel("", self)
        self.size_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        sub.addWidget(self.activity, 1)
        sub.addWidget(self.size_label)
        root.addLayout(sub)

        for label in (self.dot, self.name, self.activity, self.size_label):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        # 兼容旧头像属性访问（如未引用可忽略）
        self.avatar = None
        T.events().changed.connect(self._restyle)

    def _on_captain_clicked(self):
        # 互斥队长不允许通过再次点击取消自己，最终状态由外部 selection 刷新驱动。
        if self._value is not None:
            self.captain.setChecked(bool(self._value[2]))
        self.captain_requested.emit()

    def set_interactive(self, enabled):
        if self._interactive == enabled:
            return
        self._interactive = enabled
        self.selected_box.setEnabled(enabled)
        self.captain.setEnabled(enabled)
        self.setCursor(Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event):
        if (self._interactive and event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.selection_toggled.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self._interactive and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return):
            self.selection_toggled.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def _restyle(self):
        if self._value is None:
            return
        state, selected, captain, activity, target_size = self._value
        p = T.current_palette()
        dot_color = (
            p["OK_DOT"] if state.status == "ready"
            else p["WARN_DOT"] if state.status == "pending"
            else p["ERR_DOT"]
        )
        self.dot.set_color(dot_color)
        self.name.setStyleSheet(
            f"color:{p['TEXT']}; font-size:12.5px; font-weight:{'700' if selected else '500'}; "
            "border:none; background:transparent;"
        )
        if captain:
            self.captain.setText("★ 队长")
            self.captain.setStyleSheet(
                f"QPushButton {{ background:{p['CAP_BG']}; color:{p['CAP_FG']}; border:1px solid {p['CAP_BD']}; "
                "border-radius:10px; padding:1px 7px; min-height:18px; font-size:11.5px; font-weight:700; }"
                f"QPushButton:focus {{ border-color:{p['ACCENT']}; }}"
                f"QPushButton:disabled {{ color:{p['DISABLED']}; background:{p['DISABLED_BG']}; border-color:{p['DIVIDER']}; }}"
            )
        else:
            self.captain.setText("设队长")
            self.captain.setStyleSheet(
                f"QPushButton {{ background:{p['BG_CHIP']}; color:{p['TEXT_DIM']}; border:1px solid {p['DIVIDER']}; "
                "border-radius:10px; padding:1px 7px; min-height:18px; font-size:11.5px; font-weight:500; }"
                f"QPushButton:hover:enabled {{ background:{p['BG_HOVER']}; border-color:{p['BORDER_HOVER']}; }}"
                f"QPushButton:focus {{ border-color:{p['ACCENT']}; }}"
                f"QPushButton:disabled {{ color:{p['DISABLED']}; background:{p['DISABLED_BG']}; border-color:{p['DIVIDER']}; }}"
            )
        tone = activity[1]
        act_color = (
            p["OK_FG"] if tone == "success"
            else p["WARN_FG"] if tone == "warning"
            else p["ERR_FG"] if tone == "error"
            else p["TEXT_DIM"]
        )
        self.activity.setStyleSheet(
            f"color:{act_color}; font-size:11.5px; font-weight:{'600' if tone else '400'}; "
            "border:none; background:transparent;"
        )
        if state.size:
            sz_text = f"{state.size[0]}×{state.size[1]}"
            mismatch = bool(target_size) and tuple(state.size) != tuple(target_size)
            if mismatch:
                self.size_label.setText(sz_text + " !")
                self.size_label.setAccessibleName(f"窗口尺寸不一致：{sz_text}")
                self.size_label.setToolTip(
                    f"当前窗口尺寸 {sz_text} 与激活尺寸组 {target_size[0]}×{target_size[1]} 不一致"
                )
                self.size_label.setStyleSheet(
                    f"color:{p['WARN_FG']}; font-size:11.5px; font-weight:600; border:none; background:transparent;"
                )
            else:
                self.size_label.setText(sz_text)
                self.size_label.setAccessibleName(f"窗口尺寸：{sz_text}")
                self.size_label.setToolTip(f"窗口尺寸 {sz_text}")
                self.size_label.setStyleSheet(
                    f"color:{p['TEXT_SUBTLE']}; font-size:11.5px; font-weight:400; border:none; background:transparent;"
                )
        else:
            self.size_label.setText("")
            self.size_label.setAccessibleName("")
            self.size_label.setToolTip("")

    def update_state(self, state: WindowState, selected: bool, captain: bool,
                     activity=("空闲", ""), target_size=None):
        self.selected_box.setChecked(selected)
        self.captain.setChecked(captain)
        value = (state, bool(selected), bool(captain), tuple(activity),
                 tuple(target_size) if target_size else None)
        if value == self._value:
            return
        self._value = value
        self.name.set_full_text(state.label)
        self.selected_box.setAccessibleName("选择执行窗口：" + state.label)
        self.captain.setAccessibleName("设为队长：" + state.label)
        status_name = STATUS_NAMES[state.status]
        self.setAccessibleName(f"{state.label}，{status_name}")
        self.dot.setAccessibleName(status_name)
        self.dot.setToolTip(status_name)
        self.light.setText({"ready": "●", "pending": "?", "failed": "!"}[state.status])
        self.light.setAccessibleName(status_name)
        T.set_tone(self.light, {"ready": "success", "pending": "warning", "failed": "error"}[state.status])
        self.activity.set_full_text(activity[0])
        self.activity.setAccessibleName(activity[0])
        T.set_tone(self.activity, activity[1])
        if self.property("selected") != bool(selected):
            self.setProperty("selected", bool(selected))
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()
        self._restyle()
        self.setToolTip(
            state.label + " · " + STATUS_NAMES[state.status]
            + (" · 已最小化" if state.minimized else "")
        )


class RoleStrip(QScrollArea):
    """纵向常驻角色编队列表（禁用横向滚动，垂直按需滚动）。"""

    selection_toggled = Signal(int)
    captain_requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("roleStrip")
        self.items: dict[int, RoleItem] = {}
        self._order = []
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        body = QWidget(self)
        body.setObjectName("roleStripBody")
        self.row = QVBoxLayout(body)
        self.row.setContentsMargins(0, 0, 2, 0)
        self.row.setSpacing(CARD_GAP)
        self.empty = QLabel("检测中…", body)
        self.empty.setProperty("role", "muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.row.addWidget(self.empty)
        self.row.addStretch(1)
        self.setWidget(body)

    def update_windows(self, states, selected=(), captain=None, error="", *,
                       activities=None, locked=False, target_size=None):
        order = [state.hwnd for state in states]
        for hwnd in list(self.items):
            if hwnd not in order:
                item = self.items.pop(hwnd)
                try:
                    T.events().changed.disconnect(item._restyle)
                except (RuntimeError, TypeError):
                    pass
                self.row.removeWidget(item)
                item.hide()
                item.setParent(None)
                item.deleteLater()
        for index, state in enumerate(states):
            item = self.items.get(state.hwnd)
            if item is None:
                item = self.items[state.hwnd] = RoleItem(self.widget())
                item.selection_toggled.connect(lambda h=state.hwnd: self.selection_toggled.emit(h))
                item.captain_requested.connect(lambda h=state.hwnd: self.captain_requested.emit(h))
                self.row.insertWidget(index, item)
            elif order != self._order:
                self.row.insertWidget(index, item)
            item.update_state(
                state,
                index in selected,
                index == captain,
                (activities or {}).get(state.hwnd, ("空闲", "")),
                target_size=target_size,
            )
            item.set_interactive(not locked)
        self._order = order
        self.empty.setVisible(not states)
        self.empty.setText("检测失败" if error else "未检测到游戏窗口")
