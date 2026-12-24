"""从真实窗口帧提取经验链证据。回放不枚举或激活窗口，也不执行任务。"""
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path
import time

import cv2
import numpy as np

from mhxy.core import config, vision
from mhxy.tasks import experience_scene as scene
from mhxy.tasks.experience import over_limit
from mhxy.tasks.experience_shop import SIZE, ShopReader


class Evidence:
    def __init__(self, mode):
        self.folder = config.CAPTURES_DIR / "verify" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        self.folder.mkdir(parents=True)
        self.start = time.monotonic()
        self.count = 0
        print(self.folder, flush=True)
        self.event("start", mode=mode)

    def event(self, kind, **data):
        row = dict(seconds=round(time.monotonic() - self.start, 3), kind=kind, **data)
        with (self.folder / "events.jsonl").open("a", encoding="utf-8") as stream:
            print(json.dumps(row, ensure_ascii=False), file=stream)

    def frame(self, image, reason, phase):
        self.count += 1
        name = f"{self.count:05d}.png"
        ok, buf = cv2.imencode(".png", image)
        if not ok:
            raise RuntimeError("截图编码失败")
        (self.folder / name).write_bytes(buf.tobytes())
        self.event("frame", file=name, reason=reason, phase=phase)
        return name


def describe(image, reader, limits):
    shop = reader.inspect(image)
    if shop:
        price = None if shop.problem else shop.price(shop.selected)
        limit = limits.get(shop.currency)
        return dict(view="shop", problem=shop.problem, currency=shop.currency,
                    price=price, limit=limit, over=over_limit(price, limit),
                    product=reader.product_name(shop) if not shop.problem else None)
    normalized = cv2.resize(image, SIZE)
    if scene.marker(normalized, reader.icons, "afk", 475, 146):
        return dict(view="panel", cards=scene.map_cards(normalized),
                    controls=bool(scene.marker(normalized, reader.icons, "afk_controls", 204, 579)))
    chain = vision.match(normalized, reader.icons["chain"], .85)
    submit = bool(vision.match(normalized, reader.icons["submit"], .85))
    state = dict(view="submit" if submit else "unknown", builtin_chain=bool(chain), submit=submit)
    if scene.main_visible(normalized, reader.icons):
        quest = scene.read_quest(normalized)
        state.update(view="main", location=scene.current_map(normalized),
                     quest=asdict(quest) if quest else None)
    return state


def npc_pair(previous, current):
    q, old = current.get("quest"), previous.get("quest")
    return (q and old and q["stage"] == old["stage"] == "寻物" and q["item"]
            and q["item"] == old["item"] and q["ring"] == old["ring"]
            and q["owned"] == old["owned"] == q["needed"] == old["needed"]
            and current.get("builtin_chain") and previous.get("builtin_chain"))


def handoff(records, rows):
    """返回动作必须恰有一次，并且有相邻的按钮帧、会话响应和上交帧。"""
    sequence = [r for r in records if r["kind"] in ("frame", "attempt", "dispatch")]
    if len(sequence) != len(rows) + 2:
        return False
    for i, event in enumerate(sequence):
        if event["kind"] != "attempt" or not 2 <= i < len(rows):
            continue
        sent, after = sequence[i+1:i+3]
        return (event.get("action") == "click" and event.get("frame") == rows[i-1]["file"]
                and sent["kind"] == "dispatch" and sent.get("accepted") is True
                and sent.get("action") == "click" and after.get("reason") == "after"
                and rows[i].get("submit") and not rows[i].get("builtin_chain")
                and npc_pair(rows[i-2], rows[i-1]))
    return False


def check(rows, expect, records=()):
    """单帧不作业务结论。战斗、遮挡和未识别帧不能提供成功证据。"""
    previous = origin = None
    found = set()
    problems = []
    last_minutes = None
    for row in rows:
        q = row.get("quest")
        if q and q["stage"] == "寻物" and q["target"] and q["minutes"] is not None:
            key = (q["ring"], q["item"], q["target"])
            if last_minutes and key == last_minutes[0] and q["minutes"] > last_minutes[1]:
                problems.append(f"{row['file']} 同环剩余时间增加，请核对原图")
            last_minutes = key, q["minutes"]
        if previous:
            old = previous.get("quest")
            if row.get("over") and previous.get("over") and all(
                    row[k] == previous[k] for k in ("price", "currency", "product")):
                found.add("quote")
            if npc_pair(previous, row):
                found.add("npc")
            if q and old and all(q[k] == old[k] for k in ("ring", "stage", "item", "target", "needed")):
                if (q.get("timeout_point") and old.get("timeout_point")
                        and old["owned"] == q["owned"] < q["needed"]
                        and not row.get("builtin_chain") and not previous.get("builtin_chain")):
                    found.add("timeout")
                if origin and (q["ring"] > origin or
                               (q["ring"] == origin and q["stage"] != "寻物")):
                    found.add("progress")
                if (q["stage"] == "寻物" and q["target"] and q["minutes"]
                        and old["minutes"] and old["owned"] == q["owned"] < q["needed"]):
                    found.add("quest")
                    origin = origin or q["ring"]
                    if previous["location"] == row["location"] == q["target"]:
                        found.add("arrival")
        previous = row
    if records and handoff(records, rows):
        found.add("handoff")
    if expect and expect not in found:
        problems.append(f"缺少验收证据：{expect}")
    return dict(observed=sorted(found), problems=problems, frames=len(rows))


def replay(source: Path, proof, expect):
    events = source / "events.jsonl"
    limits = {}
    records = []
    if events.is_file():
        records = [json.loads(line) for line in events.read_text(encoding="utf-8").splitlines()]
        files = [source / r["file"] for r in records if r["kind"] == "frame"]
        limits = next((r["limits"] for r in records if r["kind"] == "target"), {})
    else:
        files = sorted(source.glob("*.png"))
    if not files:
        raise ValueError("没有可回放的 PNG")
    reader = ShopReader()
    rows = []
    proof.event("source", directory=str(source.resolve()), limits=limits)
    for path in files:
        if path.parent != source or path.suffix.lower() != ".png":
            raise ValueError("只读取来源目录中的 PNG")
        image = cv2.imdecode(np.frombuffer(path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"损坏的截图：{path.name}")
        row = dict(file=path.name, **describe(image, reader, limits))
        rows.append(row)
        proof.event("observation", **row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    return check(rows, expect, records)
