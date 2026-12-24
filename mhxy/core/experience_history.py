"""经验链寻物明细。每次寻物独立编号，统计只从最新明细派生。"""
from contextlib import closing
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path
import sqlite3
from uuid import uuid4

from . import config

HISTORY_ERRORS = (sqlite3.Error, OSError, ValueError, OverflowError)
AFK_SUCCESS = "挂机成功"
PURCHASE_SUCCESS = "购买成功"


@dataclass(frozen=True)
class Record:
    role: str
    product: str | None
    currency: str
    price: int
    ring: int | None = None
    item: str = ""
    target: str = ""
    elapsed: int = 0
    afk_seconds: int | None = None
    timed_out: bool = False
    clicked_price: int | None = None
    result: str = "待确认"
    created: str = field(default_factory=lambda: datetime.now().isoformat(" ", "seconds"))
    search_id: str = field(default_factory=lambda: uuid4().hex)

    @property
    def spent(self) -> int | None:
        if self.result == PURCHASE_SUCCESS:
            return self.clicked_price
        return 0 if self.result == AFK_SUCCESS else None

    def validate(self):
        required_text = (self.search_id, self.created, self.role, self.result)
        if (self.currency not in ("gold", "silver") or self.timed_out not in (0, 1)
                or not all(isinstance(v, str) and v for v in required_text)
                or not isinstance(self.item, str) or not isinstance(self.target, str)
                or (self.product is not None and not isinstance(self.product, str))
                or (self.ring is not None and not (isinstance(self.ring, int) and 1 <= self.ring <= 200))
                or not all(isinstance(v, int) and v >= 0 for v in (self.price, self.elapsed))
                or any(v is not None and (not isinstance(v, int) or v < 0)
                       for v in (self.afk_seconds, self.clicked_price))
                or (self.result == AFK_SUCCESS and (self.afk_seconds is None or self.timed_out))
                or (self.result == PURCHASE_SUCCESS and not (self.timed_out and self.clicked_price))):
            raise ValueError("寻物记录数据异常")


@dataclass
class Summary:
    attempts: int = 0
    successes: int = 0
    resolved: int = 0
    seconds: int = 0
    saved: dict[str, int] = field(default_factory=lambda: {"gold": 0, "silver": 0})
    spent: dict[str, int] = field(default_factory=lambda: {"gold": 0, "silver": 0})

    @property
    def rate(self):
        return self.successes / self.resolved if self.resolved else None


def summarize(rows: list[Record]) -> Summary:
    total = Summary()
    for row in rows:
        if row.spent is not None:
            total.spent[row.currency] += row.spent
        if row.afk_seconds is not None:
            total.attempts += 1
            total.seconds += row.afk_seconds
            if row.timed_out or row.result == AFK_SUCCESS:
                total.resolved += 1
            if row.result == AFK_SUCCESS:
                total.successes += 1
                total.saved[row.currency] += row.price
    return total


class History:
    def __init__(self, path: Path | None = None):
        self.path = path or config.CONFIG_PATH.with_name("experience_history.sqlite3")

    def save(self, row: Record):
        row.validate()
        with closing(sqlite3.connect(self.path, timeout=.2)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS searches (
                search_id TEXT PRIMARY KEY, created TEXT, role TEXT, product TEXT,
                currency TEXT, price INTEGER, ring INTEGER, item TEXT, target TEXT,
                elapsed INTEGER, afk_seconds INTEGER, result TEXT, timed_out INTEGER,
                clicked_price INTEGER
            )""")
            db.execute("""INSERT INTO searches VALUES (
                :search_id, :created, :role, :product, :currency, :price, :ring,
                :item, :target, :elapsed, :afk_seconds, :result, :timed_out, :clicked_price
            ) ON CONFLICT(search_id) DO UPDATE SET
                ring=:ring, item=:item, target=:target, elapsed=:elapsed,
                afk_seconds=:afk_seconds, result=:result,
                timed_out=:timed_out, clicked_price=:clicked_price
            WHERE result NOT IN (:success, :purchase)""",
                       dict(asdict(row), success=AFK_SUCCESS, purchase=PURCHASE_SUCCESS))

    def read(self) -> list[Record]:
        if not self.path.exists():
            return []
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=.2)) as db:
            db.row_factory = sqlite3.Row
            rows = []
            cursor = db.execute("SELECT * FROM searches ORDER BY rowid DESC")
            if {col[0] for col in cursor.description} != {f.name for f in fields(Record)}:
                raise ValueError("寻物记录字段异常")
            for data in cursor:
                row = Record(**data)
                row.validate()
                rows.append(row)
            return rows
