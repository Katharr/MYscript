"""刷副本 Qt 页面（UI 4.0 双卡片化布局）。

页面只负责选择已注册的副本、编辑该副本的运行选项和展示三维就绪诊断；
副本任务、组队握手以及解散流程继续由 ``mhxy.tasks`` 和 ``core.teaming`` 执行。
"""

import copy

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from ..core import calibration
from ..core import config as cfg_mod
from ..core import leader_history as lh
from ..core import vision
from ..core.teaming import (
    DISBAND_REQUIRED_TEMPLATES,
    TEAM_REQUIRED_REGIONS,
    TEAM_REQUIRED_TEMPLATES,
)
from ..tasks import get_task
from ..tasks.base import dungeon_tasks
from . import theme as T
from .role_window_page import target_indices
from .task_page import TaskPage
from .widgets import (
    Card, CheckTable, ComboBox as QComboBox, ToggleSwitch,
    field_row, make_badge, update_badge,
)


class LeaderIdSelector(QWidget):
    """显示当前队长 ID 与历史项，并把切换写回既有历史结构。"""

    changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("cleanHost")
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.combo = QComboBox(self)
        self.combo.setObjectName("leaderIdCombo")
        self.combo.setMinimumWidth(140)
        self.combo.currentIndexChanged.connect(self._activate)
        row.addWidget(self.combo, 1)
        self.refresh_button = QPushButton("刷新", self)
        self.refresh_button.setProperty("role", "rowAction")
        self.refresh_button.clicked.connect(lambda: self.refresh())
        row.addWidget(self.refresh_button, 0)
        layout.addLayout(row)
        self.status = QLabel("暂无队长 ID", self)
        self.status.setObjectName("fieldDesc")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.cfg = None
        self._loading = False

    def refresh(self, cfg=None):
        if cfg is not None:
            self.cfg = copy.deepcopy(cfg)
        if self.cfg is None:
            self.cfg = cfg_mod.load_config()
        try:
            # 兼容旧配置：只有激活图、没有历史时，由现有历史模块一次性收编。
            lh.initialize(self.cfg)
        except Exception as exc:
            self.status.setText("初始化失败：" + str(exc))
        history = lh.get_history(self.cfg)
        active = lh.get_active_index(self.cfg)
        self._loading = True
        self.combo.clear()
        for index, item in enumerate(history):
            label = str(item.get("label") or item.get("slot") or f"队长 ID {index + 1}")
            prefix = "当前 · " if index == active else "历史 · "
            self.combo.addItem(prefix + label, index)
        if history:
            self.combo.setCurrentIndex(max(0, min(active, len(history) - 1)))
            self.status.setText(f"共 {len(history)} 项，当前第 {active + 1} 项")
        else:
            self.status.setText("暂无队长 ID，请先在组队标定中保存")
        self._loading = False

    def _activate(self, row):
        if self._loading or row < 0 or self.cfg is None:
            return
        index = self.combo.itemData(row)
        if not isinstance(index, int):
            return
        try:
            cfg = copy.deepcopy(self.cfg)
            lh.activate(cfg, index)
        except Exception as exc:
            self.status.setText("切换失败：" + str(exc))
            self.refresh(self.cfg)
            return
        self.cfg = cfg
        self.refresh(cfg)
        self.changed.emit(copy.deepcopy(cfg))


