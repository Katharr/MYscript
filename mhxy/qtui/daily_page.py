"""日常一条龙：UI 4.0 圆角卡片队列，后台复用子任务 preflight 显示本次计划。"""

import copy
import threading
from types import SimpleNamespace

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QBoxLayout, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from ..core import config as cfg_mod
from ..core.context import TaskContext
from ..core.input_session import InputSession
from ..tasks.daily import CHAINABLE, DailyTask
from . import theme as T
from .icons import svg_pixmap
from .task_page import TaskPage
from .widgets import (
    Card, DoubleSpinBox as QDoubleSpinBox, FlowLayout, ModeSegment,
    ToggleSwitch, clear_layout_widgets, make_badge, update_badge,
)

_STEP_TITLES = {
    "treasure_map": "宝图",
    "escort": "运镖",
    "secret_realm": "秘境降妖",
    "dungeon": "刷副本",
}


def normalize_steps(stored):
    """保留已存顺序与开关，过滤非法/重复项，缺项补到末尾。"""
    steps, seen = [], set()
    for step in stored or []:
        if isinstance(step, dict) and step.get("task") in CHAINABLE and step["task"] not in seen:
            steps.append({"task": step["task"], "enabled": bool(step.get("enabled", True))})
            seen.add(step["task"])
    steps.extend({"task": name, "enabled": True} for name in CHAINABLE if name not in seen)
    return steps


def summarize_daily(ctx, steps):
    """只读计划；解析副本、演练优先跳过、真实 preflight 均沿用原任务。"""
    daily = DailyTask()
    wins = ctx.select_windows()
    rows = []
    for step in steps:
        name = step["task"]
        effective, task_cls = daily._resolve(name, ctx)
        dry = ctx.task_cfg(effective).get("dry_run", True) if effective else True
        row = dict(step, title=daily._title_of(name, ctx),
                   mode="演练" if dry else "实战", result="", problems=[])
        if not step["enabled"]:
            row["result"] = "已停用"
        elif task_cls is None:
            row.update(result="缺少标定", problems=["未选/未收录可运行的任务，请检查对应任务页"])
        elif name != "dungeon" and not getattr(task_cls, "CHAINS_PER_WINDOW", False):
            row.update(result="缺少标定", problems=["该任务不支持每窗口独立链，将跳过"])
        elif dry:
            # 与 DailyTask 一致：演练不做自检、不建驱动器，直接跳过。
            row.update(result="演练将跳过", problems=["一条龙不运行演练任务；请在对应任务页切换实战"])
        else:
            ok, problems = task_cls().preflight(ctx)
            row.update(result="未选窗口" if not wins else "将执行" if ok else "缺少标定",
                       problems=list(problems or []))
            if not wins and not row["problems"]:
                row["problems"] = ["没找到/没选中目标窗口，请先在左侧编队中选择"]
        rows.append(row)
    return rows, len(wins)


class _PlannedDailyTask(DailyTask):
    """仅在原启动检查前报告计划；继承原 run，不改变编排和跳过策略。"""

    def __init__(self, report):
        self._report = report

    def preflight(self, ctx):
        rows, count = summarize_daily(ctx, ctx.task_cfg(self.name).get("steps", []))
        self._report(rows, count)
        return super().preflight(ctx)


