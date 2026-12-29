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

        chk = self.track(W.RoleCheckBox(False))
        chk.set_state(True, T.current_palette())
        chk.repaint()

        card = self.track(W.Card("参数分组", "settings", extra_widget=badge))
        self.assertEqual(card.objectName(), "protoCard")
        row = W.field_row("开关项", "说明文字", sw)
        self.assertEqual(row.objectName(), "fieldRow")
        card.body.addWidget(row)
        card.show()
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
        self.assertNotIn("QFrame { border: none", qss)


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

        # 宝图：默认演练安全态，切换拨杆同步配置与任务页复选框
        w.show_page("treasure_map")
        self.app.processEvents()
        page = w.pages["treasure_map"]
        self.assertTrue(w.cmd_mode_seg.isVisible())
        self.assertFalse(w.cmd_daily_note.isVisible())
        self.assertTrue(w.cmd_mode_seg._is_dry)
        self.assertFalse(page.live_mode.isChecked())
        self.assertIn("演练", w.cmd_action_btn.text())

        w.cmd_mode_seg.btn_live.click()
        self.app.processEvents()
        self.assertFalse(self.cfg["tasks"]["treasure_map"]["dry_run"])
        self.assertTrue(page.live_mode.isChecked())
        self.assertFalse(w.cmd_mode_seg._is_dry)
        self.assertIn("实战", w.cmd_action_btn.text())
        self.assertIn("实战", w.task_nav_items["treasure_map"].sub_lbl.text())

        # 反向同步：任务页内切换回演练
        page.live_mode.setChecked(False)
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

        # 尚未打开刷副本页时，选中副本若为实战，任务列表应正确反映实战
        self.cfg["tasks"]["dungeon"]["selected"] = "taohaiqu"
        C.set_task_config(self.cfg, "taohaiqu", {"dry_run": False})
        w = self.window
        w.cfg = copy.deepcopy(self.cfg)
        w._apply_windows([WindowState(101, "测试甲", "ready")], "")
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

    def test_set_dry_run_rolls_back_checkbox_on_save_failure(self):
        from mhxy.qtui.role_strip import WindowState

        w = self.window
        w._apply_windows([WindowState(101, "测试甲", "ready")], "")
        w.select_all_button.click()
        w.show_page("treasure_map")
        page = w.pages["treasure_map"]
        self.assertFalse(page.live_mode.isChecked())
        with patch("mhxy.core.config.save_config", side_effect=OSError("模拟磁盘只读")):
            page.set_dry_run(False)
        self.assertFalse(page.live_mode.isChecked())
        self.assertTrue(page.is_dry_run())
        self.assertEqual(page.mode_label.text(), "演练")


if __name__ == "__main__":
    unittest.main()
