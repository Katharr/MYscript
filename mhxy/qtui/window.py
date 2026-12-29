"""Qt 主窗口及小型线程桥；检测和启动结果只通过 signal 回到 UI。"""

import copy
from dataclasses import replace
import threading

from PySide6.QtCore import QObject, QSettings, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
    QStatusBar,
)

from . import theme as T
from ..core import config as cfg_mod
from .role_strip import RoleStrip, WindowState
from .role_window_page import RoleWindowPage
from .window_selection import WindowSelection
from .log_panel import LogPanel
from .log_workspace import LogWorkspace
from .window_tools import WindowTools
from .icons import line_icon, svg_icon, svg_pixmap
from .widgets import ModeSegment, TaskNavItem, clear_layout_widgets, make_badge


class _Bridge(QObject):
    windows_ready = Signal(object, str)
    launch_ready = Signal(bool, object)
    launcher_ready = Signal(object, str)
    window_action_ready = Signal(str, object, str)


def scan_windows(cfg):
    """后台只读快照；不唤窗、截图或 OCR，最小化不视作消失。"""
    from ..core import accounts, window as win_mod

    win_mod.set_game_process(cfg.get("window_process") or win_mod.DEFAULT_GAME_PROCESS_SPEC)
    accounts.set_game_dir(cfg.get("game_dir"))
    accounts.set_launcher_path((cfg.get("account_launch") or {}).get("launcher_path"))
    wins = win_mod.locate_all(cfg.get("window_title", "梦幻西游"),
                              cfg.get("window_offset", [0, 0]), include_minimized=True)
    labels = accounts.sync_window_labels(wins)
    states = []
    for index, win in enumerate(wins):
        fallback = accounts.fallback_label(index)
        label = labels[index] if index < len(labels) and labels[index] else fallback
        hwnd = int(win._win._hWnd)
        try:
            minimized = bool(win._win.isMinimized)
            rect = win.rect() if not minimized else None
            valid = minimized or rect is not None
            status = ("ready" if label != fallback else "pending") if valid else "failed"
        except Exception:
            minimized, status = False, "failed"
        size = None
        if status != "failed":
            try:
                size = win.normal_size() if minimized else tuple(rect[2:4]) if rect else None
            except Exception:
                pass  # 尺寸暂不可读不影响窗口存在或角色身份。
        states.append(WindowState(hwnd, label, status, minimized, size))
    return states


def run_window_action(cfg, action):
    """显式窗口操作；普通定时扫描仍只读身份缓存。"""
    from ..core import accounts, window as win_mod

    win_mod.set_game_process(cfg.get("window_process") or win_mod.DEFAULT_GAME_PROCESS_SPEC)
    title, offset = cfg.get("window_title", "梦幻西游"), cfg.get("window_offset", [0, 0])
    if action == "close":
        return win_mod.close_all(title, offset)
    if action == "restore_size":
        from ..core import calib_profiles as calib
        targets = cfg.get("targets") or {}
        base = calib.active_size(cfg)
        if not targets.get("window_handles") or not base:
            raise ValueError("未选择目标窗口或未记录基准尺寸")
        return win_mod.restore_targets_size(title, offset, targets, base)
    if action != "wake":
        raise ValueError("未知窗口操作")
    accounts.set_game_dir(cfg.get("game_dir"))
    accounts.set_launcher_path((cfg.get("account_launch") or {}).get("launcher_path"))

    def identify(win):
        # 切过角色的窗口需两次一致观察才更新身份；首次识别后第二次会命中缓存。
        accounts.labels_for([win])
        accounts.labels_for([win])

    total, woken = win_mod.wake_all_to_front(title, offset, on_woken=identify)
    states = scan_windows(cfg)
    return total, woken, sum(s.status == "ready" for s in states), accounts.ocr_status()


