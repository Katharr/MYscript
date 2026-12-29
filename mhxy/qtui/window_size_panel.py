"""窗口尺寸组及只读分辨率一致性对比表；窗口实际调整交给主窗口的后台操作。"""

import copy

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QDialogButtonBox, QFrame, QHBoxLayout,
    QInputDialog, QLabel, QPushButton, QVBoxLayout,
)

from ..core import calib_profiles as calib, config as cfg_mod
from . import theme as T
from .widgets import Card, CheckTable, FlowLayout, make_badge, update_badge


class WindowSizePanel(Card):
    config_changed = Signal(object)
    restore_requested = Signal()
    editing_changed = Signal()

    def __init__(self, parent=None, cfg=None):
        self.cfg = copy.deepcopy(cfg) if cfg is not None else cfg_mod.load_config()
        self.states = []
        self.selected = set()
        self._locked = False
        self._error = ""
        self._editing = False
        self._context = None
        self.profile_badge = make_badge("未记录", "neutral")
        super().__init__("游戏窗口尺寸组", "role_window", extra_widget=self.profile_badge, parent=parent)
        self.profile_badge.setParent(self)

        banner = QFrame(self)
        banner.setObjectName("infoBanner")
        bl = QHBoxLayout(banner)
        bl.setContentsMargins(12, 8, 12, 8)
        self.summary = QLabel(banner)
        self.summary.setObjectName("infoBannerText")
        self.summary.setWordWrap(True)
        bl.addWidget(self.summary, 1)
        self.body.addWidget(banner)

        profiles = FlowLayout()
        self.profile_group = QButtonGroup(self)
        self.profile_buttons = []
        for index in range(calib.MAX_PROFILES):
            button = QPushButton(self)
            button.setCheckable(True)
            T.set_role(button, "profile")
            self.profile_group.addButton(button)
            button.clicked.connect(lambda checked=False, i=index: self.activate_profile(i))
            profiles.addWidget(button)
            self.profile_buttons.append(button)
        self.body.addLayout(profiles)

        actions = FlowLayout()
        self.restore_button = QPushButton(self)
        T.set_role(self.restore_button, "primary")
        self.restore_button.clicked.connect(self.restore_requested.emit)
        self.record_button = QPushButton("记录参照窗口尺寸", self)
        self.record_button.clicked.connect(self.record_size)
        self.manage_button = QPushButton("管理尺寸组", self)
        self.manage_button.clicked.connect(self.manage_profiles)
        for button in (self.restore_button, self.record_button, self.manage_button):
            actions.addWidget(button)
        self.body.addLayout(actions)

        self.reason = QLabel(self)
        self.reason.setObjectName("fieldDesc")
        self.reason.setWordWrap(True)
        self.body.addWidget(self.reason)

        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.hide()
        self.body.addWidget(self.status)

        self.size_table = CheckTable(["角色", "当前尺寸", "尺寸状态"], self)
        self.window_list = self.size_table
        self.body.addWidget(self.size_table)
        self.row_labels = {}
        self.refresh_profiles()

    def set_context(self, cfg, states, selected, *, locked=False, error=""):
        context = (cfg.get("calib_profiles"), cfg.get("targets", {}).get("base_size"),
                   tuple(states), frozenset(selected), locked, error)
        if self._context == context:
            return
        self._context = copy.deepcopy(context)
        self.cfg = copy.deepcopy(cfg)
        self.states, self.selected = list(states), set(selected)
        self._locked, self._error = locked, error
        self.refresh_profiles()

    def refresh_profiles(self):
        self.profiles = calib.items(self.cfg)
        active_id = calib.active_id(self.cfg)
        size = calib.active_size(self.cfg)
        active = calib.active(self.cfg)
        target = f"{size[0]}×{size[1]}" if size else "未记录"
        prefix = active["label"] + " · " if active else ""
        count = len(self.selected)
        self.summary.setText(f"当前尺寸组：{prefix}{target}　·　已选 {count} 个角色")
        update_badge(self.profile_badge, f"{prefix}{target}" if size else "未记录", "info" if size else "neutral")
        self.profile_group.setExclusive(False)
        for index, button in enumerate(self.profile_buttons):
            profile = self.profiles[index] if index < len(self.profiles) else None
            button.setText(f"{profile['label']} {calib.size_text(profile)}" if profile else "未记录")
            button.setChecked(bool(profile and profile["id"] == active_id))
            button.setEnabled(bool(profile) and not self._locked)
        self.profile_group.setExclusive(True)
        reason = ("请先停止任务或等待当前操作结束" if self._locked else
                  "窗口检测失败，请刷新后重试" if self._error else
                  "请在顶部选择目标角色" if not count else
                  "请先记录窗口尺寸或完成一次标定" if not size else "")
        self.restore_button.setText(f"恢复选中尺寸（{count}）")
        self.restore_button.setEnabled(not reason)
        self.restore_button.setToolTip(reason or f"恢复到 {target}")
        self.reason.setText(reason)
        self.reason.setVisible(bool(reason))
        self.record_button.setEnabled(not self._locked and not self._error and bool(self._references()))
        self.record_button.setToolTip("" if self._references() else "请先选择尺寸可读取的角色窗口")
        self.manage_button.setEnabled(bool(self.profiles) and not self._locked)
        self._render_windows(size)

    def _render_windows(self, base):
        self.row_labels = {}
        rows = []
        for state in self.states:
            size = state.size
            match = bool(base and size and all(abs(a - b) <= calib.SIZE_TOL for a, b in zip(base, size)))
            if state.status == "failed":
                comparison, badge_tone, text_tone = "检测失败", "err", "error"
            elif not size:
                comparison, badge_tone, text_tone = "未读取", "neutral", ""
            elif not base:
                comparison, badge_tone, text_tone = "无基准", "neutral", ""
            elif match:
                comparison, badge_tone, text_tone = "一致", "ok", "success"
            else:
                comparison, badge_tone, text_tone = "不一致", "warn", "warning"
            tip = state.label + (" · 已最小化" if state.minimized else "")
            name_lbl = QLabel(("● " if state.hwnd in self.selected else "") + state.label, self.size_table)
            name_lbl.setTextFormat(Qt.TextFormat.PlainText)
            name_lbl.setToolTip(tip)
            size_lbl = QLabel(f"{size[0]}×{size[1]}" if size else "—", self.size_table)
            size_lbl.setTextFormat(Qt.TextFormat.PlainText)
            size_lbl.setToolTip(tip)
            status_badge = make_badge(comparison, badge_tone)
            status_badge.setToolTip(tip)
            T.set_tone(status_badge, text_tone)
            labels = [name_lbl, size_lbl, status_badge]
            self.row_labels[state.hwnd] = labels
            rows.append(labels)
        if not rows:
            empty_lbl = QLabel("未检测到游戏窗口", self.size_table)
            empty_lbl.setObjectName("fieldDesc")
            rows.append([empty_lbl, QLabel("—", self.size_table), make_badge("等待检测", "neutral")])
        self.size_table.set_rows(rows)

    def set_status(self, message, level="info"):
        self.status.setText(message)
        T.set_tone(self.status, {"warn": "warning", "error": "error", "success": "success"}.get(level, ""))
        self.status.setVisible(bool(message))

    def _busy(self):
        if self._locked or getattr(self.window(), "_selection_locked", lambda: False)():
            self.set_status("请先停止任务或关闭编辑窗口，再调整尺寸组。", "warn")
            self.refresh_profiles()
            return True
        return False

    def _commit(self, draft):
        try:
            cfg_mod.save_config(draft)
        except Exception as exc:
            self.set_status(f"保存失败，本次修改未保留：{exc}", "error")
            self.refresh_profiles()
            return False
        self.cfg = draft
        self._context = None
        self.refresh_profiles()
        self.config_changed.emit(draft)
        self.set_status("已保存", "success")
        return True

    def activate_profile(self, index):
        if self._busy() or not 0 <= index < len(self.profiles):
            return
        try:
            draft = cfg_mod.load_config()
            if calib.set_active(draft, self.profiles[index]["id"]):
                self._commit(draft)
        except Exception as exc:
            self.set_status(f"切换尺寸组失败：{exc}", "error")
            self.refresh_profiles()

    def delete_profile(self, pid):
        """管理弹窗内使用；只删记录，模板文件由 calib.delete 保留。"""
        try:
            draft = cfg_mod.load_config()
            if not calib.get(draft, pid):
                return False
            calib.delete(draft, pid)
            return self._commit(draft)
        except Exception as exc:
            self.set_status(f"删除尺寸组失败：{exc}", "error")
            return False

    def _references(self):
        return [state for state in self.states if state.hwnd in self.selected
                and state.size and state.status != "failed"]

    def record_size(self):
        from .calibration_dialog import resolve_profile

        if self._busy():
            return
        references = self._references()
        if not references or self._error:
            self.set_status("请先选择尺寸可读取的角色窗口。", "warn")
            return
        self._editing = True
        self.editing_changed.emit()
        try:
            index = 0
            if len(references) > 1:
                labels = [f"{i + 1}. {s.label} · {s.size[0]}×{s.size[1]}" for i, s in enumerate(references)]
                label, ok = QInputDialog.getItem(self, "记录窗口尺寸", "参照角色：", labels, 0, False)
                if not ok:
                    return
                index = labels.index(label)
            reference = references[index]
            current = next((s for s in self._references() if s.hwnd == reference.hwnd), None)
            if self._error or current is None or current.size != reference.size:
                self.set_status("参照窗口已变化，请重新记录。", "warn")
                return
            draft = cfg_mod.load_config()
            if resolve_profile(draft, current.size, self) is not None:
                latest = next((s for s in self._references() if s.hwnd == reference.hwnd), None)
                if self._error or latest is None or latest.size != current.size:
                    self.set_status("参照窗口已变化，请重新记录。", "warn")
                    return
                self._commit(draft)
        except Exception as exc:
            self.set_status(f"记录尺寸失败：{exc}", "error")
        finally:
            self._editing = False
            self._context = None
            self.editing_changed.emit()

    def manage_profiles(self):
        if self._busy():
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("管理尺寸组")
        dialog.setMinimumWidth(360)
        layout = QVBoxLayout(dialog)
        layout.setSpacing(8)
        for profile in self.profiles:
            row_frame = QFrame(dialog)
            row_frame.setObjectName("dailyRow")
            row = QHBoxLayout(row_frame)
            row.setContentsMargins(12, 8, 12, 8)
            title = QLabel(f"{profile['label']} · {calib.size_text(profile)}", row_frame)
            title.setObjectName("dailyRowTitle")
            row.addWidget(title, 1)
            remove = QPushButton("删除（保留模板）", row_frame)
            remove.setProperty("role", "rowDanger")
            def delete(checked=False, pid=profile["id"], button=remove):
                if self.delete_profile(pid):
                    button.setText("已删除")
                    button.setEnabled(False)
                    feedback.hide()
                else:
                    feedback.setText(self.status.text())
                    feedback.show()
            remove.clicked.connect(delete)
            row.addWidget(remove)
            layout.addWidget(row_frame)
        feedback = QLabel(dialog)
        feedback.setWordWrap(True)
        feedback.hide()
        layout.addWidget(feedback)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, dialog)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        self._editing = True
        self.editing_changed.emit()
        try:
            dialog.exec()
        finally:
            self._editing = False
            self._context = None
            self.editing_changed.emit()
            dialog.deleteLater()
