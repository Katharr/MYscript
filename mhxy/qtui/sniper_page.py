"""秒装备 Qt 页（UI 4.0 双卡片化布局）：只展示配置和任务快照，不参与识别或购买。"""

import copy
import os
import re
import threading

from PySide6.QtCore import Qt, QSize, Signal, Slot
from PySide6.QtGui import QIcon, QImage, QPixmap, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QInputDialog, QLabel,
    QPushButton, QWidget,
)

from ..core import calib_profiles as calib, calibration_assets, config as cfg_mod, vision
from ..tasks.sniper import SniperTask
from . import theme as T
from .task_page import TaskPage
from .widgets import (
    Card, SpinBox as QSpinBox, TableView as QTableView,
    field_row, make_badge, set_window_summary, update_badge,
)


def _template_signature(path):
    """与旧 widgets.load_thumb 一样支持项目相对路径及中文绝对路径。"""
    if not path:
        return None
    absolute = os.path.abspath(path if os.path.isabs(path) else cfg_mod.PROJECT_ROOT / path)
    try:
        stamp = os.stat(absolute).st_mtime_ns
    except OSError:
        stamp = None
    return absolute, stamp


def _load_thumb(path, max_h=64):
    """仅在 worker 调用；返回独立 QImage，QPixmap 留到 Qt 主线程创建。

    沿用旧 widgets.load_thumb 的 PIL 读取、RGB fallback 和失败返回空值
    约束，避免为复用 CTkImage 引入 Tk。
    """
    if not path:
        return None
    try:
        from PIL import Image

        absolute = path if os.path.isabs(path) else str(cfg_mod.PROJECT_ROOT / path)
        if not os.path.exists(absolute):
            return None
        try:
            with Image.open(absolute) as source:
                source.load()
                img = source.convert("RGBA")
        except Exception:
            pixels = vision.load_template_rgb(path)
            if pixels is None:
                return None
            img = Image.fromarray(pixels).convert("RGBA")
        scale = min(max_h / max(1, img.height), 240 / max(1, img.width))
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))))
        return QImage(img.tobytes(), img.width, img.height, img.width * 4,
                      QImage.Format.Format_RGBA8888).copy()
    except Exception:
        return None


def _table(parent, headers, widths):
    view = QTableView(parent)
    model = QStandardItemModel(0, len(headers), view)
    model.setHorizontalHeaderLabels(headers)
    view.setModel(model)
    view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.verticalHeader().hide()
    view.set_column_widths(widths)
    view.setWordWrap(False)
    return view, model