class _DailyStepCard(QFrame):
    """日常一条龙队列中的单个圆角任务卡片行。"""

    enable_toggled = Signal(str, bool)
    mode_changed = Signal(str, bool)
    move_requested = Signal(str, int)
    configure_requested = Signal(str)

    def __init__(self, task_key: str, enabled: bool, parent=None):
        super().__init__(parent)
        self.task_key = task_key
        self._editable = True
        self._is_first = False
        self._is_last = False
        self.setObjectName("dailyRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self._root = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._root.setContentsMargins(10, 9, 10, 9)
        self._root.setSpacing(8)

        info_row = QHBoxLayout()
        info_row.setContentsMargins(0, 0, 0, 0)
        info_row.setSpacing(8)

        self.num_label = QLabel("1", self)
        self.num_label.setObjectName("dailyNum")
        self.num_label.setFixedWidth(18)
        self.num_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        info_row.addWidget(self.num_label)

        self.enable_switch = ToggleSwitch(enabled, self)
        self.enable_switch.setToolTip("启用或停用该串联步骤")
        self.enable_switch.toggled.connect(self._on_enable_toggled)
        info_row.addWidget(self.enable_switch)

        self.icon_box = QLabel(self)
        self.icon_box.setFixedSize(28, 28)
        self.icon_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        info_row.addWidget(self.icon_box)

        txt = QVBoxLayout()
        txt.setContentsMargins(0, 0, 0, 0)
        txt.setSpacing(2)
        title_line = QHBoxLayout()
        title_line.setContentsMargins(0, 0, 0, 0)
        title_line.setSpacing(6)
        self.title_label = QLabel(_STEP_TITLES.get(task_key, task_key), self)
        self.title_label.setObjectName("dailyRowTitle")
        self.status_badge = make_badge("检查中…", "neutral")
        title_line.addWidget(self.title_label)
        title_line.addWidget(self.status_badge)
        title_line.addStretch()

        self.detail_label = QLabel("", self)
        self.detail_label.setObjectName("dailyRowDetail")
        self.detail_label.setWordWrap(True)
        self.detail_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        txt.addLayout(title_line)
        txt.addWidget(self.detail_label)
        info_row.addLayout(txt, 1)
        self._root.addLayout(info_row, 1)

        actions_row = QHBoxLayout()
        actions_row.setContentsMargins(0, 0, 0, 0)
        actions_row.setSpacing(6)
        self._actions_spacer = QWidget(self)
        self._actions_spacer.setFixedWidth(0)
        self._actions_spacer.hide()
        actions_row.addWidget(self._actions_spacer, 1)

        self.mode_seg = ModeSegment(compact=True, parent=self)
        self.mode_seg.btn_dry.setToolTip("演练模式：一条龙自动跳过该步骤")
        self.mode_seg.btn_live.setToolTip("实战模式：允许一条龙实际执行该步骤")
        self.mode_seg.mode_changed.connect(self._on_mode_changed)
        actions_row.addWidget(self.mode_seg)

        self.up_button = QPushButton("↑", self)
        self.up_button.setProperty("role", "orderBtn")
        self.up_button.setFixedSize(26, 26)
        self.up_button.setToolTip("上移此步骤")
        self.up_button.setAccessibleName(f"上移{_STEP_TITLES.get(task_key, task_key)}")
        self.up_button.clicked.connect(self._on_move_up)

        self.down_button = QPushButton("↓", self)
        self.down_button.setProperty("role", "orderBtn")
        self.down_button.setFixedSize(26, 26)
        self.down_button.setToolTip("下移此步骤")
        self.down_button.setAccessibleName(f"下移{_STEP_TITLES.get(task_key, task_key)}")
        self.down_button.clicked.connect(self._on_move_down)

        self.configure_button = QPushButton("参数", self)
        self.configure_button.setProperty("role", "rowAction")
        self.configure_button.setToolTip("跳转到该任务页调整参数与标定")
        self.configure_button.setAccessibleName(f"打开{_STEP_TITLES.get(task_key, task_key)}参数页")
        self.configure_button.clicked.connect(self._on_configure)

        actions_row.addWidget(self.up_button)
        actions_row.addWidget(self.down_button)
        actions_row.addWidget(self.configure_button)
        self._root.addLayout(actions_row, 0)

        self._refresh_icon()
        T.events().changed.connect(self._refresh_icon)

    def _on_enable_toggled(self, checked: bool):
        self.enable_toggled.emit(self.task_key, checked)

    def _on_mode_changed(self, is_dry: bool):
        self.mode_changed.emit(self.task_key, is_dry)

    def _on_move_up(self):
        self.move_requested.emit(self.task_key, -1)

    def _on_move_down(self):
        self.move_requested.emit(self.task_key, 1)

    def _on_configure(self):
        self.configure_requested.emit(self.task_key)

    def _refresh_icon(self):
        p = T.current_palette()
        th = T.current_appearance()
        ink, fill = T.TASK_ICON_TONES[th].get(self.task_key, (p["ACCENT"], p["ACCENT_SOFT"]))
        self.icon_box.setPixmap(svg_pixmap(self.task_key, ink, 15))
        self.icon_box.setStyleSheet(f"background:{fill}; border-radius:6px; border:none;")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        stacked = event.size().width() < 520
        direction = QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight
        if self._root.direction() != direction:
            self._root.setDirection(direction)
            self._actions_spacer.setVisible(stacked)
            self._root.invalidate()
            self.updateGeometry()

    def set_order_bounds(self, is_first: bool, is_last: bool):
        self._is_first = is_first
        self._is_last = is_last
        self.up_button.setEnabled(self._editable and not is_first)
        self.down_button.setEnabled(self._editable and not is_last)

    def set_editable(self, editable: bool):
        self._editable = bool(editable)
        self.enable_switch.setEnabled(self._editable)
        self.mode_seg.update_state(self.mode_seg._is_dry, T.current_palette(), enabled=self._editable)
        self.up_button.setEnabled(self._editable and not self._is_first)
        self.down_button.setEnabled(self._editable and not self._is_last)
        self.configure_button.setEnabled(self._editable)

    def update_view(self, num_text: str, enabled: bool, title: str,
                    is_dry: bool, status_text: str, tone: str, detail: str):
        self.num_label.setText(num_text)
        self.enable_switch.blockSignals(True)
        self.enable_switch.setChecked(enabled)
        self.enable_switch.blockSignals(False)
        self.title_label.setText(title)
        update_badge(self.status_badge, status_text, tone)
        self.detail_label.setText(detail)
        self.detail_label.setVisible(bool(detail))
        self.mode_seg.update_state(is_dry, T.current_palette(), enabled=self._editable)
        self.setToolTip("\n".join([title, detail] if detail else [title]))


class DailyPage(TaskPage):
    TASK_NAME = "daily"
    TITLE = "日常一条龙"
    LOG_SOURCE = "一条龙"
    START_TEXT = "开始一条龙"
    USE_V4_CARDS = True
    # 仅发送 Python 数据，所有控件操作都在主线程的 slot 中执行。
    summary_ready = Signal(int, object, int, str)
    config_changed = Signal(object)

    def __init__(self, *args, **kwargs):
        self._summary_generation = 0
        self._summary_rows = {}
        self._last_summary_key = None
        self._last_applied_key = None
        self._last_summary_counts = None
        self._last_show_key = None
        self._window_snapshot = None
        self._steps_data = []
        self.step_cards = []
        self.step_card_map = {}
        self.log_consumption_paused = False
        super().__init__(*args, **kwargs)
        self.start_requested.connect(lambda: self._set_editable(False))

    def _build_ui(self):
        super()._build_ui()
        self.summary_ready.connect(self._apply_summary, Qt.ConnectionType.QueuedConnection)

        self.refresh_button = QPushButton("刷新自检计划", self)
        self.refresh_button.setToolTip("重新读取配置并在后台检查本次执行条件")
        self.refresh_button.clicked.connect(self._force_refresh)

        card = Card("日常一条龙 · 连续执行队列", "daily", extra_widget=self.refresh_button, parent=self)

        meta_wrap = QWidget(card)
        meta_wrap.setObjectName("cleanHost")
        meta_row = FlowLayout(meta_wrap, spacing=8)
        self.badge_exec = make_badge("将实战执行 0 项", "ok")
        self.badge_skip = make_badge("演练自动跳过 0 项", "warn")
        self.badge_missing = make_badge("缺少条件 0 项", "err")
        self.badge_missing.hide()
        meta_row.addWidget(self.badge_exec)
        meta_row.addWidget(self.badge_skip)
        meta_row.addWidget(self.badge_missing)

        time_wrap = QWidget(meta_wrap)
        time_wrap.setObjectName("cleanHost")
        time_lay = QHBoxLayout(time_wrap)
        time_lay.setContentsMargins(0, 0, 0, 0)
        time_lay.setSpacing(6)
        lim_lbl = QLabel("整体时间上限", time_wrap)
        lim_lbl.setObjectName("fieldDesc")
        self.time_limit = QDoubleSpinBox(time_wrap)
        self.time_limit.setRange(0, 999999)
        self.time_limit.setDecimals(1)
        self.time_limit.setSuffix(" 分钟")
        self.time_limit.setSpecialValueText("不限")
        self.time_limit.editingFinished.connect(self._save_edits)
        lim_lbl.setBuddy(self.time_limit)
        time_lay.addWidget(lim_lbl)
        time_lay.addWidget(self.time_limit)
        meta_row.addWidget(time_wrap)
        card.body.addWidget(meta_wrap)

        self.summary_label = QLabel("尚未检查", card)
        self.summary_label.setObjectName("fieldDesc")
        self.summary_label.setWordWrap(True)
        card.body.addWidget(self.summary_label)

        self.queue_host = QWidget(card)
        self.queue_host.setObjectName("cleanHost")
        self.queue_layout = QVBoxLayout(self.queue_host)
        self.queue_layout.setContentsMargins(0, 2, 0, 0)
        self.queue_layout.setSpacing(8)
        card.body.addWidget(self.queue_host)

        self.content_layout.addWidget(card)
        self.content_layout.addStretch(1)

    def _force_refresh(self):
        self._last_summary_key = None
        self._last_show_key = None
        self.refresh_config()

    def _effective_namespace(self, cfg, task_key: str) -> str:
        if task_key == "dungeon":
            return DailyTask._selected_dungeon(SimpleNamespace(task_cfg=lambda key: cfg_mod.task_config(cfg, key))) or ""
        return task_key

    def _rebuild_step_cards(self):
        clear_layout_widgets(self.queue_layout)
        self.step_cards = []
        self.step_card_map = {}
        editable = not self._start_pending and not self._runtime_running()
        for idx, step in enumerate(self._steps_data):
            card = _DailyStepCard(step["task"], step["enabled"], self.queue_host)
            card.enable_toggled.connect(self._toggle_step_enabled)
            card.mode_changed.connect(self._set_step_dry)
            card.move_requested.connect(self._move_step)
            card.configure_requested.connect(self._configure_step)
            card.set_editable(editable)
            card.set_order_bounds(idx == 0, idx == len(self._steps_data) - 1)
            self.queue_layout.addWidget(card)
            self.step_cards.append(card)
            self.step_card_map[step["task"]] = card

    def _sync_step_cards(self):
        current_order = [c.task_key for c in self.step_cards]
        desired_order = [s["task"] for s in self._steps_data]
        if current_order != desired_order:
            if set(current_order) == set(desired_order) and len(current_order) == len(desired_order):
                while self.queue_layout.count():
                    self.queue_layout.takeAt(0)
                self.step_cards = [self.step_card_map[k] for k in desired_order]
                for card in self.step_cards:
                    self.queue_layout.addWidget(card)
            else:
                self._rebuild_step_cards()
        editable = not self._start_pending and not self._runtime_running()
        for idx, card in enumerate(self.step_cards):
            card.set_editable(editable)
            card.set_order_bounds(idx == 0, idx == len(self.step_cards) - 1)
        self._render_rows()

    def _update_count_badges(self, execute: int, dry: int, missing: int):
        update_badge(self.badge_exec, f"将实战执行 {execute} 项", "ok")
        update_badge(self.badge_skip, f"演练自动跳过 {dry} 项", "warn")
        update_badge(self.badge_missing, f"缺少条件 {missing} 项", "err")
        self.badge_missing.setVisible(missing > 0)

    def _estimate_counts(self):
        execute = dry = missing = 0
        for step in self._steps_data:
            if not step["enabled"]:
                continue
            effective = self._effective_namespace(self.cfg, step["task"])
            is_dry = cfg_mod.task_config(self.cfg, effective).get("dry_run", True) if effective else True
            if is_dry:
                dry += 1
            else:
                prev = self._summary_rows.get(step["task"]) or {}
                if prev.get("result") in ("缺少标定", "未选窗口"):
                    missing += 1
                else:
                    execute += 1
        return execute, dry, missing

    def daily_counts(self):
        """若当前配置与最近一次后台自检匹配，返回 (实战执行, 演练跳过, 缺少条件)。"""
        if self._last_summary_counts is not None and self._last_applied_key == self._summary_cache_key():
            return self._last_summary_counts
        return None

    def update_windows(self, states, error=""):
        self._window_snapshot = (states, error)
        if not self._start_pending and not self._runtime_running():
            self._request_summary()

    def refresh_config(self):
        if self._start_pending or self._runtime_running():
            return self.cfg
        super().refresh_config()
        self.mode_label.setText("沿用子任务模式")
        tc = cfg_mod.task_config(self.cfg, self.TASK_NAME)
        self._steps_data = normalize_steps(tc.get("steps", []))
        self.time_limit.blockSignals(True)
        self.time_limit.setValue(float(tc.get("loop", {}).get("time_limit_min", 0) or 0))
        self.time_limit.blockSignals(False)
        self._sync_step_cards()
        counts = self.daily_counts() or self._estimate_counts()
        self._update_count_badges(*counts)
        self._request_summary()
        return self.cfg

    def _steps(self):
        return [dict(step) for step in self._steps_data]

    def _save_edits(self):
        if self._start_pending or self._runtime_running():
            return False
        try:
            # 读盘后只覆盖本页字段，避免覆盖其它任务刚保存的参数。
            cfg = cfg_mod.load_config()
            tc = cfg_mod.task_config(cfg, self.TASK_NAME)
            tc["steps"] = self._steps()
            tc.setdefault("loop", {})["time_limit_min"] = self.time_limit.value()
            cfg_mod.set_task_config(cfg, self.TASK_NAME, tc)
            cfg_mod.save_config(cfg)
        except Exception as exc:
            old_limit = float(cfg_mod.task_config(self.cfg, self.TASK_NAME).get("loop", {}).get("time_limit_min", 0) or 0)
            self.time_limit.blockSignals(True)
            self.time_limit.setValue(old_limit)
            self.time_limit.blockSignals(False)
            self.summary_label.setText("保存失败：" + str(exc))
            return False
        self.cfg = cfg
        self._last_summary_counts = None
        self._last_applied_key = None
        self.config_changed.emit(cfg)
        self.readiness_changed.emit()
        return True

    def _render_rows(self):
        order = 0
        for step in self._steps_data:
            key = step["task"]
            card = self.step_card_map.get(key)
            if card is None:
                continue
            row = self._summary_rows.get(key) or {}
            enabled = bool(step["enabled"])
            order += int(enabled)
            num_text = str(order) if enabled else "·"
            effective = self._effective_namespace(self.cfg, key)
            is_dry = cfg_mod.task_config(self.cfg, effective).get("dry_run", True) if effective else True
            if "mode" in row:
                is_dry = row["mode"] == "演练"
            title = str(row.get("title") or _STEP_TITLES.get(key, key))
            if not enabled:
                status_text, tone = "已停用", "neutral"
                detail = "已停用，一条龙将跳过此项"
            elif row.get("result"):
                status_text = str(row["result"])
                tone = (
                    "ok" if status_text == "将执行"
                    else "warn" if status_text == "演练将跳过"
                    else "err" if status_text in ("缺少标定", "未选窗口")
                    else "neutral"
                )
                problems = [str(p) for p in row.get("problems", []) if p]
                detail = "；".join(problems) if problems else (
                    "已就绪，将按顺序实战执行" if status_text == "将执行" else ""
                )
            else:
                status_text = "演练将跳过" if is_dry else "检查中…"
                tone = "warn" if is_dry else "neutral"
                detail = "一条龙不运行演练任务；切换实战后自动参与执行" if is_dry else "正在后台检查标定与启动条件…"
            card.update_view(num_text, enabled, title, is_dry, status_text, tone, detail)

    def _summary_cache_key(self):
        cfg = self.cfg if isinstance(self.cfg, dict) else {}
        win = self._window_snapshot
        win_key = (tuple(win[0]), win[1]) if win is not None else None
        return (
            tuple((s["task"], s["enabled"]) for s in self._steps_data),
            cfg_mod._clone_json(cfg.get("tasks")),
            cfg_mod._clone_json(cfg.get("calib_profiles")),
            cfg_mod._clone_json(cfg.get("targets")),
            cfg.get("window_title"),
            cfg.get("window_process"),
            win_key,
        )

    def _request_summary(self, force=False):
        summary_key = self._summary_cache_key()
        if not force and summary_key == self._last_summary_key:
            return
        self._last_summary_key = summary_key
        self._summary_generation += 1
        generation = self._summary_generation
        self._summary_rows = {}
        self._last_summary_counts = None
        self._last_applied_key = None
        self._render_rows()
        self.summary_label.setText("正在后台检查本次计划…")
        cfg, steps = copy.deepcopy(self.cfg), self._steps()
        signal = self.summary_ready

        def work():
            try:
                cancel = threading.Event()
                session = InputSession(cfg, cancel, "daily")
                ctx = TaskContext(cfg, stop_event=cancel, input_session=session)
                with session.activate(preflight=True):
                    rows, count = summarize_daily(ctx, steps)
                error = ""
            except Exception as exc:
                rows, count, error = [], 0, str(exc)
            try:
                signal.emit(generation, rows, count, error)
            except RuntimeError:
                pass

        threading.Thread(target=work, name="mhxy-daily-summary", daemon=True).start()

    @Slot(int, object, int, str)
    def _apply_summary(self, generation, rows, count, error):
        if self._closed or generation != self._summary_generation:
            return
        if error:
            self._last_summary_counts = None
            self._last_applied_key = None
            self.summary_label.setText("计划检查失败：" + error)
            self.readiness_changed.emit()
            return
        self._summary_rows = {row["task"]: row for row in rows}
        self._render_rows()
        self.window_status.setText(f"已选择 {count} 个窗口" if count else "未选窗口")
        execute = sum(row["result"] == "将执行" for row in rows)
        dry = sum(row["result"] == "演练将跳过" for row in rows)
        missing = sum(row["result"] in ("缺少标定", "未选窗口") for row in rows)
        self._last_summary_counts = (execute, dry, missing)
        self._last_applied_key = self._last_summary_key
        self._update_count_badges(execute, dry, missing)
        self.summary_label.setText(f"执行 {execute} 项 · 演练跳过 {dry} 项 · 缺少条件 {missing} 项")
        self.readiness_changed.emit()

    def _toggle_step_enabled(self, task_key: str, checked: bool):
        if self._start_pending or self._runtime_running():
            self._render_rows()
            return
        previous = [dict(s) for s in self._steps_data]
        for step in self._steps_data:
            if step["task"] == task_key:
                step["enabled"] = bool(checked)
                break
        if not self._save_edits():
            self._steps_data = previous
            self._render_rows()
            return
        self._render_rows()
        self._update_count_badges(*self._estimate_counts())
        self._request_summary()

    def _move_step(self, task_key: str, offset: int):
        if self._start_pending or self._runtime_running():
            return
        idx = next((i for i, s in enumerate(self._steps_data) if s["task"] == task_key), -1)
        target = idx + offset
        if idx < 0 or not 0 <= target < len(self._steps_data):
            return
        previous = [dict(s) for s in self._steps_data]
        self._steps_data[idx], self._steps_data[target] = self._steps_data[target], self._steps_data[idx]
        if not self._save_edits():
            self._steps_data = previous
            return
        self._sync_step_cards()
        self._request_summary()

    def _configure_step(self, task_key: str):
        if not self._start_pending and not self._runtime_running():
            navigate = getattr(self.window(), "show_page", None)
            if navigate:
                navigate(task_key)

    def _set_step_dry(self, task_key: str, is_dry: bool):
        if self._start_pending or self._runtime_running():
            self._render_rows()
            return
        try:
            cfg = cfg_mod.load_config()
            name = self._effective_namespace(cfg, task_key)
            if not name:
                raise ValueError("请先选择副本")
            tc = cfg_mod.task_config(cfg, name)
            tc["dry_run"] = bool(is_dry)
            cfg_mod.set_task_config(cfg, name, tc)
            cfg_mod.save_config(cfg)
        except Exception as exc:
            self._render_rows()
            self.summary_label.setText("保存失败：" + str(exc))
            return
        self.cfg = cfg
        self._last_summary_counts = None
        self._last_applied_key = None
        row = self._summary_rows.get(task_key)
        if row is not None:
            row["mode"] = "演练" if is_dry else "实战"
        self._render_rows()
        self._update_count_badges(*self._estimate_counts())
        self.config_changed.emit(cfg)
        self.readiness_changed.emit()
        self._request_summary()

    def _make_runner(self):
        # TaskPage 的 worker 调 runtime.start；本计划也在同一个受保护的
        # preflight 中先算完，再由原 TaskRunner 启动 DailyTask.run。
        self._summary_generation += 1
        generation, signal = self._summary_generation, self.summary_ready

        def report(rows, count):
            try:
                signal.emit(generation, rows, count, "")
            except RuntimeError:
                pass

        self.task_factory = lambda: _PlannedDailyTask(report)
        return super()._make_runner()

    def toggle_run(self):
        if self._start_pending or self._runtime_running():
            self.stop()
        elif self._save_edits():
            super().toggle_run()

    start = toggle_run

    def _set_editable(self, editable: bool):
        for widget in (self.time_limit, self.refresh_button):
            widget.setEnabled(editable)
        for card in self.step_cards:
            card.set_editable(editable)

    def _start_result(self, ok, problems):
        super()._start_result(ok, problems)
        if not self._closed:
            self._set_editable(not self._start_pending and not self._runtime_running())

    def _pump(self):
        # 空闲的一条龙页不消费其它任务（例如启动登录）的日志。
        if self.runner is not None and not self.log_consumption_paused:
            super()._pump()
        if self._visible and not self._closed:
            self._set_editable(not self._start_pending and not self._runtime_running())

    def showEvent(self, event):
        super().showEvent(event)
        if not self._start_pending and not self._runtime_running():
            key = self._summary_cache_key()
            if key != self._last_show_key:
                self._last_show_key = key
                self.refresh_config()
