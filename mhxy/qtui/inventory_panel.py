"""通用页背包入口；执行和自动维护策略沿用原任务及 core。"""

import copy

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QBoxLayout, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from ..core import calibration_assets, config as cfg_mod
from ..tasks.organize_bag import OrganizeBagTask
from . import theme as T
from .inventory_items_dialog import InventoryItemsDialog
from .task_page import TaskPage
from .widgets import (
    Card, FlowLayout, ModeSegment, ToggleSwitch, field_row, make_badge,
    set_window_summary, update_badge,
)


class _ConfigTaskPage(TaskPage):
    """清单页的保存、窗口摘要和运行期间编辑门禁。"""

    USE_V4_CARDS = True
    config_changed = Signal(object)

    def __init__(self, *args, **kwargs):
        self.log_consumption_paused = False
        self._edit_controls = []
        self._editor = None
        self._capturing = False
        self._window_snapshot = None
        super().__init__(*args, **kwargs)
        self.start_requested.connect(lambda: self._set_editable(False))

    def _build_ui(self):
        super()._build_ui()

    def _busy(self):
        return (self._start_pending or self._runtime_running() or self._capturing
                or self._editor is not None or getattr(self, "_calibration_dialog", None) is not None)

    def refresh_config(self):
        if self._busy():
            return self.cfg
        super().refresh_config()
        if self._window_snapshot is not None:
            self.update_windows(*self._window_snapshot)
        return self.cfg

    def _draft(self):
        return copy.deepcopy(self.cfg) if self._cfg_supplied else cfg_mod.load_config()

    def _commit(self, draft, image=None):
        try:
            if image is not None:
                calibration_assets.commit_image(draft, *image)
            else:
                cfg_mod.save_config(draft)
        except Exception as exc:
            self.log_panel.append(f"保存失败，本次修改未保留：{exc}", "error", self.LOG_SOURCE)
            return False
        self.cfg = draft
        self.config_changed.emit(draft)
        return True

    def _save_namespace_mode(self, namespace, checked):
        if self._busy():
            return False
        draft = self._draft()
        tc = cfg_mod.task_config(draft, namespace)
        tc["dry_run"] = not checked
        cfg_mod.set_task_config(draft, namespace, tc)
        ok = self._commit(draft)
        self.refresh_config()
        return ok

    def _save_mode(self, checked):
        return self._save_namespace_mode(self.TASK_NAME, checked)

    def is_dry_run(self) -> bool:
        active = self._start_pending or self._runtime_running()
        namespace = "teaming" if active and getattr(self, "tool_task", "") in ("dungeon", "disband") else self.TASK_NAME
        return bool(cfg_mod.task_config(self.cfg, namespace).get("dry_run", True))

    def set_dry_run(self, is_dry: bool) -> None:
        if self._busy():
            return
        self._save_mode(not bool(is_dry))

    def update_windows(self, states, error=""):
        from .role_window_page import target_indices

        self._window_snapshot = (states, error)
        selected = target_indices(self.cfg.get("targets") or {}, len(states), apply_limit=True, states=states)
        labels = [states[i].label for i in selected if states[i].status != "failed"]
        set_window_summary(self.window_status, labels, error)

    def toggle_run(self):
        if self._start_pending or self._runtime_running():
            self.stop()
        elif self._busy():
            self.log_panel.append("请先结束清单编辑或截图。", "warn", self.LOG_SOURCE)
        else:
            super().toggle_run()

    start = toggle_run

    def _set_editable(self, editable):
        for control in self._edit_controls:
            control.setEnabled(editable)
        model = getattr(self, "model", None)
        if model is not None:
            model.editable = editable

    def _start_result(self, ok, problems):
        super()._start_result(ok, problems)
        if not self._closed:
            self._set_editable(not self._busy())

    def _pump(self):
        if not self.log_consumption_paused and self.runner is not None:
            super()._pump()
        if self._visible and not self._closed:
            self._set_editable(not self._busy())

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_config()


