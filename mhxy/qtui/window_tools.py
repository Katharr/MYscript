"""窗口管理入口；实际唤窗/关闭由主窗口在后台执行。"""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import theme as T
from .widgets import FlowLayout


class WindowTools(QWidget):
    wake_requested = Signal()
    close_requested = Signal()
    login_requested = Signal()

    def __init__(self, parent=None, *, separate_close=False, compact=False, show_login=False):
        super().__init__(parent)
        self.compact = compact
        self.show_login = show_login
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        actions = QHBoxLayout() if compact else FlowLayout()
        if compact:
            actions.setContentsMargins(0, 0, 0, 0)
            actions.setSpacing(5)
        self.wake_button = QPushButton("唤出识名" if compact else "唤出所有游戏窗口", self)
        self.wake_button.setToolTip("还原所有游戏窗口，并逐窗识别角色名；任务运行时请先停止。")
        self.wake_button.clicked.connect(self.wake_requested.emit)
        actions.addWidget(self.wake_button, 1 if compact else 0)
        self.login_button = QPushButton("登录/尺寸", self)
        self.login_button.setToolTip("快速进入启动登录与窗口尺寸组管理")
        self.login_button.clicked.connect(self.login_requested.emit)
        if show_login:
            actions.addWidget(self.login_button, 1 if compact else 0)
        else:
            self.login_button.hide()
        self.close_button = QPushButton("全关进程" if compact else "关闭所有游戏窗口", self)
        T.set_role(self.close_button, "danger")
        self.close_button.clicked.connect(self.close_requested.emit)
        if not separate_close:
            actions.addWidget(self.close_button, 1 if compact else 0)
        if compact:
            for btn in (self.wake_button, self.login_button, self.close_button):
                btn.setStyleSheet("padding: 3px 4px; min-height: 24px; font-size: 12px;")
        layout.addLayout(actions)
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)

    def update_state(self, action="", message="", level="info"):
        self.wake_button.setEnabled(not action)
        self.close_button.setEnabled(not action)
        self.login_button.setEnabled(not action)
        if self.compact:
            self.wake_button.setText("唤出中…" if action == "wake" else "唤出识名")
            self.close_button.setText("关闭中…" if action == "close" else "全关进程")
        else:
            self.wake_button.setText("正在唤出并识别…" if action == "wake" else "唤出所有游戏窗口")
            self.close_button.setText("正在关闭…" if action == "close" else "关闭所有游戏窗口")
        self.status.setText(message)
        T.set_tone(self.status, {"warn": "warning", "error": "error"}.get(level, ""))
        self.status.setVisible(bool(message) and not self.compact)
