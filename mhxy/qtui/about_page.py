"""Qt 关于页（UI 4.0 卡片化）。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QLayout, QScrollArea, QVBoxLayout, QWidget

from . import theme as T
from .widgets import Card


class AboutPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("page_about")
        T.set_role(self, "v4page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.body_scroll = QScrollArea(self)
        self.body_scroll.setObjectName("cleanScroll")
        self.body_scroll.setWidgetResizable(True)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body = QWidget(self.body_scroll)
        self.body.setObjectName("v4PageBody")
        body_lay = QVBoxLayout(self.body)
        body_lay.setContentsMargins(16, 14, 16, 16)
        body_lay.setSpacing(12)
        body_lay.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.body_scroll.setWidget(self.body)
        root.addWidget(self.body_scroll, 1)

        intro_card = Card("关于梦幻小助手", "about", parent=self.body)
        self.description = QLabel(
            "梦幻小助手\n\n"
            "通过截屏、图像识别和模拟点击执行任务，不读内存、不注入进程、不抓包。\n"
            "界面使用 PySide6 Qt Widgets 四段式桌面工作台，复用现有任务、识别、输入与配置核心。",
            intro_card,
        )
        self.description.setObjectName("fieldTitle")
        self.description.setWordWrap(True)
        intro_card.body.addWidget(self.description)
        body_lay.addWidget(intro_card)

        safety_card = Card("安全护栏与急停方式", "escort", parent=self.body)
        safety_lbl = QLabel(
            "• 默认演练模式（dry_run=true）：仅截屏识别并输出日志，不发送真实键鼠输入。\n"
            "• 拟人化输入与目标快照：启动后锁定执行窗口集合，运行期间禁止更改参战窗口与任务参数。\n"
            "• 全局急停：可在置顶控制栏、悬浮条、右侧日志抽屉点击停止，或按下急停热键（默认 Ctrl+Alt+F12）与甩至失控急停角。\n"
            "• 配置安全写盘：所有配置统一经原子写盘、完整性校验与世代备份落盘。",
            safety_card,
        )
        safety_lbl.setObjectName("fieldDesc")
        safety_lbl.setWordWrap(True)
        safety_card.body.addWidget(safety_lbl)
        body_lay.addWidget(safety_card)

        notice_card = Card("使用须知与风险提示", "settings", parent=self.body)
        notice_lbl = QLabel(
            "使用第三方脚本可能违反目标客户端用户协议并导致封号。"
            "请先在演练模式下确认识别与流程，使用小号测试，自负风险。本工具仅供学习交流。",
            notice_card,
        )
        notice_lbl.setObjectName("fieldDesc")
        notice_lbl.setWordWrap(True)
        notice_card.body.addWidget(notice_lbl)
        body_lay.addWidget(notice_card)

        body_lay.addStretch(1)
