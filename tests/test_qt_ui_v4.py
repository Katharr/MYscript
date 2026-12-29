"""UI 4.0（A+B 融合版）双主题、自绘控件与四段式工作台回归测试。"""

import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from mhxy.core import config as C
from mhxy.qtui import icons, theme as T, widgets as W
from mhxy.qtui.main import get_application


def _contrast(first, second):
    def luminance(value):
        color = QColor(value)
        channels = [color.redF(), color.greenF(), color.blueF()]
        linear = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in channels]
        return sum(x * weight for x, weight in zip(linear, (0.2126, 0.7152, 0.0722)))

    lo, hi = sorted((luminance(first), luminance(second)))
    return (hi + 0.05) / (lo + 0.05)


class UiV4ThemeAndWidgetsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = get_application(["ui-v4-tests", "-platform", "offscreen"])

    def setUp(self):
        self.addCleanup(T.apply_theme, self.app, "light")

    def track(self, widget):
        self.addCleanup(widget.deleteLater)
        self.addCleanup(widget.close)
        return widget

    def test_dual_theme_palettes_expose_v4_tokens_and_meet_contrast(self):
        required_keys = {
            "BG", "SIDEBAR", "SURFACE", "INPUT", "BORDER", "DIVIDER", "TEXT", "TEXT_DIM",
            "ACCENT", "ON_ACCENT", "BUTTON_HOVER", "SELECTION", "DISABLED", "DISABLED_BG",
            "SUCCESS", "WARNING", "ERROR", "AUX_SURFACE", "ROLE_SELECTED", "ROLE_BORDER",
            "BG_APP", "BG_RAIL", "BG_SUB", "BG_CARD", "BG_CHIP", "BG_HOVER", "BORDER_HOVER",
            "TEXT_SUBTLE", "ACCENT_HOVER", "ACCENT_SOFT", "ACCENT_BORDER",
            "OK_BG", "OK_FG", "OK_BD", "OK_DOT", "OK_SOLID",
            "WARN_BG", "WARN_FG", "WARN_BD", "WARN_DOT", "WARN_SOLID",
            "ERR_BG", "ERR_FG", "ERR_BD", "ERR_DOT", "ERR_SOLID",
            "CMD_DRY_BG", "CMD_DRY_BD", "CMD_LIVE_BG", "CMD_LIVE_BD", "CMD_RUN_BG", "CMD_RUN_BD",
            "SW_OFF", "CAP_BG", "CAP_FG", "CAP_BD", "SCROLL_THUMB",
        }
        expected_tasks = {
            "daily", "treasure_map", "escort", "secret_realm",
            "dungeon", "sniper", "experience", "freeclick", "general",
        }
        for name in ("light", "dark"):
            pal = T.PALETTES[name]
            self.assertTrue(required_keys.issubset(pal.keys()), f"{name} 缺少令牌: {required_keys - set(pal)}")
            self.assertTrue(expected_tasks.issubset(T.TASK_ICON_TONES[name].keys()))
            for fg in ("TEXT", "TEXT_DIM", "SUCCESS", "WARNING", "ERROR"):
                for bg in ("SURFACE", "INPUT"):
                    self.assertGreaterEqual(_contrast(pal[fg], pal[bg]), 4.5, (name, fg, bg))
            for fg in ("WARN_SOLID", "OK_SOLID", "ERR_SOLID"):
                self.assertGreaterEqual(_contrast("#FFFFFF", pal[fg]), 4.5, (name, fg))
            for bg in ("BG_CARD", "BG_RAIL", "BG_SUB", "BG_CHIP"):
                self.assertGreaterEqual(_contrast(pal["TEXT_SUBTLE"], pal[bg]), 4.5, (name, "TEXT_SUBTLE", bg))
            self.assertGreaterEqual(_contrast(pal["DISABLED"], pal["DISABLED_BG"]), 4.5, (name, "DISABLED"))
            self.assertGreaterEqual(_contrast(pal["ON_ACCENT"], pal["ACCENT"]), 4.5, name)
            self.assertGreaterEqual(_contrast(pal["ACCENT"], pal["SURFACE"]), 3.0, name)
        T.apply_theme(self.app, "dark")
        self.assertEqual(T.current_palette()["BG_APP"], "#0B0F17")
        T.apply_theme(self.app, "light")
        self.assertEqual(T.current_palette()["BG_APP"], "#EEF2F6")

    def test_svg_icons_render_antialiased_2x_pixmaps_for_all_v4_names(self):
        for name in (
            "daily", "treasure_map", "escort", "secret_realm", "dungeon", "sniper",
            "experience", "freeclick", "general", "tools", "box", "users",
            "role_window", "calibration", "settings", "about",
            "play", "stop", "eye", "terminal", "float_win", "sun", "moon", "copy",
        ):
            pm = icons.svg_pixmap(name, "#2563EB", 16)
            self.assertIsInstance(pm, QPixmap)
            self.assertFalse(pm.isNull(), name)
            self.assertEqual(pm.devicePixelRatio(), 2.0)

    def test_toggle_switch_status_dot_badge_checkbox_and_card_work(self):
        sw = self.track(W.ToggleSwitch(False))
        self.assertEqual(sw.sizeHint().width(), 36)
        self.assertEqual(sw.sizeHint().height(), 20)
        sw.click()
        self.assertTrue(sw.isChecked())
        sw.repaint()

        dot = self.track(W.StatusDot(8, "#10B981"))
        dot.set_color("#EF4444")
        dot.repaint()

        badge = self.track(W.make_badge("就绪可运行", "ok"))
        self.assertEqual(badge.text(), "就绪可运行")
        self.assertEqual(badge.property("role"), "badge")
        self.assertEqual(badge.property("badgeTone"), "ok")
        W.update_badge(badge, "缺少标定", "warn")
        self.assertEqual(badge.text(), "缺少标定")
        self.assertEqual(badge.property("badgeTone"), "warn")

        chk = self.track(W.RoleCheckBox(False))
        chk.set_state(True, T.current_palette())
        chk.repaint()

        card = self.track(W.Card("参数分组", "settings", extra_widget=badge))
        self.assertEqual(card.objectName(), "protoCard")
        row = W.field_row("开关项", "说明文字", sw)
        self.assertEqual(row.objectName(), "fieldRow")
        self.assertEqual(row.title_label.objectName(), "fieldTitle")
        self.assertEqual(row.desc_label.objectName(), "fieldDesc")
        self.assertIs(row.title_label.buddy(), sw)
        card.body.addWidget(row)
        table = W.CheckTable(["检查项", "来源", "状态"], card)
        self.assertEqual(table.objectName(), "checkTable")
        table.set_rows([["活动列表区", W.make_badge("通用标定", "neutral"), W.make_badge("已继承", "ok")]])
        self.assertEqual(table.rowCount(), 1)
        card.body.addWidget(table)
        card.show()
        T.apply_theme(self.app, "dark")
        T.apply_theme(self.app, "light")
        self.app.processEvents()

    def test_mode_segment_emits_only_on_change_and_respects_disabled_state(self):
        seg = self.track(W.ModeSegment(compact=True))
        spy = QSignalSpy(seg.mode_changed)
        seg.update_state(True, T.current_palette(), enabled=True)
        seg.btn_dry.click()
        self.assertEqual(spy.count(), 0)
        seg.btn_live.click()
        self.assertEqual(spy.count(), 1)
        self.assertEqual(spy.at(0), [False])

        seg.update_state(False, T.current_palette(), enabled=False)
        seg.btn_dry.click()
        self.assertEqual(spy.count(), 1)

    def test_task_nav_item_supports_click_keyboard_and_checked_state(self):
        item = self.track(W.TaskNavItem("treasure_map", "宝图", "演练安全态"))
        spy = QSignalSpy(item.clicked)
        item.update_view(True, "实战就绪", "live", False, T.current_palette(), "light")
        self.assertTrue(item.isChecked())
        self.assertEqual(item.sub_lbl.text(), "实战就绪")
        item.show()
        QTest.mouseClick(item, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
        QTest.keyClick(item, Qt.Key.Key_Return)
        self.assertEqual(spy.count(), 2)
        self.assertEqual(spy.at(0), ["treasure_map"])

        item.update_view(False, "演练安全态", "warn", True, T.current_palette(), "dark")
        self.assertFalse(item.isEnabled())
        self.assertFalse(item.isChecked())

    def test_clear_layout_widgets_hides_and_detaches_immediately(self):
        host = self.track(QWidget())
        lay = QVBoxLayout(host)
        child = QLabel("旧内容", host)
        lay.addWidget(child)
        host.show()
        self.app.processEvents()
        self.assertTrue(child.isVisible())
        W.clear_layout_widgets(lay)
        self.assertEqual(lay.count(), 0)
        self.assertFalse(child.isVisible())
        self.assertIsNone(child.parent())

    def test_qss_scopes_border_none_without_stripping_input_borders(self):
        qss = self.app.styleSheet()
        self.assertIn("QFrame#fleetRail", qss)
        self.assertIn("QFrame#taskRail", qss)
        self.assertIn("QFrame#cmdBar", qss)
        self.assertIn("QFrame#protoCard", qss)
        self.assertIn("QFrame#dailyRow", qss)
        self.assertIn("QTableWidget#checkTable", qss)
        self.assertIn('QLabel[role="badge"]', qss)
        self.assertIn('QWidget[role="v4page"]', qss)
        self.assertNotIn("QFrame { border: none", qss)

    def test_task_page_v4_cards_hides_legacy_bottom_controls(self):
        from mhxy.qtui.task_page import TaskPage

        class _V4TaskPage(TaskPage):
            TASK_NAME = "escort"
            TITLE = "运镖"
            USE_V4_CARDS = True

        page = self.track(_V4TaskPage(cfg=copy.deepcopy(C.DEFAULT_CONFIG)))
        page.show()
        self.app.processEvents()
        self.assertEqual(page.property("role"), "v4page")
        self.assertEqual(page.body.objectName(), "v4PageBody")
        self.assertFalse(page.start_button.isVisible())
        self.assertFalse(page.stop_button.isVisible())
        self.assertFalse(page.mode_label.isVisible())
        self.assertFalse(page.title_label.isVisible())
        self.assertTrue(page.body_scroll.isVisible())

    def test_sniper_real_config_roundtrip_preserves_live_mode_and_count(self):
        from mhxy.qtui.sniper_page import SniperPage

        with tempfile.TemporaryDirectory(prefix="mhxy_sniper_rt_") as tmp:
            cfg_path = Path(tmp) / "config.json"
            bak_dir = Path(tmp) / "backups"
            with patch.object(C, "CONFIG_PATH", cfg_path), \
                 patch.object(C, "CONFIG_BACKUP_DIR", bak_dir), \
                 patch.object(C, "_CONFIG_CACHE", (None, None)):
                initial = copy.deepcopy(C.DEFAULT_CONFIG)
                initial["tasks"]["sniper"]["templates"]["sniper_product"] = "templates/prod.png"
                C.save_config(initial, force=True)
                page = self.track(SniperPage())
                page.set_dry_run(False)
                page.target_count.setValue(4)
                page.target_count.editingFinished.emit()
                page._clear_template_item("sniper_product")
                reloaded = C.load_config()
                self.assertFalse(reloaded["tasks"]["sniper"]["dry_run"])
                self.assertEqual(reloaded["tasks"]["sniper"]["target_count"], 4)
                self.assertIsNone(reloaded["tasks"]["sniper"]["templates"]["sniper_product"])


class UiV4RoleFleetAndWindowToolsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = get_application(["ui-v4-tests", "-platform", "offscreen"])

    def track(self, widget):
        self.addCleanup(widget.deleteLater)
        self.addCleanup(widget.close)
        return widget

    def test_vertical_role_fleet_shows_size_mismatch_and_exclusive_captain(self):
        from mhxy.qtui.role_strip import RoleStrip, WindowState

        strip = self.track(RoleStrip())
        strip.resize(216, 400)
        strip.show()
        states = [
            WindowState(201, "清风望月 · 89大唐", "ready", False, (1024, 768)),
            WindowState(202, "云舟渡水 · 69方寸", "pending", True, (960, 720)),
        ]
        strip.update_windows(states, selected=[0], captain=0, target_size=(1024, 768))
        self.app.processEvents()

        c1, c2 = strip.items[201], strip.items[202]
        # 纵向排列：第二张卡在第一张卡下方
        self.assertGreater(c2.y(), c1.y())
        self.assertEqual(strip.horizontalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        # 分辨率一致性告警
        self.assertEqual(c1.size_label.text(), "1024×768")
        self.assertEqual(c2.size_label.text(), "960×720 !")
        self.assertIn("不一致", c2.size_label.toolTip())
        self.assertIn("不一致", c2.size_label.accessibleName())
        self.assertEqual(c1.dot.accessibleName(), "可用")
        self.assertEqual(c2.dot.accessibleName(), "身份未确认")
        self.assertIn("身份未确认", c2.accessibleName())

        # 互斥队长按钮：已选队长显示“★ 队长”且不可取消
        self.assertIn("队长", c1.captain.text())
        self.assertTrue(c1.captain.isChecked())
        self.assertFalse(c2.captain.isChecked())
        cap_spy = QSignalSpy(strip.captain_requested)
        c1.captain.click()
        self.assertTrue(c1.captain.isChecked())
        self.assertEqual(cap_spy.count(), 1)
        c2.captain.click()
        self.assertEqual(cap_spy.count(), 2)
        self.assertEqual(cap_spy.at(1), [202])

        # 移除窗口时同步隐藏与摘除父级
        strip.update_windows([states[0]], selected=[0], captain=0, target_size=(1024, 768))
        self.assertNotIn(202, strip.items)
        self.assertFalse(c2.isVisible())
        self.assertIsNone(c2.parent())

    def test_window_tools_supports_compact_login_quick_entry(self):
        from mhxy.qtui.window_tools import WindowTools

        tools = self.track(WindowTools(compact=True, show_login=True))
        tools.show()
        self.app.processEvents()
        spy = QSignalSpy(tools.login_requested)
        self.assertTrue(tools.login_button.isVisible())
        tools.login_button.click()
        self.assertEqual(spy.count(), 1)
        tools.update_state("wake", "正在唤出…")
        self.assertFalse(tools.login_button.isEnabled())
        tools.update_state("")
        self.assertTrue(tools.login_button.isEnabled())


class UiV4MainWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = get_application(["ui-v4-main-tests", "-platform", "offscreen"])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="mhxy_ui_v4_")
        self.addCleanup(self.temp.cleanup)
        self.cfg = copy.deepcopy(C.DEFAULT_CONFIG)
        for target, kwargs in (
            ("mhxy.core.config.load_config", dict(side_effect=lambda: copy.deepcopy(self.cfg))),
            ("mhxy.core.config.save_config", dict(side_effect=self._save)),
            ("mhxy.qtui.window.MainWindow.refresh_windows", {}),
            ("mhxy.qtui.window.MainWindow._fit_work_area", {}),
            ("mhxy.qtui.daily_page.DailyPage._request_summary", {}),
            ("mhxy.qtui.treasure_map_page._ActivityPage._request_calibration", {}),
        ):
            p = patch(target, **kwargs)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(T.apply_theme, self.app, "light")
        self.settings = QSettings(str(Path(self.temp.name) / "ui.ini"), QSettings.Format.IniFormat)
        from mhxy.qtui.window import MainWindow
        self.window = MainWindow(settings=self.settings)
        self.window.scan_timer.stop()
        self.window.runtime_timer.stop()
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close)
        self.window.resize(T.WINDOW_SIZE[0], T.WINDOW_SIZE[1])
        self.window.show()
        self.app.processEvents()

    def _save(self, cfg):
        self.cfg = copy.deepcopy(cfg)

    def test_four_column_workbench_layout_and_direct_task_navigation(self):
        w = self.window
        # 四段式核心容器就位
        self.assertTrue(w.fleet_rail.isVisible())
        self.assertTrue(w.task_rail.isVisible())
        self.assertTrue(w.cmd_bar.isVisible())
        self.assertTrue(w.log_panel.isVisible())
        self.assertLess(w.fleet_rail.x(), w.task_rail.x())
        self.assertLess(w.task_rail.x(), w.log_workspace.x())
        self.assertEqual(w.cmd_bar.height(), T.CMD_BAR_HEIGHT)

        # 全部 9 个作战任务与工具直接平铺在列 2，无需二级标签页
        expected_tasks = [
            "daily", "treasure_map", "escort", "secret_realm",
            "dungeon", "sniper", "experience", "freeclick", "general",
        ]
        self.assertEqual(list(w.task_nav_items.keys()), expected_tasks)
        self.assertFalse(hasattr(w, "task_tabs"))

        # 默认页为 role_window，且为非任务管理页形态
        self.assertEqual(w.current_page, "role_window")
        self.assertFalse(w.cmd_mode_seg.isVisible())
        self.assertFalse(w.cmd_action_btn.isVisible())

        # 一键直达各个任务
        for key in expected_tasks:
            w.task_nav_items[key].click()
            self.assertEqual(w.current_page, key)
            self.assertTrue(w.task_nav_items[key].isChecked())

    def test_cmd_bar_mode_segment_syncs_with_task_page_and_daily_note(self):
        from mhxy.qtui.role_strip import WindowState

        w = self.window
        w._apply_windows([WindowState(101, "测试甲", "ready", False, (1024, 768))], "")
        w.select_all_button.click()

        # 日常一条龙：显示“沿用子任务模式”，隐藏拨杆
        w.show_page("daily")
        self.app.processEvents()
        self.assertTrue(w.cmd_daily_note.isVisible())
        self.assertFalse(w.cmd_mode_seg.isVisible())
        self.assertTrue(w.cmd_action_btn.isVisible())

        # 宝图：默认演练安全态，页内不再重复旧模式复选框与旧底部栏，置顶拨杆同步配置
        w.show_page("treasure_map")
        self.app.processEvents()
        page = w.pages["treasure_map"]
        self.assertTrue(w.cmd_mode_seg.isVisible())
        self.assertFalse(w.cmd_daily_note.isVisible())
        self.assertTrue(w.cmd_mode_seg._is_dry)
        self.assertFalse(hasattr(page, "live_mode"))
        self.assertFalse(page.start_button.isVisible())
        self.assertFalse(page.stop_button.isVisible())
        self.assertIn("演练", w.cmd_action_btn.text())

        w.cmd_mode_seg.btn_live.click()
        self.app.processEvents()
        self.assertFalse(self.cfg["tasks"]["treasure_map"]["dry_run"])
        self.assertFalse(page.is_dry_run())
        self.assertFalse(w.cmd_mode_seg._is_dry)
        self.assertIn("实战", w.cmd_action_btn.text())
        self.assertIn("实战", w.task_nav_items["treasure_map"].sub_lbl.text())

        # 反向同步：通过页面 set_dry_run 切回演练
        page.set_dry_run(True)
        w._update_strip()
        self.app.processEvents()
        self.assertTrue(self.cfg["tasks"]["treasure_map"]["dry_run"])
        self.assertTrue(w.cmd_mode_seg._is_dry)

    def test_running_state_locks_selection_tasks_and_keeps_stop_on_every_page(self):
        from mhxy.qtui.role_strip import WindowState

        w = self.window
        w._apply_windows([WindowState(101, "测试甲", "ready")], "")
        w.select_all_button.click()
        w.show_page("escort")
        page = w.pages["escort"]
        page._start_pending = True
        w._update_strip()
        self.app.processEvents()

        self.assertFalse(w.task_nav_items["sniper"].isEnabled())
        self.assertFalse(w.cmd_mode_seg.isEnabled())
        self.assertFalse(w.clear_selection_button.isEnabled())
        self.assertTrue(w.cmd_action_btn.isVisible())
        self.assertTrue(w.cmd_action_btn.isEnabled())
        self.assertIn("停止", w.cmd_action_btn.text())

        # 切换到管理页（如设置）尝试无效，但若手动查看仍可见急停
        w.show_page("sniper")
        self.assertEqual(w.current_page, "escort")
        page._start_pending = False
        w._update_strip()
        self.assertTrue(w.task_nav_items["sniper"].isEnabled())
        self.assertTrue(w.cmd_mode_seg.isEnabled())

    def test_theme_toggle_persists_and_syncs_with_settings_page(self):
        w = self.window
        self.assertEqual(self.app.property("appearance"), "light")
        w.theme_toggle_button.click()
        self.app.processEvents()
        self.assertEqual(self.app.property("appearance"), "dark")
        self.assertEqual(self.settings.value("window/v3Appearance"), "dark")
        w.show_page("settings")
        self.assertEqual(w.pages["settings"].appearance.currentData(), "dark")
        w.theme_toggle_button.click()
        self.app.processEvents()
        self.assertEqual(self.app.property("appearance"), "light")
        self.assertEqual(w.pages["settings"].appearance.currentData(), "light")

    def test_log_drawer_copy_button_and_escape_return_focus(self):
        w = self.window
        w.log_panel.append("可复制日志内容", "info", "测试")
        self.app.processEvents()
        w.log_panel.copy_button.click()
        self.assertIn("可复制日志内容", self.app.clipboard().text())

        w.log_panel.append("未读警告示例", "warn", "测试")
        w.log_button.click()
        self.app.processEvents()
        self.assertFalse(w.log_panel.isVisible())
        w.log_panel.append("收起时警告", "warn", "测试")
        self.assertIn("1", w.log_button.text())

        w.log_button.click()
        self.app.processEvents()
        self.assertTrue(w.log_panel.isVisible())
        self.assertEqual(w.log_button.text(), "日志")
        QTest.keyClick(w.log_panel.text_edit, Qt.Key.Key_Escape)
        self.app.processEvents()
        self.assertFalse(w.log_panel.isVisible())
        self.assertTrue(w.log_button.hasFocus())

    def test_dungeon_lazy_mode_and_general_unselected_status_are_accurate(self):
        from mhxy.qtui.role_strip import WindowState

        # 尚未打开刷副本页时，仅 1 个窗口且未开启已组队，左侧任务行应提示需≥2角色
        self.cfg["tasks"]["dungeon"]["selected"] = "taohaiqu"
        C.set_task_config(self.cfg, "taohaiqu", {"dry_run": False, "skip_team": False})
        w = self.window
        w.cfg = copy.deepcopy(self.cfg)
        w._apply_windows([WindowState(101, "测试甲", "ready")], "")
        w.select_all_button.click()
        w._update_strip()
        self.assertNotIn("dungeon", w.pages)
        self.assertEqual(w.task_nav_items["dungeon"].sub_lbl.text(), "需≥2角色")

        # 补充第 2 个窗口且全选（含队长），未打开刷副本页时应准确反映实战
        w._apply_windows([
            WindowState(101, "测试甲", "ready"),
            WindowState(102, "测试乙", "ready"),
        ], "")
        w.select_all_button.click()
        w._update_strip()
        self.assertNotIn("dungeon", w.pages)
        self.assertIn("实战", w.task_nav_items["dungeon"].sub_lbl.text())

        # 未选角色时，“队伍与背包”任务行与顶栏均应报“未选角色”
        w.clear_selection_button.click()
        self.assertEqual(w.task_nav_items["general"].sub_lbl.text(), "未选角色")

        # 选中角色后切到“队伍与背包”，顶栏主按钮明确标识控制整理背包
        w.select_all_button.click()
        w.show_page("general")
        self.app.processEvents()
        self.assertIn("整理背包", w.cmd_action_btn.text())

    def test_dungeon_v4_cards_interceptions_options_and_rollback(self):
        from mhxy.qtui.role_strip import WindowState
        from mhxy.qtui.widgets import ToggleSwitch

        w = self.window
        w._apply_windows([
            WindowState(101, "测试甲", "ready", False, (1024, 768)),
            WindowState(102, "测试乙", "ready", False, (1024, 768)),
        ], "")
        w.select_all_button.click()
        w.show_page("dungeon")
        page = w.pages["dungeon"]
        self.app.processEvents()

        # UI 4.0 卡片化：无旧底部启动栏与重复 live_mode 复选框
        self.assertTrue(page.USE_V4_CARDS)
        self.assertFalse(hasattr(page, "live_mode"))
        self.assertFalse(page.start_button.isVisible())
        self.assertFalse(page.stop_button.isVisible())
        self.assertIsInstance(page.skip_team, ToggleSwitch)
        self.assertIsInstance(page.auto_disband, ToggleSwitch)
        self.assertEqual(page.readiness_table.rowCount(), 3)

        # 队长未勾选参战时，置顶控制栏与三维诊断卡同步拦截
        w._toggle_window(w.selection.captain)
        self.app.processEvents()
        self.assertFalse(w.cmd_action_btn.isEnabled())
        self.assertIn("队长未参战", page.readiness_badge.text())
        self.assertIn("队长", page.readiness.text())
        self.assertEqual(page.readiness_banner.property("tone"), "err")
        self.assertEqual(w.task_nav_items["dungeon"].sub_lbl.text(), "队长未参战")

        # 仅 1 个参战角色（队长已参战）且未开已组队时，置顶栏与诊断卡同步拦截人数不足
        w.select_all_button.click()
        other = next(h for h in w.selection.order if h != w.selection.captain)
        w._toggle_window(other)
        self.app.processEvents()
        self.assertFalse(w.cmd_action_btn.isEnabled())
        self.assertEqual(w.task_nav_items["dungeon"].sub_lbl.text(), "需≥2角色")
        self.assertIn("需≥2角色", page.readiness_badge.text())
        self.assertEqual(page.readiness_banner.property("tone"), "err")

        # 开启「已组队」后解除人数拦截，组队维度显示免检
        page.skip_team.click()
        self.app.processEvents()
        self.assertTrue(C.task_config(self.cfg, page._selected)["skip_team"])
        self.assertTrue(w.cmd_action_btn.isEnabled())
        self.assertIn("跳过组队", page.readiness_table.item(1, 1).text())

        # 开启「跑完自动解散队伍」，第三维度显示模板检测状态
        page.auto_disband.click()
        self.app.processEvents()
        self.assertTrue(C.task_config(self.cfg, page._selected)["auto_disband"])
        self.assertIn("模板", page.readiness_table.item(2, 1).text())

        # 置顶控制栏演练/实战双向同步，且保存失败时回滚
        self.assertTrue(page.is_dry_run())
        w.cmd_mode_seg.btn_live.click()
        self.app.processEvents()
        self.assertFalse(C.task_config(self.cfg, page._selected)["dry_run"])
        self.assertFalse(page.is_dry_run())

        with patch("mhxy.core.config.save_config", side_effect=OSError("模拟磁盘只读")):
            page.set_dry_run(True)
            page.skip_team.click()
            page.auto_disband.click()
        self.app.processEvents()
        self.assertFalse(page.is_dry_run())
        self.assertTrue(page.skip_team.isChecked())
        self.assertTrue(page.auto_disband.isChecked())
        self.assertIn("保存失败", page.readiness.text())

        # 切换副本时保存失败回滚下拉框
        if page.dungeon_combo.count() > 1:
            orig_idx = page.dungeon_combo.currentIndex()
            other_idx = 1 if orig_idx == 0 else 0
            with patch("mhxy.core.config.save_config", side_effect=OSError("模拟磁盘只读")):
                page.dungeon_combo.setCurrentIndex(other_idx)
            self.assertEqual(page.dungeon_combo.currentIndex(), orig_idx)
            self.assertIn("切换副本失败", page.readiness.text())

        # 标定按钮传递对应任务名（兼容 Qt clicked(bool) 参数）
        with patch("mhxy.qtui.calibration_dialog.open_calibration") as open_cal:
            page.team_calib_button.click()
            open_cal.assert_called_with(page, "teaming")
            page.calibration_button.click()
            open_cal.assert_called_with(page, page._selected)

        # 运行期锁定所有编辑控件
        page._start_pending = True
        page._set_editable(False)
        for widget in (
            page.dungeon_combo, page.skip_team, page.auto_disband,
            page.refresh_button, page.calibration_button, page.team_calib_button,
            page.leader_selector,
        ):
            self.assertFalse(widget.isEnabled())
        page._start_pending = False
        page._set_editable(True)

        # 切换暗色主题不报错
        w.theme_toggle_button.click()
        self.app.processEvents()
        self.assertEqual(page.property("role"), "v4page")

        # 单窗口 status == "failed" 时置顶栏、左侧状态灯与诊断卡同步拦截
        w._apply_windows([
            WindowState(101, "测试甲", "ready", False, (1024, 768)),
            WindowState(102, "测试乙", "failed", False, (1024, 768)),
        ], "")
        page.skip_team.click()  # 关闭已组队，恢复需要 2 角色
        self.app.processEvents()
        self.assertFalse(w.cmd_action_btn.isEnabled())
        self.assertEqual(w.task_nav_items["dungeon"].sub_lbl.text(), "需≥2角色")
        self.assertEqual(page.readiness_badge.text(), "需≥2角色")
        self.assertEqual(page.readiness_banner.property("tone"), "err")

        # _apply_summary 同步更新横幅文字、徽章与语义色调
        page._apply_summary("缺组队标定：请补齐模板\n详细行")
        self.assertEqual(page.readiness.text(), "缺组队标定：请补齐模板")
        self.assertEqual(page.readiness_badge.text(), "缺少标定")
        self.assertEqual(page.readiness_banner.property("tone"), "warn")

        # 复用已打开的标定对话框时，会自动切回目标任务并定位目标行
        from mhxy.qtui import calibration_dialog as cd
        page._open_calibration("teaming")
        dlg = page._calibration_dialog
        self.addCleanup(lambda: dlg.reject() if page._calibration_dialog is dlg else None)
        dlg.tasks.setCurrentIndex(dlg.tasks.findData("sniper"))
        cd.open_calibration(page, "teaming", select_target=("templates", "leader_id"))
        self.assertEqual(dlg.task_name, "teaming")
        selected_row = dlg.view.currentIndex().row()
        self.assertEqual(dlg.rows[selected_row][:2], ("templates", "leader_id"))
        dlg.reject()

    def test_sniper_v4_cards_templates_clear_progress_and_sync(self):
        from mhxy.qtui.role_strip import WindowState

        tpl_path = Path(self.temp.name) / "templates" / "sniper_product.png"
        tpl_path.parent.mkdir(parents=True, exist_ok=True)
        tpl_path.write_bytes(b"not-a-valid-png")
        sniper_tc = self.cfg["tasks"]["sniper"]
        sniper_tc["templates"]["sniper_product"] = str(tpl_path)
        sniper_tc.setdefault("templates_calib", {})["sniper_product"] = 1

        # 其余 4 个核心模板也填入同一损坏路径，验证异步校验完成前不会误报齐全
        for key in ("sniper_buy", "sniper_buy_confirm", "sniper_interference_close", "sniper_success"):
            sniper_tc["templates"][key] = str(tpl_path)

        w = self.window
        w.cfg = copy.deepcopy(self.cfg)
        w._apply_windows([WindowState(101, "测试甲", "ready", False, (1024, 768))], "")
        w.select_all_button.click()
        with patch("mhxy.qtui.sniper_page.threading.Thread") as thread_cls:
            w.show_page("sniper")
            page = w.pages["sniper"]
            self.app.processEvents()
            # 异步解码未完成前显示「正在校验」且不误报齐全
            self.assertIn("正在校验", page.regions_status.text())
            self.assertIsNone(page.calibration_readiness())
            self.assertGreaterEqual(thread_cls.call_count, 1)

        # UI 4.0 卡片化：无旧底部启动栏与重复 live_mode 复选框，标题条操作区为水平布局
        from PySide6.QtWidgets import QHBoxLayout
        self.assertTrue(page.USE_V4_CARDS)
        self.assertFalse(hasattr(page, "live_mode"))
        self.assertFalse(page.start_button.isVisible())
        self.assertFalse(page.stop_button.isVisible())
        self.assertIsInstance(page.add_equipment_button.parentWidget().layout(), QHBoxLayout)
        self.assertEqual(page.templates_view.objectName(), "v4Table")
        self.assertEqual(page.progress_view.objectName(), "v4Table")
        self.assertIn("QTableView#v4Table", self.app.styleSheet())

        # 5 个核心模板清单表（5 列 5 行）
        self.assertEqual(page.templates_model.columnCount(), 5)
        self.assertEqual(page.templates_model.rowCount(), 5)
        self.assertEqual(len(page._row_status_badges), 5)
        self.assertEqual(page.add_equipment_button.text(), "+ 标定商品模板")

        # 模拟异步解码返回损坏（None），立即切为缺标定并同步置顶栏、状态徽章与左侧状态灯
        import os
        sig = (os.path.abspath(str(tpl_path)), os.stat(tpl_path).st_mtime_ns)
        page._apply_thumbnails([(sig, None)])
        self.app.processEvents()
        self.assertEqual(page._row_status_badges[0].text(), "未标定")
        self.assertEqual(page._row_status_badges[0].property("badgeTone"), "warn")
        self.assertIn("缺标定", w.task_nav_items["sniper"].sub_lbl.text())
        self.assertIn("缺少 5 项必要标定", w.cmd_reason.text())

        # 修改每窗口购买数量并落盘
        page.target_count.setValue(3)
        page.target_count.editingFinished.emit()
        self.app.processEvents()
        self.assertEqual(self.cfg["tasks"]["sniper"]["target_count"], 3)

        # 保存失败时回滚购买数量
        with patch("mhxy.core.config.save_config", side_effect=OSError("模拟磁盘只读")):
            page.target_count.setValue(9)
            page.target_count.editingFinished.emit()
        self.assertEqual(page.target_count.value(), 3)
        self.assertIn("保存失败", page.regions_status.text())

        # 演练/实战拨杆与置顶控制栏双向同步
        self.assertTrue(page.is_dry_run())
        w.cmd_mode_seg.btn_live.click()
        self.app.processEvents()
        self.assertFalse(self.cfg["tasks"]["sniper"]["dry_run"])
        self.assertFalse(page.is_dry_run())
        with patch("mhxy.core.config.save_config", side_effect=OSError("模拟磁盘只读")):
            page.set_dry_run(True)
        self.assertFalse(page.is_dry_run())

        # 顶部「+ 标定商品模板」直达 sniper_product
        with patch("mhxy.qtui.calibration_dialog.open_calibration") as open_cal:
            page.add_equipment_button.click()
            open_cal.assert_called_with(page, "sniper", select_target=("templates", "sniper_product"))

        # 删除模板引用：保存失败时不污染配置；成功后清路径与 templates_calib 指针但保留磁盘图片
        with patch("mhxy.core.config.save_config", side_effect=OSError("模拟磁盘只读")):
            page._clear_template_item("sniper_product")
        self.assertEqual(self.cfg["tasks"]["sniper"]["templates"]["sniper_product"], str(tpl_path))
        self.assertIn("删除模板引用失败", page.regions_status.text())

        page._clear_template_item("sniper_product")
        self.app.processEvents()
        self.assertIsNone(self.cfg["tasks"]["sniper"]["templates"]["sniper_product"])
        self.assertNotIn("sniper_product", self.cfg["tasks"]["sniper"].get("templates_calib", {}))
        self.assertTrue(tpl_path.exists())
        del_btn_product = dict((k, b) for b, k in page._row_delete_buttons)["sniper_product"]
        self.assertFalse(del_btn_product.isEnabled())

        # 各窗口实时抢购进度表与徽章联动
        page._render_progress((("测试甲", 2, 3, "等待旧提示消失"), ("测试乙", 0, 3, "识别中")))
        self.assertEqual(page.progress_model.rowCount(), 2)
        self.assertIn("2 件", page.progress_label.text())
        self.assertEqual(page.progress_badge.property("badgeTone"), "ok")
        page._render_progress(())
        self.assertEqual(page.progress_badge.property("badgeTone"), "neutral")

        # 运行期锁定全部按钮与数量输入
        page._start_pending = True
        page._set_editable(False)
        for widget in (page.target_count, page.add_equipment_button, page.calibration_button,
                       page.refresh_button, *page._row_action_buttons):
            self.assertFalse(widget.isEnabled())
        page._start_pending = False
        page._set_editable(True)
        self.assertFalse(del_btn_product.isEnabled())

        # 切换暗色主题不报错
        w.theme_toggle_button.click()
        self.app.processEvents()
        self.assertEqual(page.property("role"), "v4page")

    def test_set_dry_run_rolls_back_state_on_save_failure(self):
        from mhxy.qtui.role_strip import WindowState

        w = self.window
        w._apply_windows([WindowState(101, "测试甲", "ready")], "")
        w.select_all_button.click()
        w.show_page("treasure_map")
        page = w.pages["treasure_map"]
        self.assertTrue(page.is_dry_run())
        with patch("mhxy.core.config.save_config", side_effect=OSError("模拟磁盘只读")):
            page.set_dry_run(False)
        self.assertTrue(page.is_dry_run())
        self.assertEqual(page.mode_label.text(), "演练")
        self.assertIn("保存失败", page.calibration_status.text())

    def test_daily_card_queue_order_switch_mode_time_limit_and_lock(self):
        from mhxy.qtui.role_strip import WindowState

        w = self.window
        w._apply_windows([WindowState(101, "测试甲", "ready", False, (1024, 768))], "")
        w.select_all_button.click()
        w.show_page("daily")
        page = w.pages["daily"]
        self.app.processEvents()

        # 页面内不再显示旧底部启动栏与旧模式复选框
        self.assertFalse(page.start_button.isVisible())
        self.assertFalse(page.stop_button.isVisible())
        self.assertEqual(len(page.step_cards), 4)
        self.assertFalse(page.step_cards[0].up_button.isEnabled())
        self.assertFalse(page.step_cards[-1].down_button.isEnabled())

        # 上下调序并写盘
        first_key = page.step_cards[0].task_key
        second_key = page.step_cards[1].task_key
        page.step_cards[0].down_button.click()
        self.app.processEvents()
        self.assertEqual(page.step_cards[0].task_key, second_key)
        self.assertEqual(page.step_cards[1].task_key, first_key)
        self.assertEqual(self.cfg["tasks"]["daily"]["steps"][0]["task"], second_key)

        # 行内切换实战并联动顶栏与左侧状态灯
        page.step_card_map["escort"].mode_seg.btn_live.click()
        self.app.processEvents()
        self.assertFalse(self.cfg["tasks"]["escort"]["dry_run"])
        self.assertIn("将实战 1 项", w.cmd_reason.text())
        self.assertIn("实跑 1", w.task_nav_items["daily"].sub_lbl.text())
        self.assertIn("实战", w.task_nav_items["escort"].sub_lbl.text())

        # 启用开关停用后计数归零
        page.step_card_map["escort"].enable_switch.click()
        self.app.processEvents()
        self.assertFalse(page.step_card_map["escort"].enable_switch.isChecked())
        self.assertIn("将实战执行 0 项", page.badge_exec.text())
        self.assertIn("实跑 0", w.task_nav_items["daily"].sub_lbl.text())

        # 整体时间上限保存
        page.time_limit.setValue(45.5)
        page.time_limit.editingFinished.emit()
        self.assertEqual(self.cfg["tasks"]["daily"]["loop"]["time_limit_min"], 45.5)

        # 模拟后台自检返回缺少条件，顶栏与左侧实时反映缺失项数
        page._summary_generation = 9
        page._last_summary_key = page._summary_cache_key()
        page._apply_summary(
            9,
            [
                {"task": "treasure_map", "enabled": True, "title": "宝图", "mode": "实战",
                 "result": "缺少标定", "problems": ["背包列表区域未标定"]},
                {"task": "escort", "enabled": False, "title": "运镖", "mode": "演练",
                 "result": "已停用", "problems": []},
                {"task": "secret_realm", "enabled": True, "title": "秘境降妖", "mode": "演练",
                 "result": "演练将跳过", "problems": []},
                {"task": "dungeon", "enabled": True, "title": "刷副本", "mode": "演练",
                 "result": "演练将跳过", "problems": []},
            ],
            1,
            "",
        )
        self.app.processEvents()
        self.assertTrue(page.badge_missing.isVisible())
        self.assertIn("缺少条件 1 项", page.badge_missing.text())
        self.assertIn("缺 1", w.task_nav_items["daily"].sub_lbl.text())
        self.assertIn("缺少条件 1 项", w.cmd_reason.text())

        # 运行期锁定所有行内编辑控件
        page._start_pending = True
        page._set_editable(False)
        for card in page.step_cards:
            self.assertFalse(card.enable_switch.isEnabled())
            self.assertFalse(card.mode_seg.isEnabled())
            self.assertFalse(card.up_button.isEnabled())
            self.assertFalse(card.down_button.isEnabled())
            self.assertFalse(card.configure_button.isEnabled())
        self.assertFalse(page.time_limit.isEnabled())
        self.assertFalse(page.refresh_button.isEnabled())
        page._start_pending = False
        page._set_editable(True)

    def test_activity_pages_cards_estimates_calibration_table_and_sync(self):
        from mhxy.qtui.role_strip import WindowState

        w = self.window
        w._apply_windows([
            WindowState(101, "测试甲", "ready", False, (1024, 768)),
            WindowState(102, "测试乙", "ready", False, (1024, 768)),
        ], "")
        w.select_all_button.click()

        # 宝图页：已有宝图开关、静止阈值与结构化标定自检表
        w.show_page("treasure_map")
        tm = w.pages["treasure_map"]
        self.app.processEvents()
        self.assertFalse(tm.skip_collect.isChecked())
        tm.skip_collect.click()
        self.assertTrue(self.cfg["tasks"]["treasure_map"]["skip_collect"])
        tm.parameters["still_diff"].setValue(10.5)
        tm.parameters["still_diff"].editingFinished.emit()
        self.assertEqual(self.cfg["tasks"]["treasure_map"]["loop"]["still_diff"], 10.5)

        tm._calibration_generation = 5
        tm._apply_calibration(
            5,
            {
                "text": "缺少标定",
                "missing": 2,
                "ok": False,
                "problems": ["背包列表区域未标定"],
                "rows": [
                    {"label": "背包列表区域", "source_text": "专属标定", "source_tone": "info",
                     "state_text": "缺少标定", "state_tone": "warn", "necessary": True},
                    {"label": "背包打开标志", "source_text": "复用整理背包", "source_tone": "neutral",
                     "state_text": "自动复用", "state_tone": "ok", "necessary": True},
                    {"label": "活动列表区域", "source_text": "通用标定", "source_tone": "neutral",
                     "state_text": "跳过领取免检", "state_tone": "neutral", "necessary": False},
                ],
            },
            "",
        )
        self.app.processEvents()
        self.assertEqual(tm.calibration_table.rowCount(), 3)
        self.assertTrue(tm.calibration_problems.isVisible())
        self.assertIn("缺标定", w.task_nav_items["treasure_map"].sub_lbl.text())
        self.assertIn("缺少 2 项必要标定", w.cmd_reason.text())

        # 运镖页：预计总轮次随选窗与每号次数实时联动
        w.show_page("escort")
        esc = w.pages["escort"]
        self.app.processEvents()
        self.assertIn("6 趟", esc.estimate_label.text())
        esc.parameters["max_escorts"].setValue(5)
        esc.parameters["max_escorts"].editingFinished.emit()
        self.assertEqual(self.cfg["tasks"]["escort"]["loop"]["max_escorts"], 5)
        self.assertIn("10 趟", esc.estimate_label.text())
        w._toggle_window(102)
        self.app.processEvents()
        self.assertIn("5 趟", esc.estimate_label.text())

        # 秘境降妖页：轮数、时间上限与单轮战斗超时保存，切实战立即同步一条龙跳过计数
        w.show_page("secret_realm")
        sr = w.pages["secret_realm"]
        self.app.processEvents()
        sr.parameters["max_runs"].setValue(2)
        sr.parameters["max_runs"].editingFinished.emit()
        sr.parameters["battle_timeout_sec"].setValue(900)
        sr.parameters["battle_timeout_sec"].editingFinished.emit()
        self.assertEqual(self.cfg["tasks"]["secret_realm"]["loop"]["max_runs"], 2)
        self.assertEqual(self.cfg["tasks"]["secret_realm"]["loop"]["battle_timeout_sec"], 900)
        w.cmd_mode_seg.btn_live.click()
        self.app.processEvents()
        self.assertIn("实跑 1 · 跳过 3", w.task_nav_items["daily"].sub_lbl.text())

        # 切到一条龙与暗色主题不报错
        w.show_page("daily")
        w.theme_toggle_button.click()
        self.app.processEvents()
        self.assertIn("将实战执行 1 项", w.pages["daily"].badge_exec.text())
        self.assertIn("演练自动跳过 3 项", w.pages["daily"].badge_skip.text())

    def test_review_fixes_rollback_card_reuse_cache_keys_and_scan_error_sync(self):
        from mhxy.qtui.role_strip import WindowState

        w = self.window
        w._apply_windows([WindowState(101, "测试甲", "ready", False, (1024, 768))], "")
        w.select_all_button.click()

        # 1. 运镖参数保存失败回滚数值控件与预计总轮次
        w.show_page("escort")
        esc = w.pages["escort"]
        self.app.processEvents()
        orig_cnt = esc.parameters["max_escorts"].value()
        with patch("mhxy.core.config.save_config", side_effect=OSError("模拟磁盘只读")):
            esc.parameters["max_escorts"].setValue(7)
            esc.parameters["max_escorts"].editingFinished.emit()
        self.assertEqual(esc.parameters["max_escorts"].value(), orig_cnt)
        self.assertIn(f"{orig_cnt} 趟", esc.estimate_label.text())
        self.assertIn("保存失败", esc.calibration_status.text())

        # 2. 宝图缓存键监听 organize_bag 与 activity
        w.show_page("treasure_map")
        tm = w.pages["treasure_map"]
        k1 = tm._calib_cache_key()
        tm.cfg["tasks"].setdefault("organize_bag", {}).setdefault("templates", {})["btn_sort"] = "templates/sort.png"
        k2 = tm._calib_cache_key()
        self.assertNotEqual(k1, k2)
        tm.cfg["tasks"].setdefault("activity", {}).setdefault("templates", {})["daily_activity"] = "templates/daily.png"
        k3 = tm._calib_cache_key()
        self.assertNotEqual(k2, k3)

        # 3. _config_changed 透传 _window_scan_error
        w._window_scan_error = "枚举超时"
        w._config_changed(copy.deepcopy(self.cfg))
        self.assertEqual(tm._window_snapshot[1], "枚举超时")
        w._window_scan_error = ""

        # 4. 日常一条龙保存失败回滚时间上限，调序复用已有卡片，且 set_editable 同步 ModeSegment
        w.show_page("daily")
        daily = w.pages["daily"]
        orig_limit = daily.time_limit.value()
        with patch("mhxy.core.config.save_config", side_effect=OSError("模拟磁盘只读")):
            daily.time_limit.setValue(99.0)
            daily.time_limit.editingFinished.emit()
        self.assertEqual(daily.time_limit.value(), orig_limit)
        self.assertIn("保存失败", daily.summary_label.text())

        card_0, card_1 = daily.step_cards[0], daily.step_cards[1]
        card_0.down_button.click()
        self.app.processEvents()
        self.assertIs(daily.step_cards[0], card_1)
        self.assertIs(daily.step_cards[1], card_0)

        card_0.set_editable(False)
        self.assertFalse(card_0.mode_seg.isEnabled())
        self.assertEqual(card_0.mode_seg._state_key[1], False)
        card_0.set_editable(True)
        self.assertTrue(card_0.mode_seg.isEnabled())
        self.assertEqual(card_0.mode_seg._state_key[1], True)

    def test_stat_box_qss_and_config_task_page_v4_mode_sync_and_rollback(self):
        from mhxy.qtui.inventory_panel import _ConfigTaskPage

        qss = self.app.styleSheet()
        self.assertIn("QFrame#statBox", qss)
        self.assertIn("QLabel#statLabel", qss)
        self.assertIn("QLabel#statValue", qss)
        self.assertIn('QLabel#statValue[tone="ok"]', qss)
        self.assertIn('QLabel#statValue[tone="warn"]', qss)
        self.assertIn('QLabel#statValue[tone="err"]', qss)

        class _DemoConfigPage(_ConfigTaskPage):
            TASK_NAME = "freeclick"
            TITLE = "自由点击"
            LOG_SOURCE = "自由点击"

        page = _DemoConfigPage(cfg=copy.deepcopy(self.cfg))
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        self.assertTrue(page.USE_V4_CARDS)
        self.assertFalse(hasattr(page, "live_mode"))
        self.assertTrue(page.is_dry_run())
        self.assertTrue(page._save_mode(True))
        self.assertFalse(page.is_dry_run())
        self.assertFalse(self.cfg["tasks"]["freeclick"]["dry_run"])

        page.set_dry_run(True)
        self.assertTrue(page.is_dry_run())
        self.assertTrue(self.cfg["tasks"]["freeclick"]["dry_run"])

        with patch("mhxy.core.config.save_config", side_effect=OSError("模拟磁盘只读")):
            self.assertFalse(page._save_mode(True))
            page.set_dry_run(False)
        self.assertTrue(page.is_dry_run())
        self.assertTrue(self.cfg["tasks"]["freeclick"]["dry_run"])
        self.assertEqual(page.mode_label.text(), "演练")

    def test_experience_v4_cards_limits_search_options_stats_and_history_dialog(self):
        from mhxy.core.experience_history import History, Record
        from mhxy.qtui.role_strip import WindowState

        hist_path = Path(self.temp.name) / "experience_history.sqlite3"
        with patch("mhxy.core.config.CONFIG_PATH", Path(self.temp.name) / "config.json"):
            w = self.window
            w._apply_windows([WindowState(101, "测试甲", "ready", False, (1024, 768))], "")
            w.select_all_button.click()
            w.show_page("experience")
            page = w.pages["experience"]
            self.app.processEvents()

            self.assertTrue(page.USE_V4_CARDS)
            self.assertFalse(hasattr(page, "live_mode"))
            self.assertFalse(page.start_button.isVisible())
            self.assertFalse(page.stop_button.isVisible())

            # 金币/银币上限与无上限 ToggleSwitch
            gold, gold_unlimited = page.limits["gold"]
            silver, silver_unlimited = page.limits["silver"]
            self.assertTrue(silver_unlimited.isChecked())
            self.assertFalse(silver.isEnabled())
            self.assertFalse(gold_unlimited.isChecked())
            gold.setValue(3500)
            gold.editingFinished.emit()
            self.assertEqual(self.cfg["tasks"]["experience"]["gold_limit"], 3500)

            # 保存失败时回滚上限与无上限开关
            with patch("mhxy.core.config.save_config", side_effect=OSError("磁盘只读")):
                gold_unlimited.click()
            self.assertFalse(gold_unlimited.isChecked())
            self.assertEqual(self.cfg["tasks"]["experience"]["gold_limit"], 3500)
            self.assertTrue(gold.isEnabled())

            # 挂机与超时开关
            page.auto_afk.click()
            page.timeout_buy.click()
            self.assertTrue(self.cfg["tasks"]["experience"]["auto_afk"])
            self.assertTrue(self.cfg["tasks"]["experience"]["timeout_buy"])
            with patch("mhxy.core.config.save_config", side_effect=OSError("磁盘只读")):
                page.auto_afk.click()
            self.assertTrue(page.auto_afk.isChecked())

            # 运行期锁定后解锁：保持处于“无上限”的数值框仍禁用
            page._set_editable(False)
            self.assertFalse(gold.isEnabled())
            self.assertFalse(silver.isEnabled())
            self.assertFalse(gold_unlimited.isEnabled())
            page._set_editable(True)
            self.assertTrue(gold.isEnabled())
            self.assertFalse(silver.isEnabled())
            self.assertTrue(gold_unlimited.isEnabled())

            # 写入历史并校验统计盒与 7 列弹窗
            History(hist_path).save(Record(
                "测试甲", "火属性吸收", "gold", 4607, ring=54, item="魔兽要诀",
                target="瑶池西", afk_seconds=65, elapsed=70, result="挂机成功",
            ))
            page._refresh_history(force=True)
            self.assertIn("100%", page.stat_rate_val.text())
            self.assertIn("4,607", page.stat_saved_val.text())
            self.assertIn("0", page.stat_spent_val.text())
            self.assertEqual(len(page.template_badges), 3)

            page.history_button.click()
            self.app.processEvents()
            dlg = page.history_dialog
            self.assertTrue(dlg.isVisible())
            self.assertEqual(dlg.table.columnCount(), 7)
            self.assertEqual(dlg.table.rowCount(), 1)
            self.assertIn("100%", dlg.stat_rate_val.text())
            self.assertIn("4,607", dlg.stat_saved_val.text())
            dlg.close()

            # 隐藏后停止后台定时器
            w.show_page("settings")
            self.app.processEvents()
            self.assertFalse(page.history_timer.isActive())

            # 审查修复验证：fieldDesc error QSS、无上限可点击、步进无障碍名、损坏历史统计盒、暗色主题、弹窗窄窗折行
            self.assertIn('QLabel#fieldDesc[tone="error"]', self.app.styleSheet())
            w.show_page("experience")
            self.app.processEvents()
            self.assertEqual(gold.increase_button.accessibleName(), "增加金币单笔上限")
            self.assertEqual(silver.decrease_button.accessibleName(), "减少银币单笔上限")
            from PySide6.QtWidgets import QBoxLayout, QPushButton
            un_btns = [b for b in page.findChildren(QPushButton) if b.text() == "无上限"]
            self.assertEqual(len(un_btns), 2)
            un_btns[0].click()
            self.assertTrue(gold_unlimited.isChecked())
            self.assertIsNone(self.cfg["tasks"]["experience"]["gold_limit"])
            un_btns[0].click()
            self.assertFalse(gold_unlimited.isChecked())

            hist_path.write_bytes(b"corrupted")
            page._refresh_history(force=True)
            self.assertEqual(page.history_summary.property("tone"), "error")
            self.assertEqual(page.stat_rate_val.text(), "读取失败")
            self.assertEqual(page.stat_saved_val.text(), "—")
            self.assertEqual(page.stat_spent_val.text(), "—")

            T.apply_theme(self.app, "dark")
            dlg.resize(480, 420)
            dlg.show()
            self.app.processEvents()
            self.assertEqual(dlg.stats_row._layout.direction(), QBoxLayout.Direction.TopToBottom)
            dlg.close()

    def test_freeclick_v4_cards_list_crud_region_and_step_editing(self):
        from mhxy.qtui.role_strip import WindowState

        w = self.window
        w._apply_windows([WindowState(101, "测试甲", "ready", False, (1024, 768))], "")
        w.select_all_button.click()
        w.show_page("freeclick")
        page = w.pages["freeclick"]
        self.app.processEvents()

        from PySide6.QtWidgets import QHBoxLayout
        self.assertTrue(page.USE_V4_CARDS)
        self.assertFalse(hasattr(page, "live_mode"))
        self.assertFalse(page.start_button.isVisible())
        self.assertFalse(page.stop_button.isVisible())
        self.assertIsInstance(page.delete_list_button.parentWidget().layout(), QHBoxLayout)
        self.assertEqual(page.view.objectName(), "v4Table")
        self.assertEqual(page.region_status.text(), "识别区：整窗检测")
        self.assertEqual(page.region_badge.text(), "整窗检测")
        self.assertEqual(page.step_count_badge.text(), "0 步")
        # 仅有一套清单时禁用删除
        self.assertFalse(page.delete_list_button.isEnabled())
        from mhxy.qtui.widgets import Card
        step_cards = page.findChildren(Card)
        self.assertEqual(len(step_cards), 2)
        for card in step_cards:
            self.assertIsInstance(card._extra_widget.layout(), QHBoxLayout)

        # 新建清单并切换
        with patch("PySide6.QtWidgets.QInputDialog.getText", return_value=("活动二", True)):
            page.create_list()
        self.assertEqual(page.list_combo.count(), 2)
        self.assertEqual(page.list_combo.currentText(), "活动二")
        self.assertTrue(page.delete_list_button.isEnabled())

        # 写入两个步骤并验证计数徽章、上下移与编辑
        lists = copy.deepcopy(page._lists)
        lists[1]["items"] = [
            {"name": "步骤甲", "template": ""},
            {"name": "步骤乙", "template": ""},
        ]
        self.assertTrue(page._save_lists(lists, page._selected_list_id))
        self.assertEqual(page.step_count_badge.text(), "2 步")
        page.view.selectRow(0)
        self.assertTrue(page.move_step(1))
        self.assertEqual([it["name"] for it in page.model.items], ["步骤乙", "步骤甲"])
        self.assertTrue(page.edit_step(0, "name", "步骤丙"))
        self.assertEqual(page.model.items[0]["name"], "步骤丙")

        # 保存失败时回滚清单与步骤
        with patch("mhxy.core.config.save_config", side_effect=OSError("磁盘只读")):
            self.assertFalse(page.move_step(-1))
        self.assertEqual([it["name"] for it in page.model.items], ["步骤丙", "步骤甲"])

        # 运行期锁定与解锁：保留单清单不可删除护栏
        page.delete_list()
        self.assertEqual(page.list_combo.count(), 1)
        self.assertFalse(page.delete_list_button.isEnabled())
        page._set_editable(False)
        self.assertFalse(page.list_combo.isEnabled())
        self.assertFalse(page.delete_list_button.isEnabled())
        page._set_editable(True)
        self.assertTrue(page.list_combo.isEnabled())
        self.assertFalse(page.delete_list_button.isEnabled())

        # 框选识别区状态徽章切换
        with patch("mhxy.qtui.freeclick_page.capture_item", return_value=([10, 20, 100, 80], None, "p1")), \
             patch("mhxy.core.calib_profiles.set_task_profile"):
            page.set_region(False)
        self.assertEqual(page.region_status.text(), "识别区：已标定")
        self.assertEqual(page.region_badge.text(), "已标定")
        page.set_region(True)
        self.assertEqual(page.region_status.text(), "识别区：整窗检测")
        self.assertEqual(page.region_badge.text(), "整窗检测")

    def test_inventory_panel_symmetric_dual_cards_modes_auto_organize_and_rollback(self):
        from PySide6.QtWidgets import QBoxLayout
        from mhxy.qtui.role_strip import WindowState

        w = self.window
        w._apply_windows([
            WindowState(101, "测试甲", "ready", False, (1024, 768)),
            WindowState(102, "测试乙", "ready", False, (1024, 768)),
        ], "")
        w.select_all_button.click()
        w.show_page("general")
        page = w.pages["general"]
        self.app.processEvents()

        self.assertTrue(page.USE_V4_CARDS)
        self.assertFalse(hasattr(page, "live_mode"))
        self.assertEqual(page.tool_groups, [page.team_card, page.bag_card])
        self.assertIn("测试甲", page.team_hint.text())
        self.assertIn("2", page.team_hint.text())
        self.assertIn("实战", page.team_hint.text())

        # 队长窗口处于 failed 状态时给出精确“窗口异常”提示并同步 infoBanner 告警色
        page.update_windows([
            WindowState(101, "测试甲", "failed", False, (1024, 768)),
            WindowState(102, "测试乙", "ready", False, (1024, 768)),
        ], "")
        self.assertIn("窗口异常", page.team_hint.text())
        self.assertEqual(page.team_banner.property("tone"), "warn")
        self.assertEqual(page.team_hint.property("tone"), "warn")
        page.update_windows([
            WindowState(101, "测试甲", "ready", False, (1024, 768)),
            WindowState(102, "测试乙", "ready", False, (1024, 768)),
        ], "")
        self.assertEqual(page.team_banner.property("tone"), "")
        self.assertEqual(page.team_hint.property("tone"), "")

        # 与全站其他页面一致：宽屏与窄窗均采用全宽纵向双卡，标题条右上角聚合标定/刷新/模式拨杆
        from PySide6.QtWidgets import QHBoxLayout
        self.assertIsInstance(page.team_card._extra_widget.layout(), QHBoxLayout)
        self.assertIsInstance(page.bag_card._extra_widget.layout(), QHBoxLayout)
        self.assertIs(page.team_calibration_button.parentWidget(), page.team_card._extra_widget)
        self.assertIs(page.team_mode_seg.parentWidget(), page.team_card._extra_widget)
        self.assertIs(page.calibrate_button.parentWidget(), page.bag_card._extra_widget)
        self.assertIs(page.refresh_button.parentWidget(), page.bag_card._extra_widget)
        self.assertIs(page.bag_mode_seg.parentWidget(), page.bag_card._extra_widget)
        page.resize(820, 600)
        self.app.processEvents()
        self.assertEqual(page.cards_layout.direction(), QBoxLayout.Direction.TopToBottom)
        page.resize(520, 600)
        self.app.processEvents()
        self.assertEqual(page.cards_layout.direction(), QBoxLayout.Direction.TopToBottom)
        page.resize(820, 600)
        self.app.processEvents()

        # 队伍与背包 ModeSegment 独立切换，背包与置顶控制栏双向同步
        self.assertEqual(page.team_mode_seg._is_dry, bool(self.cfg["tasks"]["teaming"]["dry_run"]))
        self.assertTrue(page.bag_mode_seg._is_dry)
        page.team_mode_seg.btn_dry.click()
        self.app.processEvents()
        self.assertTrue(self.cfg["tasks"]["teaming"]["dry_run"])
        self.assertTrue(self.cfg["tasks"]["organize_bag"]["dry_run"])
        self.assertTrue(page.team_mode_seg._is_dry)
        self.assertTrue(page.bag_mode_seg._is_dry)

        page.team_mode_seg.btn_live.click()
        self.app.processEvents()
        self.assertFalse(self.cfg["tasks"]["teaming"]["dry_run"])
        self.assertTrue(self.cfg["tasks"]["organize_bag"]["dry_run"])
        self.assertFalse(page.team_mode_seg._is_dry)
        self.assertTrue(page.bag_mode_seg._is_dry)

        page.bag_mode_seg.btn_live.click()
        self.app.processEvents()
        self.assertFalse(self.cfg["tasks"]["organize_bag"]["dry_run"])
        self.assertFalse(w.cmd_mode_seg._is_dry)

        w.cmd_mode_seg.btn_dry.click()
        self.app.processEvents()
        self.assertTrue(self.cfg["tasks"]["organize_bag"]["dry_run"])
        self.assertTrue(page.bag_mode_seg._is_dry)

        # 全局自动整理开关保存与失败回滚
        page.auto_organize.click()
        self.assertTrue(self.cfg["tasks"]["organize_bag"]["auto_organize"])
        with patch("mhxy.core.config.save_config", side_effect=OSError("磁盘只读")):
            page.auto_organize.click()
            page.team_mode_seg.btn_dry.click()
            page.bag_mode_seg.btn_live.click()
        self.assertTrue(page.auto_organize.isChecked())
        self.assertFalse(page.team_mode_seg._is_dry)
        self.assertTrue(page.bag_mode_seg._is_dry)

        # 运行期锁定同步到两个 ModeSegment 的内部缓存
        page._set_editable(False)
        self.assertFalse(page.team_mode_seg.isEnabled())
        self.assertEqual(page.team_mode_seg._state_key[1], False)
        self.assertFalse(page.bag_mode_seg.isEnabled())
        self.assertEqual(page.bag_mode_seg._state_key[1], False)
        page._set_editable(True)
        self.assertTrue(page.team_mode_seg.isEnabled())
        self.assertEqual(page.team_mode_seg._state_key[1], True)
        self.assertTrue(page.bag_mode_seg.isEnabled())
        self.assertEqual(page.bag_mode_seg._state_key[1], True)


if __name__ == "__main__":
    unittest.main()
