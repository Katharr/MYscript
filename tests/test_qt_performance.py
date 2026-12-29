"""Qt 启动速度、空闲轮询与配置深合并的性能回归测试。"""

import copy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QSettings

from mhxy.core import config as C
from mhxy.qtui import theme as T, widgets as W
from mhxy.qtui.main import get_application


class ConfigMergePerformanceTests(unittest.TestCase):
    def test_deep_merge_matches_semantics_and_isolates_mutable_objects(self):
        base = {
            "a": 1,
            "nested": {"x": 10, "y": [1, 2], "deep": {"k": "v"}},
            "keep": {"m": [3, 4]},
        }
        new = {
            "nested": {"y": [9], "z": 30, "deep": {"k2": "v2"}},
            "extra": {"items": [{"n": 1}]},
        }
        merged = C._deep_merge(base, new)
        self.assertEqual(merged["a"], 1)
        self.assertEqual(merged["nested"], {"x": 10, "y": [9], "z": 30, "deep": {"k": "v", "k2": "v2"}})
        self.assertEqual(merged["keep"], {"m": [3, 4]})
        self.assertEqual(merged["extra"], {"items": [{"n": 1}]})

        # 修改结果不得污染 base / new
        merged["keep"]["m"].append(99)
        merged["nested"]["y"].append(88)
        merged["extra"]["items"][0]["n"] = 7
        self.assertEqual(base["keep"]["m"], [3, 4])
        self.assertEqual(new["nested"]["y"], [9])
        self.assertEqual(new["extra"]["items"][0]["n"], 1)

    def test_lightweight_metadata_helpers(self):
        steps = C.normalize_daily_steps([
            {"task": "escort", "enabled": False},
            {"task": "invalid", "enabled": True},
            {"task": "escort", "enabled": True},
        ])
        self.assertEqual(steps[0], {"task": "escort", "enabled": False})
        self.assertEqual([s["task"] for s in steps], ["escort", "treasure_map", "secret_realm", "dungeon"])
        cfg = copy.deepcopy(C.DEFAULT_CONFIG)
        self.assertTrue(C.task_dry_run(cfg, "treasure_map"))
        cfg["tasks"]["treasure_map"]["dry_run"] = False
        self.assertFalse(C.task_dry_run(cfg, "treasure_map"))

    def test_load_config_cache_isolates_copies_and_invalidates_on_save(self):
        with tempfile.TemporaryDirectory(prefix="mhxy_cfg_cache_") as tmp:
            cfg_path = Path(tmp) / "config.json"
            bak_dir = Path(tmp) / "backups"
            with patch.object(C, "CONFIG_PATH", cfg_path), \
                 patch.object(C, "CONFIG_BACKUP_DIR", bak_dir), \
                 patch.object(C, "_CONFIG_CACHE", (None, None)):
                initial = C._clone_json(C.DEFAULT_CONFIG)
                C.save_config(initial, force=True)
                loaded1 = C.load_config()
                loaded1["tasks"]["treasure_map"]["dry_run"] = False
                loaded2 = C.load_config()
                self.assertTrue(loaded2["tasks"]["treasure_map"]["dry_run"])

                loaded2["tasks"]["treasure_map"]["dry_run"] = False
                C.save_config(loaded2)
                loaded3 = C.load_config()
                self.assertFalse(loaded3["tasks"]["treasure_map"]["dry_run"])


class QtPerformanceRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = get_application(["perf-tests", "-platform", "offscreen"])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="mhxy_perf_")
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(T.apply_theme, self.app, "light")

    def test_startup_does_not_import_heavy_task_or_cv_modules(self):
        code = (
            "import sys\n"
            "from unittest.mock import patch\n"
            "from PySide6.QtCore import QSettings\n"
            "from mhxy.qtui.main import get_application\n"
            "from mhxy.qtui.window import MainWindow, scan_windows\n"
            "app = get_application(['probe', '-platform', 'offscreen'])\n"
            "with patch.object(MainWindow, 'refresh_windows'):\n"
            "    w = MainWindow(settings=QSettings('MHXY', 'PerfProbeTest'))\n"
            "    w.scan_timer.stop(); w.runtime_timer.stop()\n"
            "    w.show(); app.processEvents()\n"
            "    heavy_ui = [m for m in ('mhxy.tasks.daily', 'mhxy.qtui.daily_page', "
            "                            'mhxy.core.window', 'numpy', 'cv2', 'pygetwindow') if m in sys.modules]\n"
            "    scan_windows(w.cfg)\n"
            "    heavy_scan = [m for m in ('numpy', 'cv2', 'pygetwindow') if m in sys.modules]\n"
            "    print('HEAVY_UI=' + ','.join(heavy_ui))\n"
            "    print('HEAVY_SCAN=' + ','.join(heavy_scan))\n"
            "    w.close()\n"
        )
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        self.assertIn("HEAVY_UI=\n", proc.stdout, proc.stdout + proc.stderr)
        self.assertIn("HEAVY_SCAN=\n", proc.stdout, proc.stdout + proc.stderr)

    def test_task_nav_item_skips_redundant_style_updates(self):
        item = W.TaskNavItem("treasure_map", "宝图", "演练安全态")
        self.addCleanup(item.deleteLater)
        self.addCleanup(item.close)
        pal = T.current_palette()
        item.update_view(False, "演练安全态", "warn", False, pal, "light")
        with patch.object(item.indicator, "setStyleSheet") as set_ind, \
             patch.object(item.title_lbl, "setStyleSheet") as set_title, \
             patch.object(item.sub_lbl, "setStyleSheet") as set_sub:
            item.update_view(False, "演练安全态", "warn", False, pal, "light")
            set_ind.assert_not_called()
            set_title.assert_not_called()
            set_sub.assert_not_called()

    def test_apply_theme_short_circuits_when_unchanged(self):
        T.apply_theme(self.app, "light")
        with patch.object(self.app, "setStyleSheet") as set_qss, \
             patch.object(self.app, "setPalette") as set_pal:
            T.apply_theme(self.app, "light")
            set_qss.assert_not_called()
            set_pal.assert_not_called()

    def test_idle_pump_launch_skips_redundant_update_strip(self):
        from mhxy.qtui.window import MainWindow

        cfg = copy.deepcopy(C.DEFAULT_CONFIG)
        settings = QSettings(str(Path(self.temp.name) / "ui.ini"), QSettings.Format.IniFormat)
        with patch("mhxy.core.config.load_config", side_effect=lambda: copy.deepcopy(cfg)), \
             patch("mhxy.qtui.window.MainWindow.refresh_windows"), \
             patch("mhxy.qtui.window.MainWindow._fit_work_area"):
            w = MainWindow(settings=settings)
            w.scan_timer.stop()
            w.runtime_timer.stop()
            self.addCleanup(w.deleteLater)
            self.addCleanup(w.close)
            w.show()
            self.app.processEvents()
            w._pump_launch()
            with patch.object(w, "_update_strip") as update_strip:
                for _ in range(10):
                    w._pump_launch()
                update_strip.assert_not_called()
            self.assertEqual(w.runtime_timer.interval(), 250)


if __name__ == "__main__":
    unittest.main()