class DungeonPage(TaskPage):
    """副本选择与运行页，任务实例动态来自 ``dungeon_tasks()`` 注册表。"""

    TASK_NAME = "dungeon"
    TITLE = "刷副本"
    LOG_SOURCE = "刷副本"
    START_TEXT = "开始刷副本"
    USE_V4_CARDS = True
    config_changed = Signal(object)
    calibration_ready = Signal(str)

    def __init__(self, *args, **kwargs):
        self._dungeons = list(dungeon_tasks())
        self._dungeon_names = [task.name for task in self._dungeons]
        self._selected = None
        self._window_snapshot = ([], "")
        self._window_error = ""
        self._selected_count = 0
        self._captain_in = False
        self._captain_label = "未指定"
        self._calibration_dialog = None
        self._calibration_missing = None
        self._calibration_ok = False
        self._summary = ""
        self._last_readiness_key = None
        self._last_show_key = None
        super().__init__(*args, **kwargs)
        self.start_requested.connect(lambda: self._set_editable(False))

    def _build_ui(self):
        super()._build_ui()

        # ---- 卡片 1：队伍与副本编排 ----
        plan_card = Card("刷副本 · 队伍与副本编排", "dungeon", parent=self)

        self.dungeon_combo = QComboBox(plan_card)
        self.dungeon_combo.setObjectName("dungeonCombo")
        self.dungeon_combo.currentIndexChanged.connect(self._select_dungeon)
        plan_card.body.addWidget(field_row(
            "选择目标副本", "从已注册的副本任务中选择挑战目标", self.dungeon_combo,
        ))

        self.leader_selector = LeaderIdSelector(plan_card)
        self.leader_selector.changed.connect(self._leader_changed)
        plan_card.body.addWidget(field_row(
            "队长 ID 库", "队员申请入队时按此截图核验队长 ID", self.leader_selector,
        ))

        self.skip_team = ToggleSwitch(False, plan_card)
        self.skip_team.setToolTip("跳过组队，直接开刷")
        self.skip_team.toggled.connect(self._on_skip_team_toggled)
        plan_card.body.addWidget(field_row(
            "已组队（跳过组队握手）", "队伍已在游戏内组好时开启，直接带队进本", self.skip_team,
        ))

        self.auto_disband = ToggleSwitch(False, plan_card)
        self.auto_disband.setToolTip("所有所选角色退出队伍")
        self.auto_disband.toggled.connect(self._on_auto_disband_toggled)
        plan_card.body.addWidget(field_row(
            "跑完自动解散队伍", "通关后所有参战角色退队，衔接后续单人任务", self.auto_disband,
            with_divider=False,
        ))
        self.content_layout.addWidget(plan_card)

        # ---- 卡片 2：三维组队与副本就绪诊断 ----
        actions_host = QWidget(self)
        actions_host.setObjectName("cleanHost")
        actions = QHBoxLayout(actions_host)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)
        self.team_calib_button = QPushButton("组队标定", actions_host)
        self.team_calib_button.setProperty("role", "rowAction")
        self.team_calib_button.clicked.connect(lambda: self._open_calibration("teaming"))
        self.calibration_button = QPushButton("副本标定", actions_host)
        self.calibration_button.setProperty("role", "rowAction")
        self.calibration_button.clicked.connect(lambda: self._open_calibration())
        self.refresh_button = QPushButton("刷新自检", actions_host)
        self.refresh_button.setProperty("role", "rowAction")
        self.refresh_button.clicked.connect(self._force_refresh)
        actions.addWidget(self.team_calib_button)
        actions.addWidget(self.calibration_button)
        actions.addWidget(self.refresh_button)

        diag_card = Card("三维组队与副本就绪诊断", "calibration", extra_widget=actions_host, parent=self)

        self.readiness_banner = QFrame(diag_card)
        self.readiness_banner.setObjectName("infoBanner")
        bl = QHBoxLayout(self.readiness_banner)
        bl.setContentsMargins(12, 9, 12, 9)
        bl.setSpacing(8)
        self.readiness = QLabel("正在检查运行条件…", self.readiness_banner)
        self.readiness.setObjectName("infoBannerText")
        self.readiness.setWordWrap(True)
        self.readiness.setTextFormat(Qt.TextFormat.PlainText)
        self.readiness_badge = make_badge("检查中", "neutral")
        bl.addWidget(self.readiness, 1)
        bl.addWidget(self.readiness_badge, 0)
        diag_card.body.addWidget(self.readiness_banner)

        self.readiness_table = CheckTable(["诊断维度", "完成度 / 详情", "状态"], diag_card)
        diag_card.body.addWidget(self.readiness_table)

        self.content_layout.addWidget(diag_card)
        self.content_layout.addStretch(1)
        self.calibration_ready.connect(self._apply_summary, Qt.ConnectionType.QueuedConnection)

    def _force_refresh(self):
        self._last_readiness_key = None
        self._last_show_key = None
        self.refresh_config()

    def _set_banner(self, text: str, badge_text: str, badge_tone: str, banner_tone: str = ""):
        self.readiness.setText(text)
        update_badge(self.readiness_badge, badge_text, badge_tone)
        T.set_tone(self.readiness_banner, banner_tone)
        T.set_tone(self.readiness, banner_tone)

    def _on_skip_team_toggled(self, _checked: bool):
        if not self._save_options():
            old = bool(cfg_mod.task_config(self.cfg, self._selected).get("skip_team", False)) if self._selected else False
            self.skip_team.blockSignals(True)
            self.skip_team.setChecked(old)
            self.skip_team.blockSignals(False)

    def _on_auto_disband_toggled(self, _checked: bool):
        if not self._save_options():
            old = bool(cfg_mod.task_config(self.cfg, self._selected).get("auto_disband", False)) if self._selected else False
            self.auto_disband.blockSignals(True)
            self.auto_disband.setChecked(old)
            self.auto_disband.blockSignals(False)

    @property
    def selected_task(self):
        if not self._selected:
            return None
        for task in self._dungeons:
            if getattr(task, "name", None) == self._selected:
                return task
        return get_task(self._selected)

    def is_dry_run(self) -> bool:
        namespace = self._selected or self.TASK_NAME
        return bool(cfg_mod.task_config(self.cfg, namespace).get("dry_run", True))

    def set_dry_run(self, is_dry: bool) -> None:
        if (self._start_pending or self._runtime_running()
                or getattr(self, "_calibration_dialog", None) is not None
                or not self._selected):
            return
        self._save_options(dry_run=bool(is_dry))

    def calibration_readiness(self):
        if self._calibration_missing is None:
            return None
        return (self._calibration_missing, self._calibration_ok)

    def refresh_config(self):
        if getattr(self, "_start_pending", False) or self._runtime_running():
            return self.cfg
        if not self._cfg_supplied:
            self.cfg = cfg_mod.load_config()
        selection = getattr(self.window(), "selection", None)
        if selection is not None:
            selection.write(self.cfg)
        hub = cfg_mod.task_config(self.cfg, self.TASK_NAME)
        selected = hub.get("selected")
        if selected not in self._dungeon_names:
            selected = self._dungeon_names[0] if self._dungeon_names else None
        self._selected = selected
        task = self.selected_task
        self.task_name = selected or self.TASK_NAME
        self.task_factory = task
        self._populate_dungeons()
        tc = cfg_mod.task_config(self.cfg, self._selected) if self._selected else {}
        for control, value in (
            (self.skip_team, bool(tc.get("skip_team", False))),
            (self.auto_disband, bool(tc.get("auto_disband", False))),
        ):
            control.blockSignals(True)
            control.setChecked(value)
            control.blockSignals(False)
        self.mode_label.setText("演练" if tc.get("dry_run", True) else "实战")
        self.leader_selector.refresh(self.cfg)
        if self._window_snapshot:
            self.update_windows(*self._window_snapshot)
        else:
            self._render_readiness()
        return self.cfg

    def _populate_dungeons(self):
        if not hasattr(self, "dungeon_combo"):
            return
        current = self._selected
        self.dungeon_combo.blockSignals(True)
        self.dungeon_combo.clear()
        for task in self._dungeons:
            self.dungeon_combo.addItem(str(task.title), task.name)
        row = self.dungeon_combo.findData(current)
        self.dungeon_combo.setCurrentIndex(row if row >= 0 else (-1 if not self._dungeons else 0))
        self.dungeon_combo.blockSignals(False)

    def _save_options(self, _checked=False, *, dry_run=None):
        if self._start_pending or self._runtime_running() or not self._selected:
            return False
        try:
            cfg = copy.deepcopy(self.cfg) if self._cfg_supplied else cfg_mod.load_config()
            tc = cfg_mod.task_config(cfg, self._selected)
            if dry_run is not None:
                tc["dry_run"] = bool(dry_run)
            tc["skip_team"] = self.skip_team.isChecked()
            tc["auto_disband"] = self.auto_disband.isChecked()
            cfg_mod.set_task_config(cfg, self._selected, tc)
            cfg_mod.save_config(cfg)
        except Exception as exc:
            self._set_banner("保存失败：" + str(exc), "保存失败", "err", "err")
            return False
        self.cfg = cfg
        self.mode_label.setText("演练" if tc.get("dry_run", True) else "实战")
        self.config_changed.emit(copy.deepcopy(cfg))
        self._render_readiness(force=True)
        return True

    def _select_dungeon(self, row):
        if row < 0 or self._start_pending or self._runtime_running():
            return
        selected = self.dungeon_combo.itemData(row)
        if selected not in self._dungeon_names or selected == self._selected:
            return
        try:
            cfg = copy.deepcopy(self.cfg) if self._cfg_supplied else cfg_mod.load_config()
            hub = cfg_mod.task_config(cfg, self.TASK_NAME)
            hub["selected"] = selected
            cfg_mod.set_task_config(cfg, self.TASK_NAME, hub)
            cfg_mod.save_config(cfg)
        except Exception as exc:
            self._populate_dungeons()
            self._set_banner("切换副本失败：" + str(exc), "保存失败", "err", "err")
            return
        self.cfg = cfg
        self._selected = selected
        self.task_name = selected
        self.task_factory = self.selected_task
        self.refresh_config()
        self.log_panel.append(f"已切换副本：{self._selected_title()}", "info", self.LOG_SOURCE)
        self.config_changed.emit(copy.deepcopy(cfg))

    def _selected_title(self):
        task = self.selected_task
        return str(getattr(task, "title", self._selected or "（无副本）"))

    def _leader_changed(self, cfg):
        self.cfg = cfg
        self.config_changed.emit(copy.deepcopy(cfg))
        self._render_readiness(force=True)

    def update_windows(self, states, error=""):
        self._window_snapshot = (states, error)
        self._window_error = str(error or "")
        indices = target_indices(self.cfg.get("targets") or {}, len(states), apply_limit=True, states=states)
        selected_hwnds = {states[i].hwnd for i in indices if states[i].status != "failed"}
        self._selected_count = len(selected_hwnds)
        captain_hwnd = (self.cfg.get("targets") or {}).get("captain_hwnd")
        self._captain_in = captain_hwnd is not None and captain_hwnd in selected_hwnds
        self._captain_label = next((state.label for state in states if state.hwnd == captain_hwnd), "未指定")
        if error:
            self.window_status.setText("窗口检测失败：" + str(error))
        elif not selected_hwnds:
            self.window_status.setText("未选目标窗口")
        else:
            self.window_status.setText(f"已选 {len(selected_hwnds)} 个目标窗口")
        self._render_readiness()

    def _required_calibration(self):
        task = self.selected_task
        tc = calibration.effective_task_config(self.cfg, self._selected) if self._selected else {}
        spec = getattr(task, "CALIBRATION", {}) or {}
        regions = tc.get("regions", {})
        templates = tc.get("templates", {})
        required_regions = [entry[0] for entry in spec.get("regions", [])
                            if not (len(entry) >= 4 and entry[3])]
        required_templates = [entry[0] for entry in spec.get("templates", [])]
        rdone = sum(bool(regions.get(key)) for key in required_regions)
        tdone = sum(self._template_ready(templates.get(key)) for key in required_templates)
        return rdone, len(required_regions), tdone, len(required_templates)

    def _team_calibration(self):
        team = cfg_mod.task_config(self.cfg, "teaming")
        regions, templates = team.get("regions", {}), team.get("templates", {})
        rdone = sum(bool(regions.get(key)) for key in TEAM_REQUIRED_REGIONS)
        tdone = sum(self._template_ready(templates.get(key)) for key in TEAM_REQUIRED_TEMPLATES)
        return rdone, len(TEAM_REQUIRED_REGIONS), tdone, len(TEAM_REQUIRED_TEMPLATES)

    def _disband_calibration(self):
        templates = cfg_mod.task_config(self.cfg, "teaming").get("templates", {})
        done = sum(self._template_ready(templates.get(key)) for key in DISBAND_REQUIRED_TEMPLATES)
        return done, len(DISBAND_REQUIRED_TEMPLATES)

    @staticmethod
    def _template_ready(path):
        if not path:
            return False
        try:
            return vision.load_template(path) is not None
        except Exception:
            return False

    def _readiness_cache_key(self):
        cfg = self.cfg if isinstance(self.cfg, dict) else {}
        tasks_cfg = cfg.get("tasks") if isinstance(cfg.get("tasks"), dict) else {}
        return (
            self._selected,
            self._selected_count,
            self._captain_in,
            self._captain_label,
            self._window_error,
            cfg_mod._clone_json(tasks_cfg.get(self._selected)) if self._selected else None,
            cfg_mod._clone_json(tasks_cfg.get("teaming")),
            cfg_mod._clone_json(tasks_cfg.get("common")),
            cfg_mod._clone_json(cfg.get("calib_profiles")),
            cfg_mod._clone_json(cfg.get("targets")),
        )

    def _render_readiness(self, force=False):
        if not hasattr(self, "readiness"):
            return
        readiness_key = self._readiness_cache_key()
        if not force and readiness_key == self._last_readiness_key:
            return
        self._last_readiness_key = readiness_key
        n = self._selected_count
        if not self._selected:
            text = "未收录副本：请先注册一个 is_dungeon=True 的副本任务。"
            self._calibration_missing = None
            self._calibration_ok = False
            self._summary = text
            self._set_banner(text, "未收录副本", "err", "err")
            self.readiness_table.set_rows([])
            self.readiness_changed.emit()
            return

        rdone, rneed, tdone, tneed = self._required_calibration()
        trdone, trneed, ttdone, ttneed = self._team_calibration()
        ddone, dneed = self._disband_calibration()
        tc = cfg_mod.task_config(self.cfg, self._selected)
        skip = bool(tc.get("skip_team", False))
        auto_disband = bool(tc.get("auto_disband", False))

        missing_d = (rneed - rdone) + (tneed - tdone)
        missing_t = 0 if skip else (trneed - trdone) + (ttneed - ttdone)
        missing_dis = (dneed - ddone) if auto_disband else 0
        total_missing = missing_d + missing_t + missing_dis
        self._calibration_missing = total_missing

        # 三维诊断表
        rows = [
            [
                f"副本专属标定（{self._selected_title()}）",
                f"区域 {rdone}/{rneed} · 模板 {tdone}/{tneed}",
                make_badge("齐全" if missing_d == 0 else f"缺 {missing_d} 项",
                           "ok" if missing_d == 0 else "warn"),
            ],
            [
                "全局组队标定",
                "已组队，本次跳过组队握手" if skip else f"区域 {trdone}/{trneed} · 模板 {ttdone}/{ttneed}",
                make_badge("免检", "neutral") if skip else make_badge(
                    "齐全" if missing_t == 0 else f"缺 {missing_t} 项",
                    "ok" if missing_t == 0 else "warn",
                ),
            ],
            [
                "跑完解散模板",
                f"退出/建队模板 {ddone}/{dneed}" if auto_disband else "未启用跑完解散队伍",
                make_badge("未启用", "neutral") if not auto_disband else make_badge(
                    "就绪" if missing_dis == 0 else f"缺 {missing_dis} 项",
                    "ok" if missing_dis == 0 else "warn",
                ),
            ],
        ]
        self.readiness_table.set_rows(rows)

        # 拦截提示优先级与置顶控制栏一致
        cap_txt = f"全局队长：{self._captain_label}"
        if self._window_error:
            summary = f"窗口检测失败：{self._window_error}"
            badge_text, badge_tone, banner_tone = "检测失败", "err", "err"
            self._calibration_ok = False
        elif n == 0:
            summary = f"{cap_txt} · 尚未勾选参战窗口，请在左侧编队中至少勾选 1 个角色。"
            badge_text, badge_tone, banner_tone = "未选角色", "err", "err"
            self._calibration_ok = False
        elif not self._captain_in:
            summary = f"{cap_txt} 未勾选参战，请先在左侧角色编队中勾选队长。"
            badge_text, badge_tone, banner_tone = "队长未参战", "err", "err"
            self._calibration_ok = False
        elif not skip and n < 2:
            summary = f"{cap_txt} · 参战窗口不足（当前 {n} 个），自动组队至少需 2 个角色或开启「已组队」。"
            badge_text, badge_tone, banner_tone = "需≥2角色", "err", "err"
            self._calibration_ok = False
        elif missing_t > 0:
            summary = f"{cap_txt} · 缺组队标定：请在「组队标定」中补齐 {missing_t} 项必要区域或模板。"
            badge_text, badge_tone, banner_tone = f"缺 {total_missing} 项标定", "warn", "warn"
            self._calibration_ok = False
        elif missing_d > 0:
            summary = f"{cap_txt} · 缺副本标定：请在「副本标定」中补齐 {missing_d} 项必要项目。"
            badge_text, badge_tone, banner_tone = f"缺 {total_missing} 项标定", "warn", "warn"
            self._calibration_ok = False
        elif missing_dis > 0:
            summary = f"{cap_txt} · 缺解散标定：已开启跑完解散，请补齐退出/建队模板。"
            badge_text, badge_tone, banner_tone = f"缺 {total_missing} 项标定", "warn", "warn"
            self._calibration_ok = False
        else:
            summary = f"{cap_txt} · 已选 {n} 个参战窗口，三维条件就绪可运行。"
            badge_text, badge_tone, banner_tone = "就绪可运行", "ok", ""
            self._calibration_ok = True

        lines = [
            summary,
            f"副本标定（{self._selected_title()}）：区域 {rdone}/{rneed}，模板 {tdone}/{tneed}",
            "组队标定：已组队，本次跳过组队" if skip else f"组队标定：区域 {trdone}/{trneed}，模板 {ttdone}/{ttneed}",
            f"解散模板：{ddone}/{dneed}" if auto_disband else "解散模板：未启用",
            f"已选 {n} 个号，队长={self._captain_label}",
        ]
        self._summary = "\n".join(lines)
        self._set_banner(summary, badge_text, badge_tone, banner_tone)
        self.readiness_changed.emit()

    @Slot(str)
    def _apply_summary(self, summary):
        """把后台或测试桥接传回的摘要安全地落到主线程控件。"""
        if self._closed:
            return
        self._summary = str(summary)
        self.readiness.setText(self._summary.split("\n", 1)[0])

    def _has_disband_template(self):
        done, need = self._disband_calibration()
        return done == need

    def _open_calibration(self, task_name=None):
        from .calibration_dialog import open_calibration

        target = task_name if isinstance(task_name, str) else self._selected
        open_calibration(self, target)

    def _make_runner(self):
        self.refresh_config()
        if self.selected_task is None:
            raise ValueError("未收录可运行的副本任务")
        self.task_name = self._selected
        self.task_factory = self.selected_task
        return super()._make_runner()

    def _set_editable(self, enabled):
        for widget in (
            self.dungeon_combo, self.skip_team, self.auto_disband,
            self.refresh_button, self.calibration_button, self.team_calib_button,
            self.leader_selector,
        ):
            widget.setEnabled(bool(enabled))

    @Slot(bool, object)
    def _start_result(self, ok, problems):
        super()._start_result(ok, problems)
        if not self._closed:
            self._set_editable(not self._start_pending and not self._runtime_running())

    def _pump(self):
        if not getattr(self, "log_consumption_paused", False) and self.runner is not None:
            super()._pump()
        if self._visible and not self._closed:
            self._set_editable(not self._start_pending and not self._runtime_running())

    def showEvent(self, event):
        super().showEvent(event)
        win = self._window_snapshot
        win_key = (tuple(win[0]), win[1]) if win is not None else None
        key = (self._readiness_cache_key(), win_key)
        if key != self._last_show_key:
            self._last_show_key = key
            self.refresh_config()
