"""经验链商店。布局只负责定位，价格和币种始终来自同一行。"""
from dataclasses import dataclass
from pathlib import Path
import re

import cv2
import numpy as np

from ..core import accounts, vision

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "experience"
SIZE = (951, 771)
NEED_ICONS = ("silver_need", "shop_need", "gold_need")


@dataclass(frozen=True)
class Layout:
    marker: str
    anchor: tuple
    button: str
    buy: tuple
    # 第一张卡片的币种中心、列间距、行间距、行数、需求角标相对位置、价格区宽
    grid: tuple
    payable: tuple = ()
    quantity: tuple = ()


# 坐标均为截图归一化后的参照位置，运行时跟随锚点移动。药店同类布局用总价定位。
LAYOUTS = (
    Layout("silver_title", (481, 149), "silver_buy", (801, 649),
           (437, 268, 283, 105, 3, -108, -59, 124), (369, 632)),
    Layout("gold_title", (467, 150), "gold_buy", (782, 656),
           (363, 306, 294, 95, 4, -86, -51, 128)),
    Layout("total", (635, 487), "shop_buy", (750, 600),
           (190, 262, 258, 111, 3, -93, -48, 96), (672, 487), (789, 440)),
)


@dataclass(frozen=True)
class Product:
    pos: tuple
    currency: str | None
    selected: bool
    width: int
    slot: tuple

    def same_listing(self, other):
        """按行列核对同一格，币标中心只用于本帧裁图和点击。名称、价格另核。"""
        return (self.slot == other.slot and self.currency == other.currency
                and self.selected == other.selected)


@dataclass
class Shop:
    layout: Layout
    image: np.ndarray
    buy: tuple
    cards: list
    payable: tuple = ()
    problem: str = ""

    def price(self, card):
        x, y = self.payable if self.payable and card.selected else card.pos
        width = 160 if self.payable and card.selected else card.width
        return read_amount(self.image[y-14:y+14, x+17:x+17+width])

    def name_patch(self, card):
        # 只取名称的深色笔画，选中背景变化不影响比对。
        x, y = card.pos
        return self.image[y-50:y-14, x-17:x+card.width, 2] < 165


def parse_amount(text):
    text = text.strip()
    if not re.fullmatch(r"[1-9][0-9]{0,8}|[1-9][0-9]{0,2}([.,])[0-9]{3}(?:\1[0-9]{3})?", text):
        return None
    return int(text.replace(",", "").replace(".", ""))


