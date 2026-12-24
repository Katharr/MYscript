"""经验链寻物画面。坐标与商店共用 951×771 基准，OCR 只读对应区域。"""
from dataclasses import dataclass
import re
import unicodedata

import cv2

from ..core import accounts, vision


@dataclass(frozen=True)
class Quest:
    ring: int
    stage: str
    item: str = ""
    owned: int = 0
    needed: int = 0
    target: str = ""
    minutes: int | None = None
    timeout_point: tuple[int, int] | None = None

    @property
    def demand(self):
        return self.ring, self.stage, self.item, self.needed

    def matches(self, previous):
        return bool(previous and self.demand == previous.demand and self.target == previous.target)

    def progressed_from(self, origin):
        if not origin:
            return self.stage != "寻物"
        return self.ring > origin.ring or (self.ring == origin.ring and self.stage != "寻物")

    def confirms_fulfillment(self, previous):
        return self.matches(previous) and previous.owned == self.owned >= self.needed

    def confirms_timeout(self, previous):
        return bool(self.stage == "寻物" and not self.target and self.minutes is None
                    and self.timeout_point and previous and previous.timeout_point
                    and not previous.target and previous.minutes is None
                    and self.demand == previous.demand and self.owned == previous.owned < self.needed)


AFK_ICONS = ("task_tab", "mall", "afk", "afk_controls", "afk_left", "afk_right")


def marker(image, icons, key, x, y, margin=9, threshold=.78):
    icon = icons.get(key)
    if icon is None:
        return None
    h, w = icon.shape[:2]
    left, top = max(0, x-w//2-margin), max(0, y-h//2-margin)
    roi = image[top:y+h//2+margin+1, left:x+w//2+margin+1]
    hit = vision.match(roi, icon, threshold)
    return (left+hit[0], top+hit[1]) if hit else None


def main_visible(image, icons):
    # Alt+G 在战斗中是捕捉。必须同时看到主界面两侧控件，任务另按连续两帧核实。
    return (marker(image, icons, "task_tab", 800, 171) is not None
            and marker(image, icons, "mall", 32, 236) is not None)


def current_map(image):
    """仅用左上角地图名确认到达。出发地的名称不影响右侧任务指定的目的地。"""
    result = accounts.recognize_line(cv2.resize(image[75:106, 92:187], None, fx=2, fy=2,
                                                interpolation=cv2.INTER_CUBIC))
    if result and result[1] >= .85 and re.fullmatch(r"[\u4e00-\u9fff]{2,9}", result[0].strip()):
        return result[0].strip()


def task_rows(boxes):
    lines = []
    for box in sorted(boxes, key=lambda b: (b.y, b.x)):
        if box.confidence < .80 or box.height < 10:
            continue
        text = "".join(unicodedata.normalize("NFKC", box.text).split())
        if lines and abs(box.y-lines[-1][0]) < 7:
            lines[-1][1].append((box.x, text))
        else:
            lines.append((box.y, [(box.x, text)]))
    return [(y, "".join(t for x, t in sorted(parts))) for y, parts in lines]


HEADER = re.compile(r"经验(?:任务)?链[-一—](寻物|战斗|寻人|上交|交付|提交)\((\d{1,3})/200\)")


def read_quest(image):
    boxes = accounts.recognize_boxes(image[237:526, 740:])
    rows = task_rows(boxes)
    titles = [(i, match) for i, (_, text) in enumerate(rows) if (match := HEADER.fullmatch(text))]
    if len(titles) != 1:
        return None
    i, title = titles[0]
    stage, ring = title[1], int(title[2])
    if not 1 <= ring <= 200:
        return None
    if stage != "寻物":
        return Quest(ring, stage)
    heading = last = rows[i][0]
    body = ""
    for y, text in rows[i+1:i+8]:
        # 标题到首行约 26px，正文行距约 17px。遇到另一任务标题或断行即停止。
        if y-last > (32 if not body else 23) or re.search(r"^[^()拥有]+\(\d+/\d+\)", text):
            break
        last = y
        body += text
    item = re.search(r"找到([\u4e00-\u9fff·]{1,12})\(?拥有(\d+)/(\d+)\)?", body)
    if not item or not 0 < int(item[3]) <= 99:
        return None
    # 只接受紧跟拥有数量的寻物说明，不能跳过无环数的相邻标题去找地图或时间。
    # 小字号逗号有时被 OCR 读作英文句点，只在两个已知分隔位置兼容。
    target = re.match(r"[,。.]?在([\u4e00-\u9fff]{2,9}?)击败", body[item.end():])
    minutes = re.match(r"(?:怪物(?:有概率获得任务物品)?)?[,。.]?剩余时间:?(\d{1,2})分钟",
                       body[item.end()+target.end():]) if target else None
    owned, needed = int(item[2]), int(item[3])
    # 地图解析失败也会得到空字段。只接受完整数量收尾，排除残句、低置信度行和截断的底部。
    point = None
    if (owned < needed and re.fullmatch(r"[^()]*\(拥有\d+/\d+\)[。.]?", body)
            and last + 32 < 526 - 237
            and not any(heading - 6 <= b.y <= last + 32 and
                        (b.confidence < .80 or b.height < 10 or b.y > last + 6) for b in boxes)):
        point = (845, 237 + heading)
    return Quest(ring, stage, item[1], owned, needed,
                 target[1] if target else "", int(minutes[1]) if minutes else None, point)


def map_cards(image):
    """按名称与等级行的中心配对，排除两端淡出区及滑动中截断的名字。"""
    labels = accounts.recognize_boxes(image[440:525, 67:882])
    levels = [x for text, score, x, y, _, _ in labels
              if score >= .8 and 51 <= y <= 72 and re.fullmatch(r"\d+.*级", text)]
    return sorted((x+67, y+440, name) for name, score, x, y, width, _ in labels
                  if score >= .9 and 19 <= y <= 37 and re.fullmatch(r"[\u4e00-\u9fff]{2,9}", name)
                  and 55 <= x <= 760 and width/2+16 < min(x, 815-x)
                  and any(abs(x-center) <= 10 for center in levels))