class SniperPage(TaskPage):
    TASK_NAME = "sniper"
    TITLE = "秒装备"
    LOG_SOURCE = "秒装备"
    START_TEXT = "开始秒装备"
    USE_V4_CARDS = True
    config_changed = Signal(object)
    thumbnails_ready = Signal(object)

    def __init__(self, *args, **kwargs):
        self._thumb_cache = {}
        self._thumb_pending = set()
        self._template_signatures = {}
        self._template_rows = []
        self._row_action_buttons = []
        self._progress_snapshot = None
        self._calibration_dialog = None
        self._capturing = False
        self._window_snapshot = None
        self._saved_count = 1
        self._missing_core = None
        self.log_consumption_paused = False
        kwargs.setdefault("task_factory", SniperTask)
        super().__init__(*args, **kwargs)
        self.start_requested.connect(lambda: self._set_editable(False))

    def _build_ui(self):
        super()._build_ui()
        self.thumbnails_ready.connect(self._apply_thumbnails, Qt.ConnectionType.QueuedConnection)

        # ---- 卡片 1：监控模板与购买上限 ----
        actions_host = QWidget(self)
        actions_host.setObjectName("cleanHost")
        actions = QHBoxLayout(actions_host)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)
        self.add_equipment_button = QPushButton("+ 添加装备", actions_host)
        self.add_equipment_button.setProperty("role", "rowAction")
        self.add_equipment_button.clicked.connect(self._add_watchlist_item)
        self.calibration_button = QPushButton("标定区域与模板", actions_host)
        self.calibration_button.setProperty("role", "rowAction")
        self.calibration_button.clicked.connect(lambda: self._open_calibration())
        self.refresh_button = QPushButton("刷新配置", actions_host)
        self.refresh_button.setProperty("role", "rowAction")
        self.refresh_button.clicked.connect(self.refresh_config)
        actions.addWidget(self.add_equipment_button)
        actions.addWidget(self.calibration_button)
        actions.addWidget(self.refresh_button)

        config_card = Card("秒装备 · 监控模板与购买上限", "sniper", extra_widget=actions_host, parent=self)

        self.target_count = QSpinBox(config_card)
        self.target_count.setRange(1, 2147483647)
        self.target_count.setSuffix(" 件")
        self.target_count.setKeyboardTracking(False)
        self.target_count.editingFinished.connect(self._save_edits)
        config_card.body.addWidget(field_row(
            "每窗口目标购买数量", "每个窗口达到目标成功件数后自动停止刷新下单", self.target_count,
            with_divider=False,
        ))

        self.regions_banner = QFrame(config_card)
        self.regions_banner.setObjectName("infoBanner")
        rb_lay = QHBoxLayout(self.regions_banner)
        rb_lay.setContentsMargins(12, 8, 12, 8)
        self.regions_status = QLabel("", self.regions_banner)
        self.regions_status.setObjectName("infoBannerText")
        self.regions_status.setTextFormat(Qt.TextFormat.PlainText)
        self.regions_status.setWordWrap(True)
        rb_lay.addWidget(self.regions_status, 1)
        config_card.body.addWidget(self.regions_banner)

        self.templates_view, self.templates_model = _table(
            config_card,
            ("监控项 / 模板", "缩略图", "状态", "模板路径", "操作"),
            (136, 84, 140, 128),
        )
        self.templates_view.setIconSize(QSize(128, 64))
        self.templates_view.verticalHeader().setDefaultSectionSize(72)
        self.templates_view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.templates_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.templates_view.doubleClicked.connect(self._on_template_double_clicked)
        config_card.body.addWidget(self.templates_view)
        self.content_layout.addWidget(config_card)

        # ---- 卡片 2：各窗口实时抢购进度 ----
        self.progress_badge = make_badge("待启动", "neutral")
        progress_card = Card("各窗口实时抢购进度", "role_window", extra_widget=self.progress_badge, parent=self)
        self.progress_label = QLabel("购买进度：待启动", progress_card)
        self.progress_label.setObjectName("fieldDesc")
        self.progress_label.setWordWrap(True)
        progress_card.body.addWidget(self.progress_label)
        self.progress_view, self.progress_model = _table(
            progress_card, ("目标窗口", "成功数量", "目标数量", "当前状态"), (88, 88, 128),
        )
        self.progress_view.setMinimumHeight(150)
        progress_card.body.addWidget(self.progress_view)
        self.content_layout.addWidget(progress_card)
        self.content_layout.addStretch(1)

    def _fit_templates_height(self):
        hdr_h = max(32, self.templates_view.horizontalHeader().height() or 32)
        rows = max(1, self.templates_model.rowCount())
        total = hdr_h + rows * 72 + 4
        self.templates_view.setMinimumHeight(total)
        self.templates_view.setMaximumHeight(total)

    def is_dry_run(self) -> bool:
        return bool(cfg_mod.task_config(self.cfg, self.TASK_NAME).get("dry_run", True))

    def set_dry_run(self, is_dry: bool) -> None:
        if (self._start_pending or self._runtime_running()
                or self._calibration_dialog is not None or self._capturing):
            return
        self._save_edits(dry_run=bool(is_dry))

    def calibration_readiness(self):
        if self._missing_core is None:
            return None
        return (self._missing_core, self._missing_core == 0)

    def refresh_config(self):
        if self._start_pending or self._runtime_running():
            return self.cfg
        super().refresh_config()
        tc = cfg_mod.task_config(self.cfg, self.TASK_NAME)
        count = max(1, int(tc.get("target_count", 1) or 1))
        self.target_count.blockSignals(True)
        self.target_count.setValue(count)
        self.target_count.blockSignals(False)
        self._saved_count = self.target_count.value()
        self.mode_label.setText("演练" if tc.get("dry_run", True) else "实战")
        self._rebuild_templates_table(tc)
        self._update_regions_and_readiness(tc)
        if self._window_snapshot is not None:
            self.update_windows(*self._window_snapshot)
        self.readiness_changed.emit()
        return self.cfg

    def _save_edits(self, *args, dry_run=None):
        if self._start_pending or self._runtime_running():
            return False
        new_count = self.target_count.value()
        changed_count = new_count != self._saved_count
        if dry_run is None and not changed_count:
            return True
        try:
            cfg = copy.deepcopy(self.cfg) if self._cfg_supplied else cfg_mod.load_config()
            tc = cfg_mod.task_config(cfg, self.TASK_NAME)
            if dry_run is not None:
                tc["dry_run"] = bool(dry_run)
            if changed_count:
                tc["target_count"] = new_count
            cfg_mod.set_task_config(cfg, self.TASK_NAME, tc)
            cfg_mod.save_config(cfg)
        except Exception as exc:
            self.target_count.blockSignals(True)
            self.target_count.setValue(self._saved_count)
            self.target_count.blockSignals(False)
            msg = "配置保存失败：" + str(exc)
            self.log_panel.append(msg, "error", self.LOG_SOURCE)
            self.regions_status.setText(msg)
            T.set_tone(self.regions_banner, "err")
            T.set_tone(self.regions_status, "err")
            return False
        self.cfg = cfg
        self._saved_count = new_count
        self.mode_label.setText("演练" if tc.get("dry_run", True) else "实战")
        self._update_regions_and_readiness(tc)
        self.config_changed.emit(copy.deepcopy(cfg))
        self.readiness_changed.emit()
        return True

    def _build_template_entries(self, tc):
        entries = []
        templates = tc.get("templates") or {}
        for key, label, _hint in SniperTask.CALIBRATION["templates"]:
            entries.append(("templates", key, label, templates.get(key)))
        for idx, item in enumerate(tc.get("watchlist") or []):
            entries.append(("watchlist", idx, str(item.get("name") or f"装备 #{idx + 1}"), item.get("template")))
        return entries

    def _clear_action_widgets(self):
        for btn in self._row_action_buttons:
            btn.hide()
            btn.setParent(None)
            btn.deleteLater()
        self._row_action_buttons = []

    def _rebuild_templates_table(self, tc):
        entries = self._build_template_entries(tc)
        self._clear_action_widgets()
        self.templates_model.removeRows(0, self.templates_model.rowCount())
        self._template_rows = entries
        valid_keys = {(kind, key) for kind, key, _label, _path in entries}
        self._template_signatures = {k: v for k, v in self._template_signatures.items() if k in valid_keys}

        editable = not self._start_pending and not self._runtime_running() and not self._capturing
        pending = {}
        for row, (kind, key, label, path) in enumerate(entries):
            prefix = label if kind == "templates" else f"[装备] {label}"
            name_item = QStandardItem(prefix)
            name_item.setToolTip(label)
            thumb_item = QStandardItem("未标定")
            status_item = QStandardItem("未标定")
            path_item = QStandardItem(os.path.basename(str(path or "")))
            path_item.setToolTip(str(path or "未标定；点击右侧「标定」或双击行打开标定"))
            op_item = QStandardItem("")
            self.templates_model.appendRow([name_item, thumb_item, status_item, path_item, op_item])

            wrap = QWidget(self.templates_view)
            wrap.setObjectName("cellWrap")
            wl = QHBoxLayout(wrap)
            wl.setContentsMargins(6, 2, 6, 2)
            wl.setSpacing(6)
            cal_btn = QPushButton("标定", wrap)
            cal_btn.setProperty("role", "rowAction")
            cal_btn.setEnabled(editable)
            cal_btn.clicked.connect(
                lambda _checked=False, target=(kind, key): self._open_calibration_for(target),
            )
            wl.addWidget(cal_btn)
            self._row_action_buttons.append(cal_btn)
            if kind == "watchlist":
                del_btn = QPushButton("删除", wrap)
                del_btn.setProperty("role", "danger")
                del_btn.setStyleSheet("min-height:24px; padding:3px 9px; font-size:12px; border-radius:6px;")
                del_btn.setEnabled(editable)
                del_btn.clicked.connect(lambda _checked=False, idx=key: self._delete_watchlist_item(idx))
                wl.addWidget(del_btn)
                self._row_action_buttons.append(del_btn)
            wl.addStretch()
            self.templates_view.setIndexWidget(self.templates_model.index(row, 4), wrap)

            sig_key = (kind, key)
            signature = _template_signature(path)
            self._template_signatures[sig_key] = signature
            if signature in self._thumb_cache:
                self._render_thumbnail(row, self._thumb_cache[signature])
            elif signature is None or signature[1] is None:
                self._render_thumbnail(row, None)
            else:
                self._render_thumbnail(row, None, loading=True)
                if signature not in self._thumb_pending:
                    pending[signature] = path

        self._fit_templates_height()
        if not pending:
            return
        self._thumb_pending.update(pending)
        signal = self.thumbnails_ready

        def work():
            results = [(signature, _load_thumb(path)) for signature, path in pending.items()]
            try:
                signal.emit(results)
            except RuntimeError:
                pass

        threading.Thread(target=work, name="mhxy-sniper-thumbnails", daemon=True).start()

    def _update_regions_and_readiness(self, tc=None):
        if tc is None:
            tc = cfg_mod.task_config(self.cfg, self.TASK_NAME)
        region_text = "  ·  ".join(
            f"{label}：{'已标定' if (tc.get('regions') or {}).get(key) else '整窗检测'}"
            for key, label, *_ in SniperTask.CALIBRATION["regions"]
        )
        missing = 0
        for row, (kind, key, _label, path) in enumerate(self._template_rows):
            if kind != "templates":
                continue
            sig = self._template_signatures.get((kind, key))
            if sig is None or sig[1] is None:
                missing += 1
            elif sig in self._thumb_cache and self._thumb_cache[sig] is None:
                missing += 1
        self._missing_core = missing
        if missing:
            self.regions_status.setText(f"{region_text}  ·  缺少 {missing} 项核心模板标定")
            T.set_tone(self.regions_banner, "warn")
            T.set_tone(self.regions_status, "warn")
        else:
            self.regions_status.setText(f"{region_text}  ·  核心模板齐全")
            T.set_tone(self.regions_banner, "")
            T.set_tone(self.regions_status, "")

    def _render_thumbnail(self, row, image, loading=False):
        if row < 0 or row >= self.templates_model.rowCount():
            return
        item = self.templates_model.item(row, 1)
        item.setIcon(QIcon(QPixmap.fromImage(image)) if image is not None else QIcon())
        item.setText("" if image is not None else "加载中…" if loading else "未标定")
        self.templates_model.item(row, 2).setText(
            "已标定" if image is not None else "加载中…" if loading else "未标定",
        )

    @Slot(object)
    def _apply_thumbnails(self, results):
        if self._closed:
            return
        for signature, image in results:
            self._thumb_pending.discard(signature)
            if signature not in self._template_signatures.values():
                continue
            for old in list(self._thumb_cache):
                if old[0] == signature[0] and old != signature:
                    del self._thumb_cache[old]
            self._thumb_cache[signature] = image
            for row, (kind, key, _label, _path) in enumerate(self._template_rows):
                if self._template_signatures.get((kind, key)) == signature:
                    self._render_thumbnail(row, image)
        self._update_regions_and_readiness()
        self.readiness_changed.emit()

    def _render_progress(self, snapshot):
        snapshot = tuple(snapshot)
        if snapshot == self._progress_snapshot:
            return
        self._progress_snapshot = snapshot
        self.progress_model.setRowCount(len(snapshot))
        for row, record in enumerate(snapshot):
            for column, value in enumerate(record):
                item = self.progress_model.item(row, column)
                if item is None:
                    item = QStandardItem()
                    self.progress_model.setItem(row, column, item)
                if item.text() != str(value):
                    item.setText(str(value))
        if snapshot:
            success_total = sum(row[1] for row in snapshot)
            self.progress_label.setText(f"购买进度：成功 {success_total} 件")
            update_badge(
                self.progress_badge,
                f"成功 {success_total} 件" if success_total else "抢购中",
                "ok" if success_total else "info",
            )
        else:
            self.progress_label.setText("购买进度：待启动")
            update_badge(self.progress_badge, "待启动", "neutral")

    def _on_template_double_clicked(self, index):
        row = index.row()
        if 0 <= row < len(self._template_rows):
            kind, key, _label, _path = self._template_rows[row]
            self._open_calibration_for((kind, key))

    def _open_calibration_for(self, target):
        from .calibration_dialog import open_calibration

        open_calibration(self, self.TASK_NAME, select_target=target)

    def _open_calibration(self, *args):
        from .calibration_dialog import open_calibration

        open_calibration(self)

    def _notify_strip(self):
        update = getattr(self.window(), "_update_strip", None)
        if callable(update):
            update()

    def _add_watchlist_item(self):
        if (self._start_pending or self._runtime_running()
                or self._calibration_dialog is not None or self._capturing):
            return
        from .calibration_dialog import capture_item

        self._capturing = True
        self._set_editable(False)
        self._notify_strip()
        try:
            draft = copy.deepcopy(self.cfg) if self._cfg_supplied else cfg_mod.load_config()
            captured = capture_item(self, draft, "框选装备图标和名字，不含价格")
            if captured is None:
                return
            _roi, crop, pid = captured
            raw, ok = QInputDialog.getText(self, "添加监控装备", "装备名称（支持中文）：")
            if not ok:
                return
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", raw).strip().rstrip(".")
            if not name or name in (".", ".."):
                raise ValueError("装备名称不能为空。")
            tc = cfg_mod.task_config(draft, self.TASK_NAME)
            if any(it.get("name") == name for it in tc.get("watchlist", [])):
                raise ValueError("装备名称已存在。")
            path = f"templates/{name}.png"
            tc.setdefault("watchlist", []).append({"name": name, "template": path, "max_price": None})
            cfg_mod.set_task_config(draft, self.TASK_NAME, tc)
            if pid is not None:
                calib.set_task_profile(draft, self.TASK_NAME, pid)
                calib.set_template_profile(draft, self.TASK_NAME, name, pid)
            if crop is None or crop.size == 0:
                raise ValueError("截图为空，请重新框选。")
            encoded = vision.encode_png(crop)
            calibration_assets.commit_image(draft, path, encoded)
            self.cfg = draft
            self.config_changed.emit(copy.deepcopy(draft))
            self.refresh_config()
        except Exception as exc:
            msg = "添加装备失败：" + str(exc)
            self.log_panel.append(msg, "error", self.LOG_SOURCE)
            self.regions_status.setText(msg)
            T.set_tone(self.regions_banner, "err")
            T.set_tone(self.regions_status, "err")
        finally:
            self._capturing = False
            self._set_editable(not self._start_pending and not self._runtime_running())
            self._notify_strip()

    def _delete_watchlist_item(self, index: int):
        if (self._start_pending or self._runtime_running()
                or self._calibration_dialog is not None or self._capturing):
            return
        try:
            draft = copy.deepcopy(self.cfg) if self._cfg_supplied else cfg_mod.load_config()
            tc = cfg_mod.task_config(draft, self.TASK_NAME)
            watchlist = tc.get("watchlist") or []
            if not (0 <= index < len(watchlist)):
                return
            removed = watchlist.pop(index)
            name = removed.get("name")
            if name not in tc.get("templates", {}) and not any(it.get("name") == name for it in watchlist):
                tc.get("templates_calib", {}).pop(name, None)
            cfg_mod.set_task_config(draft, self.TASK_NAME, tc)
            cfg_mod.save_config(draft)
            self.cfg = draft
            self.config_changed.emit(copy.deepcopy(draft))
            self.refresh_config()
        except Exception as exc:
            msg = "删除装备失败：" + str(exc)
            self.log_panel.append(msg, "error", self.LOG_SOURCE)
            self.regions_status.setText(msg)
            T.set_tone(self.regions_banner, "err")
            T.set_tone(self.regions_status, "err")

    def update_windows(self, states, error=""):
        from .role_window_page import target_indices

        self._window_snapshot = (states, error)
        indices = target_indices(self.cfg.get("targets") or {}, len(states), apply_limit=True, states=states)
        labels = [states[i].label for i in indices if states[i].status != "failed"]
        set_window_summary(self.window_status, labels, error)

    def toggle_run(self):
        if self._start_pending or self._runtime_running():
            self.stop()
        elif self._calibration_dialog is not None:
            self.log_panel.append("无法启动：请先关闭标定窗口", "error", self.LOG_SOURCE)
        elif self._save_edits():
            self._render_progress(())
            super().toggle_run()

    start = toggle_run

    def _set_editable(self, editable):
        enabled = bool(editable) and not self._capturing
        for widget in (
            self.target_count, self.add_equipment_button,
            self.refresh_button, self.calibration_button,
            *self._row_action_buttons,
        ):
            widget.setEnabled(enabled)

    def _start_result(self, ok, problems):
        super()._start_result(ok, problems)
        if not self._closed:
            self._set_editable(not self._start_pending and not self._runtime_running())

    def _pump(self):
        if not self.log_consumption_paused and self.runner is not None:
            super()._pump()
        if self._visible and not self._closed:
            if self.runner is not None:
                self._render_progress(getattr(self.runner.task, "progress", ()))
            self._set_editable(not self._start_pending and not self._runtime_running())

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_config()
