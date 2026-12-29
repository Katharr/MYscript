"""运镖参数页；次数、时限和运行流程沿用 escort 命名空间。"""

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel

from ..tasks.escort import EscortTask, _REQUIRED_FLAGS
from .treasure_map_page import _ActivityPage


class EscortPage(_ActivityPage):
    TASK_NAME = "escort"
    TITLE = "运镖"
    LOG_SOURCE = "运镖"
    START_TEXT = "开始运镖"
    CALIB_CARD_TITLE = "运镖标定与轮次预估"
    TASK_CLASS = EscortTask
    REQUIRED_TEMPLATES = tuple(_REQUIRED_FLAGS)
    PARAMETERS = (
        ("max_escorts", "每号运镖次数", "押满指定次数后自动切换下一角色窗口", 3, 1, True, " 次"),
        ("time_limit_min", "时间上限", "超时保护阈值，0 = 不限时长", 30, 0, False, " 分钟"),
    )

    def _build_calib_header(self, card):
        self.estimate_banner = QFrame(card)
        self.estimate_banner.setObjectName("infoBanner")
        lay = QHBoxLayout(self.estimate_banner)
        lay.setContentsMargins(12, 8, 12, 8)
        self.estimate_label = QLabel("", self.estimate_banner)
        self.estimate_label.setObjectName("infoBannerText")
        self.estimate_label.setWordWrap(True)
        lay.addWidget(self.estimate_label, 1)
        card.body.addWidget(self.estimate_banner)
        self.parameters["max_escorts"].valueChanged.connect(self._update_estimate)
        self._update_estimate()

    def _update_estimate(self, *_):
        if not hasattr(self, "estimate_label"):
            return
        per_win = int(self.parameters["max_escorts"].value())
        count = self._selected_window_count()
        total = count * per_win
        if count:
            self.estimate_label.setText(f"预计总轮次：{total} 趟（{count} 个窗口 × {per_win} 次/号）")
        else:
            self.estimate_label.setText(f"预计总轮次：0 趟（未选窗口 × {per_win} 次/号）")

    def _on_config_updated(self):
        self._update_estimate()
