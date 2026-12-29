"""标定中心（UI 4.0 卡片化）：通用标定、专属覆盖、整窗检测与尺寸归属总览入口。"""

import copy
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from ..core import calib_profiles as calib, calibration, config as cfg_mod
from .calibration_dialog import CalibrationDialog, calibration_tasks, task_spec
from . import theme as T
from .widgets import (
    Card, CheckTable, ComboBox as QComboBox, FlowLayout,
    field_row, make_badge, update_badge,
)


def _format_profile_owner(cfg, pid) -> str:
    if not pid:
        return "—"
    profile = calib.get(cfg, pid)
    if profile:
        return f"{profile['label']} · {calib.size_text(profile)}"
    return str(pid)


def _template_file_exists(value) -> bool:
    if not value:
        return False
    path = Path(value)
    if not path.is_absolute():
        path = cfg_mod.PROJECT_ROOT / path
    return path.is_file()


class CalibrationPage(QWidget):
    config_changed = Signal(object)
    manage_sizes_requested = Signal()

    def __init__(self, parent=None, cfg=None):
        super().__init__(parent)
        self._cfg_supplied = cfg is not None
        self.cfg = copy.deepcopy(cfg) if cfg is not None else cfg_mod.load_config()
        self._editor = None
        self.setObjectName("page_calibration")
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
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(16, 14, 16, 16)
        body_lay.setSpacing(12)
        self.body_scroll.setWidget(body)
        root.addWidget(self.body_scroll, 1)

        # ---- 卡片 1：通用标定与尺寸归属 ----
        header_actions = QWidget(body)
        header_actions.setObjectName("cleanHost")
        ha_lay = QHBoxLayout(header_actions)
        ha_lay.setContentsMargins(0, 0, 0, 0)
        ha_lay.setSpacing(6)
        self.profile_badge = make_badge("未记录", "neutral")
        self.manage_sizes_button = QPushButton("管理窗口尺寸", header_actions)
        self.manage_sizes_button.setProperty("role", "rowAction")
        self.manage_sizes_button.clicked.connect(self.manage_sizes_requested.emit)
        self.refresh_button = QPushButton("刷新", header_actions)
        self.refresh_button.setProperty("role", "rowAction")
        self.refresh_button.setToolTip("重新读取配置与标定归属")
        self.refresh_button.clicked.connect(self.refresh_config)
        ha_lay.addWidget(self.profile_badge)
        ha_lay.addWidget(self.manage_sizes_button)
        ha_lay.addWidget(self.refresh_button)

        common_card = Card("通用标定与尺寸归属", "calibration", extra_widget=header_actions, parent=body)

        note_banner = QFrame(common_card)
        note_banner.setObjectName("infoBanner")
        nb_lay = QHBoxLayout(note_banner)
        nb_lay.setContentsMargins(12, 8, 12, 8)
        self.profile_note = QLabel(note_banner)
        self.profile_note.setObjectName("infoBannerText")
        self.profile_note.setWordWrap(True)
        nb_lay.addWidget(self.profile_note, 1)
        common_card.body.addWidget(note_banner)

        self.common_button = QPushButton("通用标定", common_card)
        T.set_role(self.common_button, "primary")
        self.common_button.clicked.connect(self.open_common)
        common_card.body.addWidget(field_row(
            "通用标定",
            "多个适用任务共同使用的识别区域与图像标定；修改后实时影响继承项",
            self.common_button,
        ))

        self.common_table = CheckTable(["通用标定项", "类型", "状态", "尺寸归属"], common_card)
        common_card.body.addWidget(self.common_table)
        body_lay.addWidget(common_card)

        # ---- 卡片 2：任务专属标定与覆盖管理 ----
        self.task_summary_badge = make_badge("只读预览", "neutral")
        task_card = Card(
            "任务专属标定与覆盖管理", "tasks",
            extra_widget=self.task_summary_badge, parent=body,
        )

        selector_host = QWidget(task_card)
        selector_host.setObjectName("cleanHost")
        sel_lay = FlowLayout(selector_host, spacing=8)
        self.tasks = QComboBox(selector_host)
        self.tasks.setMinimumWidth(148)
        self.tasks.setMaximumWidth(280)
        for name, title in calibration_tasks():
            self.tasks.addItem(title, name)
        self.tasks.currentIndexChanged.connect(self._refresh_task_table)
        self.open_button = QPushButton("打开标定", selector_host)
        T.set_role(self.open_button, "primary")
        self.open_button.clicked.connect(self.open_task)
        sel_lay.addWidget(self.tasks)
        sel_lay.addWidget(self.open_button)
        task_card.body.addWidget(field_row(
            "目标任务标定",
            "支持专属标定覆盖、恢复通用与整窗检测；底层框选流程与资产模型不变",
            selector_host,
        ))

        rule_banner = QFrame(task_card)
        rule_banner.setObjectName("infoBanner")
        rb_lay = QHBoxLayout(rule_banner)
        rb_lay.setContentsMargins(12, 8, 12, 8)
        rule_lbl = QLabel(
            "规则说明：专属标定优先于通用标定；恢复通用撤销专属设置并重新继承；整窗检测是明确覆盖而非恢复通用。",
            rule_banner,
        )
        rule_lbl.setObjectName("infoBannerText")
        rule_lbl.setWordWrap(True)
        rb_lay.addWidget(rule_lbl, 1)
        task_card.body.addWidget(rule_banner)

        self.task_table = CheckTable(["标定项", "来源", "状态", "尺寸归属"], task_card)
        task_card.body.addWidget(self.task_table)

        self.status = QLabel("", task_card)
        self.status.setObjectName("fieldDesc")
        self.status.setWordWrap(True)
        task_card.body.addWidget(self.status)
        body_lay.addWidget(task_card)

        body_lay.addStretch(1)
        self.refresh_config()

    def _busy(self):
        running = getattr(self.window(), "_selection_locked", lambda: False)
        if self._editor is not None or running():
            self.status.setText("请先停止运行中的任务或关闭编辑窗口。")
            T.set_tone(self.status, "warning")
            return True
        return False

    def _item_badges(self, task_name: str, group: str, key: str, label: str):
        resolved = calibration.resolve_item(self.cfg, task_name, group, key)
        source = resolved.get("source", "missing")
        value = resolved.get("value")
        pid = resolved.get("profile")

        if task_name == "common":
            if source == "missing":
                src_badge = make_badge("未标定", "warn")
            else:
                src_badge = make_badge("通用标定", "info")
        elif source == "common":
            src_badge = make_badge("通用标定", "neutral")
        elif source == "local":
            src_badge = make_badge("专属标定", "info")
        else:
            src_badge = make_badge("未标定", "warn")

        if group == "regions":
            if value is None and source == "local":
                st_badge = make_badge("整窗检测", "info")
            elif value is not None:
                st_badge = make_badge("已标定", "ok")
            else:
                st_badge = make_badge("未标定", "warn")
        else:
            if not value:
                st_badge = make_badge("未标定", "warn")
            elif _template_file_exists(value):
                st_badge = make_badge("已标定", "ok")
            else:
                st_badge = make_badge("文件缺失", "err")

        if task_name == "launch_login" and pid is None:
            ls = cfg_mod.task_config(self.cfg, "launch_login").get("launcher_size")
            if isinstance(ls, (list, tuple)) and len(ls) == 2 and all(isinstance(v, (int, float)) and v > 0 for v in ls):
                owner = f"启动器 {int(ls[0])}×{int(ls[1])}"
            else:
                owner = "—"
        else:
            owner = _format_profile_owner(self.cfg, pid)
        return label, src_badge, st_badge, owner, source, st_badge.text()

    def _refresh_common_table(self):
        rows = []
        for group, kind_label in (("regions", "识别区域"), ("templates", "图像模板")):
            for entry in calibration.COMMON_CALIBRATION.get(group, ()):
                key, label = entry[0], entry[1]
                _, _, st_badge, owner, _, _ = self._item_badges("common", group, key, label)
                rows.append([label, kind_label, st_badge, owner])
        self.common_table.set_rows(rows)

    def _refresh_task_table(self):
        task_name = self.tasks.currentData() or "common"
        _title, spec = task_spec(task_name)
        rows = []
        local_n = common_n = miss_n = 0
        for group in ("regions", "templates"):
            for entry in spec.get(group, ()):
                key, label = entry[0], entry[1]
                text, src_badge, st_badge, owner, source, st_text = self._item_badges(task_name, group, key, label)
                if source == "local":
                    local_n += 1
                elif source == "common":
                    common_n += 1
                if st_text in ("未标定", "文件缺失"):
                    miss_n += 1
                rows.append([text, src_badge, st_badge, owner])
        if not rows:
            rows.append(["当前任务暂无清单项", make_badge("—", "neutral"), make_badge("—", "neutral"), "—"])
        self.task_table.set_rows(rows)
        if task_name == "common":
            update_badge(self.task_summary_badge, f"通用 · 缺 {miss_n}" if miss_n else "通用齐全", "warn" if miss_n else "ok")
        else:
            summary = f"专属 {local_n} · 通用 {common_n}"
            if miss_n:
                summary += f" · 缺 {miss_n}"
            update_badge(self.task_summary_badge, summary, "warn" if miss_n else "ok")

    def refresh_config(self):
        if not self._cfg_supplied:
            self.cfg = cfg_mod.load_config()
        size = calib.active_size(self.cfg)
        profile = calib.active(self.cfg)
        count = len(calib.items(self.cfg))
        text = f"{size[0]}×{size[1]}" if size else "未记录"
        prefix = profile["label"] + " · " if profile else ""
        self.profile_note.setText(f"当前尺寸组：{prefix}{text}　·　已记录 {count}/{calib.MAX_PROFILES} 组（仅只读展示，调整请点击「管理窗口尺寸」）")
        update_badge(self.profile_badge, f"{prefix}{text}" if size else "未记录", "info" if size else "neutral")
        self._refresh_common_table()
        self._refresh_task_table()

    def _publish(self, cfg):
        self.cfg = cfg
        self.refresh_config()
        self.config_changed.emit(cfg)

    def open_task(self):
        self._open_task(self.tasks.currentData())

    def open_common(self):
        self._open_task("common")

    def _open_task(self, task_name):
        if self._busy():
            return
        dialog = CalibrationDialog(self, task_name, self.cfg if self._cfg_supplied else None)
        self._editor = dialog
        dialog.config_changed.connect(self._publish)
        try:
            dialog.exec()
        finally:
            self._editor = None
            dialog.deleteLater()
            self.refresh_config()
            win = self.window()
            if hasattr(win, "_update_strip"):
                win._update_strip()

    def showEvent(self, event):
        self.refresh_config()
        super().showEvent(event)
