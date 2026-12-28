# -*- coding: utf-8 -*-
"""单文件 .zip 配置包导出、校验与覆盖导入；纯逻辑、零 GUI 依赖。

遵循 docs/adr/0001-config-bundle-migration.md 的三分组边界与本机隔离约定：
- 纯本机路径、窗口句柄、屏幕坐标、本机点击偏移与经验链历史库永不导出。
- 导出宽容（缺失模板记录并提示），导入严格原子校验且导入前生成同格式回滚快照。
- 模板路径统一通过 cfg_mod.PROJECT_ROOT 动态解析，便于打包运行与测试隔离。
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile
import time
import zipfile

from . import calib_profiles as calib
from . import config as cfg_mod
from . import leader_history

SCHEMA_VERSION = 1

SECTION_TASKS_CALIB = "tasks_calibration"
SECTION_GLOBAL = "global_settings"
SECTION_PERSONAL = "personal_account"
ALL_SECTIONS = (SECTION_TASKS_CALIB, SECTION_GLOBAL, SECTION_PERSONAL)

SECTION_META = {
    SECTION_TASKS_CALIB: {
        "title": "任务配置、标定与尺寸组",
        "description": "全部任务参数与演练/实战开关、通用/专属标定、模板图片、游戏窗口尺寸组及启动器标定尺寸",
    },
    SECTION_GLOBAL: {
        "title": "全局设置与操作习惯",
        "description": "窗口识别规则、输入后端、急停键与急停角、拟人化速度、快捷键及界面外观",
    },
    SECTION_PERSONAL: {
        "title": "个人账号与角色信息",
        "description": "一键登录角色列表（不含启动器路径），以及组队队长 ID 激活图与历史槽",
    },
}

_GLOBAL_TOP_KEYS = (
    "window_title",
    "window_process",
    "input_backend",
    "hotkey_stop",
    "failsafe_corner",
    "appearance",
    "humanize",
    "hotkeys",
    "game_hotkeys",
)
_GLOBAL_TARGET_KEYS = ("max_windows", "switch_delay_sec")
_CAPTAIN_INDEX_TASKS = ("teaming", "dungeon", "taohaiqu")

_TASK_LABELS = {
    "launch_login": "启动登录",
    "sniper": "秒装备",
    "experience": "经验链",
    "freeclick": "自由点击",
    "treasure_map": "宝图",
    "escort": "运镖",
    "secret_realm": "秘境降妖",
    "teaming": "组队",
    "organize_bag": "整理背包",
    "taohaiqu": "蹈海去",
}


class BundleError(RuntimeError):
    """配置包导出、校验或导入失败；消息可直接展示给用户。"""


@dataclass(frozen=True)
class ExportResult:
    path: Path
    sections: tuple[str, ...]
    template_count: int
    profile_count: int
    missing_templates: tuple[str, ...]


@dataclass(frozen=True)
class BundleSummary:
    schema_version: int
    exported_at: str
    sections: tuple[str, ...]
    profile_sizes: tuple[str, ...]
    active_size: str | None
    template_count: int
    live_tasks: tuple[str, ...]
    account_profile_count: int


@dataclass(frozen=True)
class ImportResult:
    sections: tuple[str, ...]
    backup_path: Path
    template_count: int
    active_size: str | None
    live_tasks: tuple[str, ...]


def _normalize_sections(sections) -> tuple[str, ...]:
    if not sections:
        raise BundleError("请至少选择一个导出分组。")
    selected = []
    for item in sections:
        if item not in SECTION_META:
            raise BundleError(f"包含未知的配置分组：{item}")
        if item not in selected:
            selected.append(item)
    return tuple(sec for sec in ALL_SECTIONS if sec in selected)


def _norm_template_rel(raw) -> str | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip().replace("\\", "/")
    if not text:
        return None
    if os.path.isabs(text) or text.startswith("/"):
        return None
    parts = text.split("/")
    if len(parts) != 2 or parts[0] != "templates" or parts[1] in ("", ".", ".."):
        return None
    return f"templates/{parts[1]}"


def _add_template_ref(refs: list[str], seen: set[str], raw) -> None:
    rel = _norm_template_rel(raw)
    if rel and rel not in seen:
        seen.add(rel)
        refs.append(rel)


def _collect_live_tasks(tasks_cfg: dict) -> tuple[str, ...]:
    live = []
    if not isinstance(tasks_cfg, dict):
        return ()
    for name, tc in tasks_cfg.items():
        if isinstance(tc, dict) and tc.get("dry_run") is False:
            live.append(_TASK_LABELS.get(name, name))
    return tuple(live)


def _extract_section_payload(cfg: dict, sections: tuple[str, ...]) -> tuple[dict, list[str]]:
    payload: dict = {}
    refs: list[str] = []
    seen: set[str] = set()
    src_tasks = cfg.get("tasks") if isinstance(cfg.get("tasks"), dict) else {}

    if SECTION_GLOBAL in sections:
        for key in _GLOBAL_TOP_KEYS:
            if key in cfg:
                payload[key] = copy.deepcopy(cfg[key])
        src_targets = cfg.get("targets") if isinstance(cfg.get("targets"), dict) else {}
        targets_out = {k: copy.deepcopy(src_targets[k]) for k in _GLOBAL_TARGET_KEYS if k in src_targets}
        if targets_out:
            payload.setdefault("targets", {}).update(targets_out)

    if SECTION_TASKS_CALIB in sections:
        if "calib_profiles" in cfg:
            payload["calib_profiles"] = copy.deepcopy(cfg["calib_profiles"])
        active_size = calib.active_size(cfg)
        payload.setdefault("targets", {})["base_size"] = copy.deepcopy(active_size)
        tasks_out = payload.setdefault("tasks", {})
        for name, raw_tc in src_tasks.items():
            if not isinstance(raw_tc, dict):
                continue
            tc = copy.deepcopy(raw_tc)
            if name in _CAPTAIN_INDEX_TASKS:
                tc.pop("captain_index", None)
            if name == "teaming":
                tc.pop("leader_id_history", None)
                tc.pop("leader_id_active", None)
                if isinstance(tc.get("templates"), dict):
                    tc["templates"].pop("leader_id", None)
                if SECTION_PERSONAL not in sections and isinstance(tc.get("templates_calib"), dict):
                    tc["templates_calib"].pop("leader_id", None)
            tasks_out[name] = tc
            # 收集任务模板引用
            templates = tc.get("templates")
            if isinstance(templates, dict):
                for val in templates.values():
                    _add_template_ref(refs, seen, val)
            if name == "freeclick":
                for fc_list in tc.get("lists") or []:
                    if isinstance(fc_list, dict):
                        for item in fc_list.get("items") or []:
                            if isinstance(item, dict):
                                _add_template_ref(refs, seen, item.get("template"))
                for item in tc.get("items") or []:
                    if isinstance(item, dict):
                        _add_template_ref(refs, seen, item.get("template"))
            elif name == "organize_bag":
                for item in tc.get("items") or []:
                    if isinstance(item, dict):
                        _add_template_ref(refs, seen, item.get("template"))

    if SECTION_PERSONAL in sections:
        launch = cfg.get("account_launch") if isinstance(cfg.get("account_launch"), dict) else {}
        payload["account_launch"] = {"profiles": copy.deepcopy(launch.get("profiles") or [])}
        teaming = src_tasks.get("teaming") if isinstance(src_tasks.get("teaming"), dict) else {}
        teaming_out = payload.setdefault("tasks", {}).setdefault("teaming", {})
        leader_id = (teaming.get("templates") or {}).get("leader_id") if isinstance(teaming.get("templates"), dict) else None
        teaming_out.setdefault("templates", {})["leader_id"] = copy.deepcopy(leader_id)
        history = copy.deepcopy(teaming.get("leader_id_history") or [])
        teaming_out["leader_id_history"] = history
        teaming_out["leader_id_active"] = copy.deepcopy(teaming.get("leader_id_active", 0))
        _add_template_ref(refs, seen, leader_id)
        for entry in history:
            if isinstance(entry, dict):
                _add_template_ref(refs, seen, entry.get("slot"))

    return payload, sorted(refs)


def _template_abs_path(rel: str) -> Path:
    return Path(cfg_mod.PROJECT_ROOT) / rel


def _build_summary_dict(exported_at: str, sections: tuple[str, ...], payload: dict, template_count: int) -> dict:
    profile_sizes = tuple(calib.size_text(p) for p in calib.items(payload)) if SECTION_TASKS_CALIB in sections else ()
    active_prof = calib.active(payload) if SECTION_TASKS_CALIB in sections else None
    active_size = calib.size_text(active_prof) if active_prof else None
    live_tasks = _collect_live_tasks(payload.get("tasks") or {}) if SECTION_TASKS_CALIB in sections else ()
    account_count = (
        len((payload.get("account_launch") or {}).get("profiles") or [])
        if SECTION_PERSONAL in sections
        else 0
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "exported_at": exported_at,
        "sections": list(sections),
        "profile_sizes": list(profile_sizes),
        "active_size": active_size,
        "template_count": template_count,
        "live_tasks": list(live_tasks),
        "account_profile_count": account_count,
    }


def export_bundle(dest_path, sections, *, cfg: dict | None = None) -> ExportResult:
    """将指定分组的配置与模板打包为单个 .zip 配置包。"""
    norm_sections = _normalize_sections(sections)
    source_cfg = cfg_mod.load_config() if cfg is None else cfg
    payload, refs = _extract_section_payload(source_cfg, norm_sections)

    included: list[str] = []
    missing: list[str] = []
    blobs: dict[str, bytes] = {}
    for rel in refs:
        fpath = _template_abs_path(rel)
        if not fpath.is_file():
            missing.append(rel)
            continue
        blobs[rel] = fpath.read_bytes()
        included.append(rel)

    exported_at = time.strftime("%Y-%m-%d %H:%M:%S")
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "exported_at": exported_at,
        "sections": list(norm_sections),
        "templates": included,
        "summary": _build_summary_dict(exported_at, norm_sections, payload, len(included)),
    }

    dest = Path(dest_path)
    tmp = dest.with_name(dest.name + ".tmp")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
            zf.writestr("config.json", json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
            for rel in included:
                zf.writestr(rel, blobs[rel])
        os.replace(tmp, dest)
    except OSError as exc:
        raise BundleError(f"导出配置包失败：{exc}") from exc
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass

    profile_count = len(calib.items(payload)) if SECTION_TASKS_CALIB in norm_sections else 0
    return ExportResult(
        path=dest,
        sections=norm_sections,
        template_count=len(included),
        profile_count=profile_count,
        missing_templates=tuple(missing),
    )


def _is_safe_member_name(name: str) -> bool:
    if not isinstance(name, str) or not name:
        return False
    if "\\" in name or name.startswith("/") or os.path.isabs(name):
        return False
    if name in ("manifest.json", "config.json"):
        return True
    parts = name.split("/")
    return len(parts) == 2 and parts[0] == "templates" and parts[1] not in ("", ".", "..")


def _read_and_validate_bundle(src_path) -> tuple[BundleSummary, dict, dict[str, bytes]]:
    src = Path(src_path)
    if not src.is_file():
        raise BundleError("配置包文件不存在。")
    try:
        zf = zipfile.ZipFile(src, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise BundleError(f"配置包已损坏或不是有效的 zip 文件：{exc}") from exc

    with zf:
        names = zf.namelist()
        for name in names:
            if not _is_safe_member_name(name):
                raise BundleError(f"配置包包含非法文件路径：{name}")
        name_set = set(names)
        if "manifest.json" not in name_set or "config.json" not in name_set:
            raise BundleError("配置包缺少 manifest.json 或 config.json。")

        try:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            payload = json.loads(zf.read("config.json").decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, zipfile.BadZipFile, OSError) as exc:
            raise BundleError(f"配置包元数据损坏：{exc}") from exc

        if not isinstance(manifest, dict) or not isinstance(payload, dict):
            raise BundleError("配置包内容格式无效。")

        version = manifest.get("schema_version")
        if type(version) is not int or version < 1:
            raise BundleError("配置包版本信息无效。")
        if version > SCHEMA_VERSION:
            raise BundleError(f"配置包版本（v{version}）高于当前软件支持版本（v{SCHEMA_VERSION}），请升级软件后再导入。")

        raw_sections = manifest.get("sections")
        if not isinstance(raw_sections, list):
            raise BundleError("配置包分组信息无效。")
        sections = _normalize_sections(raw_sections)

        raw_templates = manifest.get("templates")
        if not isinstance(raw_templates, list):
            raise BundleError("配置包模板清单无效。")

        blobs: dict[str, bytes] = {}
        for item in raw_templates:
            rel = _norm_template_rel(item)
            if rel is None or rel != item:
                raise BundleError(f"配置包模板路径无效：{item}")
            if rel not in name_set:
                raise BundleError(f"配置包缺少声明的模板文件：{rel}")
            try:
                data = zf.read(rel)
            except (zipfile.BadZipFile, OSError) as exc:
                raise BundleError(f"读取模板文件失败（{rel}）：{exc}") from exc
            if not data:
                raise BundleError(f"配置包中的模板文件为空：{rel}")
            blobs[rel] = data

    summary_data = _build_summary_dict(
        str(manifest.get("exported_at") or ""),
        sections,
        payload,
        len(blobs),
    )
    summary = BundleSummary(
        schema_version=version,
        exported_at=summary_data["exported_at"],
        sections=sections,
        profile_sizes=tuple(summary_data["profile_sizes"]),
        active_size=summary_data["active_size"],
        template_count=len(blobs),
        live_tasks=tuple(summary_data["live_tasks"]),
        account_profile_count=summary_data["account_profile_count"],
    )
    return summary, payload, blobs


def inspect_bundle(src_path) -> BundleSummary:
    """校验配置包并返回用于导入前确认弹窗的摘要信息。"""
    summary, _payload, _blobs = _read_and_validate_bundle(src_path)
    return summary


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".bundle-", suffix=".tmp", delete=False) as stream:
            tmp = stream.name
            stream.write(data)
        os.replace(tmp, path)
    finally:
        if tmp is not None and os.path.exists(tmp):
            os.remove(tmp)


def _merge_imported_config(current: dict, payload: dict, sections: tuple[str, ...]) -> dict:
    merged = copy.deepcopy(current)

    if SECTION_GLOBAL in sections:
        for key in _GLOBAL_TOP_KEYS:
            if key in payload:
                merged[key] = copy.deepcopy(payload[key])
        src_targets = payload.get("targets") if isinstance(payload.get("targets"), dict) else {}
        for key in _GLOBAL_TARGET_KEYS:
            if key in src_targets:
                merged.setdefault("targets", {})[key] = copy.deepcopy(src_targets[key])

    if SECTION_TASKS_CALIB in sections:
        # 保留目标设备本机派生的 captain_index，以及未导入个人组时的队长历史字段。
        old_tasks = current.get("tasks") if isinstance(current.get("tasks"), dict) else {}
        old_captains = {
            name: old_tasks[name]["captain_index"]
            for name in _CAPTAIN_INDEX_TASKS
            if isinstance(old_tasks.get(name), dict) and "captain_index" in old_tasks[name]
        }
        old_teaming = old_tasks.get("teaming") if isinstance(old_tasks.get("teaming"), dict) else {}
        keep_personal = SECTION_PERSONAL not in sections
        old_leader_id = (
            copy.deepcopy((old_teaming.get("templates") or {}).get("leader_id"))
            if keep_personal and isinstance(old_teaming.get("templates"), dict)
            else None
        )
        old_history = copy.deepcopy(old_teaming.get("leader_id_history") or []) if keep_personal else None
        old_active = copy.deepcopy(old_teaming.get("leader_id_active", 0)) if keep_personal else None
        old_leader_calib = (
            calib.template_profile(current, "teaming", "leader_id")
            if keep_personal
            else None
        )

        if "calib_profiles" in payload:
            merged["calib_profiles"] = copy.deepcopy(payload["calib_profiles"])
        else:
            merged["calib_profiles"] = copy.deepcopy(cfg_mod.DEFAULT_CONFIG["calib_profiles"])

        new_tasks = copy.deepcopy(payload.get("tasks") if isinstance(payload.get("tasks"), dict) else {})
        # 用默认值补齐任务块缺失字段，但保留导入任务块中的显式值。
        rebuilt_tasks = copy.deepcopy(cfg_mod.DEFAULT_CONFIG["tasks"])
        for name, tc in new_tasks.items():
            if not isinstance(tc, dict):
                continue
            base = rebuilt_tasks.get(name, {})
            rebuilt_tasks[name] = cfg_mod._deep_merge(base, tc) if isinstance(base, dict) else copy.deepcopy(tc)
        for name, cap in old_captains.items():
            rebuilt_tasks.setdefault(name, {})["captain_index"] = cap
        if keep_personal:
            teaming_blk = rebuilt_tasks.setdefault("teaming", {})
            teaming_blk.setdefault("templates", {})["leader_id"] = old_leader_id
            teaming_blk["leader_id_history"] = old_history
            teaming_blk["leader_id_active"] = old_active
            valid_leader_calib = (
                old_leader_calib
                if old_leader_calib is not None and calib.get(merged, old_leader_calib) is not None
                else None
            )
            teaming_blk.setdefault("templates_calib", {})["leader_id"] = valid_leader_calib
        merged["tasks"] = rebuilt_tasks

    if SECTION_PERSONAL in sections:
        src_launch = payload.get("account_launch") if isinstance(payload.get("account_launch"), dict) else {}
        merged.setdefault("account_launch", {})["profiles"] = copy.deepcopy(src_launch.get("profiles") or [])
        src_teaming = ((payload.get("tasks") or {}).get("teaming")
                       if isinstance(payload.get("tasks"), dict) else None)
        src_teaming = src_teaming if isinstance(src_teaming, dict) else {}
        dst_teaming = merged.setdefault("tasks", {}).setdefault("teaming", {})
        src_leader = (
            (src_teaming.get("templates") or {}).get("leader_id")
            if isinstance(src_teaming.get("templates"), dict)
            else None
        )
        dst_teaming.setdefault("templates", {})["leader_id"] = copy.deepcopy(src_leader)
        dst_teaming["leader_id_history"] = copy.deepcopy(src_teaming.get("leader_id_history") or [])
        dst_teaming["leader_id_active"] = copy.deepcopy(src_teaming.get("leader_id_active", 0))
        if SECTION_TASKS_CALIB not in sections:
            # 未同步尺寸组时置空 leader_id 的尺寸组指针，防止指向目标设备错误的组。
            calib.set_template_profile(merged, "teaming", "leader_id", None)

    merged = cfg_mod._normalize_sniper(cfg_mod._deep_merge(cfg_mod.DEFAULT_CONFIG, merged))
    if SECTION_TASKS_CALIB in sections:
        payload_base = (payload.get("targets") or {}).get("base_size") if isinstance(payload.get("targets"), dict) else None
        calib.sync_base_size(merged, fallback=payload_base)
    return merged


def _leader_cleanup_targets(merged: dict) -> set[str]:
    teaming = (merged.get("tasks") or {}).get("teaming") or {}
    history = teaming.get("leader_id_history") or []
    keep = {
        rel
        for entry in history
        if isinstance(entry, dict)
        for rel in (_norm_template_rel(entry.get("slot")),)
        if rel
    }
    leader_rel = _norm_template_rel((teaming.get("templates") or {}).get("leader_id"))
    if history or leader_rel == leader_history.ACTIVE_REL:
        keep.add(leader_history.ACTIVE_REL)
    all_leader = set(leader_history._all_slots()) | {leader_history.ACTIVE_REL}
    return all_leader - keep


def import_bundle(src_path) -> ImportResult:
    """校验、备份当前配置与模板，并按配置包内分组覆盖导入。"""
    summary, payload, blobs = _read_and_validate_bundle(src_path)
    if cfg_mod._is_test_process():
        if Path(cfg_mod.CONFIG_PATH) == cfg_mod._REAL_CONFIG_PATH:
            raise BundleError("测试进程禁止写入真实配置。")
        if Path(cfg_mod.PROJECT_ROOT) == cfg_mod._REAL_CONFIG_PATH.parent:
            raise BundleError("测试进程禁止写入真实模板目录。")

    current = cfg_mod.load_config()
    merged = _merge_imported_config(current, payload, summary.sections)

    backup_path = cfg_mod.CONFIG_BACKUP_DIR / f"pre-import-{cfg_mod._stamp()}.zip"
    try:
        export_bundle(backup_path, ALL_SECTIONS, cfg=current)
    except BundleError as exc:
        raise BundleError(f"导入前自动备份失败，已中止导入：{exc}") from exc

    to_remove = _leader_cleanup_targets(merged) if SECTION_PERSONAL in summary.sections else set()
    affected = set(blobs) | to_remove
    snapshots: dict[str, bytes | None] = {}
    for rel in affected:
        fpath = _template_abs_path(rel)
        snapshots[rel] = fpath.read_bytes() if fpath.is_file() else None

    try:
        for rel, data in blobs.items():
            _write_bytes_atomic(_template_abs_path(rel), data)
        for rel in to_remove:
            fpath = _template_abs_path(rel)
            if fpath.exists():
                fpath.unlink()
        cfg_mod.save_config(merged, allow_shrink=True)
    except Exception as exc:
        restore_failed = False
        for rel, old_data in snapshots.items():
            fpath = _template_abs_path(rel)
            try:
                if old_data is None:
                    if fpath.exists():
                        fpath.unlink()
                else:
                    _write_bytes_atomic(fpath, old_data)
            except OSError:
                restore_failed = True
        detail = (
            f"部分模板恢复失败，请使用备份包手动还原（{backup_path.name}）。"
            if restore_failed
            else f"已保留原配置与模板（备份：{backup_path.name}）。"
        )
        raise BundleError(f"导入失败，已自动回滚：{exc}；{detail}") from exc

    return ImportResult(
        sections=summary.sections,
        backup_path=backup_path,
        template_count=summary.template_count,
        active_size=summary.active_size,
        live_tasks=summary.live_tasks,
    )
