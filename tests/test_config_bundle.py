# -*- coding: utf-8 -*-
"""配置包导出、校验、覆盖导入与回滚快照测试（隔离真实配置与模板目录）。"""
import copy
import json
import os
import shutil
import tempfile
import unittest
import uuid
import zipfile
from pathlib import Path
from unittest import mock

from mhxy.core import calib_profiles as calib
from mhxy.core import config as cfg_mod
from mhxy.core import config_bundle as bundle_mod


def _make_source_cfg():
    cfg = copy.deepcopy(cfg_mod.DEFAULT_CONFIG)
    # 纯本机 / 运行时字段：绝不导出，也绝不覆盖目标设备
    cfg["game_dir"] = "C:/OldPC/Game"
    cfg["window_offset"] = [5, -3]
    cfg["float_log"] = {"geometry": "500x120+10+10", "topmost": False}
    cfg["account_launch"]["launcher_path"] = "C:/OldPC/launcher.exe"
    cfg["account_launch"]["launcher_args"] = ["--old"]
    cfg["account_launch"]["profiles"] = [
        {
            "id": "p1",
            "label": "主力号",
            "enabled": True,
            "expected_role_id": "10001",
            "expected_role_name": "剑侠客",
        }
    ]
    cfg["targets"]["selected_hwnds"] = [111, 222]
    cfg["targets"]["captain_hwnd"] = 111
    cfg["targets"]["window_handles"] = [111, 222]
    cfg["targets"]["multi"] = True
    cfg["targets"]["single_index"] = 1
    cfg["targets"]["multi_indices"] = [0, 1]
    cfg["targets"]["max_windows"] = 5
    cfg["targets"]["switch_delay_sec"] = 0.25

    # 全局设置
    cfg["window_title"] = "测试窗口"
    cfg["window_process"] = "MyGame.exe"
    cfg["input_backend"] = "pydirectinput"
    cfg["hotkey_stop"] = "ctrl+F10"
    cfg["failsafe_corner"] = "bottom_left"
    cfg["appearance"] = "dark"
    cfg["humanize"]["speed"] = 2.4
    cfg["hotkeys"]["open_bag"] = ["alt", "b"]

    # 尺寸组与任务配置、标定、模板
    pid1 = calib.get_or_create(cfg, [1521, 1198])
    pid2 = calib.get_or_create(cfg, [1280, 960])
    calib.set_active(cfg, pid1)

    common = cfg["tasks"]["common"]
    common["regions"]["activity_list"] = [10, 20, 300, 400]
    common["templates"]["daily_activity"] = "templates/tm_common_daily.png"
    common["regions_calib"] = {"activity_list": pid1}
    common["templates_calib"] = {"daily_activity": pid1}
    common["calibration_modes"] = {"daily_activity": "common"}

    escort = cfg["tasks"]["escort"]
    escort["dry_run"] = False
    escort["regions"]["scene"] = [0, 0, 1521, 1198]
    escort["templates"]["escort_entry"] = "templates/tm_escort_entry.png"
    calib.set_task_profile(cfg, "escort", pid1)
    calib.set_template_profile(cfg, "escort", "escort_entry", pid2)

    sniper = cfg["tasks"]["sniper"]
    sniper["dry_run"] = False
    sniper["templates"]["sniper_product"] = "templates/tm_sniper_product.png"

    freeclick = cfg["tasks"]["freeclick"]
    freeclick["lists"] = [
        {
            "id": "fc1",
            "name": "日常点点",
            "items": [{"name": "确定", "template": "templates/fc_ok.png"}],
        }
    ]
    freeclick["selected_list"] = "fc1"
    freeclick["items"] = [{"name": "旧项", "template": "templates/fc_legacy.png"}]

    org = cfg["tasks"]["organize_bag"]
    org["templates"]["sort_button"] = "templates/tm_sort_button.png"
    org["items"] = [
        {"name": "金创药", "template": "templates/ob_hp.png", "action": "use"}
    ]

    launch = cfg["tasks"]["launch_login"]
    launch["launcher_size"] = [1000, 700]
    launch["templates"]["start_game"] = "templates/tm_start_game.png"

    teaming = cfg["tasks"]["teaming"]
    teaming["captain_index"] = 2
    teaming["templates"]["team_create"] = "templates/tm_team_create.png"
    teaming["templates"]["leader_id"] = "templates/tm_leader_id.png"
    teaming["leader_id_history"] = [
        {"slot": "templates/tm_leader_id_slot0.png", "label": "01-01 12:00"},
        {"slot": "templates/tm_leader_id_slot1.png", "label": "01-02 12:00"},
    ]
    teaming["leader_id_active"] = 0
    calib.set_template_profile(cfg, "teaming", "leader_id", pid1)

    cfg["tasks"]["dungeon"]["captain_index"] = 1
    cfg["tasks"]["taohaiqu"]["captain_index"] = 2
    return cfg


