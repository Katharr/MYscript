"""启动登录与窗口尺寸页（UI 4.0 卡片化）；执行窗口及队长统一在左侧编队舱选择。"""

import uuid

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLayout, QLineEdit,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from ..core import config as cfg_mod
from . import theme as T
from .widgets import (
    CollapsibleCard, FlowLayout, ToggleSwitch,
    clear_layout_widgets, field_row, make_badge, set_field_width, update_badge,
)
from .window_size_panel import WindowSizePanel


def target_indices(targets, count, *, apply_limit=False, states=None):
    """与 resolve_targets 同序；编辑时保留勾选集，展示实际目标时应用数量上限。"""
    if not count:
        return []
    if "selected_hwnds" in targets:
        if states is not None:
            selected = set(targets.get("window_handles", targets["selected_hwnds"]))
            return [i for i, state in enumerate(states) if state.hwnd in selected]
        return [i for i in targets.get("multi_indices", []) if 0 <= i < count]
    if targets.get("multi"):
        indices = [i for i in (targets.get("multi_indices") or range(count)) if 0 <= i < count]
        indices = indices or list(range(count))
        limit = targets.get("max_windows", 0)
        return indices[:limit] if apply_limit and limit and limit > 0 else indices
    index = targets.get("single_index", 0)
    return [index if isinstance(index, int) and 0 <= index < count else 0]