class MainWindow(QMainWindow):
    TASK_NAV = (
        ("daily", "日常一条龙"),
        ("treasure_map", "宝图"),
        ("escort", "运镖"),
        ("secret_realm", "秘境降妖"),
        ("dungeon", "刷副本"),
        ("sniper", "秒装备"),
        ("experience", "经验链"),
        ("freeclick", "自由点击"),
        ("general", "队伍与背包"),
    )
    SYS_NAV = (
        ("role_window", "启动登录与窗口尺寸"),
        ("calibration", "标定中心"),
        ("settings", "系统设置与配置包"),
        ("about", "关于"),
    )
    NAV = TASK_NAV + SYS_NAV
    TASK_SUBS = {
        "daily": "串联自动执行",
        "treasure_map": "领图挖宝",
        "escort": "押镖收益",
        "secret_realm": "单人闯关",
        "dungeon": "组队副本",
        "sniper": "商城监控",
        "experience": "核价挂机",
        "freeclick": "自定义连点",
        "general": "快捷工具箱",
    }
    PAGE_DESCS = {
        "role_window": "游戏窗口尺寸组恢复与客户端批量启动登录",
        "calibration": "通用标定继承、活动专属覆盖与整窗检测管理",
        "settings": "识别置信度、输入后端、急停热键、拟人化节奏与配置包迁移",
        "about": "版本信息、快捷键与安全护栏说明",
    }
    SINGLE_TASK_KEYS = frozenset({
        "treasure_map", "escort", "secret_realm", "dungeon", "sniper", "experience",
    })
    RUNNABLE_KEYS = frozenset({
        "daily", "treasure_map", "escort", "secret_realm",
        "dungeon", "sniper", "experience", "freeclick", "general",
    })

    def __init__(self, settings: QSettings | None = None):
        super().__init__()
        # 此存储仅包含界面布局信息，任务配置仍由 core.config 管理。
        self._settings = settings if settings is not None else QSettings("MHXY", "QtUI")
        self.pages: dict[str, QWidget] = {}
        self.nav_buttons: dict[str, QWidget] = {}
        self.task_nav_items: dict[str, TaskNavItem] = {}
        self.sys_nav_buttons: dict[str, QPushButton] = {}
        self.current_page: str | None = None
        self.cfg = cfg_mod.load_config()
        T.apply_theme(QApplication.instance(), self._settings.value("window/v3Appearance", "light"))
        self.window_states = []
        self.selection = WindowSelection()
        self._role_runs = []
        self._missing_captain_notified = False
        self._window_scan_error = ""
        self._windows_observed = False
        self._closed = False
        self._scanning = False
        self._detecting_launcher = False
        self._launching = False
        self._syncing_config = False
        self._window_action = ""
        self._window_action_message = ""
        self._window_action_level = "info"
        self._rescan_after_action = False
        self._hotkey_down = False
        self._last_cmd_state = None
        self._last_nav_icon_state = None
        self._last_selection_sync = None
        self._last_pump_sig = None
        self.runner = None
        self._runtime = None
        self.float_log = None
        self.bridge = _Bridge(self)
        self.bridge.windows_ready.connect(self._apply_windows, Qt.ConnectionType.QueuedConnection)
        self.bridge.launch_ready.connect(self._launch_result, Qt.ConnectionType.QueuedConnection)
        self.bridge.launcher_ready.connect(self._launcher_result, Qt.ConnectionType.QueuedConnection)
        self.bridge.window_action_ready.connect(self._window_action_result, Qt.ConnectionType.QueuedConnection)
        self.setWindowTitle("梦幻小助手")
        self.resize(*T.WINDOW_SIZE)
        self.setMinimumSize(*T.MIN_WINDOW_SIZE)

        shell = QWidget(self)
        shell.setObjectName("shell")
        layout = QHBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setCentralWidget(shell)

        # ---- 列 1：常驻角色编队与基础设施舱 ----
        self.fleet_rail = QFrame(shell)
        self.fleet_rail.setObjectName("fleetRail")
        self.fleet_rail.setFixedWidth(T.FLEET_WIDTH)
        fr_lay = QVBoxLayout(self.fleet_rail)
        fr_lay.setContentsMargins(0, 0, 0, 0)
        fr_lay.setSpacing(0)

        brand_bar = QFrame(self.fleet_rail)
        brand_bar.setObjectName("brandBar")
        brand_bar.setFixedHeight(T.CMD_BAR_HEIGHT)
        bl = QHBoxLayout(brand_bar)
        bl.setContentsMargins(12, 0, 10, 0)
        bl.setSpacing(7)
        self.logo_box = QLabel("梦", brand_bar)
        self.logo_box.setObjectName("logoBox")
        self.logo_box.setFixedSize(26, 26)
        self.logo_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.brand_lbl = QLabel("梦幻小助手", brand_bar)
        self.brand_lbl.setObjectName("brandLbl")
        self.brand_lbl.setProperty("role", "brand")
        self.float_button = QPushButton("悬浮条", brand_bar)
        T.set_role(self.float_button, "ghost")
        self.float_button.setToolTip("收起为桌面悬浮信息条")
        self.float_button.clicked.connect(self.collapse_to_float)
        bl.addWidget(self.logo_box)
        bl.addWidget(self.brand_lbl)
        bl.addStretch()
        bl.addWidget(self.float_button)
        fr_lay.addWidget(brand_bar)

        fleet_body = QWidget(self.fleet_rail)
        fb_lay = QVBoxLayout(fleet_body)
        fb_lay.setContentsMargins(10, 10, 10, 8)
        fb_lay.setSpacing(6)

        selection_actions = QHBoxLayout()
        selection_actions.setSpacing(2)
        self.selection_count = QLabel("已选 0 / 0", fleet_body)
        self.selection_count.setObjectName("selectionCount")
        selection_actions.addWidget(self.selection_count, 1)
        self.select_all_button = QPushButton("全选", fleet_body)
        self.clear_selection_button = QPushButton("清空", fleet_body)
        self.select_all_button.clicked.connect(lambda: self._change_selection("all"))
        self.clear_selection_button.clicked.connect(lambda: self._change_selection("clear"))
        T.set_role(self.select_all_button, "link")
        T.set_role(self.clear_selection_button, "link")
        selection_actions.addWidget(self.select_all_button)
        selection_actions.addWidget(self.clear_selection_button)
        fb_lay.addLayout(selection_actions)

        self.role_strip = RoleStrip(fleet_body)
        self.role_strip.selection_toggled.connect(self._toggle_window)
        self.role_strip.captain_requested.connect(self._select_captain)
        fb_lay.addWidget(self.role_strip, 1)

        self.window_tools = WindowTools(fleet_body, compact=True, show_login=True)
        self._connect_window_tools(self.window_tools)
        self.window_tools.login_requested.connect(lambda: self.show_page("role_window"))
        fb_lay.addWidget(self.window_tools)
        fr_lay.addWidget(fleet_body, 1)

        sys_box = QFrame(self.fleet_rail)
        sys_box.setObjectName("sysBox")
        sb_lay = QVBoxLayout(sys_box)
        sb_lay.setContentsMargins(10, 8, 10, 8)
        sb_lay.setSpacing(3)
        self.sys_hdr = QLabel("配置与基础设施", sys_box)
        self.sys_hdr.setObjectName("sysHdr")
        sb_lay.addWidget(self.sys_hdr)
        self._sys_group = QButtonGroup(self)
        self._sys_group.setExclusive(True)
        for key, title in self.SYS_NAV:
            button = QPushButton(title, sys_box)
            T.set_role(button, "sysNav")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, page_key=key: self.show_page(page_key))
            self._sys_group.addButton(button)
            self.sys_nav_buttons[key] = button
            self.nav_buttons[key] = button
            sb_lay.addWidget(button)

        self.theme_toggle_button = QPushButton(sys_box)
        self.theme_toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_toggle_button.setMinimumHeight(28)
        self.theme_toggle_button.clicked.connect(self.toggle_theme)
        sb_lay.addWidget(self.theme_toggle_button)
        fr_lay.addWidget(sys_box)
        layout.addWidget(self.fleet_rail)

        # ---- 列 2：醒目纵向作战任务列表 ----
        self.task_rail = QFrame(shell)
        self.task_rail.setObjectName("taskRail")
        self.task_rail.setFixedWidth(T.TASK_RAIL_WIDTH)
        tr_lay = QVBoxLayout(self.task_rail)
        tr_lay.setContentsMargins(8, 10, 8, 10)
        tr_lay.setSpacing(4)
        self.task_rail_hdr = QLabel("作战任务与工具", self.task_rail)
        self.task_rail_hdr.setObjectName("taskRailHdr")
        tr_lay.addWidget(self.task_rail_hdr)

        task_scroll = QScrollArea(self.task_rail)
        task_scroll.setWidgetResizable(True)
        task_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        task_scroll.setObjectName("cleanScroll")
        task_host = QWidget(task_scroll)
        task_host.setObjectName("cleanHost")
        tl = QVBoxLayout(task_host)
        tl.setContentsMargins(0, 2, 2, 0)
        tl.setSpacing(4)
        for key, title in self.TASK_NAV:
            if key in ("treasure_map", "freeclick"):
                sep = QFrame(task_host)
                sep.setFixedHeight(1)
                sep.setObjectName("navSep")
                tl.addSpacing(2)
                tl.addWidget(sep)
                tl.addSpacing(2)
            item = TaskNavItem(key, title, self.TASK_SUBS.get(key, ""), task_host)
            item.clicked.connect(self.show_page)
            self.task_nav_items[key] = item
            self.nav_buttons[key] = item
            tl.addWidget(item)
        tl.addStretch(1)
        task_scroll.setWidget(task_host)
        tr_lay.addWidget(task_scroll, 1)
        layout.addWidget(self.task_rail)

        # ---- 列 3：主工作区（置顶一体化运行控制栏 + 页面堆栈）----
        workspace = QWidget(shell)
        workspace.setObjectName("workspace")
        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(0)

        self.cmd_bar = QFrame(workspace)
        self.cmd_bar.setObjectName("cmdBar")
        self.cmd_bar.setFixedHeight(T.CMD_BAR_HEIGHT)
        cb_lay = QHBoxLayout(self.cmd_bar)
        cb_lay.setContentsMargins(16, 0, 14, 0)
        cb_lay.setSpacing(10)

        self.cmd_icon = QLabel(self.cmd_bar)
        self.cmd_icon.setFixedSize(32, 32)
        self.cmd_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cb_lay.addWidget(self.cmd_icon)

        title_stack = QVBoxLayout()
        title_stack.setContentsMargins(0, 0, 0, 0)
        title_stack.setSpacing(2)
        title_top = QHBoxLayout()
        title_top.setContentsMargins(0, 0, 0, 0)
        title_top.setSpacing(8)
        self.cmd_title = QLabel("", self.cmd_bar)
        self.cmd_title.setObjectName("cmdTitle")
        self.cmd_title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.cmd_badge_host = QHBoxLayout()
        self.cmd_badge_host.setContentsMargins(0, 0, 0, 0)
        self.cmd_badge_host.setSpacing(4)
        title_top.addWidget(self.cmd_title)
        title_top.addLayout(self.cmd_badge_host)
        title_top.addStretch()
        self.cmd_reason = QLabel("", self.cmd_bar)
        self.cmd_reason.setObjectName("cmdReason")
        self.cmd_reason.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        title_stack.addStretch()
        title_stack.addLayout(title_top)
        title_stack.addWidget(self.cmd_reason)
        title_stack.addStretch()
        cb_lay.addLayout(title_stack, 1)

        self.breadcrumb = QLabel("角色与窗口", self.cmd_bar)
        self.breadcrumb.hide()

        self.cmd_mode_seg = ModeSegment(compact=True, parent=self.cmd_bar)
        self.cmd_mode_seg.btn_dry.setToolTip("演练模式：只截屏匹配识别，不发送任何真实键鼠输入")
        self.cmd_mode_seg.btn_live.setToolTip("实战模式：真实点击操作游戏窗口")
        self.cmd_mode_seg.mode_changed.connect(self._set_current_task_dry)
        cb_lay.addWidget(self.cmd_mode_seg)

        self.cmd_daily_note = QLabel("沿用子任务模式", self.cmd_bar)
        self.cmd_daily_note.setObjectName("cmdDailyNote")
        self.cmd_daily_note.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        cb_lay.addWidget(self.cmd_daily_note)

        self.cmd_action_btn = QPushButton(self.cmd_bar)
        self.cmd_action_btn.setObjectName("cmdActionBtn")
        self.cmd_action_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cmd_action_btn.setMinimumHeight(36)
        self.cmd_action_btn.clicked.connect(self._on_cmd_action)
        cb_lay.addWidget(self.cmd_action_btn)

        self.log_button = QPushButton("日志", self.cmd_bar)
        self.log_button.setCheckable(True)
        self.log_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.log_button.clicked.connect(self.toggle_log)
        T.set_role(self.log_button, "toolbar")
        cb_lay.addWidget(self.log_button)
        workspace_layout.addWidget(self.cmd_bar)

        self.stack = QStackedWidget(workspace)
        self.stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        workspace_layout.addWidget(self.stack, 1)

        # ---- 列 4：全高可折叠右侧日志抽屉 ----
        self.log_panel = LogPanel(shell, collapsed=False, sidebar=True)
        self.log_panel.message_added.connect(self._float_message)
        self.log_stop_button = QPushButton("停止任务", self.log_panel)
        T.set_role(self.log_stop_button, "danger")
        self.log_stop_button.clicked.connect(self.stop_all_tasks)
        self.log_panel.layout().addWidget(self.log_stop_button)

        self.log_workspace = LogWorkspace(workspace, self.log_panel, self._settings, shell)
        self.log_workspace.bind_toolbar(self.cmd_bar, self.log_button)
        layout.addWidget(self.log_workspace, 1)

        status = QStatusBar(workspace)
        self._left_status = status
        workspace_layout.addWidget(status)
        status.setSizeGripEnabled(True)
        status.showMessage("就绪")
        self._page_status = QLabel(self)
        self._page_status.setProperty("role", "muted")
        status.addPermanentWidget(self._page_status)

        T.events().changed.connect(self._refresh_chrome_styles)
        geometry = self._settings.value("window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        self._fit_work_area()
        self._refresh_chrome_styles()
        self.show_page("role_window")
        self.scan_timer = QTimer(self)
        self.scan_timer.setInterval(1500)
        self.scan_timer.timeout.connect(self.refresh_windows)
        self.scan_timer.start()
        self.runtime_timer = QTimer(self)
        self.runtime_timer.setInterval(250)
        self.runtime_timer.timeout.connect(self._pump_launch)
        self.runtime_timer.start()
        # 窗口先显示，再开始后台检测；零窗口和检测慢都不改变启动入口。
        QTimer.singleShot(0, self.refresh_windows)

    def statusBar(self):
        return self._left_status

    def _fit_work_area(self, screen=None):
        """高缩放或小屏幕下，最小尺寸也不能超过实际可用逻辑空间。"""
        screen = screen or self.screen()
        area = screen.availableGeometry()
        frame_width = max(0, self.frameGeometry().width() - self.width())
        frame_height = max(0, self.frameGeometry().height() - self.height())
        if QApplication.platformName() == "offscreen":
            frame_width = frame_height = 0
        width, height = max(1, area.width() - frame_width), max(1, area.height() - frame_height)
        self.setMinimumSize(min(T.MIN_WINDOW_SIZE[0], width), min(T.MIN_WINDOW_SIZE[1], height))
        self.resize(min(self.width(), width), min(self.height(), height))

    def showEvent(self, event):
        super().showEvent(event)
        if not getattr(self, "_screen_connected", False) and self.windowHandle():
            self.windowHandle().screenChanged.connect(self._fit_work_area)
            self._screen_connected = True
        self._fit_work_area()

    def _create_page(self, key: str, title: str) -> QWidget:
        if key == "settings":
            from .settings_page import SettingsPage

            page = SettingsPage(self.stack)
            page.config_changed.connect(self._settings_changed)
            page.bundle_imported.connect(self._config_changed)
            page.set_interaction_locked(self._selection_locked())
            return page
        if key == "about":
            from .about_page import AboutPage

            return AboutPage(self.stack)
        if key == "calibration":
            from .calibration_page import CalibrationPage

            page = CalibrationPage(parent=self.stack)
            page.config_changed.connect(self._config_changed)
            page.manage_sizes_requested.connect(self.show_window_sizes)
            return page
        if key == "role_window":
            page = RoleWindowPage(self.cfg, self.stack)
            page.config_changed.connect(self._config_changed)
            page.refresh_requested.connect(self.refresh_windows)
            page.launch_requested.connect(self.toggle_launch)
            page.detect_launcher_requested.connect(self.detect_launcher)
            page.size_panel.restore_requested.connect(self.restore_selected_size)
            page.size_panel.editing_changed.connect(self._update_strip)
            return page
        if key == "daily":
            from .daily_page import DailyPage

            page = DailyPage(parent=self.stack)
            self._manage_task_page(page)
            page.config_changed.connect(self._config_changed)
            return page
        if key == "freeclick":
            from .freeclick_page import FreeClickPage

            page = FreeClickPage(parent=self.stack)
            self._manage_task_page(page)
            page.config_changed.connect(self._config_changed)
            page.update_windows(self.window_states)
            return page
        if key == "general":
            from .inventory_panel import InventoryPanel

            page = InventoryPanel(parent=self.stack)
            self._manage_task_page(page)
            page.config_changed.connect(self._config_changed)
            page.update_windows(self.window_states)
            return page
        if key == "dungeon":
            from .dungeon_page import DungeonPage

            page = DungeonPage(parent=self.stack)
            self._manage_task_page(page)
            page.config_changed.connect(self._config_changed)
            page.update_windows(self.window_states)
            return page
        if key in ("sniper", "treasure_map", "escort", "secret_realm", "experience"):
            if key == "sniper":
                from .sniper_page import SniperPage as page_cls
            elif key == "treasure_map":
                from .treasure_map_page import TreasureMapPage as page_cls
            elif key == "escort":
                from .escort_page import EscortPage as page_cls
            elif key == "secret_realm":
                from .secret_realm_page import SecretRealmPage as page_cls
            else:
                from .experience_page import ExperiencePage as page_cls
            page = page_cls(parent=self.stack)
            self._manage_task_page(page)
            page.config_changed.connect(self._config_changed)
            page.update_windows(self.window_states)
            return page
        page = QWidget(self.stack)
        page.setObjectName(f"page_{key}")
        page.setProperty("role", "page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(T.SPACE_LG, T.SPACE_LG, T.SPACE_LG, T.SPACE_LG)
        layout.setSpacing(T.SPACE_MD)
        heading = QLabel(title, page)
        heading.setProperty("role", "heading")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        state = QLabel("待迁移", page)
        state.setProperty("role", "muted")
        layout.addWidget(state)
        layout.addStretch()
        return page

    def show_page(self, key: str) -> None:
        titles = dict(self.NAV)
        if key == "tasks":
            key = "treasure_map"
        if key in self.RUNNABLE_KEYS and self._task_tabs_locked() and key != self.current_page:
            return
        if key not in titles:
            raise KeyError(f"未知页面: {key}")
        if key == self.current_page and key in self.pages:
            return
        if key not in self.pages:
            page = self._create_page(key, titles[key])
            self.stack.addWidget(page)
            self.pages[key] = page
        self.stack.setCurrentWidget(self.pages[key])
        self.current_page = key
        is_sys = key in self.sys_nav_buttons
        if is_sys:
            self.sys_nav_buttons[key].setChecked(True)
        else:
            self._sys_group.setExclusive(False)
            for btn in self.sys_nav_buttons.values():
                btn.setChecked(False)
            self._sys_group.setExclusive(True)
        self.breadcrumb.setText(titles[key])
        self._refresh_nav_icons()
        self._page_status.setText(titles[key])
        self._update_strip()
        self.log_workspace.set_page(self.pages[key])

    def _refresh_nav_icons(self):
        active_sys = next((k for k, b in self.sys_nav_buttons.items() if b.isChecked()), None)
        state = (active_sys, T.current_appearance())
        if state == self._last_nav_icon_state:
            return
        self._last_nav_icon_state = state
        p = T.current_palette()
        for key, button in self.sys_nav_buttons.items():
            button.setIcon(svg_icon(key, p["ACCENT"] if key == active_sys else p["TEXT_DIM"], 15))

    def _refresh_chrome_styles(self):
        p = T.current_palette()
        is_dark = T.current_appearance() == "dark"
        self.float_button.setIcon(svg_icon("float_win", p["TEXT_DIM"], 14))
        self.theme_toggle_button.setText("切换浅色" if is_dark else "切换暗色")
        self.theme_toggle_button.setIcon(svg_icon("sun" if is_dark else "moon", p["TEXT_DIM"], 14))
        self._last_nav_icon_state = None
        self._refresh_nav_icons()
        self._last_cmd_state = None
        self._last_pump_sig = None
        if self.current_page is not None:
            self._refresh_task_rail(self._selection_locked())
            self._refresh_cmd_bar(self._selection_locked())

    def toggle_theme(self):
        next_theme = "light" if T.current_appearance() == "dark" else "dark"
        self._settings.setValue("window/v3Appearance", next_theme)
        T.apply_theme(QApplication.instance(), next_theme)
        settings_page = self.pages.get("settings")
        if settings_page is not None and hasattr(settings_page, "appearance"):
            idx = settings_page.appearance.findData(next_theme)
            if idx >= 0:
                settings_page.appearance.blockSignals(True)
                settings_page.appearance.setCurrentIndex(idx)
                settings_page.appearance.blockSignals(False)

    def _task_tabs_locked(self):
        return any(page._start_pending or page._runtime_running() for page in self._task_pages())

    def _running_task_info(self):
        for key, page in self.pages.items():
            if key in self.RUNNABLE_KEYS and (page._start_pending or page._runtime_running()):
                return key, dict(self.NAV).get(key, key)
        if self._launching or self._runner_running():
            return "role_window", "启动登录"
        return None, ""

    def _set_cmd_action_tone(self, tone: str) -> None:
        if self.cmd_action_btn.property("cmdTone") != tone:
            self.cmd_action_btn.setProperty("cmdTone", tone)
            self.cmd_action_btn.style().unpolish(self.cmd_action_btn)
            self.cmd_action_btn.style().polish(self.cmd_action_btn)
            self.cmd_action_btn.update()

    def _effective_task_namespace(self, key: str) -> str:
        if key == "general":
            return "organize_bag"
        if key == "dungeon":
            return cfg_mod.selected_dungeon_name(self.cfg) or "dungeon"
        return key

    def _task_is_dry(self, key: str) -> bool:
        page = self.pages.get(key)
        if page is not None and hasattr(page, "is_dry_run"):
            return bool(page.is_dry_run())
        namespace = self._effective_task_namespace(key)
        return cfg_mod.task_dry_run(self.cfg, namespace)

    def _daily_summary_counts(self):
        daily_page = self.pages.get("daily")
        if daily_page is not None and hasattr(daily_page, "daily_counts"):
            counts = daily_page.daily_counts()
            if counts is not None:
                return counts
        tasks_cfg = self.cfg.get("tasks") if isinstance(self.cfg, dict) else None
        daily_cfg = tasks_cfg.get("daily") if isinstance(tasks_cfg, dict) else None
        raw_steps = (daily_cfg.get("steps") if isinstance(daily_cfg, dict) and "steps" in daily_cfg
                     else cfg_mod.DEFAULT_CONFIG["tasks"]["daily"].get("steps"))
        steps = cfg_mod.normalize_daily_steps(raw_steps)
        exec_n = skip_n = 0
        for step in steps:
            if not step["enabled"]:
                continue
            namespace = self._effective_task_namespace(step["task"])
            if cfg_mod.task_dry_run(self.cfg, namespace):
                skip_n += 1
            else:
                exec_n += 1
        return exec_n, skip_n, 0

    def _page_missing_calibration(self, key: str) -> int:
        page = self.pages.get(key)
        if page is None or not hasattr(page, "calibration_readiness"):
            return 0
        info = page.calibration_readiness()
        if info is None:
            return 0
        missing, _ok = info
        return max(0, int(missing or 0))

    def _on_page_readiness_changed(self):
        self._last_cmd_state = None
        self._update_strip()

    def _task_readiness(self, key: str, sel_cnt: int, has_error: bool, cap_in: bool):
        if has_error:
            return False, "检测失败", "err", "窗口检测失败，请刷新后重试。"
        if sel_cnt == 0:
            return False, "未选角色", "err", "尚未勾选执行角色窗口，请在左侧编队中至少勾选 1 个角色。"
        if key == "dungeon":
            if not cap_in:
                return False, "队长未参战", "err", "全局队长未包含在本次勾选的执行角色中。"
            tc = cfg_mod.task_config(self.cfg, self._effective_task_namespace("dungeon"))
            if not tc.get("skip_team", False) and sel_cnt < 2:
                return (
                    False,
                    "需≥2角色",
                    "err",
                    "参战窗口不足：自动组队刷副本至少需勾选 2 个角色（或开启「已组队」跳过组队握手）。",
                )
        return True, "就绪可运行", "ok", ""

    def _refresh_task_rail(self, locked: bool):
        p = T.current_palette()
        theme = T.current_appearance()
        sel_cnt = len(self.selection.selected)
        has_error = bool(self._window_scan_error)
        cap_in = self.selection.captain in self.selection.selected if self.selection.captain is not None else False
        running_key, _ = self._running_task_info()
        for key, _title in self.TASK_NAV:
            item = self.task_nav_items[key]
            if key == running_key:
                sub, tone = "运行中", "live"
            elif key == "daily":
                ex, sk, miss = self._daily_summary_counts()
                if not sel_cnt or has_error:
                    sub, tone = f"实跑 {ex} · 跳过 {sk}", "err"
                elif miss > 0:
                    sub, tone = f"实跑 {ex} · 缺 {miss}", "warn"
                else:
                    sub = f"实跑 {ex} · 跳过 {sk}"
                    tone = "live" if ex > 0 else "warn"
            else:
                ok, badge, rt, _ = self._task_readiness(key, sel_cnt, has_error, cap_in)
                if not ok:
                    sub, tone = badge, rt
                else:
                    is_dry = self._task_is_dry(key)
                    missing = self._page_missing_calibration(key)
                    if missing > 0:
                        sub = f"{'演练' if is_dry else '实战'} · 缺标定"
                        tone = "warn"
                    else:
                        sub = "演练安全态" if is_dry else "实战就绪"
                        tone = "warn" if is_dry else "live"
            item.update_view(self.current_page == key, sub, tone, locked, p, theme)

    def _refresh_cmd_bar(self, locked: bool):
        key = self.current_page
        if key is None:
            return
        p = T.current_palette()
        theme = T.current_appearance()
        titles = dict(self.NAV)
        cur_title = titles.get(key, key)
        running_key, running_title = self._running_task_info()
        running = running_key is not None
        is_runnable = key in self.RUNNABLE_KEYS
        sel_cnt = len(self.selection.selected)
        has_error = bool(self._window_scan_error)
        cap_in = self.selection.captain in self.selection.selected if self.selection.captain is not None else False

        if is_runnable:
            if key == "daily":
                ex, sk, miss = self._daily_summary_counts()
                is_dry = ex == 0
                ok, badge, tone, reason = self._task_readiness(key, sel_cnt, has_error, cap_in)
                if ok:
                    reason = f"已选 {sel_cnt} 号 · 将实战 {ex} 项 · 演练跳过 {sk} 项"
                    if miss > 0:
                        badge, tone = f"缺少 {miss} 项条件", "warn"
                        reason += f" · 缺少条件 {miss} 项"
            else:
                is_dry = self._task_is_dry(key)
                ok, badge, tone, reason = self._task_readiness(key, sel_cnt, has_error, cap_in)
                if ok:
                    missing = self._page_missing_calibration(key)
                    scope = "整理背包 · " if key == "general" else ""
                    mode_desc = "仅识别不发送真实输入" if is_dry else "真实操作游戏窗口"
                    if missing > 0:
                        badge, tone = f"缺少 {missing} 项标定", "warn"
                        reason = f"{scope}缺少 {missing} 项必要标定 · 当前为{'演练' if is_dry else '实战'}模式（{mode_desc}）"
                    else:
                        reason = f"{scope}已锁定 {sel_cnt} 个执行角色 · {mode_desc}"
        else:
            is_dry, ok, badge, tone = True, True, "", "neutral"
            reason = self.PAGE_DESCS.get(key, "")

        hotkey = self.cfg.get("hotkey_stop", "ctrl+alt+F12")
        state_key = (key, cur_title, is_runnable, running, running_title, is_dry, ok, badge, tone, reason, theme, locked, sel_cnt, hotkey)
        if state_key == self._last_cmd_state:
            return
        self._last_cmd_state = state_key

        clear_layout_widgets(self.cmd_badge_host)
        ink, fill = T.TASK_ICON_TONES[theme].get(key, (p["ACCENT"], p["ACCENT_SOFT"]))
        self.cmd_icon.setPixmap(svg_pixmap(key, ink, 17))
        self.cmd_icon.setStyleSheet(f"background:{fill}; border-radius:8px;")
        self.cmd_title.setText(cur_title)

        if is_runnable:
            if running:
                bg, bd = p["CMD_RUN_BG"], p["CMD_RUN_BD"]
                self.cmd_badge_host.addWidget(make_badge("● 运行锁定中", "err", p))
                self.cmd_reason.setText(f"正在执行【{running_title}】· 急停热键 {hotkey}")
            else:
                bg, bd = (p["CMD_DRY_BG"], p["CMD_DRY_BD"]) if is_dry else (p["CMD_LIVE_BG"], p["CMD_LIVE_BD"])
                self.cmd_badge_host.addWidget(make_badge(badge, tone, p))
                self.cmd_reason.setText(reason)
            self.cmd_bar.setStyleSheet(f"QFrame#cmdBar {{ background:{bg}; border-bottom:1.5px solid {bd}; }}")

            self.cmd_mode_seg.setVisible(key != "daily")
            self.cmd_daily_note.setVisible(key == "daily")
            if key != "daily":
                self.cmd_mode_seg.update_state(is_dry, p, enabled=not running and not locked)

            self.cmd_action_btn.setVisible(True)
            can_start = ok and not locked
            if running:
                self.cmd_action_btn.setEnabled(True)
                self.cmd_action_btn.setText(f"紧急停止 ({hotkey})")
                self.cmd_action_btn.setIcon(svg_icon("stop", "#FFFFFF", 14))
                self._set_cmd_action_tone("stop")
            elif key == "daily":
                self.cmd_action_btn.setEnabled(can_start)
                self.cmd_action_btn.setText(f"开始一条龙 ({sel_cnt}号)")
                self.cmd_action_btn.setIcon(svg_icon("play", p["ON_ACCENT"] if can_start else p["TEXT_SUBTLE"], 14))
                self._set_cmd_action_tone("primary" if can_start else "disabled")
            elif is_dry:
                self.cmd_action_btn.setEnabled(can_start)
                label = "演练背包 · 整理背包" if key == "general" else f"演练自检 · {cur_title}"
                self.cmd_action_btn.setText(label)
                self.cmd_action_btn.setIcon(svg_icon("eye", "#FFFFFF" if can_start else p["TEXT_SUBTLE"], 14))
                self._set_cmd_action_tone("dry" if can_start else "disabled")
            else:
                self.cmd_action_btn.setEnabled(can_start)
                label = "实战背包 · 整理背包" if key == "general" else f"实战运行 · {cur_title}"
                self.cmd_action_btn.setText(label)
                self.cmd_action_btn.setIcon(svg_icon("play", "#FFFFFF" if can_start else p["TEXT_SUBTLE"], 14))
                self._set_cmd_action_tone("live" if can_start else "disabled")
        else:
            self.cmd_bar.setStyleSheet(f"QFrame#cmdBar {{ background:{p['BG_CARD']}; border-bottom:1px solid {p['DIVIDER']}; }}")
            self.cmd_reason.setText(reason)
            self.cmd_mode_seg.setVisible(False)
            self.cmd_daily_note.setVisible(False)
            self.cmd_action_btn.setVisible(running)
            if running:
                self.cmd_action_btn.setEnabled(True)
                self.cmd_action_btn.setText(f"紧急停止 ({hotkey})")
                self.cmd_action_btn.setIcon(svg_icon("stop", "#FFFFFF", 14))
                self._set_cmd_action_tone("stop")

    def _set_current_task_dry(self, is_dry: bool):
        key = self.current_page
        if key not in self.RUNNABLE_KEYS or key == "daily" or self._selection_locked():
            return
        page = self.pages.get(key)
        if page is not None and hasattr(page, "set_dry_run"):
            page.set_dry_run(is_dry)
        self._last_cmd_state = None
        self._update_strip()

    def _on_cmd_action(self):
        running_key, _ = self._running_task_info()
        if running_key is not None:
            self.stop_all_tasks()
            return
        key = self.current_page
        page = self.pages.get(key)
        if page is not None and key in self.RUNNABLE_KEYS and hasattr(page, "toggle_run"):
            page.toggle_run()
            self._last_cmd_state = None
            self._last_selection_sync = None
            self._last_pump_sig = None
            self._update_strip()

    def toggle_log(self):
        workspace = self.log_workspace
        visible = workspace.overlay_open if workspace.overlay_mode else workspace.expanded
        (workspace.close_log if visible else workspace.open_log)()

    @property
    def role_page(self) -> RoleWindowPage:
        return self.pages["role_window"]

    def show_window_sizes(self):
        self.show_page("role_window")
        self.role_page.body_scroll.ensureWidgetVisible(self.role_page.size_panel)
        self.role_page.size_panel.restore_button.setFocus()

    def _settings_changed(self, cfg):
        self._settings.setValue("window/v3Appearance", cfg.get("appearance", "light"))
        self._config_changed(cfg)

    def _config_changed(self, cfg):
        if self._syncing_config:
            return
        self._syncing_config = True
        try:
            self.selection.write(cfg)
            self.cfg = cfg
            self.role_page.sync_config(copy.deepcopy(cfg))
            calibration = self.pages.get("calibration")
            if calibration is not None:
                calibration.cfg = copy.deepcopy(cfg)
                calibration.refresh_config()
            app = QApplication.instance()
            if app.property("appearance") != self._settings.value("window/v3Appearance", "light"):
                T.apply_theme(app, self._settings.value("window/v3Appearance", "light"))
            self._last_cmd_state = None
            self._last_selection_sync = None
            self._last_pump_sig = None
            for page in self._task_pages():
                if (not page._start_pending and not page._runtime_running()
                        and not getattr(page, "_capturing", False) and getattr(page, "_editor", None) is None):
                    page.cfg = copy.deepcopy(cfg)
                    if hasattr(page, "update_windows"):
                        page.update_windows(self.window_states, self._window_scan_error)
                    if hasattr(page, "refresh_config"):
                        page.refresh_config()
            self._update_strip()
        finally:
            self._syncing_config = False

    def _calibration_running(self):
        return (bool(self._window_action) or self._launching or self._runner_running()
                or any(page._start_pending or page._runtime_running() for page in self._task_pages()))

    def _connect_window_tools(self, tools):
        tools.wake_requested.connect(self.wake_game_windows)
        tools.close_requested.connect(self.close_game_windows)
        tools.update_state(self._window_action, self._window_action_message, self._window_action_level)

    def _show_window_action(self, message, level="info", *, action=""):
        self._window_action_message, self._window_action_level = message, level
        action = action or self._window_action
        text = "" if action == "restore_size" else message
        self.window_tools.update_state(self._window_action, text, level)
        if action == "restore_size":
            self.role_page.size_panel.set_status(message, level)
        self.statusBar().showMessage(message)

    def _window_editor_open(self):
        return (self.role_page.size_panel._editing
                or any(getattr(page, "_capturing", False) or getattr(page, "_editor", None) is not None
                       or getattr(page, "_calibration_dialog", None) is not None for page in self.pages.values()))

    def restore_selected_size(self):
        from ..core import calib_profiles as calib
        if self._closed or self._window_action:
            return
        panel = self.role_page.size_panel
        if self._selection_locked():
            panel.set_status("请先停止任务或关闭编辑窗口，再恢复尺寸。", "warn")
            return
        if self._window_scan_error:
            panel.set_status("窗口检测失败，请刷新后重试。", "warn")
            return
        if not calib.active_size(self.cfg):
            panel.set_status("请先记录窗口尺寸或完成一次标定。", "warn")
            return
        try:
            draft = self.selection.snapshot(copy.deepcopy(self.cfg))
        except ValueError as exc:
            panel.set_status(str(exc), "warn")
            return
        self._start_window_action("restore_size", draft)

    def wake_game_windows(self):
        from ..core.runtime import get_runtime

        if self._closed or self._window_action:
            return
        if self._calibration_running() or get_runtime().any_running():
            self._show_window_action("请先停止任务，再唤出并识别角色名。", "warn")
            return
        if self._window_editor_open():
            self._show_window_action("请先关闭编辑或标定窗口。", "warn")
            return
        self._start_window_action("wake")

    def close_game_windows(self):
        if self._closed or self._window_action:
            return
        if self._window_editor_open():
            self._show_window_action("请先关闭编辑或标定窗口。", "warn")
            return
        dialog = QMessageBox(QMessageBox.Icon.Warning, "关闭所有游戏窗口",
                             "将强制结束全部游戏进程，未保存的进度会丢失；正在运行的任务会先停止。",
                             QMessageBox.StandardButton.NoButton, self)
        confirm = dialog.addButton("确认关闭", QMessageBox.ButtonRole.DestructiveRole)
        T.set_role(confirm, "danger")
        cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        accepted = dialog.clickedButton() is confirm
        dialog.deleteLater()
        if accepted and not self._closed:
            self._start_window_action("close")

    def _start_window_action(self, action, cfg=None):
        from ..core import calib_profiles as calib
        cfg = copy.deepcopy(self.cfg if cfg is None else cfg)
        self._window_action_size = calib.active_size(cfg)
        self._window_action_handles = list(cfg.get("targets", {}).get("window_handles", []))
        self._window_action = action
        self._show_window_action({"wake": "正在唤出窗口并识别角色名…", "close": "正在关闭游戏窗口…",
                                  "restore_size": "正在恢复选中窗口尺寸…"}[action])
        self._update_strip()
        if action == "close":
            self.stop_all_tasks()
        bridge = self.bridge

        def work():
            try:
                result, error = run_window_action(cfg, action), ""
            except Exception as exc:
                result, error = None, str(exc)
            try:
                bridge.window_action_ready.emit(action, result, error)
            except RuntimeError:
                pass

        threading.Thread(target=work, name="mhxy-window-" + action, daemon=True).start()

    @Slot(str, object, str)
    def _window_action_result(self, action, result, error):
        if self._closed:
            return
        self._window_action = ""
        level = "info"
        if error:
            message, level = "窗口操作失败：" + error, "error"
        elif action == "wake":
            total, woken, identified, ocr = result
            message = f"检测到 {total} 个窗口 · 已唤出 {woken} 个 · 角色名已确认 {identified} 个"
            if woken < total or identified < total:
                level = "warn"
            if total and identified < total and ocr.startswith("unavailable:"):
                message += "；角色名识别不可用：" + ocr.partition(":")[2].strip()
        elif action == "restore_size":
            ok, total, actual = result
            size = self._window_action_size
            target = f"{size[0]}×{size[1]}"
            message = f"已恢复 {ok}/{total} 个窗口至 {target}"
            actual_by_handle = dict(zip(self._window_action_handles, actual))
            self.window_states = [replace(s, size=tuple(actual_by_handle[s.hwnd]) if actual_by_handle[s.hwnd] else None)
                                  if s.hwnd in actual_by_handle else s for s in self.window_states]
            if not total:
                message, level = "目标窗口已变化，请刷新并重新选择。", "warn"
            elif ok < total:
                level = "warn"
                valid = [s for s in actual if s]
                if (len(valid) == total
                        and any(abs(valid[0][i] - size[i]) > 4 for i in (0, 1))
                        and all(abs(s[0] - valid[0][0]) <= 4 and abs(s[1] - valid[0][1]) <= 4 for s in valid)):
                    message += f"；实际尺寸 {valid[0][0]}×{valid[0][1]}，目标尺寸可能受客户端比例限制，请检查后重新标定。"
                else:
                    message += "；部分窗口调整失败，请检查窗口状态或运行权限。"
        else:
            total, killed = result
            message = f"已关闭 {killed}/{total} 个游戏进程" if total else "未检测到游戏进程"
            if killed < total:
                message += "；部分进程未退出，请检查运行权限后重试。"
                level = "warn"
        self._update_strip()
        self._show_window_action(message, level, action=action)
        self.log_panel.append(message, level, "窗口管理")
        if self._scanning:
            self._rescan_after_action = True
        else:
            self.refresh_windows()

    def _activity_pages(self):
        return [page for key, page in self.pages.items()
                if key in self.SINGLE_TASK_KEYS or key in ("freeclick", "general")]

    def _task_pages(self):
        return [page for key, page in self.pages.items()
                if key in self.RUNNABLE_KEYS]

    def _manage_task_page(self, page):
        # 独立页面仍可使用原日志面板；嵌入主窗口时只显示一个全局抽屉。
        page.start_requested.connect(lambda: self._task_starting(page))
        if hasattr(page, "readiness_changed"):
            page.readiness_changed.connect(self._on_page_readiness_changed)
        page.log_consumption_paused = True
        page.log_panel.hide()
        page.log_panel.message_added.connect(self.log_panel.append)

    def _pump_task_logs(self):
        from ..core.runtime import get_runtime

        pages = self._task_pages()
        runtime = self._runtime or get_runtime()
        for event in runtime.drain_logs(64):
            source_runner, _level, msg, _source = event
            self.log_panel.append_event(event)
            if source_runner is self.runner:
                self.role_page.status.setText(msg)
                self.statusBar().showMessage(msg)
        for page in pages:
            if not page._visible:
                continue
            if page.runner is not None:
                if page._start_pending or page._runtime_running():
                    page._set_status(page._status_key())
                elif not page._terminal_rendered:
                    page._terminal_rendered = True
                    page._set_status(page._status_key())
                    page.start_button.setEnabled(True)
                    page.stop_button.setEnabled(False)

    def collapse_to_float(self):
        if self._closed:
            return
        if self.float_log is None:
            from .float_log import FloatLogWindow

            self.float_log = FloatLogWindow(self.cfg.get("float_log"))
            self.float_log.restore_requested.connect(self.restore_from_float)
            self.float_log.stop_requested.connect(self.stop_all_tasks)
        self._update_float_state()
        self.float_log.show()
        self.hide()

    def restore_from_float(self):
        floating, self.float_log = self.float_log, None
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if floating is not None:
            preferences = floating.preferences()
            floating.dispose()
            self._save_float_preferences(preferences)

    def _save_float_preferences(self, preferences):
        try:
            cfg = cfg_mod.load_config()
            cfg.setdefault("float_log", {}).update(preferences)
            cfg_mod.save_config(cfg)
            self.cfg["float_log"] = cfg["float_log"]
        except (OSError, cfg_mod.ConfigWriteRejected) as exc:
            self.log_panel.append(f"悬浮条偏好未保存：{exc}", "error", "界面")

    def _float_message(self, message, level, source):
        if self.float_log is not None:
            self.float_log.append(message, level, source)

    def _update_float_state(self):
        if self.float_log is None:
            return
        from ..core.runtime import get_runtime

        phase, label, _ = (self._runtime or get_runtime()).state()
        # start 线程尚未登记或返回时，悬浮条也应能取消启动。
        pending = next((p for p in self._task_pages() if p._start_pending), None)
        if pending is not None:
            phase, label = pending._status_key(), pending.page_title
        elif self._launching:
            phase = "stopping" if self._launch_cancel.is_set() else "running"
            label = "启动登录"
        self.float_log.update_state(phase, label)

    def _selection_locked(self):
        from ..core.runtime import get_runtime
        return self._calibration_running() or get_runtime().any_running() or self._window_editor_open()

    def prepare_task_config(self, cfg, task_name):
        if self._selection_locked():
            raise ValueError("已有任务运行或停止中，请等待结束")
        draft = self.selection.snapshot(copy.deepcopy(cfg))
        if self._needs_captain(draft, task_name) and self.selection.captain not in self.selection.selected:
            raise ValueError("请将顶部队长角色选入本次执行窗口")
        return draft

    @staticmethod
    def _needs_captain(cfg, task_name):
        from ..tasks import get_task
        task = get_task(task_name)
        if task_name == "daily":
            return any(s.get("enabled", True) and s.get("task") == "dungeon"
                       for s in cfg_mod.task_config(cfg, "daily").get("steps", []))
        return task_name == "dungeon" or bool(task and getattr(task, "is_dungeon", False))

    def _task_starting(self, page):
        if page.runner is not None:
            self._role_runs.append(page.runner)
            self._role_runs = self._role_runs[-16:]
        self._last_pump_sig = None
        if self.runtime_timer.interval() != 60:
            self.runtime_timer.setInterval(60)
        self._update_strip()

    def _toggle_window(self, hwnd):
        self._change_selection("toggle", hwnd)

    def _select_captain(self, hwnd):
        self._change_selection("captain", hwnd)

    def _change_selection(self, action, hwnd=None):
        if self._selection_locked() or (hwnd is not None and hwnd not in self.selection.order):
            self._update_strip()
            return
        previous = copy.deepcopy(self.selection)
        if action == "all":
            self.selection.selected = set(self.selection.order)
        elif action == "clear":
            self.selection.selected.clear()
        elif action == "toggle":
            self.selection.selected.symmetric_difference_update({hwnd})
        elif action == "captain":
            self.selection.captain = hwnd
        try:
            draft = cfg_mod.load_config()
            self.selection.write(draft)
            cfg_mod.save_config(draft)
        except Exception as exc:
            self.selection = previous
            self.log_panel.append("窗口选择保存失败：" + str(exc), "error", "界面")
            self._update_strip()
            return
        self._config_changed(draft)

    def _window_activities(self):
        activities = {}
        for runner in self._role_runs:
            handles = runner.cfg.get("targets", {}).get("window_handles", [])
            reported = getattr(runner, "window_activities", lambda: {})()
            pending = any(p.runner is runner and p._start_pending for p in self._task_pages())
            running = runner.is_running() or pending
            stopping = runner.stop_event.is_set() and running
            for h in handles:
                if reported.get(h, ("", ""))[0] in {"已完成", "执行异常", "部分完成"}:
                    value = reported[h]
                elif stopping:
                    value = ("停止中…", "warning")
                elif running:
                    value = reported.get(h, ("等待执行…", "warning"))
                else:
                    outcome = runner.outcome
                    value = {"completed": ("已完成", "success"), "stopped": ("已停止", ""),
                             "failed": ("执行异常", "error"), "timeout": ("已超时", "warning"),
                             "partial": ("部分完成", "warning")}.get(outcome, ("启动失败", "error"))
                activities[h] = value
        return activities

    def _update_strip(self, error=None):
        error = self._window_scan_error if error is None else error
        locked = self._selection_locked()
        changed = self.selection.reconcile(self.window_states, self.cfg, locked=locked, observed=self._windows_observed)
        team_running = any((p._start_pending or p._runtime_running())
                           and self._needs_captain(p.cfg, p.task_name) for p in self._task_pages())
        if (team_running and self.selection.captain is not None
                and self.selection.captain not in self.selection.order and not self._missing_captain_notified):
            self._missing_captain_notified = True
            self.stop_all_tasks()
            self.log_panel.append("队长窗口已消失，任务已请求停止；退出后重新指定队长。", "warn", "窗口")
        if not locked:
            self._missing_captain_notified = False
        if changed:
            self.log_panel.append("队长窗口已变化，已重新指定左侧队长。", "warn", "窗口")
        from ..core import calib_profiles as calib
        targets_raw = self.cfg.get("targets") if isinstance(self.cfg, dict) else None
        sel_sync = (
            id(self.cfg),
            tuple(self.selection.order),
            frozenset(self.selection.selected),
            self.selection.captain,
            self.selection.initialized,
            tuple(targets_raw.get("selected_hwnds", ())) if isinstance(targets_raw, dict) and "selected_hwnds" in targets_raw else None,
            targets_raw.get("captain_hwnd") if isinstance(targets_raw, dict) else None,
        )
        if sel_sync != self._last_selection_sync:
            self.selection.write(self.cfg)
            targets_after = self.cfg.get("targets") if isinstance(self.cfg, dict) else None
            self._last_selection_sync = (
                id(self.cfg),
                tuple(self.selection.order),
                frozenset(self.selection.selected),
                self.selection.captain,
                self.selection.initialized,
                tuple(targets_after.get("selected_hwnds", ())) if isinstance(targets_after, dict) and "selected_hwnds" in targets_after else None,
                targets_after.get("captain_hwnd") if isinstance(targets_after, dict) else None,
            )
        selected = [i for i, h in enumerate(self.selection.order) if h in self.selection.selected]
        captain = self.selection.order.index(self.selection.captain) if self.selection.captain in self.selection.order else None
        activities = self._window_activities()
        self.role_strip.update_windows(self.window_states, selected, captain, error,
                                       activities=activities, locked=locked,
                                       target_size=calib.active_size(self.cfg))
        self.selection_count.setText(f"已选 {len(selected)} / {len(self.window_states)}")
        task_active = self._task_tabs_locked()
        self.log_stop_button.setEnabled(task_active or self._launching or self._runner_running())
        self.select_all_button.setEnabled(not locked and bool(self.window_states))
        self.clear_selection_button.setEnabled(not locked and bool(selected))
        self.role_page.size_panel.set_context(self.cfg, self.window_states, self.selection.selected,
                                              locked=locked, error=error)
        self.role_page.set_interaction_locked(locked)
        settings = self.pages.get("settings")
        if settings is not None:
            settings.set_interaction_locked(locked)
        for page in self._task_pages():
            T.set_tone(page.mode_label, "warning" if page.mode_label.text() == "实战" else "")
            if not page._start_pending and not page._runtime_running():
                page.start_button.setEnabled(not locked and bool(selected) and not error)
                page.start_button.setToolTip("" if selected else "请在左侧选择目标窗口")
        self._refresh_task_rail(locked)
        self._refresh_cmd_bar(locked)
        running_key, _ = self._running_task_info()
        self._last_pump_sig = (locked, running_key, tuple(sorted(activities.items())))

    def refresh_windows(self):
        if self._closed or self._scanning:
            return
        self._scanning = True
        cfg, bridge = copy.deepcopy(self.cfg), self.bridge

        def work():
            try:
                states, error = scan_windows(cfg), ""
            except Exception as exc:
                states, error = [], str(exc)
            try:
                bridge.windows_ready.emit(states, error)
            except RuntimeError:
                pass  # 窗口已关闭，不等待后台系统枚举。

        threading.Thread(target=work, daemon=True).start()

    @Slot(object, str)
    def _apply_windows(self, states, error):
        if self._closed:
            return
        self._scanning = False
        self._window_scan_error = error
        if not error:
            self._windows_observed = True
        self.window_states = ([replace(state, status="failed") for state in self.window_states]
                              if error else states)
        self._update_strip(error)
        self.role_page.update_windows(self.window_states, error)
        for page in self._activity_pages():
            if not page._start_pending and not page._runtime_running():
                page.cfg = copy.deepcopy(self.cfg)
            page.update_windows(self.window_states, error)
        daily = self.pages.get("daily")
        if daily is not None and hasattr(daily, "update_windows"):
            if not daily._start_pending and not daily._runtime_running():
                daily.cfg = copy.deepcopy(self.cfg)
            daily.update_windows(self.window_states, error)
        if self._rescan_after_action:
            self._rescan_after_action = False
            self.refresh_windows()

    def detect_launcher(self):
        if self._closed or self._detecting_launcher:
            return
        self._detecting_launcher = True
        self.role_page.detect_button.setEnabled(False)
        bridge = self.bridge

        def work():
            try:
                from ..core import launcher
                paths, error = launcher.discover_candidates(), ""
            except Exception as exc:
                paths, error = [], str(exc)
            try:
                bridge.launcher_ready.emit(paths, error)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()

    @Slot(object, str)
    def _launcher_result(self, paths, error):
        if self._closed:
            return
        self._detecting_launcher = False
        self.role_page.detect_button.setEnabled(not self._launching and not self._runner_running())
        if error or not paths:
            self.role_page.status.setText("启动器检测失败：" + (error or "未发现启动器"))
            return
        self.role_page.path.setText(paths[0])
        self.role_page.save_path()

    def _runner_running(self):
        return self._runtime is not None and self._runtime.is_running(self.runner)

    def toggle_launch(self):
        if self._closed:
            return
        if self._window_action:
            self.role_page.status.setText("请等待窗口操作完成。")
            return
        if self._launching or self._runner_running():
            self.stop_all_tasks()
            return
        if self._selection_locked():
            self.role_page.status.setText("请先停止任务或关闭编辑窗口。")
            return
        # 这里只构造已有 runner；耗时的 preflight/start 全部放在线程里。
        from ..core.runtime import get_runtime
        from ..tasks.launch_login import LaunchLoginTask

        self.role_page.save_path()
        self.cfg = cfg_mod.load_config()
        self._runtime = get_runtime()
        self.runner = self._runtime.create_runner(LaunchLoginTask(), self.cfg)
        self._launching = True
        self._last_pump_sig = None
        if self.runtime_timer.interval() != 60:
            self.runtime_timer.setInterval(60)
        self.role_page.set_running(True)
        self.role_page.status.setText("启动检查中…")
        runner, runtime, bridge = self.runner, self._runtime, self.bridge
        # 独立取消标记覆盖线程尚未开始的停止请求。
        cancel = self._launch_cancel = threading.Event()

        def work():
            if cancel.is_set():
                ok, problems = False, ["启动已取消"]
            else:
                ok, problems = runtime.start(runner)
            if cancel.is_set():
                runtime.stop(runner)
            try:
                bridge.launch_ready.emit(ok, problems)
            except RuntimeError:
                runtime.stop(runner)

        threading.Thread(target=work, daemon=True).start()

    @Slot(bool, object)
    def _launch_result(self, ok, problems):
        if self._closed:
            return
        self._launching = False
        if not ok:
            self.role_page.set_running(False)
            self.role_page.status.setText("无法启动：" + "；".join(problems))
            self.runner = None
        else:
            self.role_page.status.setText("启动登录运行中")
        self.refresh_windows()

    def stop_all_tasks(self):
        from ..core.runtime import get_runtime

        for page in self._task_pages():
            page.stop()
        if self._runtime is not None:
            if hasattr(self, "_launch_cancel"):
                self._launch_cancel.set()
            self._runtime.stop(self.runner)
            if self.runner is not None:
                self.role_page.set_running(True, stopping=True)
        (self._runtime or get_runtime()).stop_all()
        self._update_float_state()

    def _pump_launch(self):
        if self._closed:
            return
        active_pages = [page for page in self._task_pages()
                        if page._start_pending or page._runtime_running()]
        launch_active = self._launching or self._runner_running()
        has_work = bool(launch_active or active_pages or self.runner is not None)
        target_interval = 60 if (has_work or self.float_log is not None) else 250
        if self.runtime_timer.interval() != target_interval:
            self.runtime_timer.setInterval(target_interval)

        if launch_active or active_pages:
            # 沿用原 GUI 的热键解析与 core 的只读急停判据，不引入 Tk 窗口。
            from .shortcuts import _parse_stop_hotkey
            from ..core.emergency import get_cursor, in_failsafe_corner, vk_down
            cfg = self.cfg
            try:
                cx, cy = get_cursor()
            except Exception:
                cx, cy = None, None
            corner = in_failsafe_corner(cx, cy, cfg.get("failsafe_corner", "top_right"))
            mods, key = _parse_stop_hotkey(cfg.get("hotkey_stop", "ctrl+alt+F12"))
            down = key is not None and all(vk_down(mod) for mod in mods) and vk_down(key)
            if corner or (down and not self._hotkey_down):
                self.stop_all_tasks()
            if launch_active and self._launch_cancel.is_set():
                self._runtime.stop(self.runner)
            self._hotkey_down = down
        else:
            self._hotkey_down = False
        if has_work or self._runtime is not None:
            self._pump_task_logs()
        if self.float_log is not None:
            self._update_float_state()
        running_key, _ = self._running_task_info()
        locked = self._selection_locked()
        pump_sig = (locked, running_key, tuple(sorted(self._window_activities().items())))
        if pump_sig != self._last_pump_sig:
            self._update_strip()
        if self._runtime is None or self.runner is None:
            return
        if not self._launching and not self._runner_running():
            outcome = self.runner.outcome
            names = {"completed": "已完成", "stopped": "已停止", "failed": "失败",
                     "timeout": "超时", "partial": "部分完成"}
            self.role_page.status.setText("启动登录：" + names.get(outcome, outcome))
            self.role_page.set_running(False)
            self.runner = None
            self.refresh_windows()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._closed = True
        self.scan_timer.stop()
        self.runtime_timer.stop()
        self.stop_all_tasks()
        if self.float_log is not None:
            floating, self.float_log = self.float_log, None
            self._save_float_preferences(floating.preferences())
            floating.dispose()
        for page in self.pages.values():
            page.close()
        self._settings.setValue("window/geometry", self.saveGeometry())
        self.log_workspace.save_settings()
        super().closeEvent(event)