def read_amount(roi):
    """只读完整单行，避免文本检测把千位逗号两侧拆成两笔。"""
    if not roi.size:
        return None
    amount = None
    confident = 0
    # 低置信度读数可触发一次额外放大，但不能参与放行，也不能忽略金额冲突。
    for scale in (2, 3, 4):
        line = cv2.resize(roi, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        line = cv2.copyMakeBorder(line, 12, 12, 20, 10, cv2.BORDER_REPLICATE)
        result = accounts.recognize_line(line)
        if not result or not (0 <= result[1] <= 1):
            return None
        value = parse_amount(result[0])
        if value is None or (amount is not None and value != amount):
            return None
        amount = value
        if result[1] >= .85:
            confident += 1
            if confident == 2:
                return amount
        elif scale == 3 and not confident:
            return None
    return None


def same_name(a, b):
    if a.shape != b.shape:
        return False
    # 同一款商品的文字在不同卡片上可能有 1~2 像素偏移。
    a, b = a.astype("uint8"), b.astype("uint8")
    return a.sum() > 20 and vision.match(cv2.copyMakeBorder(
        a, 3, 3, 3, 3, cv2.BORDER_CONSTANT), b, .72) is not None


class ShopReader:
    def __init__(self):
        self.icons = {path.stem: vision.load_template(str(path)) for path in ASSETS.glob("*.png")}
        # 31 像素角标中只有斜带是固定图案。左上是卡片边框，右下是每件商品自己的图。
        self.need_masks = {}
        for key in NEED_ICONS:
            icon = self.icons.get(key)
            if icon is not None:
                diagonal = np.indices(icon.shape[:2]).sum(axis=0)
                self.need_masks[key] = ((diagonal >= 16) & (diagonal < 39)).astype("uint8")

    def missing(self):
        keys = {"silver_coin", "silver_small", "silver_card", "gold_coin", "silver_cost",
                *NEED_ICONS, "quantity"}
        for layout in LAYOUTS:
            keys.update((layout.marker, layout.button))
        return sorted(k for k in keys if self.icons.get(k) is None)

    def _locate(self, image, key, center, margin=6, threshold=.82):
        template = self.icons[key]
        h, w = template.shape[:2]
        x, y = center
        left, top = max(0, x-w//2-margin), max(0, y-h//2-margin)
        roi = image[top:y+h//2+margin+1, left:x+w//2+margin+1]
        hit = vision.match(roi, template, threshold)
        return (left+hit[0], top+hit[1]) if hit else None

    def _coin(self, image, pos):
        silver = (self._locate(image, "silver_coin", pos, 4, .79)
                  or self._locate(image, "silver_small", pos, 4, .79)
                  or self._locate(image, "silver_card", pos, 4, .79))
        gold = self._locate(image, "gold_coin", pos, 4, .78)
        if bool(silver) == bool(gold):
            return None, pos
        return ("silver", silver) if silver else ("gold", gold)

    def _has_need(self, image, x, y):
        """仅在本卡片角标位置匹配「需求」文字，纯色区的无效分数一律拒绝。"""
        for key, mask in self.need_masks.items():
            h, w = mask.shape
            roi = image[y-6:y+h+6, x-6:x+w+6]
            scores = cv2.matchTemplate(roi, self.icons[key], cv2.TM_CCOEFF_NORMED, mask=mask)
            if np.any(np.isfinite(scores) & (scores >= .76) & (scores <= 1.0001)):
                return True
        return False

    def inspect(self, frame):
        image = cv2.resize(frame, SIZE, interpolation=cv2.INTER_LINEAR)
        for layout in LAYOUTS:
            anchor = self._locate(image, layout.marker, layout.anchor, 45)
            if anchor:
                return self._shop(image, layout, anchor)
        return None

    def _shop(self, image, layout, anchor):
        dx, dy = anchor[0]-layout.anchor[0], anchor[1]-layout.anchor[1]
        buy = self._locate(image, layout.button, (layout.buy[0]+dx, layout.buy[1]+dy), 12, .80)
        shop = Shop(layout, image, buy, [])
        if not buy:
            shop.problem = "未核实购买按钮"
            return shop
        if layout.quantity:
            x, y = layout.quantity
            # 比较数量框内部的全部笔画，不能在 10、11 中局部匹配 1。
            crop = image[y+dy-15:y+dy+15, x+dx-26:x+dx+27]
            ink = (crop[:, :, 2] < 185).astype("uint8")
            one = (self.icons["quantity"][:, :, 2] < 185).astype("uint8")
            if not (0.60*one.sum() <= ink.sum() <= 1.5*one.sum() and
                    vision.match(cv2.copyMakeBorder(ink, 2, 2, 2, 2, cv2.BORDER_CONSTANT), one, .70)):
                shop.problem = "购买数量未确认是 1"
                return shop
        x0, y0, col, row, rows, rx, ry, width = layout.grid
        for i in range(rows):
            for j in range(2):
                x, y = x0+dx+j*col, y0+dy+i*row
                # 需求角标有多种配色，不能用它推断币种。
                if not self._has_need(image, x+rx, y+ry):
                    continue
                currency, coin = self._coin(image, (x, y))
                bg = image[y-46:y-16, x+45:x+width-5]
                hsv = cv2.cvtColor(bg, cv2.COLOR_BGR2HSV)
                selected = bool(np.mean(cv2.inRange(hsv, (16, 95, 230), (28, 210, 255)) > 0) > .48)
                shop.cards.append(Product(coin, currency, selected, width, (i, j)))
        selected = [c for c in shop.cards if c.selected]
        if not shop.cards:
            shop.problem = "未识别到商品的「需求」角标"
        elif len(selected) != 1:
            shop.problem = "未确认唯一高亮的需求商品"
        elif not selected[0].currency:
            shop.problem = "未识别到选中商品的币种"
        elif layout.payable:
            x, y = layout.payable
            currency, shop.payable = self._coin(image, (x+dx, y+dy))
            if not layout.quantity and not self._locate(image, "silver_cost", (327+dx, 632+dy)):
                shop.problem = "未确认消耗栏"
            elif currency != selected[0].currency:
                shop.problem = "应付金额的币种与商品不一致"
        return shop