class ConfigBundleTests(unittest.TestCase):
    def setUp(self):
        base = Path(tempfile.gettempdir()) / (
            "mhxy_bundle_%d_%s" % (os.getpid(), uuid.uuid4().hex[:8])
        )
        self.src_root = base / "src"
        self.dst_root = base / "dst"
        for root in (self.src_root, self.dst_root):
            (root / "templates").mkdir(parents=True, exist_ok=True)
        self.bundle_path = base / "exported.zip"
        self.base = base
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        self._active_patches = []

    def _use_root(self, root):
        for p in self._active_patches:
            p.stop()
        self._active_patches = [
            mock.patch.object(cfg_mod, "PROJECT_ROOT", root),
            mock.patch.object(cfg_mod, "TEMPLATES_DIR", root / "templates"),
            mock.patch.object(cfg_mod, "CONFIG_PATH", root / "config.json"),
            mock.patch.object(cfg_mod, "CONFIG_BACKUP_DIR", root / "config_backups"),
        ]
        for p in self._active_patches:
            p.start()

    def tearDown(self):
        for p in self._active_patches:
            p.stop()

    def _write_templates(self, root, mapping):
        for rel, data in mapping.items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

    def test_export_all_sections_strips_local_fields_and_reports_missing(self):
        self._use_root(self.src_root)
        cfg = _make_source_cfg()
        cfg_mod.save_config(cfg)
        present = {
            "templates/tm_common_daily.png": b"common-daily",
            "templates/tm_escort_entry.png": b"escort-entry",
            "templates/tm_sniper_product.png": b"sniper-product",
            "templates/fc_ok.png": b"fc-ok",
            "templates/fc_legacy.png": b"fc-legacy",
            "templates/tm_sort_button.png": b"sort-btn",
            "templates/ob_hp.png": b"ob-hp",
            "templates/tm_start_game.png": b"start-game",
            "templates/tm_team_create.png": b"team-create",
            "templates/tm_leader_id.png": b"leader-active",
            "templates/tm_leader_id_slot0.png": b"leader-slot0",
            # tm_leader_id_slot1.png 故意缺失
        }
        self._write_templates(self.src_root, present)
        # 孤儿图不应被打包进配置包
        self._write_templates(self.src_root, {"templates/orphan_unused.png": b"orphan"})

        result = bundle_mod.export_bundle(self.bundle_path, bundle_mod.ALL_SECTIONS)

        self.assertEqual(result.path, self.bundle_path)
        self.assertEqual(result.sections, bundle_mod.ALL_SECTIONS)
        self.assertEqual(result.template_count, len(present))
        self.assertEqual(result.profile_count, 2)
        self.assertEqual(result.missing_templates, ("templates/tm_leader_id_slot1.png",))

        with zipfile.ZipFile(self.bundle_path, "r") as zf:
            names = set(zf.namelist())
            self.assertIn("manifest.json", names)
            self.assertIn("config.json", names)
            self.assertNotIn("templates/orphan_unused.png", names)
            for rel, raw in present.items():
                self.assertEqual(zf.read(rel), raw)
            exported_cfg = json.loads(zf.read("config.json").decode("utf-8"))
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))

        self.assertEqual(manifest["schema_version"], bundle_mod.SCHEMA_VERSION)
        self.assertEqual(set(manifest["templates"]), set(present))

        # 纯本机 / 运行时字段绝不出现在导出的 config.json 中
        for banned in ("game_dir", "window_offset", "float_log"):
            self.assertNotIn(banned, exported_cfg)
        self.assertNotIn("launcher_path", exported_cfg.get("account_launch", {}))
        self.assertNotIn("launcher_args", exported_cfg.get("account_launch", {}))
        for banned_target in (
            "selected_hwnds", "captain_hwnd", "window_handles",
            "multi", "single_index", "multi_indices",
        ):
            self.assertNotIn(banned_target, exported_cfg.get("targets", {}))
        for task_name in ("teaming", "dungeon", "taohaiqu"):
            self.assertNotIn("captain_index", exported_cfg["tasks"][task_name])

        # 业务数据完整保留
        self.assertEqual(exported_cfg["calib_profiles"]["active"], 1)
        self.assertEqual(exported_cfg["targets"]["base_size"], [1521, 1198])
        self.assertFalse(exported_cfg["tasks"]["escort"]["dry_run"])
        self.assertEqual(exported_cfg["tasks"]["launch_login"]["launcher_size"], [1000, 700])
        self.assertEqual(exported_cfg["appearance"], "dark")
        self.assertEqual(len(exported_cfg["account_launch"]["profiles"]), 1)

    def test_export_selected_sections_only_includes_chosen_data(self):
        self._use_root(self.src_root)
        cfg = _make_source_cfg()
        cfg_mod.save_config(cfg)
        self._write_templates(self.src_root, {
            "templates/tm_leader_id.png": b"leader-active",
            "templates/tm_leader_id_slot0.png": b"leader-slot0",
            "templates/tm_escort_entry.png": b"escort-entry",
        })

        # 只导出个人账号与角色信息
        result = bundle_mod.export_bundle(self.bundle_path, (bundle_mod.SECTION_PERSONAL,))
        self.assertEqual(result.sections, (bundle_mod.SECTION_PERSONAL,))
        self.assertEqual(result.profile_count, 0)
        with zipfile.ZipFile(self.bundle_path, "r") as zf:
            exported_cfg = json.loads(zf.read("config.json").decode("utf-8"))
            names = set(zf.namelist())
        self.assertIn("templates/tm_leader_id.png", names)
        self.assertIn("templates/tm_leader_id_slot0.png", names)
        self.assertNotIn("templates/tm_escort_entry.png", names)
        self.assertIn("account_launch", exported_cfg)
        self.assertNotIn("calib_profiles", exported_cfg)
        self.assertNotIn("appearance", exported_cfg)
        self.assertNotIn("escort", exported_cfg.get("tasks", {}))

    def test_export_rejects_empty_or_unknown_sections(self):
        self._use_root(self.src_root)
        cfg_mod.save_config(copy.deepcopy(cfg_mod.DEFAULT_CONFIG))
        with self.assertRaises(bundle_mod.BundleError):
            bundle_mod.export_bundle(self.bundle_path, ())
        with self.assertRaises(bundle_mod.BundleError):
            bundle_mod.export_bundle(self.bundle_path, ("unknown_group",))

    def test_inspect_bundle_returns_summary(self):
        self._use_root(self.src_root)
        cfg = _make_source_cfg()
        cfg_mod.save_config(cfg)
        self._write_templates(self.src_root, {
            "templates/tm_escort_entry.png": b"escort",
            "templates/tm_sniper_product.png": b"sniper",
            "templates/tm_leader_id.png": b"leader",
        })
        bundle_mod.export_bundle(self.bundle_path, bundle_mod.ALL_SECTIONS)

        summary = bundle_mod.inspect_bundle(self.bundle_path)
        self.assertEqual(summary.schema_version, bundle_mod.SCHEMA_VERSION)
        self.assertTrue(summary.exported_at)
        self.assertEqual(summary.sections, bundle_mod.ALL_SECTIONS)
        self.assertEqual(summary.profile_sizes, ("1521×1198", "1280×960"))
        self.assertEqual(summary.active_size, "1521×1198")
        self.assertEqual(summary.template_count, 3)
        self.assertEqual(set(summary.live_tasks), {"运镖", "秒装备", "组队"})
        self.assertEqual(summary.account_profile_count, 1)

    def test_inspect_bundle_rejects_corrupt_version_traversal_and_missing_template(self):
        # 1. 非 zip 文件
        corrupt = self.base / "corrupt.zip"
        corrupt.write_bytes(b"not-a-zip")
        with self.assertRaises(bundle_mod.BundleError):
            bundle_mod.inspect_bundle(corrupt)

        # 2. 更高版本 schema
        future = self.base / "future.zip"
        with zipfile.ZipFile(future, "w") as zf:
            zf.writestr("manifest.json", json.dumps({
                "schema_version": bundle_mod.SCHEMA_VERSION + 1,
                "exported_at": "2026-12-28 12:00:00",
                "sections": [bundle_mod.SECTION_GLOBAL],
                "templates": [],
            }))
            zf.writestr("config.json", "{}")
        with self.assertRaisesRegex(bundle_mod.BundleError, "升级"):
            bundle_mod.inspect_bundle(future)

        # 3. 路径穿越成员
        traversal = self.base / "traversal.zip"
        with zipfile.ZipFile(traversal, "w") as zf:
            zf.writestr("manifest.json", json.dumps({
                "schema_version": 1,
                "exported_at": "2026-12-28 12:00:00",
                "sections": [bundle_mod.SECTION_GLOBAL],
                "templates": [],
            }))
            zf.writestr("config.json", "{}")
            zf.writestr("templates/../evil.txt", b"boom")
        with self.assertRaises(bundle_mod.BundleError):
            bundle_mod.inspect_bundle(traversal)

        # 4. 声明的模板文件缺失或为空
        missing_tpl = self.base / "missing_tpl.zip"
        with zipfile.ZipFile(missing_tpl, "w") as zf:
            zf.writestr("manifest.json", json.dumps({
                "schema_version": 1,
                "exported_at": "2026-12-28 12:00:00",
                "sections": [bundle_mod.SECTION_TASKS_CALIB],
                "templates": ["templates/tm_escort_entry.png"],
            }))
            zf.writestr("config.json", "{}")
        with self.assertRaises(bundle_mod.BundleError):
            bundle_mod.inspect_bundle(missing_tpl)

        empty_tpl = self.base / "empty_tpl.zip"
        with zipfile.ZipFile(empty_tpl, "w") as zf:
            zf.writestr("manifest.json", json.dumps({
                "schema_version": 1,
                "exported_at": "2026-12-28 12:00:00",
                "sections": [bundle_mod.SECTION_TASKS_CALIB],
                "templates": ["templates/tm_escort_entry.png"],
            }))
            zf.writestr("config.json", "{}")
            zf.writestr("templates/tm_escort_entry.png", b"")
        with self.assertRaises(bundle_mod.BundleError):
            bundle_mod.inspect_bundle(empty_tpl)

    def _make_target_cfg(self):
        cfg = copy.deepcopy(cfg_mod.DEFAULT_CONFIG)
        cfg["game_dir"] = "D:/NewPC/Game"
        cfg["window_offset"] = [2, 3]
        cfg["float_log"] = {"geometry": "600x160+20+30", "topmost": True}
        cfg["account_launch"]["launcher_path"] = "D:/NewPC/launcher.exe"
        cfg["account_launch"]["launcher_args"] = ["--new"]
        cfg["account_launch"]["profiles"] = [
            {"id": "dst-p1", "label": "目标号", "enabled": True, "expected_role_id": "999", "expected_role_name": "逍遥生"}
        ]
        cfg["targets"]["selected_hwnds"] = [888]
        cfg["targets"]["captain_hwnd"] = 888
        cfg["targets"]["window_handles"] = [888]
        cfg["targets"]["multi"] = False
        cfg["targets"]["single_index"] = 0
        cfg["targets"]["multi_indices"] = [0]
        cfg["targets"]["max_windows"] = 2
        cfg["targets"]["switch_delay_sec"] = 0.5
        cfg["window_title"] = "目标标题"
        cfg["appearance"] = "light"
        pid = calib.get_or_create(cfg, [1024, 768])
        cfg["tasks"]["escort"]["dry_run"] = True
        cfg["tasks"]["escort"]["templates"]["escort_entry"] = "templates/tm_escort_entry.png"
        cfg["tasks"]["teaming"]["captain_index"] = 0
        cfg["tasks"]["teaming"]["templates"]["leader_id"] = "templates/tm_leader_id.png"
        cfg["tasks"]["teaming"]["leader_id_history"] = [
            {"slot": "templates/tm_leader_id_slot0.png", "label": "old0"},
            {"slot": "templates/tm_leader_id_slot1.png", "label": "old1"},
            {"slot": "templates/tm_leader_id_slot2.png", "label": "old2"},
        ]
        cfg["tasks"]["teaming"]["leader_id_active"] = 0
        calib.set_template_profile(cfg, "teaming", "leader_id", pid)
        return cfg

    def test_import_full_bundle_preserves_local_fields_and_roundtrips_backup(self):
        self._use_root(self.src_root)
        src_cfg = _make_source_cfg()
        src_cfg["tasks"]["teaming"]["leader_id_history"] = [
            {"slot": "templates/tm_leader_id_slot0.png", "label": "new0"},
        ]
        cfg_mod.save_config(src_cfg)
        self._write_templates(self.src_root, {
            "templates/tm_common_daily.png": b"new-common",
            "templates/tm_escort_entry.png": b"new-escort",
            "templates/tm_sniper_product.png": b"new-sniper",
            "templates/fc_ok.png": b"new-fc-ok",
            "templates/fc_legacy.png": b"new-fc-legacy",
            "templates/tm_sort_button.png": b"new-sort",
            "templates/ob_hp.png": b"new-hp",
            "templates/tm_start_game.png": b"new-start",
            "templates/tm_team_create.png": b"new-team",
            "templates/tm_leader_id.png": b"new-leader",
            "templates/tm_leader_id_slot0.png": b"new-slot0",
        })
        bundle_mod.export_bundle(self.bundle_path, bundle_mod.ALL_SECTIONS)

        # 切换到目标设备
        self._use_root(self.dst_root)
        dst_cfg = self._make_target_cfg()
        cfg_mod.save_config(dst_cfg)
        self._write_templates(self.dst_root, {
            "templates/tm_escort_entry.png": b"old-escort",
            "templates/tm_leader_id.png": b"old-leader",
            "templates/tm_leader_id_slot0.png": b"old-slot0",
            "templates/tm_leader_id_slot1.png": b"old-slot1",
            "templates/tm_leader_id_slot2.png": b"old-slot2",
            "templates/user_orphan.png": b"keep-me",
        })

        result = bundle_mod.import_bundle(self.bundle_path)
        self.assertTrue(result.backup_path.is_file())
        self.assertEqual(result.backup_path.parent, self.dst_root / "config_backups")
        self.assertEqual(result.active_size, "1521×1198")
        self.assertEqual(result.template_count, 11)

        after = cfg_mod.load_config()
        # 本机字段完整保留
        self.assertEqual(after["game_dir"], "D:/NewPC/Game")
        self.assertEqual(after["window_offset"], [2, 3])
        self.assertEqual(after["float_log"], {"geometry": "600x160+20+30", "topmost": True})
        self.assertEqual(after["account_launch"]["launcher_path"], "D:/NewPC/launcher.exe")
        self.assertEqual(after["account_launch"]["launcher_args"], ["--new"])
        self.assertEqual(after["targets"]["selected_hwnds"], [888])
        self.assertEqual(after["targets"]["captain_hwnd"], 888)
        self.assertEqual(after["tasks"]["teaming"]["captain_index"], 0)
        # 导入数据已覆盖且保留实战开关
        self.assertEqual(after["window_title"], "测试窗口")
        self.assertEqual(after["appearance"], "dark")
        self.assertEqual(after["targets"]["max_windows"], 5)
        self.assertEqual(after["targets"]["base_size"], [1521, 1198])
        self.assertFalse(after["tasks"]["escort"]["dry_run"])
        self.assertEqual(after["account_launch"]["profiles"][0]["label"], "主力号")
        self.assertEqual((self.dst_root / "templates/tm_escort_entry.png").read_bytes(), b"new-escort")
        self.assertEqual((self.dst_root / "templates/tm_leader_id.png").read_bytes(), b"new-leader")
        self.assertEqual((self.dst_root / "templates/tm_leader_id_slot0.png").read_bytes(), b"new-slot0")
        # 多余旧队长槽已清理，其他孤儿图保留
        self.assertFalse((self.dst_root / "templates/tm_leader_id_slot1.png").exists())
        self.assertFalse((self.dst_root / "templates/tm_leader_id_slot2.png").exists())
        self.assertEqual((self.dst_root / "templates/user_orphan.png").read_bytes(), b"keep-me")

        # 回滚快照本身是标准配置包，可直接导回还原
        bundle_mod.import_bundle(result.backup_path)
        restored = cfg_mod.load_config()
        self.assertEqual(restored["window_title"], "目标标题")
        self.assertTrue(restored["tasks"]["escort"]["dry_run"])
        self.assertEqual(restored["account_launch"]["profiles"][0]["label"], "目标号")
        self.assertEqual(restored["targets"]["base_size"], [1024, 768])
        self.assertEqual((self.dst_root / "templates/tm_leader_id_slot2.png").read_bytes(), b"old-slot2")

    def test_import_partial_personal_only_keeps_other_sections_and_clears_leader_calib(self):
        self._use_root(self.src_root)
        src_cfg = _make_source_cfg()
        src_cfg["tasks"]["teaming"]["leader_id_history"] = [
            {"slot": "templates/tm_leader_id_slot0.png", "label": "only0"},
        ]
        cfg_mod.save_config(src_cfg)
        self._write_templates(self.src_root, {
            "templates/tm_leader_id.png": b"src-leader",
            "templates/tm_leader_id_slot0.png": b"src-slot0",
        })
        bundle_mod.export_bundle(self.bundle_path, (bundle_mod.SECTION_PERSONAL,))

        self._use_root(self.dst_root)
        dst_cfg = self._make_target_cfg()
        cfg_mod.save_config(dst_cfg)
        self._write_templates(self.dst_root, {
            "templates/tm_escort_entry.png": b"dst-escort",
            "templates/tm_leader_id.png": b"dst-leader",
            "templates/tm_leader_id_slot0.png": b"dst-slot0",
            "templates/tm_leader_id_slot1.png": b"dst-slot1",
        })

        bundle_mod.import_bundle(self.bundle_path)
        after = cfg_mod.load_config()
        # 未包含的全局设置与任务配置/尺寸组保持原样
        self.assertEqual(after["window_title"], "目标标题")
        self.assertEqual(after["targets"]["base_size"], [1024, 768])
        self.assertTrue(after["tasks"]["escort"]["dry_run"])
        self.assertEqual((self.dst_root / "templates/tm_escort_entry.png").read_bytes(), b"dst-escort")
        # 个人组已更新，且 leader_id 尺寸组指针被置空防错配
        self.assertEqual(after["account_launch"]["profiles"][0]["label"], "主力号")
        self.assertIsNone(calib.template_profile(after, "teaming", "leader_id"))
        self.assertEqual((self.dst_root / "templates/tm_leader_id.png").read_bytes(), b"src-leader")
        self.assertFalse((self.dst_root / "templates/tm_leader_id_slot1.png").exists())

    def test_import_rolls_back_templates_when_save_config_fails(self):
        self._use_root(self.src_root)
        src_cfg = _make_source_cfg()
        src_cfg["tasks"]["teaming"]["leader_id_history"] = [
            {"slot": "templates/tm_leader_id_slot0.png", "label": "new0"},
        ]
        cfg_mod.save_config(src_cfg)
        self._write_templates(self.src_root, {
            "templates/tm_escort_entry.png": b"new-escort",
            "templates/tm_leader_id.png": b"new-leader",
            "templates/tm_leader_id_slot0.png": b"new-slot0",
        })
        bundle_mod.export_bundle(self.bundle_path, bundle_mod.ALL_SECTIONS)

        self._use_root(self.dst_root)
        dst_cfg = self._make_target_cfg()
        cfg_mod.save_config(dst_cfg)
        self._write_templates(self.dst_root, {
            "templates/tm_escort_entry.png": b"old-escort",
            "templates/tm_leader_id.png": b"old-leader",
            "templates/tm_leader_id_slot0.png": b"old-slot0",
            "templates/tm_leader_id_slot1.png": b"old-slot1",
        })

        with mock.patch.object(cfg_mod, "save_config", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(bundle_mod.BundleError, "回滚"):
                bundle_mod.import_bundle(self.bundle_path)

        self.assertEqual((self.dst_root / "templates/tm_escort_entry.png").read_bytes(), b"old-escort")
        self.assertEqual((self.dst_root / "templates/tm_leader_id.png").read_bytes(), b"old-leader")
        self.assertEqual((self.dst_root / "templates/tm_leader_id_slot0.png").read_bytes(), b"old-slot0")
        self.assertEqual((self.dst_root / "templates/tm_leader_id_slot1.png").read_bytes(), b"old-slot1")
        self.assertEqual(cfg_mod.load_config()["window_title"], "目标标题")

    def test_import_tasks_only_does_not_leak_source_leader_calib(self):
        self._use_root(self.src_root)
        src_cfg = _make_source_cfg()
        calib.set_template_profile(src_cfg, "teaming", "leader_id", 2)
        cfg_mod.save_config(src_cfg)
        self._write_templates(self.src_root, {"templates/tm_escort_entry.png": b"src-escort"})
        bundle_mod.export_bundle(self.bundle_path, (bundle_mod.SECTION_TASKS_CALIB,))

        with zipfile.ZipFile(self.bundle_path, "r") as zf:
            exported = json.loads(zf.read("config.json").decode("utf-8"))
        self.assertNotIn("leader_id", exported["tasks"]["teaming"].get("templates_calib", {}))

        self._use_root(self.dst_root)
        dst_cfg = self._make_target_cfg()  # 目标机 leader_id 指针 = 1
        cfg_mod.save_config(dst_cfg)
        self._write_templates(self.dst_root, {"templates/tm_leader_id.png": b"dst-leader"})
        bundle_mod.import_bundle(self.bundle_path)
        after = cfg_mod.load_config()
        # 新配置中组 1 仍存在，保留目标机自身 leader_id 指针而不是源机的组 2
        self.assertEqual(calib.template_profile(after, "teaming", "leader_id"), 1)
        self.assertEqual((self.dst_root / "templates/tm_leader_id.png").read_bytes(), b"dst-leader")

    def test_import_global_only_preserves_legacy_base_size(self):
        self._use_root(self.src_root)
        src_cfg = copy.deepcopy(cfg_mod.DEFAULT_CONFIG)
        src_cfg["window_title"] = "新标题"
        cfg_mod.save_config(src_cfg)
        bundle_mod.export_bundle(self.bundle_path, (bundle_mod.SECTION_GLOBAL,))

        self._use_root(self.dst_root)
        dst_cfg = copy.deepcopy(cfg_mod.DEFAULT_CONFIG)
        dst_cfg["calib_profiles"] = {"items": [], "active": None}
        dst_cfg["targets"]["base_size"] = [1280, 720]
        cfg_mod.save_config(dst_cfg)
        bundle_mod.import_bundle(self.bundle_path)
        after = cfg_mod.load_config()
        self.assertEqual(after["window_title"], "新标题")
        self.assertEqual(after["targets"]["base_size"], [1280, 720])

    def test_import_legacy_leader_active_without_history_keeps_image(self):
        self._use_root(self.src_root)
        src_cfg = copy.deepcopy(cfg_mod.DEFAULT_CONFIG)
        src_cfg["tasks"]["teaming"]["templates"]["leader_id"] = "templates/tm_leader_id.png"
        src_cfg["tasks"]["teaming"]["leader_id_history"] = []
        cfg_mod.save_config(src_cfg)
        self._write_templates(self.src_root, {"templates/tm_leader_id.png": b"legacy-leader"})
        bundle_mod.export_bundle(self.bundle_path, (bundle_mod.SECTION_PERSONAL,))

        self._use_root(self.dst_root)
        cfg_mod.save_config(self._make_target_cfg())
        bundle_mod.import_bundle(self.bundle_path)
        self.assertEqual((self.dst_root / "templates/tm_leader_id.png").read_bytes(), b"legacy-leader")


if __name__ == "__main__":
    unittest.main()
