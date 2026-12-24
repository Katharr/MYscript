import unittest
from sqlite3 import connect
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mhxy.core.experience_history import History, Record, summarize


class HistoryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "history.sqlite3"
        self.history = History(self.path)

    def test_restart_and_duplicate_callbacks_preserve_one_confirmed_saving(self):
        self.assertEqual(self.history.read(), [])
        pending = Record("甲", "火属性吸收", "gold", 4607, ring=54, item="魔兽要诀",
                         target="瑶池西", afk_seconds=0)
        self.history.save(pending)
        success = replace(pending, result="挂机成功", afk_seconds=65, elapsed=72)
        for event in (success, success, pending):
            self.history.save(event)
        rows = History(self.path).read()
        self.assertEqual(rows, [success])
        self.assertEqual(rows[0].spent, 0)
        total = summarize(rows)
        self.assertEqual((total.attempts, total.successes, total.rate, total.seconds), (1, 1, 1, 65))
        self.assertEqual(total.saved["gold"], 4607)

    def test_mixed_attempts_and_direct_timeout_only_charge_confirmed_prices(self):
        self.assertIsNone(summarize([]).rate)
        for row in (
            Record("甲", "鬼魂", "gold", 4607, ring=54, afk_seconds=60, result="挂机成功"),
            Record("甲", "鬼魂", "gold", 4607, ring=54, afk_seconds=90, timed_out=True,
                   clicked_price=4756, result="购买成功"),
            Record("乙", "金兰花", "silver", 6000, ring=54, timed_out=True,
                   clicked_price=5100, result="购买成功"),
            Record("乙", None, "silver", 8000, afk_seconds=10, result="已中断"),
            Record("甲", None, "gold", 6100, afk_seconds=7),
            Record("乙", "金兰花", "gold", 9000, timed_out=True, clicked_price=9500),
        ):
            self.history.save(row)
        rows = History(self.path).read()
        self.assertEqual([r.spent for r in rows], [None, None, None, 5100, 4756, 0])
        total = summarize(rows)
        self.assertEqual((total.attempts, total.successes, total.rate, total.seconds), (4, 1, .5, 167))
        self.assertEqual(total.saved, {"gold": 4607, "silver": 0})
        self.assertEqual(total.spent, {"gold": 4756, "silver": 5100})


class HistoryPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mhxy.qtui.main import get_application
        cls.app = get_application(["history", "-platform", "offscreen"])

    def setUp(self):
        from mhxy.core.config import DEFAULT_CONFIG
        from mhxy.qtui.experience_page import ExperiencePage
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = patch("mhxy.core.config.CONFIG_PATH", Path(directory.name) / "config.json")
        path.start()
        self.addCleanup(path.stop)
        self.page = ExperiencePage(DEFAULT_CONFIG)
        self.addCleanup(self.page.deleteLater)
        self.addCleanup(self.page.close)

    def test_open_empty_then_reopen_to_view_summary_and_selected_details(self):
        from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QTableWidget
        button = next(b for b in self.page.findChildren(QPushButton) if b.text() == "寻物记录")
        button.click()
        dialog = self.page.findChild(QDialog)
        self.assertTrue(dialog.isVisible())
        self.assertTrue(any("暂无寻物记录" in l.text() for l in dialog.findChildren(QLabel)))
        dialog.close()
        History().save(Record("甲", "火属性吸收", "gold", 4607, ring=54, item="魔兽要诀",
                              target="瑶池西", afk_seconds=65, elapsed=70, result="挂机成功"))
        History().save(Record("乙", None, "silver", 5000, result="已中断"))
        button.click()
        table = dialog.findChild(QTableWidget)
        self.assertEqual(table.rowCount(), 2)
        self.assertEqual(table.item(0, table.columnCount()-1).text(), "未知")
        table.selectRow(1)
        text = " ".join(l.text() for l in dialog.findChildren(QLabel))
        for word in ("火属性吸收", "瑶池西", "4,607 金币", "00:01:05", "00:01:10"):
            self.assertIn(word, text)
        self.assertEqual(table.item(1, table.columnCount()-1).text(), "0 金币")
        self.assertIn("成功率 100%", self.page.history_summary.text())

    def test_unreadable_history_is_not_shown_as_empty(self):
        History().path.write_bytes(b"bad database")
        self.page.show()
        self.assertIn("寻物记录读取失败", self.page.history_summary.text())
        self.assertEqual(History().path.read_bytes(), b"bad database")

    def test_damaged_record_cannot_be_counted_as_a_timeout(self):
        history = History()
        history.save(Record("甲", None, "gold", 4607, afk_seconds=60))
        with connect(history.path) as db:
            db.execute("UPDATE searches SET timed_out='false', item=x'FFFF'")
        db.close()
        self.page.show()
        self.assertIn("寻物记录读取失败", self.page.history_summary.text())
