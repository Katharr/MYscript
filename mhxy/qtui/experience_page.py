"""经验链的独立 UI 4.0 卡片化配置，沿用置顶运行控制栏、标定和保存护栏。"""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QBoxLayout, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from ..core import config as cfg_mod
from ..core.experience_history import HISTORY_ERRORS, History, summarize
from ..tasks.experience import CURRENCY, ExperienceTask, valid_limit
from . import theme as T
from .experience_history import HistoryDialog, format_stats_fields, make_stat_box, summary_text
from .inventory_panel import _ConfigTaskPage
from .widgets import (
    Card, FlowLayout, SpinBox, ToggleSwitch, clear_layout_widgets, field_row, make_badge,
)


class ExperiencePage(_ConfigTaskPage):
    TASK_NAME = "experience"
    TITLE = LOG_SOURCE = "经验链"
    START_TEXT = "开始经验链"

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("task_factory", ExperienceTask)
        super().__init__(*args, **kwargs)

    def _build_ui(self):
        super()._build_ui()
        self.history_dialog = None
        self.template_badges = []
        self._last_template_sig = None

        # ---- 卡片 1：单笔上限与超限挂机策略 ----
        policy_card = Card("经验链 · 单笔上限与超限挂机策略", "experience", parent=self)
        self.limits = {}
        limit_descs = {
            "gold": "等于上限也会自动买；设为 0 时由玩家自行购买",
            "silver": "等于上限也会自动买；设为 0 时由玩家自行购买",
        }
        steps = {"gold": 500, "silver": 10000}
        for key, unit in CURRENCY.items():
            wrap = QWidget(policy_card)
            wrap.setObjectName("cleanHost")
            row_lay = QHBoxLayout(wrap)
            row_lay.setContentsMargins(0, 0, 0, 0)
            row_lay.setSpacing(8)
            value = SpinBox(wrap)
            value.setRange(0, 999_999_999)
            value.setSingleStep(steps.get(key, 1))
            value.setGroupSeparatorShown(True)
            value.setAccessibleName(unit + "单笔上限")
            unlimited = ToggleSwitch(False, wrap)
            unlimited.setAccessibleName(unit + "无上限")
            un_lbl = QLabel("无上限", wrap)
            un_lbl.setObjectName("fieldDesc")
            value.editingFinished.connect(lambda k=key: self._save_limit(k))
            unlimited.toggled.connect(lambda checked, k=key: self._save_limit(k))
            row_lay.addWidget(value)
            row_lay.addWidget(unlimited)
            row_lay.addWidget(un_lbl)
            self.limits[key] = (value, unlimited)
            policy_card.body.addWidget(field_row(unit + "单笔上限", limit_descs[key], wrap))
            self._edit_controls.extend((value, unlimited))

        self.auto_afk = ToggleSwitch(False, policy_card)
        self.auto_afk.setAccessibleName("超限时自动挂机寻物")
        self.auto_afk.clicked.connect(self._save_search_options)
        policy_card.body.addWidget(field_row(
            "超限时自动挂机寻物",
            "确认应付金额高于正数单笔上限后，按地图与剩余时间发起挂机",
            self.auto_afk,
        ))

        self.timeout_buy = ToggleSwitch(False, policy_card)
        self.timeout_buy.setAccessibleName("寻物超时后自动超限购买")
        self.timeout_buy.clicked.connect(self._save_search_options)
        policy_card.body.addWidget(field_row(
            "寻物超时后自动超限购买",
            "两项均开启时，确认寻物超时后可按最新报价超限购买一次，不补买",
            self.timeout_buy,
            with_divider=False,
        ))
        self._edit_controls.extend((self.auto_afk, self.timeout_buy))

        rule_banner = QFrame(policy_card)
        rule_banner.setObjectName("infoBanner")
        rb_lay = QVBoxLayout(rule_banner)
        rb_lay.setContentsMargins(12, 8, 12, 8)
        retry = QLabel(
            "首购核价后直接买，不查「需求」。购买后画面 3 秒未变才按「需求商品」补买一次；摆摊持续无高亮时尝试关店，不补买。",
            rule_banner,
        )
        retry.setObjectName("infoBannerText")
        retry.setWordWrap(True)
        rb_lay.addWidget(retry)
        policy_card.body.addWidget(rule_banner)
        self.content_layout.addWidget(policy_card)

        # ---- 卡片 2：挂机寻物收益统计与流程模板 ----
        self.history_button = QPushButton("寻物记录", self)
        self.history_button.setProperty("role", "rowAction")
        self.history_button.clicked.connect(self._open_history)
        stats_card = Card("挂机寻物收益统计与流程模板", "calibration", extra_widget=self.history_button, parent=self)

        stats_host = QWidget(stats_card)
        stats_host.setObjectName("cleanHost")
        self.stats_row_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, stats_host)
        self.stats_row_layout.setContentsMargins(0, 0, 0, 0)
        self.stats_row_layout.setSpacing(10)
        rate_box, self.stat_rate_val = make_stat_box("挂机成功率", "暂无记录", parent=stats_host)
        saved_box, self.stat_saved_val = make_stat_box("预计节省", "0 金 · 0 银", parent=stats_host)
        spent_box, self.stat_spent_val = make_stat_box("超时花费", "0 金 · 0 银", parent=stats_host)
        for box in (rate_box, saved_box, spent_box):
            self.stats_row_layout.addWidget(box, 1)
        stats_card.body.addWidget(stats_host)

        self.history_summary = QLabel("暂无寻物记录", stats_card)
        self.history_summary.setObjectName("fieldDesc")
        self.history_summary.setWordWrap(True)
        self.history_summary.setToolTip("成功率只统计已确认成功或超时的挂机。超时花费只计已确认的购买。")
        stats_card.body.addWidget(self.history_summary)

        tpl_divider = QFrame(stats_card)
        tpl_divider.setObjectName("navSep")
        tpl_divider.setFixedHeight(1)
        stats_card.body.addWidget(tpl_divider)

        tpl_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        tpl_row.setContentsMargins(0, 2, 0, 0)
        tpl_row.setSpacing(8)
        self._tpl_row_layout = tpl_row
        tpl_left = QVBoxLayout()
        tpl_left.setContentsMargins(0, 0, 0, 0)
        tpl_left.setSpacing(4)
        tpl_title = QLabel("流程模板来源", stats_card)
        tpl_title.setObjectName("fieldTitle")
        tpl_left.addWidget(tpl_title)
        self.template_badges_layout = FlowLayout(spacing=6)
        tpl_left.addLayout(self.template_badges_layout)
        self.steps = QLabel(stats_card)
        self.steps.setObjectName("fieldDesc")
        self.steps.setWordWrap(True)
        self.steps.hide()
        tpl_left.addWidget(self.steps)
        tpl_row.addLayout(tpl_left, 1)

        self.calibrate = QPushButton("标定流程截图", stats_card)
        self.calibrate.setProperty("role", "rowAction")
        self.calibrate.clicked.connect(self._calibrate)
        self._edit_controls.append(self.calibrate)
        tpl_row.addWidget(self.calibrate)
        stats_card.body.addLayout(tpl_row)

        self.content_layout.addWidget(stats_card)
        self.content_layout.addStretch(1)

        # 仅在页面可见或寻物记录弹窗打开时轮询，减少后台空转。
        self.history_timer = QTimer(self)
        self.history_timer.setInterval(1500)
        self.history_timer.timeout.connect(self._refresh_history)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        narrow = event.size().width() < 560
        direction = QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight
        if hasattr(self, "stats_row_layout") and self.stats_row_layout.direction() != direction:
            self.stats_row_layout.setDirection(direction)
        if hasattr(self, "_tpl_row_layout") and self._tpl_row_layout.direction() != direction:
            self._tpl_row_layout.setDirection(direction)

    def _open_history(self):
        if self.history_dialog is None:
            self.history_dialog = HistoryDialog(self)
        self._refresh_history(force=True)
        if not self.history_timer.isActive():
            self.history_timer.start()
        self.history_dialog.show()
        self.history_dialog.raise_()

    def _refresh_history(self, force=False):
        opened = self.history_dialog is not None and self.history_dialog.isVisible()
        if not (force or opened or self.isVisible()):
            self.history_timer.stop()
            return
        history = History()
        total = None
        error = False
        try:
            stamp = history.path.stat().st_mtime_ns if history.path.exists() else None
            if not force and getattr(self, "_history_stamp", None) == stamp:
                return
            rows = history.read()
            if rows:
                total = summarize(rows)
                summary = summary_text(total)
            else:
                summary = "暂无寻物记录"
            self._history_stamp = stamp
        except HISTORY_ERRORS as exc:
            rows = []
            error = True
            self._history_stamp = object()
            summary = "寻物记录读取失败，请检查本地历史文件。"
            if self.history_summary.text() != summary:
                self.log_panel.append(f"{summary}{exc}", "error", self.LOG_SOURCE)
        self.history_summary.setText(summary)
        T.set_tone(self.history_summary, "error" if error else "")
        (rt, r_tone), (sv, sv_tone), (sp, sp_tone) = format_stats_fields(total, bool(rows), error=error)
        self.stat_rate_val.setText(rt)
        T.set_tone(self.stat_rate_val, r_tone)
        self.stat_saved_val.setText(sv)
        T.set_tone(self.stat_saved_val, sv_tone)
        self.stat_spent_val.setText(sp)
        T.set_tone(self.stat_spent_val, sp_tone)
        if self.history_dialog is not None:
            self.history_dialog.display(rows, summary, total=total, error=error)

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_history(force=True)
        if not self.history_timer.isActive():
            self.history_timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        opened = self.history_dialog is not None and self.history_dialog.isVisible()
        if not opened:
            self.history_timer.stop()

    def _calibrate(self):
        from .calibration_dialog import open_calibration
        open_calibration(self)

    def _set_editable(self, editable):
        super()._set_editable(editable)
        for value, unlimited in self.limits.values():
            value.setEnabled(bool(editable) and not unlimited.isChecked())

    def refresh_config(self):
        if self._busy():
            return self.cfg
        super().refresh_config()
        tc = cfg_mod.task_config(self.cfg, self.TASK_NAME)
        self.auto_afk.blockSignals(True)
        self.auto_afk.setChecked(tc.get("auto_afk") is True)
        self.auto_afk.blockSignals(False)
        self.timeout_buy.blockSignals(True)
        self.timeout_buy.setChecked(tc.get("timeout_buy") is True)
        self.timeout_buy.blockSignals(False)
        for key, (value, unlimited) in self.limits.items():
            limit = tc[key + "_limit"]
            unlimited.blockSignals(True)
            unlimited.setChecked(limit is None)
            unlimited.blockSignals(False)
            value.setEnabled(limit is not None)
            if limit is not None:
                value.blockSignals(True)
                value.setValue(limit if valid_limit(limit) else 0)
                value.blockSignals(False)
        templates = tc.get("templates") or {}
        tpl_items = tuple(
            (label, bool(templates.get(key)))
            for key, label, _ in ExperienceTask.CALIBRATION["templates"]
        )
        labels = [label + ("（专属）" if is_custom else "（内置）") for label, is_custom in tpl_items]
        self.steps.setText(" → ".join(labels))
        if tpl_items != self._last_template_sig:
            self._last_template_sig = tpl_items
            clear_layout_widgets(self.template_badges_layout)
            self.template_badges = []
            for label, is_custom in tpl_items:
                text = label + ("（专属）" if is_custom else "（内置）")
                badge = make_badge(text, "info" if is_custom else "neutral")
                self.template_badges.append(badge)
                self.template_badges_layout.addWidget(badge)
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
