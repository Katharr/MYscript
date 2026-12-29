"""活动任务共用的 UI 4.0 卡片化布局和宝图页；运行仍交给原 TaskPage / 任务类。"""

import copy
import threading

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from ..core import calibration, config as cfg_mod, vision
from ..core.context import TaskContext
from ..core.input_session import InputSession
from ..tasks.treasure_map import TreasureMapTask
from .task_page import TaskPage
from .widgets import (
    Card, CheckTable, DoubleSpinBox as QDoubleSpinBox, SpinBox as QSpinBox,
    ToggleSwitch, field_row, make_badge,
)


class _ActivityPage(TaskPage):
    """仅复用 UI，不合并任务配置、识别或状态机。"""

    TASK_CLASS = None
    USE_V4_CARDS = True
    CALIB_CARD_TITLE = "标定继承与自检清单"
    # (字段, 标题, 说明, 默认值, 最小值, 是否整数, 后缀)。识别参数没有编辑时不回写。
    PARAMETERS = ()
    REQUIRED_TEMPLATES = ()
    config_changed = Signal(object)
    calibration_ready = Signal(int, object, str)

    def __init__(self, *args, **kwargs):
        self._calibration_generation = 0
        self._calibration_text = "正在检查标定…"
        self._calibration_missing = None
        self._calibration_ok = False
        self._calibration_dialog = None
        self._window_snapshot = None
        self._last_calib_key = None
        self._last_show_key = None
        self.log_consumption_paused = False
        super().__init__(*args, **kwargs)
        self.start_requested.connect(lambda: self._set_editable(False))

    def _build_calib_header(self, card: Card):
        """子类可覆写，在标定卡片顶部插入额外摘要横幅。"""
        return None

    def _build_ui(self):
        super()._build_ui()
        self.calibration_ready.connect(self._apply_calibration, Qt.ConnectionType.QueuedConnection)

        # ---- 卡片 1：执行参数 ----
        param_card = Card(f"{self.TITLE} · 执行参数", self.TASK_NAME, parent=self)
        self.skip_collect = None
        rows = []
        if self.TASK_NAME == "treasure_map":
            self.skip_collect = ToggleSwitch(False, param_card)
            self.skip_collect.setToolTip("跳过找店小二领图，直接开背包挖图")
            self.skip_collect.toggled.connect(self._on_skip_collect_toggled)
            rows.append(("已有宝图（跳过领取）", "开启后跳过找店小二领图，直接开背包挖图", self.skip_collect))
        self.parameters = {}
        self.parameter_labels = {}
        self._parameter_values = {}
        for key, title, desc, default, minimum, integer, suffix in self.PARAMETERS:
            control = QSpinBox(param_card) if integer else QDoubleSpinBox(param_card)
            control.setRange(minimum, 2147483647 if integer else 999999999)
            if not integer:
                control.setDecimals(1)
            if suffix:
                control.setSuffix(suffix)
            if key == "time_limit_min":
                control.setSpecialValueText("不限")
            control.setToolTip(desc or title)
            control.setKeyboardTracking(False)
            control.editingFinished.connect(self._save_edits)
            self.parameters[key] = control
            rows.append((key, title, desc, control))

        for idx, item in enumerate(rows):
            is_last = idx == len(rows) - 1
            if len(item) == 3:
                title, desc, widget = item
                param_card.body.addWidget(field_row(title, desc, widget, with_divider=not is_last))
            else:
                key, title, desc, widget = item
                row = field_row(title, desc, widget, with_divider=not is_last)
                self.parameter_labels[key] = row.title_label
                param_card.body.addWidget(row)
        self.content_layout.addWidget(param_card)

        # ---- 卡片 2：标定继承与自检清单 ----
        actions_host = QWidget(self)
        actions_host.setObjectName("cleanHost")
        actions = QHBoxLayout(actions_host)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)
        self.calibration_button = QPushButton("标定区域与模板", actions_host)
        self.calibration_button.setProperty("role", "rowAction")
        self.calibration_button.clicked.connect(self._open_calibration)
        self.refresh_button = QPushButton("刷新自检", actions_host)
        self.refresh_button.setProperty("role", "rowAction")
        self.refresh_button.setToolTip("重新读取配置并在后台检查标定与启动条件")
        self.refresh_button.clicked.connect(self._force_refresh)
        actions.addWidget(self.calibration_button)
        actions.addWidget(self.refresh_button)

        calib_card = Card(self.CALIB_CARD_TITLE, "calibration", extra_widget=actions_host, parent=self)
        self._build_calib_header(calib_card)

        self.calibration_status = QLabel("正在检查标定…", calib_card)
        self.calibration_status.setObjectName("fieldDesc")
        self.calibration_status.setWordWrap(True)
        self.calibration_status.setTextFormat(Qt.TextFormat.PlainText)
        calib_card.body.addWidget(self.calibration_status)

        self.calibration_table = CheckTable(["检查项", "来源", "状态"], calib_card)
        calib_card.body.addWidget(self.calibration_table)

        self.calibration_problems = QFrame(calib_card)
        self.calibration_problems.setObjectName("infoBanner")
        self.calibration_problems.setProperty("tone", "warn")
        pb_lay = QVBoxLayout(self.calibration_problems)
        pb_lay.setContentsMargins(12, 8, 12, 8)
        self.calibration_problems_label = QLabel("", self.calibration_problems)
        self.calibration_problems_label.setObjectName("infoBannerText")
        self.calibration_problems_label.setProperty("tone", "warn")
        self.calibration_problems_label.setWordWrap(True)
        self.calibration_problems_label.setTextFormat(Qt.TextFormat.PlainText)
        pb_lay.addWidget(self.calibration_problems_label)
        self.calibration_problems.hide()
        calib_card.body.addWidget(self.calibration_problems)

        self.content_layout.addWidget(calib_card)
        self.content_layout.addStretch(1)

    def _force_refresh(self):
        self._last_calib_key = None
        self._last_show_key = None
        self.refresh_config()

    def _on_skip_collect_toggled(self, checked: bool):
        if not self._save_edits():
            old = bool(cfg_mod.task_config(self.cfg, self.TASK_NAME).get("skip_collect", False))
            self.skip_collect.blockSignals(True)
            self.skip_collect.setChecked(old)
            self.skip_collect.blockSignals(False)

    def _on_config_updated(self):
        """供子类在刷新配置、保存参数或更新窗口后刷新摘要。"""
        return None

    def calibration_readiness(self):
        """返回 (缺少必要标定数, 启动检查是否通过)，尚未检查完成或失败时返回 None。"""
        if self._calibration_missing is None:
            return None
        return (self._calibration_missing, self._calibration_ok)

    def refresh_config(self):
        if self._start_pending or self._runtime_running():
            return self.cfg
        super().refresh_config()
        tc = cfg_mod.task_config(self.cfg, self.TASK_NAME)
        if self.skip_collect is not None:
            self.skip_collect.blockSignals(True)
            self.skip_collect.setChecked(bool(tc.get("skip_collect", False)))
            self.skip_collect.blockSignals(False)
        for key, _title, _desc, default, _minimum, _integer, _suffix in self.PARAMETERS:
            control = self.parameters[key]
            control.blockSignals(True)
            control.setValue(tc.get("loop", {}).get(key, default))
            control.blockSignals(False)
            self._parameter_values[key] = control.value()
        if self._window_snapshot is not None:
            self.update_windows(*self._window_snapshot)
        self._on_config_updated()
        self._request_calibration()
        return self.cfg

    def set_dry_run(self, is_dry: bool) -> None:
        """供置顶控制栏统一同步演练/实战模式；沿用原子保存与失败回滚。"""
        if (self._start_pending or self._runtime_running()
                or getattr(self, "_calibration_dialog", None) is not None):
            return
        self._save_edits(dry_run=bool(is_dry))

    def _save_edits(self, *args, dry_run=None):
        if self._start_pending or self._runtime_running():
            return False
        try:
            # 只覆盖用户在本页修改的字段；保留其它页面刚保存的标定和参数。
            cfg = cfg_mod.load_config()
            tc = cfg_mod.task_config(cfg, self.TASK_NAME)
            if dry_run is not None:
                tc["dry_run"] = bool(dry_run)
            if self.skip_collect is not None:
                tc["skip_collect"] = bool(self.skip_collect.isChecked())
            loop = tc.setdefault("loop", {})
            for key, control in self.parameters.items():
                if control.value() != self._parameter_values[key]:
                    loop[key] = control.value()
            cfg_mod.set_task_config(cfg, self.TASK_NAME, tc)
            cfg_mod.save_config(cfg)
        except Exception as exc:
            for key, control in self.parameters.items():
                control.blockSignals(True)
                control.setValue(self._parameter_values[key])
                control.blockSignals(False)
            self._on_config_updated()
            self.calibration_status.setText("保存失败：" + str(exc))
            return False
        self.cfg = cfg
        self._parameter_values = {key: control.value() for key, control in self.parameters.items()}
        self.mode_label.setText("演练" if tc.get("dry_run", True) else "实战")
        self._on_config_updated()
        self.config_changed.emit(cfg)
        self._request_calibration()
        return True

    def _required_assets(self, tc):
        return {"activity_list"}, set(self.REQUIRED_TEMPLATES)

    def _calib_cache_key(self):
        cfg = self.cfg if isinstance(self.cfg, dict) else {}
        win = self._window_snapshot
        win_key = (tuple(win[0]), win[1]) if win is not None else None
        tasks_cfg = cfg.get("tasks") if isinstance(cfg.get("tasks"), dict) else {}
        return (
            self.TASK_NAME,
            cfg_mod._clone_json(tasks_cfg.get(self.TASK_NAME)),
            cfg_mod._clone_json(tasks_cfg.get("common")),
            cfg_mod._clone_json(tasks_cfg.get("organize_bag")),
            cfg_mod._clone_json(tasks_cfg.get("activity")),
            cfg_mod._clone_json(cfg.get("calib_profiles")),
            cfg_mod._clone_json(cfg.get("targets")),
            cfg.get("window_title"),
            cfg.get("window_process"),
            win_key,
        )

    def _request_calibration(self, force=False):
        calib_key_fn = getattr(self, "_calib_cache_key", None)
        if not force and calib_key_fn is not None:
            calib_key = calib_key_fn()
            if calib_key == getattr(self, "_last_calib_key", None):
                return
            self._last_calib_key = calib_key
        self._calibration_generation += 1
        generation = self._calibration_generation
        cfg, signal, task_cls = copy.deepcopy(self.cfg), self.calibration_ready, self.TASK_CLASS
        tc = calibration.effective_task_config(cfg, self.TASK_NAME)
        need_regions, need_templates = self._required_assets(tc)
        skip_collect = self.TASK_NAME == "treasure_map" and bool(tc.get("skip_collect", False))
        self.calibration_status.setText("正在后台检查标定与运行条件…")

        def work():
            try:
                cancel = threading.Event()
                session = InputSession(cfg, cancel, task_cls.name)
                ctx = TaskContext(cfg, stop_event=cancel, input_session=session)
                with session.activate(preflight=True):
                    ok, problems = task_cls().preflight(ctx)
                    lines, rows, missing = [], [], 0
                    for kind, required in (("regions", need_regions), ("templates", need_templates)):
                        for entry in task_cls.CALIBRATION[kind]:
                            key, label = entry[:2]
                            value = tc.get(kind, {}).get(key)
                            present = bool(value) if kind == "regions" else (
                                bool(value) and vision.load_template(value) is not None)
                            reused_bag = (self.TASK_NAME == "treasure_map" and key == "flag_bag_open"
                                          and not present and task_cls._bag_template(ctx) is not None)
                            if reused_bag:
                                present = True
                            necessary = key in required
                            skipped_by_flag = (skip_collect and not necessary and key in (
                                "activity_list", "flag_treasure_entry", "flag_join", "flag_tingting"
                            ))
                            missing += int(necessary and not present)
                            if reused_bag:
                                source_text, source_tone = "复用整理背包", "neutral"
                                state_text, state_tone = "自动复用", "ok"
                                state = "已复用整理背包标定"
                            elif skipped_by_flag:
                                source_text = "通用标定" if calibration.supports_common(self.TASK_NAME, kind, key) else "专属标定"
                                source_tone = "neutral" if source_text == "通用标定" else "info"
                                state_text, state_tone = "跳过领取免检", "neutral"
                                state = "跳过领取免检"
                            elif present:
                                source = calibration.resolve_item(cfg, self.TASK_NAME, kind, key)["source"]
                                is_common = source == "common"
                                source_text = "通用标定" if is_common else "专属标定"
                                source_tone = "neutral" if is_common else "info"
                                state_text, state_tone = ("已继承通用" if is_common else "已标定"), "ok"
                                state = "已标定" + (" · 通用" if is_common else " · 本活动")
                            elif necessary:
                                if self.TASK_NAME == "treasure_map" and key == "flag_bag_open":
                                    source_text, source_tone = "专属 / 可复用整理背包", "neutral"
                                else:
                                    source = calibration.resolve_item(cfg, self.TASK_NAME, kind, key)["canonical_key"]
                                    source_text = "通用标定" if source else "专属标定"
                                    source_tone = "neutral" if source else "info"
                                state_text, state_tone = "缺少标定", "warn"
                                state = "缺少标定"
                            elif key == "scene":
                                source_text, source_tone = "整窗检测", "neutral"
                                state_text, state_tone = "整窗检测", "ok"
                                state = "整窗检测"
                            else:
                                source = calibration.resolve_item(cfg, self.TASK_NAME, kind, key)["canonical_key"]
                                source_text = "通用标定" if source else "专属标定"
                                source_tone = "neutral" if source else "info"
                                state_text, state_tone = "可选 / 未标", "neutral"
                                state = "可选 / 未使用"

                            rows.append({
                                "label": label,
                                "source_text": source_text,
                                "source_tone": source_tone,
                                "state_text": state_text,
                                "state_tone": state_tone,
                                "necessary": necessary,
                                "value": value or "",
                            })
                            lines.append(f"{'必需' if necessary else '可选'} · {label}：{state}"
                                         + (f"\n  {value}" if value else ""))
                    problem_list = [str(p) for p in (problems or []) if p]
                    lines.extend(["", "启动检查：" + ("通过" if ok else "未通过"), *problem_list])
                    result = {
                        "text": "\n".join(lines),
                        "missing": missing,
                        "ok": ok,
                        "rows": rows,
                        "problems": problem_list,
                    }
                error = ""
            except Exception as exc:
                result, error = {}, str(exc)
            try:
                signal.emit(generation, result, error)
            except RuntimeError:
                pass

        threading.Thread(target=work, name=f"mhxy-{self.TASK_NAME}-calibration", daemon=True).start()

    @Slot(int, object, str)
    def _apply_calibration(self, generation, result, error):
        if self._closed or generation != self._calibration_generation:
            return
        self._calibration_text = error or result["text"]
        if error:
            self._calibration_missing = None
            self._calibration_ok = False
            summary = "检查失败：" + error
            self.calibration_table.set_rows([])
            self.calibration_problems_label.setText(error)
            self.calibration_problems.show()
        else:
            missing = int(result["missing"])
            ok = bool(result["ok"])
            self._calibration_missing = missing
            self._calibration_ok = ok
            if missing:
                summary = f"缺少 {missing} 项必要标定；请点击「标定区域与模板」补齐。"
            else:
                summary = "必要标定齐全；" + ("启动检查通过。" if ok else "仍有启动条件未满足。")
            table_rows = []
            for item in result.get("rows", []):
                prefix = "" if item.get("necessary") else "（可选）"
                table_rows.append([
                    prefix + str(item["label"]),
                    make_badge(item["source_text"], item["source_tone"]),
                    make_badge(item["state_text"], item["state_tone"]),
                ])
            self.calibration_table.set_rows(table_rows)
            problems = result.get("problems") or []
            if problems and not ok:
                self.calibration_problems_label.setText("；".join(problems))
                self.calibration_problems.show()
            else:
                self.calibration_problems.hide()
        self.calibration_status.setText(summary)
        self.readiness_changed.emit()

    def _open_calibration(self, *args):
        from .calibration_dialog import open_calibration

        open_calibration(self)

    def _selected_window_count(self):
        if self._window_snapshot is None:
            return 0
        from .role_window_page import target_indices

        states, _error = self._window_snapshot
        indices = target_indices(self.cfg.get("targets") or {}, len(states), apply_limit=True, states=states)
        return sum(1 for i in indices if states[i].status != "failed")

    def update_windows(self, states, error=""):
        from .role_window_page import target_indices

        self._window_snapshot = (states, error)
        indices = target_indices(self.cfg.get("targets") or {}, len(states), apply_limit=True, states=states)
        labels = [states[i].label for i in indices if states[i].status != "failed"]
        from .widgets import set_window_summary
        set_window_summary(self.window_status, labels, error)
        self._on_config_updated()

    def toggle_run(self):
        if self._start_pending or self._runtime_running():
            self.stop()
        elif self._save_edits():
            super().toggle_run()

    start = toggle_run

    def _set_editable(self, editable):
        for widget in (self.skip_collect, self.calibration_button, self.refresh_button, *self.parameters.values()):
            if widget is not None:
                widget.setEnabled(editable)

    def _start_result(self, ok, problems):
        super()._start_result(ok, problems)
        if not self._closed:
            self._set_editable(not self._start_pending and not self._runtime_running())

    def _pump(self):
        # 嵌入主窗口时由窗口统一分发日志，独立页面仍复用 TaskPage 的消费方式。
        if not self.log_consumption_paused and self.runner is not None:
            super()._pump()
        if self._visible and not self._closed:
            self._set_editable(not self._start_pending and not self._runtime_running())

    def showEvent(self, event):
        super().showEvent(event)
        key = self._calib_cache_key()
        if key != self._last_show_key:
            self._last_show_key = key
            self.refresh_config()


class TreasureMapPage(_ActivityPage):
    TASK_NAME = "treasure_map"
    TITLE = "宝图"
    LOG_SOURCE = "宝图"
    START_TEXT = "开始刷宝图"
    TASK_CLASS = TreasureMapTask
    PARAMETERS = (
        ("time_limit_min", "时间上限", "达到时长后安全收尾退出，0 = 不限时", 30, 0, False, " 分钟"),
        ("still_diff", "画面静止判定阈值", "判定跑图到达与挖宝读条完成的帧差阈值", 8.0, 0.5, False, ""),
    )

    def _required_assets(self, tc):
        regions = {"bag_list"}
        templates = {"flag_next_map", "treasure_item", "flag_bag_open"}
        if not tc.get("skip_collect", False):
            regions.add("activity_list")
            templates.update(("flag_treasure_entry", "flag_join", "flag_tingting"))
        return regions, templates
