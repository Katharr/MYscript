"""寻物统计与只读明细。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QDialog, QDialogButtonBox, QFrame,
    QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..core.experience_history import Record, Summary, summarize
from ..tasks.experience import CURRENCY
from . import theme as T


def duration(seconds):
    if seconds is None:
        return "未挂机"
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes // 60:02}:{minutes % 60:02}:{seconds:02}"


def _format_rate(total: Summary) -> str:
    return f"{total.rate:.1%}".replace(".0%", "%") if total.rate is not None else "未知"


def summary_text(total: Summary):
    return (f"挂机 {total.attempts} 次    成功 {total.successes} 次    成功率 {_format_rate(total)}    "
            f"累计 {duration(total.seconds)}\n"
            f"预计节省   {total.saved['gold']:,} 金币    {total.saved['silver']:,} 银币\n"
            f"超时花费   {total.spent['gold']:,} 金币    {total.spent['silver']:,} 银币")


def money(value, currency):
    return "未知" if value is None else f"{value:,} {CURRENCY[currency]}"


def method(row: Record):
    if row.clicked_price is not None:
        return "超时购买"
    if row.afk_seconds is not None:
        return "挂机寻物"
    return "未知"


def _make_stat_box(title: str, value: str = "暂无记录", parent=None):
    """创建 UI 4.0 统计指标盒，返回 (box, value_label)。"""
    box = QFrame(parent)
    box.setObjectName("statBox")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(12, 9, 12, 9)
    lay.setSpacing(2)
    lbl = QLabel(title, box)
    lbl.setObjectName("statLabel")
    lbl.setWordWrap(True)
    val = QLabel(value, box)
    val.setObjectName("statValue")
    val.setWordWrap(True)
    lay.addWidget(lbl)
    lay.addWidget(val)
    return box, val


def format_stats_fields(total: Summary | None, has_rows: bool = True, error: bool = False):
    """生成三联统计盒的 (rate, saved, spent) 文案与语气。"""
    if error:
        return ("读取失败", "err"), ("—", ""), ("—", "")
    if not has_rows or total is None:
        return ("暂无记录", ""), ("0 金 · 0 银", ""), ("0 金 · 0 银", "")
    if total.rate is not None:
        rate_text = f"{_format_rate(total)} ({total.successes}/{total.resolved})"
        rate_tone = "ok" if total.rate >= 0.5 else "warn"
    elif total.attempts:
        rate_text, rate_tone = f"待确认 ({total.attempts}次)", "warn"
    else:
        rate_text, rate_tone = "未知", ""
    saved_text = f"{total.saved['gold']:,} 金 · {total.saved['silver']:,} 银"
    spent_text = f"{total.spent['gold']:,} 金 · {total.spent['silver']:,} 银"
    spent_tone = "warn" if (total.spent["gold"] or total.spent["silver"]) else ""
    return (rate_text, rate_tone), (saved_text, ""), (spent_text, spent_tone)


class StatsRow(QWidget):
    """响应式三联统计指标盒（宽屏横排、窄窗纵排）。"""

    BREAKPOINT = 560

    def __init__(self, saved_title: str = "预计节省", parent=None):
        super().__init__(parent)
        self.setObjectName("cleanHost")
        self._layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(10)
        rate_box, self.rate_label = _make_stat_box("挂机成功率", "暂无记录", parent=self)
        saved_box, self.saved_label = _make_stat_box(saved_title, "0 金 · 0 银", parent=self)
        spent_box, self.spent_label = _make_stat_box("超时花费", "0 金 · 0 银", parent=self)
        for box in (rate_box, saved_box, spent_box):
            self._layout.addWidget(box, 1)

    def update_stats(self, total: Summary | None, has_rows: bool, error: bool = False):
        fields = format_stats_fields(total, has_rows, error=error)
        for label, (text, tone) in zip((self.rate_label, self.saved_label, self.spent_label), fields):
            label.setText(text)
            T.set_tone(label, tone)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        direction = (QBoxLayout.Direction.TopToBottom if event.size().width() < self.BREAKPOINT
                     else QBoxLayout.Direction.LeftToRight)
        if self._layout.direction() != direction:
            self._layout.setDirection(direction)


class HistoryDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("经验链 · 寻物记录")
        self.rows: list[Record] = []
        self.resize(840, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        self.stats_row = StatsRow("预计节省金币 / 银币", parent=self)
        self.stat_rate_val = self.stats_row.rate_label
        self.stat_saved_val = self.stats_row.saved_label
        self.stat_spent_val = self.stats_row.spent_label
        layout.addWidget(self.stats_row)

        self.summary = QLabel(self)
        self.summary.setObjectName("fieldDesc")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        columns = ["时间", "角色", "环数", "需求物品", "获取方式", "结果", "实际花费"]
        self.table = QTableWidget(0, len(columns), self)
        self.table.setHorizontalHeaderLabels(columns)
        self.table.setAccessibleName("寻物记录")
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 20)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setShowGrid(False)
        layout.addWidget(self.table, 1)

        self.detail_banner = QFrame(self)
        self.detail_banner.setObjectName("infoBanner")
        detail_lay = QVBoxLayout(self.detail_banner)
        detail_lay.setContentsMargins(12, 9, 12, 9)
        self.detail = QLabel(self.detail_banner)
        self.detail.setObjectName("infoBannerText")
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        detail_lay.addWidget(self.detail)
        layout.addWidget(self.detail_banner)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        close_btn = buttons.button(QDialogButtonBox.StandardButton.Close)
        if close_btn is not None:
            close_btn.setText("关闭")
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.table.itemSelectionChanged.connect(self._show_detail)

    def display(self, rows, summary, *, total: Summary | None = None, error: bool = False):
        selected = self.table.currentRow()
        previous = self.rows[selected].search_id if selected >= 0 else None
        self.rows = rows
        self.summary.setText(summary)
        T.set_tone(self.summary, "error" if error else "")
        computed = total if total is not None else (summarize(rows) if rows else None)
        self.stats_row.update_stats(computed, bool(rows), error=error)

        self.table.clearContents()
        self.table.setRowCount(len(rows))
        self.table.setVisible(bool(rows))
        self.detail_banner.setVisible(bool(rows))
        self.detail.setVisible(bool(rows))
        selected = 0
        for i, row in enumerate(rows):
            if row.search_id == previous:
                selected = i
            values = (row.created, row.role, str(row.ring or "未知"), row.item or "未知",
                      method(row), row.result, money(row.spent, row.currency))
            for j, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                self.table.setItem(i, j, cell)
        if rows:
            self.table.selectRow(selected)

    def _show_detail(self):
        index = self.table.currentRow()
        if not 0 <= index < len(self.rows):
            return
        row = self.rows[index]
        self.detail.setText(
            f"具体商品  {row.product or '未知'}    目标地图  {row.target or '未知'}    "
            f"寻物耗时  {duration(row.elapsed)}    挂机时长  {duration(row.afk_seconds)}\n"
            f"原始报价  {money(row.price, row.currency)}    "
            f"点击时核价  {money(row.clicked_price, row.currency)}")
