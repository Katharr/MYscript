# -*- coding: utf-8 -*-
"""Qt 设置页配置包导出/导入交互与主窗口联动测试（offscreen 隔离真实配置与模板）。"""
import copy
import os
import shutil
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QDialog, QMessageBox

from mhxy.core import calib_profiles as calib
from mhxy.core import config as cfg_mod
from mhxy.core import config_bundle as bundle_mod
from mhxy.core.runtime import RuntimeService
from mhxy.qtui.main import get_application
from mhxy.qtui.settings_page import ExportSectionsDialog, SettingsPage
from mhxy.qtui.window import MainWindow


class QtConfigBundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = get_application(["config-bundle-tests", "-platform", "offscreen"])

    def setUp(self):
        base = Path(tempfile.gettempdir()) / (
            "mhxy_qt_bundle_%d_%s" % (os.getpid(), uuid.uuid4().hex[:8])
        )
        self.root = base / "app"
        (self.root / "templates").mkdir(parents=True, exist_ok=True)
        self.bundle_path = base / "bundle.zip"
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        for target, value in (
            ("PROJECT_ROOT", self.root),
            ("TEMPLATES_DIR", self.root / "templates"),
            ("CONFIG_PATH", self.root / "config.json"),
            ("CONFIG_BACKUP_DIR", self.root / "config_backups"),
        ):
            p = patch.object(cfg_mod, target, value)
            p.start()
            self.addCleanup(p.stop)
        cfg_mod.save_config(copy.deepcopy(cfg_mod.DEFAULT_CONFIG))
        self.runtime = RuntimeService()
        for target, value in (
            ("mhxy.qtui.window.scan_windows", []),
            ("mhxy.core.runtime.get_runtime", self.runtime),
            ("mhxy.qtui.task_page.get_runtime", self.runtime),
        ):
            p = patch(target, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def widget(self, widget):
        self.addCleanup(widget.deleteLater)
        self.addCleanup(widget.close)
        return widget

    def window(self):
        win = self.widget(MainWindow(QSettings(str(self.root / "ui.ini"), QSettings.Format.IniFormat)))
        win.scan_timer.stop()
        win.runtime_timer.stop()
        return win

    def test_export_dialog_defaults_all_checked_and_blocks_empty(self):
        dialog = self.widget(ExportSectionsDialog())
        self.assertEqual(dialog.selected_sections(), bundle_mod.ALL_SECTIONS)
        self.assertTrue(dialog.export_button.isEnabled())
        for box in dialog.checkboxes.values():
            box.setChecked(False)
        self.assertEqual(dialog.selected_sections(), ())
        self.assertFalse(dialog.export_button.isEnabled())
        dialog.checkboxes[bundle_mod.SECTION_GLOBAL].setChecked(True)
        self.assertTrue(dialog.export_button.isEnabled())
        self.assertEqual(dialog.selected_sections(), (bundle_mod.SECTION_GLOBAL,))

    def test_settings_export_creates_bundle_with_selected_sections(self):
        cfg = cfg_mod.load_config()
        cfg["window_title"] = "待导出窗口"
        cfg_mod.save_config(cfg)
        page = self.widget(SettingsPage())
        with patch.object(ExportSectionsDialog, "exec", return_value=QDialog.DialogCode.Accepted), \
             patch.object(ExportSectionsDialog, "selected_sections", return_value=(bundle_mod.SECTION_GLOBAL,)), \
             patch("mhxy.qtui.settings_page.QFileDialog.getSaveFileName", return_value=(str(self.bundle_path), "")), \
             patch("mhxy.qtui.settings_page.QMessageBox.information") as info:
            self.assertTrue(page.export_config())
            info.assert_called_once()
        self.assertTrue(self.bundle_path.is_file())
        summary = bundle_mod.inspect_bundle(self.bundle_path)
        self.assertEqual(summary.sections, (bundle_mod.SECTION_GLOBAL,))
        self.assertIn("已导出", page.status.text())

    def test_settings_import_updates_main_window_without_resizing_windows(self):
        # 构造源配置包：夜间主题 + 实战启动登录 + 1 个角色档案 + 尺寸组
        src = copy.deepcopy(cfg_mod.DEFAULT_CONFIG)
        src["appearance"] = "dark"
        src["window_title"] = "导入后标题"
        src["account_launch"]["profiles"] = [
            {"id": "imp1", "label": "迁移号", "enabled": True, "expected_role_id": "123", "expected_role_name": "骨精灵"}
        ]
        src["tasks"]["launch_login"]["dry_run"] = False
        calib.get_or_create(src, [1521, 1198])
        src["tasks"]["escort"]["templates"]["escort_entry"] = "templates/tm_escort_entry.png"
        (self.root / "templates/tm_escort_entry.png").write_bytes(b"escort-bytes")
        bundle_mod.export_bundle(self.bundle_path, bundle_mod.ALL_SECTIONS, cfg=src)

        # 重置目标配置为白天主题 + 演练 + 无档案
        dst = copy.deepcopy(cfg_mod.DEFAULT_CONFIG)
        dst["appearance"] = "light"
        cfg_mod.save_config(dst)
        (self.root / "templates/tm_escort_entry.png").write_bytes(b"old-bytes")

        original_appearance = self.app.property("appearance")
        from mhxy.qtui import theme as T
        self.addCleanup(lambda: T.apply_theme(self.app, original_appearance))

        win = self.window()
        win.show_page("escort")
        escort_page = win.pages["escort"]
        self.assertEqual(escort_page.mode_label.text(), "演练")
        win.show_page("settings")
        settings = win.pages["settings"]
        spy = QSignalSpy(settings.config_changed)

        with patch("mhxy.qtui.settings_page.QFileDialog.getOpenFileName", return_value=(str(self.bundle_path), "")), \
             patch("mhxy.qtui.settings_page.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes) as confirm, \
             patch("mhxy.qtui.settings_page.QMessageBox.information") as info, \
             patch("mhxy.qtui.window.run_window_action") as win_action:
            self.assertTrue(settings.import_config())
            confirm.assert_called_once()
            # 确认框提示保留实战与尺寸组
            confirm_text = confirm.call_args.args[2]
            self.assertIn("1521×1198", confirm_text)
            self.assertIn("实战", confirm_text)
            info.assert_called_once()
            win_action.assert_not_called()

        self.assertEqual(spy.count(), 1)
        self.assertEqual(self.app.property("appearance"), "dark")
        self.assertEqual(win._settings.value("window/v3Appearance"), "dark")
        self.assertEqual(settings.window_title.text(), "导入后标题")
        self.assertTrue(win.role_page.live.isChecked())
        self.assertEqual(win.role_page.cfg["account_launch"]["profiles"][0]["label"], "迁移号")
        self.assertEqual((self.root / "templates/tm_escort_entry.png").read_bytes(), b"escort-bytes")
        # 切换一个含实战的任务包再测任务页刷新：补测不含 GLOBAL 时不覆写主题偏好
        src_tasks = copy.deepcopy(cfg_mod.DEFAULT_CONFIG)
        src_tasks["tasks"]["escort"]["dry_run"] = False
        tasks_bundle = self.bundle_path.with_name("tasks_only.zip")
        bundle_mod.export_bundle(tasks_bundle, (bundle_mod.SECTION_TASKS_CALIB,), cfg=src_tasks)
        win._settings.setValue("window/v3Appearance", "dark")
        dst_cfg = cfg_mod.load_config()
        dst_cfg["appearance"] = "light"
        cfg_mod.save_config(dst_cfg)
        with patch("mhxy.qtui.settings_page.QFileDialog.getOpenFileName", return_value=(str(tasks_bundle), "")), \
             patch("mhxy.qtui.settings_page.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes), \
             patch("mhxy.qtui.settings_page.QMessageBox.information"):
            self.assertTrue(settings.import_config())
        self.assertEqual(escort_page.mode_label.text(), "实战")
        self.assertEqual(win._settings.value("window/v3Appearance"), "dark")

    def test_settings_import_button_disabled_when_locked(self):
        win = self.window()
        win.show_page("settings")
        settings = win.pages["settings"]
        self.assertTrue(settings.import_button.isEnabled())
        settings.set_interaction_locked(True)
        self.assertFalse(settings.import_button.isEnabled())
        self.assertFalse(settings.import_config())
        settings.set_interaction_locked(False)
        self.assertTrue(settings.import_button.isEnabled())


if __name__ == "__main__":
    unittest.main()
