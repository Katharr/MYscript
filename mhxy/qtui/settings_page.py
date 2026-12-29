"""Qt 设置页（UI 4.0 卡片化）；只编辑已有字段，校验通过后合并最新配置并保存。"""

import math
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QBoxLayout, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from ..core import config as cfg_mod
from ..core import config_bundle as bundle_mod
from . import theme as T
from .shortcuts import (
    DEFAULT_FAILSAFE, DEFAULT_STOP_HOTKEY, FAILSAFE_CORNERS, HOTKEY_NAMES,
    _compose_stop_hotkey, _split_stop_hotkey,
)
from .widgets import (
    Card, ComboBox as QComboBox, FlowLayout,
    field_row, number_with_unit, set_field_width,
)


class _SpeedItem(QFrame):
    """紧凑参数项：宽屏左右并排且输入框严丝合缝竖直对齐，窄窗自动上下折行。"""

    def __init__(self, title: str, range_text: str, control: QWidget, parent=None):
        super().__init__(parent)
        self.setObjectName("fieldRow")
        self.setProperty("last", "false")
        self._layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._layout.setContentsMargins(0, 6, 0, 8)
        self._layout.setSpacing(8)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(2)
        t = QLabel(title, self)
        t.setObjectName("fieldTitle")
        t.setWordWrap(True)
        d = QLabel(range_text, self)
        d.setObjectName("fieldDesc")
        d.setWordWrap(True)
        left.addWidget(t)
        left.addWidget(d)
        self._layout.addLayout(left, 1)
        ctrl_slot = QWidget(self)
        ctrl_slot.setObjectName("cleanHost")
        ctrl_slot.setFixedWidth(180)
        slot_lay = QHBoxLayout(ctrl_slot)
        slot_lay.setContentsMargins(0, 0, 0, 0)
        slot_lay.setSpacing(0)
        slot_lay.addWidget(control, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        slot_lay.addStretch(1)
        self._layout.addWidget(ctrl_slot, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        stacked = event.size().width() < 300
        direction = QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight
        if self._layout.direction() != direction:
            self._layout.setDirection(direction)
            self._layout.invalidate()
            self.updateGeometry()


class _TwoColumnGrid(QWidget):
    """响应式双列参数网格：宽屏 2 列，窄窗自动折为单列，只移动格子坐标不重建控件。"""

    BREAKPOINT = 540

    def __init__(self, items: list[QWidget], parent=None):
        super().__init__(parent)
        self.setObjectName("cleanHost")
        self._items = list(items)
        self._cols = None
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(18)
        self._grid.setVerticalSpacing(6)
        self._relayout(2)

    def _relayout(self, cols: int):
        if cols == self._cols:
            return
        self._cols = cols
        while self._grid.count():
            self._grid.takeAt(0)
        for c in range(2):
            self._grid.setColumnStretch(c, 1 if c < cols else 0)
        total = len(self._items)
        for idx, widget in enumerate(self._items):
            if cols == 2:
                r, c = divmod(idx, 2)
                last = idx >= total - 2
            else:
                r, c = idx, 0
                last = idx == total - 1
            widget.setProperty("last", "true" if last else "false")
            widget.style().unpolish(widget)
            widget.style().polish(widget)
            self._grid.addWidget(widget, r, c)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout(2 if event.size().width() >= self.BREAKPOINT else 1)


class ExportSectionsDialog(QDialog):
    """导出配置包前选择分组；默认全选，至少保留 1 项。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("选择导出内容")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        hint = QLabel("勾选要打包的配置分组（本机路径、窗口句柄、点击偏移与历史统计永不导出）：", self)
        hint.setObjectName("fieldDesc")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.checkboxes: dict[str, QCheckBox] = {}
        for key in bundle_mod.ALL_SECTIONS:
            meta = bundle_mod.SECTION_META[key]
            row_card = QFrame(self)
            row_card.setObjectName("dailyRow")
            rl = QVBoxLayout(row_card)
            rl.setContentsMargins(12, 8, 12, 8)
            rl.setSpacing(2)
            box = QCheckBox(meta["title"], row_card)
            box.setChecked(True)
            box.toggled.connect(self._update_buttons)
            rl.addWidget(box)
            desc = QLabel(meta["description"], row_card)
            desc.setObjectName("fieldDesc")
            desc.setWordWrap(True)
            desc.setContentsMargins(28, 0, 0, 0)
            rl.addWidget(desc)
            layout.addWidget(row_card)
            self.checkboxes[key] = box

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.export_button = buttons.addButton("选择保存位置…", QDialogButtonBox.ButtonRole.AcceptRole)
        T.set_role(self.export_button, "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._update_buttons()

    def selected_sections(self) -> tuple[str, ...]:
        return tuple(key for key in bundle_mod.ALL_SECTIONS if self.checkboxes[key].isChecked())

    def _update_buttons(self):
        self.export_button.setEnabled(bool(self.selected_sections()))


class SettingsPage(QWidget):
    config_changed = Signal(object)
    bundle_imported = Signal(object)

    # 范围与原设置页的滑块一致，不导入旧 Tk 页面。
    SPEED_FIELDS = (
        ("humanize", "speed", "整体速度倍率", 0.5, 3.0),
        ("humanize", "snipe_speed", "命中下单极速倍率", 1.0, 6.0),
        ("humanize", "px_per_step", "鼠标移动步长(px)", 6, 40),
        ("loop", "shelf_load_wait_sec", "商城打开等待(秒)", 0.2, 3.0),
        ("loop", "shop_close_wait_sec", "商城关闭等待(秒)", 0.1, 1.5),
        ("loop", "second_buy_load_wait_sec", "二次购买加载等待(秒)", 0.02, 0.3),
        ("loop", "second_buy_retry_interval_sec", "二次购买重试间隔(秒)", 0.01, 0.1),
        ("loop", "second_buy_timeout_sec", "二次购买匹配超时(秒)", 0.2, 3.0),
        ("loop", "purchase_timeout_sec", "购买结果等待(秒)", 0.5, 5.0),
        ("humanize", "idle_chance", "走神概率", 0.0, 0.10),
        ("humanize", "click_radius", "落点随机半径(px)", 0, 12),
        ("humanize", "interval_jitter", "间隔抖动比例", 0.0, 0.8),
    )

    SPEED_UNITS = {
        "speed": "倍", "snipe_speed": "倍", "px_per_step": "px", "click_radius": "px",
        "shelf_load_wait_sec": "秒", "shop_close_wait_sec": "秒",
        "second_buy_load_wait_sec": "秒", "second_buy_retry_interval_sec": "秒",
        "second_buy_timeout_sec": "秒", "purchase_timeout_sec": "秒",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._interaction_locked = False
        self.setObjectName("page_settings")
        T.set_role(self, "v4page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.body_scroll = QScrollArea(self)
        self.body_scroll.setObjectName("cleanScroll")
        self.body_scroll.setWidgetResizable(True)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body = QWidget(self.body_scroll)
        self.body.setObjectName("v4PageBody")
        body_lay = QVBoxLayout(self.body)
        body_lay.setContentsMargins(16, 14, 16, 16)
        body_lay.setSpacing(12)
        self.body_scroll.setWidget(self.body)
        root.addWidget(self.body_scroll, 1)

        # ---- 卡片 1：窗口与识别 ----
        win_card = Card("窗口与识别", "role_window", parent=self.body)
        self.window_title = QLineEdit(win_card)
        set_field_width(self.window_title, "name")
        win_card.body.addWidget(field_row(
            "游戏窗口标题关键字", "用于枚举与定位目标游戏窗口", self.window_title,
        ))
        self.threshold = QLineEdit(win_card)
        self.threshold.setToolTip("0.60～0.99")
        set_field_width(self.threshold, "number")
        win_card.body.addWidget(field_row(
            "识别置信度", "模板匹配默认阈值（0.60～0.99）", self.threshold, with_divider=False,
        ))
        body_lay.addWidget(win_card)

        # ---- 卡片 2：输入、安全急停与外观 ----
        safety_card = Card("输入、安全急停与外观", "settings", parent=self.body)
        self.backend = QComboBox(safety_card)
        set_field_width(self.backend, "short")
        self.backend.addItems(["sendinput", "pyautogui", "pydirectinput"])
        safety_card.body.addWidget(field_row(
            "鼠标输入后端", "默认使用 sendinput，保持拟人化输入策略", self.backend,
        ))

        hotkey = QWidget(safety_card)
        hotkey.setObjectName("cleanHost")
        hk_lay = FlowLayout(spacing=6)
        hotkey.setLayout(hk_lay)
        self.modifiers = [QCheckBox(name, hotkey) for name in ("Ctrl", "Alt", "Shift")]
        for checkbox in self.modifiers:
            hk_lay.addWidget(checkbox)
        self.hotkey_key = QComboBox(hotkey)
        set_field_width(self.hotkey_key, "hotkey")
        self.hotkey_key.addItems(HOTKEY_NAMES)
        hk_lay.addWidget(self.hotkey_key)
        hotkey.setToolTip("停止全部任务")
        safety_card.body.addWidget(field_row(
            "急停快捷键", "任意页面与悬浮条模式下均可一键停止全部任务", hotkey,
        ))

        self.failsafe = QComboBox(safety_card)
        set_field_width(self.failsafe, "short")
        for value, label in FAILSAFE_CORNERS.items():
            self.failsafe.addItem(label, value)
        safety_card.body.addWidget(field_row(
            "失控急停角", "任务运行时将鼠标甩至该屏幕角落立即停止", self.failsafe,
        ))

        self.appearance = QComboBox(safety_card)
        set_field_width(self.appearance, "short")
        self.appearance.addItem("夜间", "dark")
        self.appearance.addItem("白天", "light")
        safety_card.body.addWidget(field_row(
            "界面外观主题", "支持极昼浅色与黑曜石暗色一键切换并自动记忆", self.appearance, with_divider=False,
        ))
        body_lay.addWidget(safety_card)

        # ---- 卡片 3：拟人化与商城节奏（12 项响应式双列） ----
        speed_card = Card("拟人化与商城节奏", "experience", parent=self.body)
        speed_hint = QFrame(speed_card)
        speed_hint.setObjectName("infoBanner")
        sh_lay = QHBoxLayout(speed_hint)
        sh_lay.setContentsMargins(12, 8, 12, 8)
        sh_lbl = QLabel("调整鼠标拟人化移动速度、随机扰动与商城二次购买等待节奏；宽屏自动双列展示。", speed_hint)
        sh_lbl.setObjectName("infoBannerText")
        sh_lbl.setWordWrap(True)
        sh_lay.addWidget(sh_lbl, 1)
        speed_card.body.addWidget(speed_hint)

        self.speed_fields = {}
        speed_items = []
        for _loc, key, label, lo, hi in self.SPEED_FIELDS:
            edit = QLineEdit(speed_card)
            edit.setToolTip(f"{lo}～{hi}")
            self.speed_fields[key] = edit
            unit = self.SPEED_UNITS.get(key, "")
            item = self._compact_speed_item(label.partition("(")[0], f"范围 {lo}～{hi}", number_with_unit(edit, unit))
            speed_items.append(item)
        self.speed_grid = _TwoColumnGrid(speed_items, speed_card)
        speed_card.body.addWidget(self.speed_grid)
        body_lay.addWidget(speed_card)

        # ---- 卡片 4：配置包迁移 ----
        bundle_card = Card("配置包迁移", "box", parent=self.body)
        hint_banner = QFrame(bundle_card)
        hint_banner.setObjectName("infoBanner")
        hb_lay = QHBoxLayout(hint_banner)
        hb_lay.setContentsMargins(12, 8, 12, 8)
        hb_lbl = QLabel(
            "配置包用于跨设备迁移所选分组的标定、任务设置、游戏窗口尺寸组及模板图片，永不包含本机路径与运行态；导入前会自动备份当前配置。",
            hint_banner,
        )
        hb_lbl.setObjectName("infoBannerText")
        hb_lbl.setWordWrap(True)
        hb_lay.addWidget(hb_lbl, 1)
        bundle_card.body.addWidget(hint_banner)

        btn_host = QWidget(bundle_card)
        btn_host.setObjectName("cleanHost")
        btn_lay = FlowLayout(spacing=8)
        btn_host.setLayout(btn_lay)
        self.export_button = QPushButton("导出配置", btn_host)
        self.import_button = QPushButton("导入配置", btn_host)
        self.export_button.clicked.connect(self.export_config)
        self.import_button.clicked.connect(self.import_config)
        btn_lay.addWidget(self.export_button)
        btn_lay.addWidget(self.import_button)
        bundle_card.body.addWidget(field_row(
            "配置包导出与导入", "导出时可按分组勾选；导入仅覆盖包含分组并自动创建回滚备份",
            btn_host, with_divider=False,
        ))
        body_lay.addWidget(bundle_card)

        body_lay.addStretch(1)

        # ---- 固定底部操作栏 ----
        self.footer = QFrame(self)
        self.footer.setObjectName("settingsFooter")
        footer_lay = QHBoxLayout(self.footer)
        footer_lay.setContentsMargins(16, 10, 16, 10)
        footer_lay.setSpacing(12)
        self.status = QLabel("", self.footer)
        self.status.setObjectName("fieldDesc")
        self.status.setWordWrap(True)
        footer_lay.addWidget(self.status, 1)
        self.save_button = QPushButton("保存设置", self.footer)
        self.save_button.setFixedWidth(128)
        T.set_role(self.save_button, "primary")
        self.save_button.clicked.connect(self.save)
        footer_lay.addWidget(self.save_button, 0)
        root.addWidget(self.footer)

        self.refresh()

    @staticmethod
    def _compact_speed_item(title: str, range_text: str, control: QWidget) -> QFrame:
        return _SpeedItem(title, range_text, control)

    def refresh(self):
        cfg = cfg_mod.load_config()
        self.window_title.setText(cfg.get("window_title", "梦幻西游"))
        self.backend.setCurrentText(cfg.get("input_backend", "sendinput"))
        *mods, key = _split_stop_hotkey(cfg.get("hotkey_stop", DEFAULT_STOP_HOTKEY))
        for checkbox, checked in zip(self.modifiers, mods):
            checkbox.setChecked(checked)
        self.hotkey_key.setCurrentText(key)
        for combo, value in ((self.failsafe, cfg.get("failsafe_corner", DEFAULT_FAILSAFE)),
                             (self.appearance, self.window()._settings.value("window/v3Appearance", "light")
                              if hasattr(self.window(), "_settings") else cfg.get("appearance", "light"))):
            combo.setCurrentIndex(max(0, combo.findData(value)))
        loop = cfg_mod.task_config(cfg, "sniper")["loop"]
        self.threshold.setText(str(loop.get("match_threshold", 0.85)))
        for loc, key, *_ in self.SPEED_FIELDS:
            src = cfg.get("humanize", {}) if loc == "humanize" else loop
            default = (cfg_mod.DEFAULT_CONFIG["humanize"] if loc == "humanize"
                       else cfg_mod.DEFAULT_CONFIG["tasks"]["sniper"]["loop"])
            self.speed_fields[key].setText(str(src.get(key, default[key])))
        self.status.clear()
        T.set_tone(self.status, "")

    @staticmethod
    def _number(edit, label, lo, hi, integer=False):
        try:
            value = float(edit.text().strip())
        except ValueError:
            raise ValueError(f"{label}请输入数字") from None
        if not math.isfinite(value) or not lo <= value <= hi or (integer and not value.is_integer()):
            raise ValueError(f"{label}须为 {lo}～{hi} 的{'整数' if integer else '数字'}")
        return int(value) if integer else round(value, 3)

    def save(self):
        try:
            title = self.window_title.text().strip()
            if not title:
                raise ValueError("游戏窗口标题关键字不能为空")
            key = self.hotkey_key.currentText()
            if key not in HOTKEY_NAMES:
                raise ValueError("请选择有效的急停主键")
            if self.backend.currentText() not in ("sendinput", "pyautogui", "pydirectinput"):
                raise ValueError("请选择有效的输入后端")
            if self.failsafe.currentData() not in FAILSAFE_CORNERS or self.appearance.currentData() not in ("dark", "light"):
                raise ValueError("请选择有效的失控角与外观")
            threshold = self._number(self.threshold, "识别置信度", 0.60, 0.99)
            values = {(loc, key): self._number(self.speed_fields[key], label, lo, hi,
                                              key in ("px_per_step", "click_radius"))
                      for loc, key, label, lo, hi in self.SPEED_FIELDS}
            # 校验全部完成后再读盘合并，保留标定、角色和各任务刚保存的内容。
            cfg = cfg_mod.load_config()
            cfg.update(window_title=title, input_backend=self.backend.currentText(),
                       hotkey_stop=_compose_stop_hotkey(*(c.isChecked() for c in self.modifiers), key=self.hotkey_key.currentText()),
                       failsafe_corner=self.failsafe.currentData(), appearance=self.appearance.currentData())
            tc = cfg_mod.task_config(cfg, "sniper")
            loop = tc.setdefault("loop", {})
            loop["match_threshold"] = threshold
            for (loc, key), value in values.items():
                (cfg.setdefault("humanize", {}) if loc == "humanize" else loop)[key] = value
            cfg_mod.set_task_config(cfg, "sniper", tc)
            cfg_mod.save_config(cfg)
        except (ValueError, OSError, cfg_mod.ConfigWriteRejected) as exc:
            self.status.setText(f"未保存：{exc}")
            T.set_tone(self.status, "error")
            return False
        self.config_changed.emit(cfg)
        self.status.setText("设置已保存")
        T.set_tone(self.status, "success")
        return True

    def set_interaction_locked(self, locked: bool):
        self._interaction_locked = bool(locked)
        self.import_button.setEnabled(not self._interaction_locked)
        self.import_button.setToolTip(
            "任务或窗口操作进行中，请先停止后再导入配置" if self._interaction_locked else ""
        )

    @staticmethod
    def _section_titles(sections):
        return "、".join(bundle_mod.SECTION_META[s]["title"] for s in sections)

    def export_config(self) -> bool:
        dialog = ExportSectionsDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        sections = dialog.selected_sections()
        if not sections:
            return False
        default_name = f"mhxy-config-{time.strftime('%Y%m%d-%H%M')}.zip"
        dest, _ = QFileDialog.getSaveFileName(self, "导出配置包", default_name, "配置包 (*.zip)")
        if not dest:
            return False
        try:
            result = bundle_mod.export_bundle(dest, sections)
        except bundle_mod.BundleError as exc:
            self.status.setText(f"导出失败：{exc}")
            T.set_tone(self.status, "error")
            QMessageBox.warning(self, "导出配置失败", str(exc))
            return False
        detail = [
            f"已导出配置包：{result.path.name}",
            f"包含分组：{self._section_titles(result.sections)}",
        ]
        if bundle_mod.SECTION_TASKS_CALIB in result.sections:
            detail.append(f"游戏窗口尺寸组：{result.profile_count} 组")
        detail.append(f"模板图片：{result.template_count} 张")
        if result.missing_templates:
            detail.append("")
            detail.append(f"以下 {len(result.missing_templates)} 张模板在磁盘上已缺失，已跳过：")
            detail.extend(result.missing_templates[:12])
            if len(result.missing_templates) > 12:
                detail.append(f"……等共 {len(result.missing_templates)} 张")
        self.status.setText(
            f"已导出配置包（{result.template_count} 张模板"
            + (f"，缺 {len(result.missing_templates)} 张" if result.missing_templates else "")
            + "）"
        )
        T.set_tone(self.status, "success")
        QMessageBox.information(self, "导出完成", "\n".join(detail))
        return True

    def import_config(self) -> bool:
        if self._interaction_locked:
            self.status.setText("任务或窗口操作进行中，请先停止后再导入配置。")
            T.set_tone(self.status, "warning")
            return False
        src, _ = QFileDialog.getOpenFileName(self, "选择配置包", "", "配置包 (*.zip)")
        if not src:
            return False
        try:
            summary = bundle_mod.inspect_bundle(src)
        except bundle_mod.BundleError as exc:
            self.status.setText(f"无法导入：{exc}")
            T.set_tone(self.status, "error")
            QMessageBox.warning(self, "配置包校验失败", str(exc))
            return False

        lines = [
            f"导出时间：{summary.exported_at or '未知'}",
            f"包含分组：{self._section_titles(summary.sections)}",
        ]
        if bundle_mod.SECTION_TASKS_CALIB in summary.sections:
            sizes = "、".join(summary.profile_sizes) if summary.profile_sizes else "无"
            active = f"（当前激活：{summary.active_size}）" if summary.active_size else ""
            lines.append(f"游戏窗口尺寸组：{sizes}{active}")
        lines.append(f"模板图片：{summary.template_count} 张")
        if bundle_mod.SECTION_PERSONAL in summary.sections:
            lines.append(f"一键登录角色：{summary.account_profile_count} 个")
        lines.append("")
        lines.append("将只覆盖配置包内包含的分组，未包含分组与本机路径/选窗状态保持原样。")
        lines.append("导入前会自动将当前配置与模板备份至 config_backups/。")
        if summary.live_tasks:
            lines.append(f"提醒：以下任务将保留为实战状态：{'、'.join(summary.live_tasks)}。")
        reply = QMessageBox.question(
            self,
            "确认导入配置包",
            "\n".join(lines),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return False

        try:
            result = bundle_mod.import_bundle(src)
        except bundle_mod.BundleError as exc:
            self.status.setText(f"导入失败：{exc}")
            T.set_tone(self.status, "error")
            QMessageBox.warning(self, "导入配置失败", str(exc))
            return False

        cfg = cfg_mod.load_config()
        if bundle_mod.SECTION_GLOBAL in result.sections:
            self.config_changed.emit(cfg)
        else:
            self.bundle_imported.emit(cfg)
        self.refresh()
        done_lines = [
            "配置包已导入并生效。",
            f"已自动备份当前配置：config_backups/{result.backup_path.name}",
        ]
        if result.active_size:
            done_lines.append(f"当前激活游戏窗口尺寸组：{result.active_size}（未自动调整已打开的游戏窗口尺寸，请按需在「角色与窗口」恢复尺寸）。")
        if result.live_tasks:
            done_lines.append(f"已保留实战状态的任务：{'、'.join(result.live_tasks)}。")
        self.status.setText(f"已导入配置包（备份：{result.backup_path.name}）")
        T.set_tone(self.status, "success")
        QMessageBox.information(self, "导入完成", "\n".join(done_lines))
        return True

    def showEvent(self, event):
        self.refresh()
        super().showEvent(event)