class InventoryPanel(_ConfigTaskPage):
    TASK_NAME = "organize_bag"
    TITLE = "通用工具"
    LOG_SOURCE = "整理背包"
    START_TEXT = "整理背包"

    def __init__(self, *args, **kwargs):
        self.tool_task = "organize_bag"
        kwargs.setdefault("task_factory", OrganizeBagTask)
        super().__init__(*args, **kwargs)

    def _build_ui(self):
        super()._build_ui()
        self.cards_layout = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(12)

        # ---- 卡片 1：队伍快捷控制 ----
        team_hdr_host = QWidget(self)
        team_hdr_host.setObjectName("cleanHost")
        team_hdr_lay = QHBoxLayout(team_hdr_host)
        team_hdr_lay.setContentsMargins(0, 0, 0, 0)
        team_hdr_lay.setSpacing(6)
        self.team_calibration_button = QPushButton("队伍标定", team_hdr_host)
        T.set_role(self.team_calibration_button, "rowAction")
        self.team_calibration_button.setToolTip("打开队伍相关区域与模板标定")
        self.team_calibration_button.clicked.connect(self._open_team_calibration)
        self.team_mode_seg = ModeSegment(compact=True, parent=team_hdr_host)
        self.team_mode_seg.mode_changed.connect(lambda dry: self._save_team_mode(not dry))
        team_hdr_lay.addWidget(self.team_calibration_button)
        team_hdr_lay.addWidget(self.team_mode_seg)
        self.team_card = Card("队伍快捷控制", "users", extra_widget=team_hdr_host, parent=self)

        self.team_banner = QFrame(self.team_card)
        self.team_banner.setObjectName("infoBanner")
        tb_lay = QHBoxLayout(self.team_banner)
        tb_lay.setContentsMargins(12, 8, 12, 8)
        self.team_hint = QLabel("请先在左侧编队中勾选执行角色与全局队长。", self.team_banner)
        self.team_hint.setObjectName("infoBannerText")
        self.team_hint.setWordWrap(True)
        tb_lay.addWidget(self.team_hint, 1)
        self.team_card.body.addWidget(self.team_banner)

        self.team_button = QPushButton("一键组队", self.team_card)
        T.set_role(self.team_button, "primary")
        self.team_button.setMinimumHeight(36)
        self.team_button.clicked.connect(lambda: self._start_tool("dungeon"))
        self.disband_button = QPushButton("一键解散", self.team_card)
        self.disband_button.setMinimumHeight(36)
        self.disband_button.clicked.connect(lambda: self._start_tool("disband"))
        team_actions = QHBoxLayout()
        team_actions.setContentsMargins(0, 0, 0, 0)
        team_actions.setSpacing(10)
        team_actions.addWidget(self.team_button, 1)
        team_actions.addWidget(self.disband_button, 1)
        self.team_card.body.addLayout(team_actions)

        # ---- 卡片 2：背包整理与物品规则 ----
        bag_hdr_host = QWidget(self)
        bag_hdr_host.setObjectName("cleanHost")
        bag_hdr_lay = QHBoxLayout(bag_hdr_host)
        bag_hdr_lay.setContentsMargins(0, 0, 0, 0)
        bag_hdr_lay.setSpacing(6)
        self.calibrate_button = QPushButton("背包标定", bag_hdr_host)
        T.set_role(self.calibrate_button, "rowAction")
        self.calibrate_button.setToolTip("打开整理背包相关区域与模板标定")
        self.calibrate_button.clicked.connect(self.open_calibration)
        self.refresh_button = QPushButton("刷新", bag_hdr_host)
        T.set_role(self.refresh_button, "rowAction")
        self.refresh_button.setToolTip("重新读取配置")
        self.refresh_button.clicked.connect(self.refresh_config)
        self.bag_mode_seg = ModeSegment(compact=True, parent=bag_hdr_host)
        self.bag_mode_seg.mode_changed.connect(lambda dry: self._save_mode(not dry))
        bag_hdr_lay.addWidget(self.calibrate_button)
        bag_hdr_lay.addWidget(self.refresh_button)
        bag_hdr_lay.addWidget(self.bag_mode_seg)
        self.bag_card = Card("背包整理与物品规则", "box", extra_widget=bag_hdr_host, parent=self)

        self.auto_organize = ToggleSwitch(False, self.bag_card)
        self.auto_organize.setAccessibleName("背包满时自动整理")
        self.auto_organize.setToolTip("所有任务共享此设置")
        self.auto_organize.toggled.connect(self._save_auto)
        self.bag_card.body.addWidget(field_row(
            "背包满时自动整理（全局共享）",
            "所有任务共享此设置；检测到背包满图标时自动触发整理",
            self.auto_organize,
            with_divider=False,
        ))

        bag_banner = QFrame(self.bag_card)
        bag_banner.setObjectName("infoBanner")
        bb_lay = QVBoxLayout(bag_banner)
        bb_lay.setContentsMargins(12, 8, 12, 8)
        bb_lay.setSpacing(6)
        self.summary = QLabel(bag_banner)
        self.summary.setObjectName("infoBannerText")
        self.summary.setWordWrap(True)
        bb_lay.addWidget(self.summary)
        bag_badges = FlowLayout(spacing=6)
        self.bag_items_badge = make_badge("物品 0 件", "neutral")
        self.bag_region_badge = make_badge("背包区：整窗检测", "neutral")
        self.bag_full_badge = make_badge("满包图标：未标定", "warn")
        for badge in (self.bag_items_badge, self.bag_region_badge, self.bag_full_badge):
            bag_badges.addWidget(badge)
        bb_lay.addLayout(bag_badges)
        self.bag_card.body.addWidget(bag_banner)

        self.organize_button = QPushButton("立即整理背包", self.bag_card)
        T.set_role(self.organize_button, "primary")
        self.organize_button.setMinimumHeight(36)
        self.organize_button.clicked.connect(lambda: self._start_tool("organize_bag"))
        self.items_button = QPushButton("管理物品清单", self.bag_card)
        self.items_button.setMinimumHeight(36)
        self.items_button.clicked.connect(self.open_items)
        bag_actions = QHBoxLayout()
        bag_actions.setContentsMargins(0, 0, 0, 0)
        bag_actions.setSpacing(10)
        bag_actions.addWidget(self.organize_button, 1)
        bag_actions.addWidget(self.items_button, 1)
        self.bag_card.body.addLayout(bag_actions)

        self.cards_layout.addWidget(self.team_card)
        self.cards_layout.addWidget(self.bag_card)
        self.tool_groups = [self.team_card, self.bag_card]
        self._edit_controls.extend((
            self.team_button, self.disband_button, self.team_calibration_button,
            self.auto_organize, self.organize_button, self.items_button,
            self.calibrate_button, self.refresh_button,
        ))
        self.content_layout.addLayout(self.cards_layout)
        self.content_layout.addStretch(1)
        self._sync_mode_segments()

    def _sync_mode_segments(self, enabled=None):
        editable = (not self._busy()) if enabled is None else bool(enabled)
        pal = T.current_palette()
        team_dry = bool(cfg_mod.task_config(self.cfg, "teaming").get("dry_run", True))
        bag_dry = bool(cfg_mod.task_config(self.cfg, self.TASK_NAME).get("dry_run", True))
        self.team_mode_seg.update_state(team_dry, pal, enabled=editable)
        self.bag_mode_seg.update_state(bag_dry, pal, enabled=editable)

    def _set_editable(self, editable):
        super()._set_editable(editable)
        self._sync_mode_segments(enabled=editable)

    def _set_team_banner(self, text: str, tone: str = ""):
        self.team_hint.setText(text)
        T.set_tone(self.team_banner, tone)
        T.set_tone(self.team_hint, tone)

    def _update_team_hint(self):
        team_dry = bool(cfg_mod.task_config(self.cfg, "teaming").get("dry_run", True))
        mode_prefix = f"队伍模式：{'演练（仅识别）' if team_dry else '实战（真操作）'} · "
        if self._window_snapshot is None:
            self._set_team_banner(mode_prefix + "基于左侧编队勾选的角色与全局队长一键执行。", "")
            return
        states, error = self._window_snapshot
        if error:
            self._set_team_banner(f"{mode_prefix}窗口检测失败：{error}", "warn")
            return
        from .role_window_page import target_indices

        targets = self.cfg.get("targets") or {}
        selected = target_indices(targets, len(states), apply_limit=True, states=states)
        valid_sel = [states[i] for i in selected if states[i].status != "failed"]
        cap_hwnd = targets.get("captain_hwnd")
        cap = next((s for s in states if s.hwnd == cap_hwnd), None)
        if not valid_sel:
            self._set_team_banner(mode_prefix + "尚未勾选执行角色，请在左侧编队中至少勾选 1 个角色。", "warn")
        elif cap is None:
            self._set_team_banner(mode_prefix + f"已选 {len(valid_sel)} 个角色 · 尚未指定全局队长。", "warn")
        elif cap.status == "failed":
            self._set_team_banner(mode_prefix + f"已选 {len(valid_sel)} 个角色 · 全局队长（{cap.label}）窗口异常。", "warn")
        elif cap.hwnd not in {s.hwnd for s in valid_sel}:
            self._set_team_banner(mode_prefix + f"已选 {len(valid_sel)} 个角色 · 全局队长（{cap.label}）未勾选参战。", "warn")
        else:
            self._set_team_banner(mode_prefix + f"基于左侧所选 {len(valid_sel)} 个角色与全局队长（{cap.label}）一键执行。", "")

    def update_windows(self, states, error=""):
        super().update_windows(states, error)
        self._update_team_hint()

    def _save_team_mode(self, checked):
        return self._save_namespace_mode("teaming", checked)

    def _open_team_calibration(self):
        from .calibration_dialog import open_calibration
        if not self._busy():
            open_calibration(self, "teaming")

    def _start_tool(self, name):
        if self._busy():
            return
        from ..tasks import get_task

        self.tool_task = self.task_name = name
        self.task_factory = get_task(name)
        self.LOG_SOURCE = {"dungeon": "组队", "disband": "解散", "organize_bag": "整理背包"}[name]
        super().toggle_run()

    def _set_status(self, status):
        super()._set_status(status)
        active = status in ("running", "stopping")
        namespace = "teaming" if active and self.tool_task in ("dungeon", "disband") else self.TASK_NAME
        tc = cfg_mod.task_config(self.cfg, namespace)
        live = not tc.get("dry_run", True)
        self.mode_label.setText("实战" if live else "演练")
        T.set_tone(self.mode_label, "warning" if live else "")

    def toggle_run(self):
        if self._start_pending or self._runtime_running():
            self.stop()
        else:
            self._start_tool("organize_bag")

    def refresh_config(self):
        if self._busy():
            return self.cfg
        super().refresh_config()
        tc = cfg_mod.task_config(self.cfg, self.TASK_NAME)
        items_count = len(tc.get("items") or [])
        has_region = bool(tc.get("regions", {}).get("bag_list"))
        has_full = bool(tc.get("templates", {}).get("bag_full_icon"))
        self.auto_organize.blockSignals(True)
        self.auto_organize.setChecked(bool(tc.get("auto_organize", False)))
        self.auto_organize.blockSignals(False)
        self.items_button.setText(f"管理物品清单 ({items_count})" if items_count else "管理物品清单")
        update_badge(self.bag_items_badge, f"物品 {items_count} 件", "info" if items_count else "neutral")
        update_badge(self.bag_region_badge,
                     "背包区：已标定" if has_region else "背包区：整窗检测",
                     "ok" if has_region else "neutral")
        update_badge(self.bag_full_badge,
                     "满包图标：已标定" if has_full else "满包图标：未标定",
                     "ok" if has_full else "warn")
        self.summary.setText(f"物品清单：{items_count} 件；"
                             f"背包列表区：{'已标定' if has_region else '整窗检测'}；"
                             f"背包满图标：{'已标定' if has_full else '未标定'}")
        self._sync_mode_segments()
        self._update_team_hint()
        live = not tc.get("dry_run", True)
        self.mode_label.setText("实战" if live else "演练")
        T.set_tone(self.mode_label, "warning" if live else "")
        return self.cfg

    def _save_auto(self, checked):
        if self._busy():
            return
        draft = self._draft()
        tc = cfg_mod.task_config(draft, self.TASK_NAME)
        tc["auto_organize"] = bool(checked)
        cfg_mod.set_task_config(draft, self.TASK_NAME, tc)
        self._commit(draft)
        self.refresh_config()

    def open_items(self):
        if self._busy():
            return
        dialog = InventoryItemsDialog(self, self._draft())
        self._editor = dialog
        self._set_editable(False)
        dialog.config_changed.connect(self._items_saved)
        try:
            dialog.exec()
        finally:
            self._editor = None
            dialog.deleteLater()
            self.refresh_config()
            self._set_editable(True)

    def _items_saved(self, cfg):
        self.cfg = cfg
        self.config_changed.emit(cfg)

    def open_calibration(self):
        from .calibration_dialog import open_calibration

        if not self._busy():
            open_calibration(self, self.TASK_NAME)
