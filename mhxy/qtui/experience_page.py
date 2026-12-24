"""经验链的独立配置，沿用任务运行栏、标定和保存护栏。"""
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QWidget

from ..core import config as cfg_mod
from ..tasks.experience import CURRENCY, ExperienceTask, valid_limit
from .inventory_panel import _ConfigTaskPage
from .widgets import SpinBox


class ExperiencePage(_ConfigTaskPage):
    TASK_NAME = "experience"
    TITLE = LOG_SOURCE = "经验链"
    START_TEXT = "开始经验链"

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("task_factory", ExperienceTask)
        super().__init__(*args, **kwargs)

    def _build_ui(self):
        super()._build_ui()
        self.limits = {}
        for key, unit in CURRENCY.items():
            row = QWidget(self)
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            value, unlimited = SpinBox(row), QCheckBox("无上限", row)
            value.setRange(0, 999_999_999)
            value.setGroupSeparatorShown(True)
            value.setAccessibleName(unit + "单笔上限")
            unlimited.setAccessibleName(unit + "无上限")
            value.editingFinished.connect(lambda k=key: self._save_limit(k))
            unlimited.toggled.connect(lambda checked, k=key: self._save_limit(k))
            layout.addWidget(value)
            layout.addWidget(unlimited)
            layout.addStretch()
            self.limits[key] = (value, unlimited)
            self.add_control(unit + "单笔上限", row)
            self._edit_controls.append(row)
        self.auto_afk = QCheckBox("超限时自动挂机寻物", self)
        self.timeout_buy = QCheckBox("寻物超时后自动超限购买", self)
        for control in (self.auto_afk, self.timeout_buy):
            control.clicked.connect(self._save_search_options)
            self._edit_controls.append(control)
            self.content_layout.addWidget(control)
        hint = QLabel("等于上限也会买，设为 0 时由你购买。两项都开启时，确认寻物超时后可按最新报价超限购买一次，不补买。", self)
        hint.setWordWrap(True)
        self.content_layout.addWidget(hint)
        retry = QLabel("首购核价后直接买，不查「需求」。购买后画面 3 秒未变才按「需求」补买一次。摆摊持续无高亮时尝试关店，不补买。", self)
        retry.setWordWrap(True)
        self.content_layout.addWidget(retry)
        self.steps = QLabel(self)
        self.steps.setWordWrap(True)
        self.content_layout.addWidget(self.steps)
        self.calibrate = QPushButton("标定流程截图", self)
        self.calibrate.clicked.connect(self._calibrate)
        self._edit_controls.append(self.calibrate)
        bar = QHBoxLayout()
        bar.addWidget(self.calibrate)
        bar.addStretch()
        self.content_layout.addLayout(bar)
        self.content_layout.addStretch()

    def _calibrate(self):
        from .calibration_dialog import open_calibration
        open_calibration(self)

    def refresh_config(self):
        if self._busy():
            return self.cfg
        super().refresh_config()
        tc = cfg_mod.task_config(self.cfg, self.TASK_NAME)
        self.auto_afk.setChecked(tc.get("auto_afk") is True)
        self.timeout_buy.setChecked(tc.get("timeout_buy") is True)
        for key, (value, unlimited) in self.limits.items():
            limit = tc[key + "_limit"]
            unlimited.blockSignals(True)
            unlimited.setChecked(limit is None)
            unlimited.blockSignals(False)
            value.setEnabled(limit is not None)
            if limit is not None:
                value.setValue(limit if valid_limit(limit) else 0)
        labels = [label + ("（专属）" if tc["templates"].get(key) else "（内置）")
                  for key, label, _ in ExperienceTask.CALIBRATION["templates"]]
        self.steps.setText(" → ".join(labels))
        return self.cfg

    def _save_search_options(self):
        if self._busy():
            return
        draft = self._draft()
        tc = cfg_mod.task_config(draft, self.TASK_NAME)
        tc["auto_afk"] = self.auto_afk.isChecked()
        tc["timeout_buy"] = self.timeout_buy.isChecked()
        cfg_mod.set_task_config(draft, self.TASK_NAME, tc)
        self._commit(draft)
        self.refresh_config()

    def _save_limit(self, key):
        if self._busy():
            return
        value, unlimited = self.limits[key]
        draft = self._draft()
        tc = cfg_mod.task_config(draft, self.TASK_NAME)
        amount = None if unlimited.isChecked() else value.value()
        if tc[key + "_limit"] != amount:
            tc[key + "_limit"] = amount
            cfg_mod.set_task_config(draft, self.TASK_NAME, tc)
            self._commit(draft)
        self.refresh_config()
