"""寻物统计与只读明细。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHeaderView, QLabel, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from ..core.experience_history import Record, Summary
from ..tasks.experience import CURRENCY


def duration(seconds):
    if seconds is None:
        return "未挂机"
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes // 60:02}:{minutes % 60:02}:{seconds:02}"


def summary_text(total: Summary):
    rate = f"{total.rate:.1%}".replace(".0%", "%") if total.rate is not None else "未知"
    return (f"挂机 {total.attempts} 次    成功 {total.successes} 次    成功率 {rate}    "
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


class HistoryDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("经验链 · 寻物记录")
        self.rows: list[Record] = []
        self.resize(820, 490)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        self.summary = QLabel(self)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        columns = ["时间", "角色", "环数", "需求物品", "获取方式", "结果", "实际花费"]
        self.table = QTableWidget(0, len(columns), self)
        self.table.setHorizontalHeaderLabels(columns)
        self.table.setAccessibleName("寻物记录")
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 20)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setShowGrid(False)
        layout.addWidget(self.table, 1)
        self.detail = QLabel(self)
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.detail)
        self.table.itemSelectionChanged.connect(self._show_detail)

    def display(self, rows, summary):
        selected = self.table.currentRow()
        previous = self.rows[selected].search_id if selected >= 0 else None
        self.rows = rows
        self.summary.setText(summary)
        self.table.clearContents()
        self.table.setRowCount(len(rows))
        self.table.setVisible(bool(rows))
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