class RoleWindowPage(QWidget):
    launch_requested = Signal()
    detect_launcher_requested = Signal()
    refresh_requested = Signal()
    config_changed = Signal(object)

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.states = []
        self._busy = False
        self._stopping = False
        self._interaction_locked = False
        self._launch_expanded = None
        self._calibration_dialog = None
        self.setObjectName("page_role_window")
        T.set_role(self, "v4page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.body_scroll = QScrollArea(self)
        self.body_scroll.setObjectName("cleanScroll")
        self.body_scroll.setWidgetResizable(True)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget(self.body_scroll)
        body.setObjectName("v4PageBody")
        self._body_layout = QVBoxLayout(body)
        self._body_layout.setContentsMargins(16, 14, 16, 16)
        self._body_layout.setSpacing(12)
        self._body_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.body_scroll.setWidget(body)
        root.addWidget(self.body_scroll, 1)

        # 轻量顶部窗口检测状态条
        status_bar = QFrame(body)
        status_bar.setObjectName("infoBanner")
        sb_lay = QHBoxLayout(status_bar)
        sb_lay.setContentsMargins(12, 8, 12, 8)
        sb_lay.setSpacing(8)
        self.window_status = QLabel("检测中…", status_bar)
        self.window_status.setObjectName("infoBannerText")
        self.window_status.setWordWrap(True)
        sb_lay.addWidget(self.window_status, 1)
        self.refresh_button = QPushButton("刷新窗口", status_bar)
        self.refresh_button.setProperty("role", "rowAction")
        self.refresh_button.clicked.connect(self.refresh_requested.emit)
        sb_lay.addWidget(self.refresh_button, 0)
        self._status_bar = status_bar
        self._body_layout.addWidget(status_bar)

        # 卡片 1：游戏窗口尺寸组与分辨率一致性对比表
        self.size_panel = WindowSizePanel(body, cfg)
        self.size_panel.config_changed.connect(self._sizes_changed)
        self._body_layout.addWidget(self.size_panel)

        # 卡片 2：启动器与批量登录（独立可折叠卡片）
        self.launch_summary_badge = make_badge("演练 · 0 档案", "warn")
        self.launch_section = CollapsibleCard(
            "启动器与批量登录", "play", extra_widget=self.launch_summary_badge, parent=body,
        )
        self.launch_summary_badge.setParent(self.launch_section)
        self.launch_section.toggle.clicked.connect(self._remember_launch_expanded)
        self._body_layout.addWidget(self.launch_section)

        self.launch_panel = self.launch_section.content
        launch_layout = QVBoxLayout(self.launch_panel)
        launch_layout.setContentsMargins(14, 12, 14, 12)
        launch_layout.setSpacing(10)

        # 启动器路径与自动检测
        path_host = QWidget(self.launch_panel)
        path_host.setObjectName("cleanHost")
        path_lay = QVBoxLayout(path_host)
        path_lay.setContentsMargins(0, 0, 0, 0)
        path_lay.setSpacing(6)
        self.path = QLineEdit((cfg.get("account_launch") or {}).get("launcher_path", ""), path_host)
        set_field_width(self.path, "path")
        self.path.setPlaceholderText("启动器路径（.exe 或 .lnk）")
        self.path.editingFinished.connect(self.save_path)
        path_lay.addWidget(self.path)
        path_actions = FlowLayout(spacing=6)
        self.browse_button = QPushButton("浏览…", path_host)
        self.browse_button.setProperty("role", "rowAction")
        self.browse_button.clicked.connect(self.browse)
        self.detect_button = QPushButton("自动检测", path_host)
        self.detect_button.setProperty("role", "rowAction")
        self.detect_button.clicked.connect(self.detect_launcher_requested.emit)
        path_actions.addWidget(self.browse_button)
        path_actions.addWidget(self.detect_button)
        path_lay.addLayout(path_actions)
        launch_layout.addWidget(field_row(
            "启动器路径", "指定客户端启动程序，或使用自动检测填充本机常见路径", path_host,
        ))

        # 启动器标定尺寸
        launcher_size_host = QWidget(self.launch_panel)
        launcher_size_host.setObjectName("cleanHost")
        ls_lay = QHBoxLayout(launcher_size_host)
        ls_lay.setContentsMargins(0, 0, 0, 0)
        ls_lay.setSpacing(8)
        self.launcher_size_badge = make_badge("未标定", "neutral")
        self.calibrate_launcher_button = QPushButton("标定启动器", launcher_size_host)
        self.calibrate_launcher_button.setProperty("role", "rowAction")
        self.calibrate_launcher_button.clicked.connect(self.open_launcher_calibration)
        ls_lay.addWidget(self.launcher_size_badge)
        ls_lay.addWidget(self.calibrate_launcher_button)
        launch_layout.addWidget(field_row(
            "启动器标定尺寸",
            "框选「开始游戏」按钮时启动器窗口的宽高，独立于游戏窗口尺寸组",
            launcher_size_host,
        ))

        # 运行模式拨杆
        mode_host = QWidget(self.launch_panel)
        mode_host.setObjectName("cleanHost")
        mode_lay = QHBoxLayout(mode_host)
        mode_lay.setContentsMargins(0, 0, 0, 0)
        mode_lay.setSpacing(8)
        self.launch_mode_badge = make_badge("演练安全态", "warn")
        self.live = ToggleSwitch(not cfg_mod.task_config(cfg, "launch_login").get("dry_run", True), mode_host)
        self.live.setAccessibleName("启动登录实战模式")
        self.live.toggled.connect(self.save_mode)
        mode_lay.addWidget(self.launch_mode_badge)
        mode_lay.addWidget(self.live)
        launch_layout.addWidget(field_row(
            "启动登录运行模式",
            "关闭为演练模式（仅检查不启动）；开启为实战模式（真实启动客户端并登录）",
            mode_host,
            with_divider=False,
        ))

        # 启动与新增操作行
        launch_actions = FlowLayout(spacing=8)
        self.run_button = QPushButton("开始启动登录", self.launch_panel)
        T.set_role(self.run_button, "primary")
        self.run_button.clicked.connect(self.launch_requested.emit)
        self.add_button = QPushButton("+ 新增档案", self.launch_panel)
        self.add_button.setProperty("role", "rowAction")
        self.add_button.clicked.connect(self.add_profile)
        launch_actions.addWidget(self.run_button)
        launch_actions.addWidget(self.add_button)
        launch_layout.addLayout(launch_actions)

        # 状态反馈（契约要求位于 profile_body 之前）
        self.status = QLabel("", self.launch_panel)
        self.status.setObjectName("fieldDesc")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        launch_layout.addWidget(self.status)

        # 批量登录角色档案列表
        self.profile_body = QWidget(self.launch_panel)
        self.profile_body.setObjectName("cleanHost")
        self.profile_rows = QVBoxLayout(self.profile_body)
        self.profile_rows.setContentsMargins(0, 0, 0, 0)
        self.profile_rows.setSpacing(6)
        launch_layout.addWidget(self.profile_body)

        self._body_layout.addStretch(1)
        self._refresh_launch_badges()
        self.render_profiles()
        self._update_launch_section()

    def _refresh_launch_badges(self):
        tc = cfg_mod.task_config(self.cfg, "launch_login")
        size = tc.get("launcher_size")
        if isinstance(size, (list, tuple)) and len(size) == 2 and all(isinstance(v, (int, float)) and v > 0 for v in size):
            update_badge(self.launcher_size_badge, f"{int(size[0])}×{int(size[1])}", "ok")
        else:
            update_badge(self.launcher_size_badge, "未标定", "neutral")
        is_live = not tc.get("dry_run", True)
        update_badge(self.launch_mode_badge, "实战模式" if is_live else "演练安全态", "ok" if is_live else "warn")
        profiles = (self.cfg.get("account_launch") or {}).get("profiles") or []
        update_badge(
            self.launch_summary_badge,
            f"{'实战' if is_live else '演练'} · {len(profiles)} 档案",
            "ok" if is_live else "warn",
        )

    def _sizes_changed(self, cfg):
        self.cfg = cfg
        self.config_changed.emit(cfg)

    def sync_config(self, cfg):
        self.cfg = cfg
        launcher_path = (cfg.get("account_launch") or {}).get("launcher_path", "")
        if not self.path.hasFocus() and self.path.text() != launcher_path:
            self.path.setText(launcher_path)
        self.live.blockSignals(True)
        self.live.setChecked(not cfg_mod.task_config(cfg, "launch_login").get("dry_run", True))
        self.live.blockSignals(False)
        self._refresh_launch_badges()
        self.render_profiles()

    def _remember_launch_expanded(self, expanded):
        self._launch_expanded = expanded

    def _update_launch_section(self):
        expanded = self._busy or (not self.states if self._launch_expanded is None else self._launch_expanded)
        self.launch_section.set_expanded(expanded)
        # 零窗口时先提供启动入口；登录运行时也让停止按钮在页面最上方。
        first = not self.states or self._busy
        current = self._body_layout.indexOf(self.launch_section)
        expected = 0 if first else self._body_layout.indexOf(self.size_panel) + 1
        if current != expected:
            self._body_layout.removeWidget(self.launch_section)
            self._body_layout.insertWidget(
                0 if first else self._body_layout.indexOf(self.size_panel) + 1,
                self.launch_section,
            )

    def update_windows(self, states, error=""):
        self.states = states
        self._update_launch_section()
        if error:
            self.window_status.setText("检测失败：" + error)
            self._status_bar.setProperty("tone", "err")
            self.window_status.setProperty("tone", "err")
        else:
            self.window_status.setText(
                f"已检测到 {len(states)} 个游戏窗口 · 左侧编队舱为唯一选窗与队长入口"
                if states else "未检测到游戏窗口 · 可展开下方卡片配置启动登录"
            )
            self._status_bar.setProperty("tone", "")
            self.window_status.setProperty("tone", "")
        for w in (self._status_bar, self.window_status):
            w.style().unpolish(w)
            w.style().polish(w)
            w.update()

    def _save(self, update):
        try:
            cfg = cfg_mod.load_config()
            update(cfg)
            cfg_mod.save_config(cfg)
        except Exception as exc:
            self.status.setText("保存失败：" + str(exc))
            T.set_tone(self.status, "error")
            return False
        self.cfg = cfg
        self._refresh_launch_badges()
        self.config_changed.emit(cfg)
        return True

    def save_path(self):
        path = self.path.text().strip()
        if path != (self.cfg.get("account_launch") or {}).get("launcher_path", ""):
            self._save(lambda cfg: cfg.setdefault("account_launch", {}).update(launcher_path=path))

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择启动器", self.path.text(), "启动程序 (*.exe *.lnk)")
        if path:
            self.path.setText(path)
            self.save_path()

    def open_launcher_calibration(self):
        if self._busy or self._interaction_locked or self._calibration_dialog is not None:
            return
        # 延迟导入标定对话框，避免主窗口启动时提前拉入 cv2/numpy。
        from .calibration_dialog import CalibrationDialog

        dialog = CalibrationDialog(self, "launch_login", self.cfg)
        self._calibration_dialog = dialog
        dialog.config_changed.connect(self._on_launcher_calibrated)
        try:
            dialog.exec()
        finally:
            self._calibration_dialog = None
            dialog.deleteLater()
            win = self.window()
            if hasattr(win, "_update_strip"):
                win._update_strip()
            else:
                self.set_interaction_locked(False)

    def _on_launcher_calibrated(self, cfg):
        self.cfg = cfg
        self._refresh_launch_badges()
        self.config_changed.emit(cfg)

    def save_mode(self, live):
        def update(cfg):
            task = cfg_mod.task_config(cfg, "launch_login")
            task["dry_run"] = not live
            cfg_mod.set_task_config(cfg, "launch_login", task)
        if not self._save(update):
            self.live.blockSignals(True)
            self.live.setChecked(not live)
            self.live.blockSignals(False)
            self._refresh_launch_badges()

    def render_profiles(self):
        clear_layout_widgets(self.profile_rows)
        profiles = (self.cfg.get("account_launch") or {}).get("profiles") or []
        if not profiles:
            empty = QLabel("暂无批量登录档案，点击「+ 新增档案」添加目标角色名", self.profile_body)
            empty.setObjectName("fieldDesc")
            empty.setWordWrap(True)
            self.profile_rows.addWidget(empty)
            return
        for profile in profiles:
            row_frame = QFrame(self.profile_body)
            row_frame.setObjectName("dailyRow")
            layout = QHBoxLayout(row_frame)
            layout.setContentsMargins(12, 8, 12, 8)
            layout.setSpacing(10)
            name = profile.get("label") or profile.get("expected_role_name") or "未命名档案"
            toggle = ToggleSwitch(profile.get("enabled", True), row_frame)
            toggle.setAccessibleName(f"启用登录档案 {name}")
            toggle.toggled.connect(lambda enabled, pid=profile["id"]: self.set_profile_enabled(pid, enabled))
            layout.addWidget(toggle, 0)
            title = QLabel(name, row_frame)
            title.setObjectName("dailyRowTitle")
            title.setTextFormat(Qt.TextFormat.PlainText)
            title.setWordWrap(True)
            layout.addWidget(title, 1)
            remove = QPushButton("删除", row_frame)
            remove.setProperty("role", "rowDanger")
            remove.clicked.connect(lambda checked=False, pid=profile["id"]: self.delete_profile(pid))
            layout.addWidget(remove, 0)
            self.profile_rows.addWidget(row_frame)

    def set_profile_enabled(self, pid, enabled):
        def update(cfg):
            for profile in cfg["account_launch"]["profiles"]:
                if profile.get("id") == pid:
                    profile["enabled"] = enabled
        self._save(update)

    def add_profile(self):
        name, ok = QInputDialog.getText(self, "新增档案", "目标角色名")
        if not ok or not name.strip():
            return
        def update(cfg):
            cfg.setdefault("account_launch", {}).setdefault("profiles", []).append({
                "id": uuid.uuid4().hex, "label": name.strip(), "enabled": True,
                "expected_role_id": "", "expected_role_name": name.strip(),
            })
        if self._save(update):
            self.render_profiles()

    def delete_profile(self, pid):
        def update(cfg):
            launch = cfg.setdefault("account_launch", {})
            launch["profiles"] = [p for p in launch.get("profiles", []) if p.get("id") != pid]
        if self._save(update):
            self.render_profiles()

    def set_running(self, busy, stopping=False):
        self._busy = busy
        self._stopping = stopping
        self.set_interaction_locked(self._interaction_locked)
        self.run_button.setText("停止中…" if stopping else "停止" if busy else "开始启动登录")
        self._update_launch_section()

    def set_interaction_locked(self, locked):
        self._interaction_locked = locked
        for widget in (
            self.path, self.browse_button, self.detect_button,
            self.calibrate_launcher_button, self.profile_body,
            self.add_button, self.live,
        ):
            widget.setEnabled(not locked and not self._busy)
        if getattr(self.window(), "_detecting_launcher", False):
            self.detect_button.setEnabled(False)
        self.run_button.setEnabled(not self._stopping if self._busy else not locked)
        self.launch_section.toggle.setEnabled(not self._busy)
