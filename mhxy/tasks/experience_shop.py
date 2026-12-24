"""经验链商店。布局只负责定位，价格和币种始终来自同一行。"""
from dataclasses import dataclass, replace
from pathlib import Path
import re

import cv2
import numpy as np

from ..core import accounts, vision
from .experience_scene import marker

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
    Layout("silver_cost", (327, 632), "silver_buy", (801, 649),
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
    offset: tuple
    payable: tuple = ()
    problem: str = ""
    currency: str | None = None
    unselected_stall: bool = False

    @property
    def selected(self) -> Product | None:
        return next((c for c in self.cards if c.selected), None)

    def unchanged_since(self, before):
        if (self.problem or self.layout != before.layout
                or self.payable != before.payable or self.currency != before.currency):
            return False
        return self.same_content(before)

    def same_content(self, before):
        """只比较商店内部，排除外部动画和购买按钮按下效果。"""
        x, y, col, row, rows, rx, ry, width = self.layout.grid
        right, bottom = self.buy
        x += right - self.layout.buy[0]
        y += bottom - self.layout.buy[1]
        end = y+(rows-1)*row+24
        regions = [
            (x+rx-12, y+ry-10, x+col+width+30, end),  # 商品列表
            (110, min(end, bottom-90), right-100, bottom+50),  # 按钮左侧，含银币余额
        ]
        if self.payable:
            px, py = self.payable
            regions.append((px-16, py-16, px+177, py+16))  # 药店总价在列表右侧
        for left, top, right, bottom in regions:
            roi = np.s_[top:bottom, left:right]
            diff = cv2.absdiff(self.image[roi], before.image[roi])
            # 分块比较，避免余额只变一位时被整页平均掉。
            mask = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY) > 24
            if cv2.boxFilter(mask.astype("uint8"), cv2.CV_32F, (16, 16), normalize=False).max() >= 16:
                return False
        return True

    def price(self, card):
        if self.payable and (card is None or card.selected):
            x, y = self.payable
            width = 160
        elif card is not None:
            x, y = card.pos
            width = card.width
        else:
            return None
        return read_amount(self.image[y-14:y+14, x+17:x+17+width])

    def name_image(self, card):
        x, y = card.pos
        return self.image[y-50:y-14, x-17:x+card.width]

    def name_patch(self, card):
        # 只取名称的深色笔画，选中背景变化不影响比对。
        return self.name_image(card)[:, :, 2] < 165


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
        self.icons = {path.stem: icon for path in ASSETS.glob("*.png")
                      if (icon := vision.load_template(str(path))) is not None}
        # 31 像素角标中只有斜带是固定图案。左上是卡片边框，右下是每件商品自己的图。
        self.need_masks = {}
        for key in NEED_ICONS:
            icon = self.icons.get(key)
            if icon is not None:
                diagonal = np.indices(icon.shape[:2]).sum(axis=0)
                self.need_masks[key] = ((diagonal >= 16) & (diagonal < 39)).astype("uint8")

    def missing(self, extra=()):
        keys = {"silver_coin", "silver_small", "silver_card", "gold_coin", *extra}
        for layout in LAYOUTS:
            keys.update((layout.marker, layout.button))
        return sorted(k for k in keys if self.icons.get(k) is None)

    def _locate(self, image, key, center, margin=6, threshold=.82):
        x, y = center
        return marker(image, self.icons, key, x, y, margin, threshold)

    def _coin(self, image, pos):
        # 卡片边框和商品图在不同窗口缩放下会让币标中心偏移数像素。
        # 旧的 4px 搜索框会把现场截图中的真实银币直接漏掉。
        margin = 12
        silver = (self._locate(image, "silver_coin", pos, margin, .79)
                  or self._locate(image, "silver_small", pos, margin, .79)
                  or self._locate(image, "silver_card", pos, margin, .79))
        gold = self._locate(image, "gold_coin", pos, margin, .78)
        if bool(silver) == bool(gold):
            return None, pos
        return ("silver", silver) if silver else ("gold", gold or pos)

    def _has_need(self, image, x, y):
        """仅在本卡片角标位置匹配「需求」文字，纯色区的无效分数一律拒绝。"""
        for key, mask in self.need_masks.items():
            h, w = mask.shape
            roi = image[y-6:y+h+6, x-6:x+w+6]
            scores = cv2.matchTemplate(roi, self.icons[key], cv2.TM_CCOEFF_NORMED, mask=mask)
            if np.any(np.isfinite(scores) & (scores >= .76) & (scores <= 1.0001)):
                return True
        return False

    def has_need(self, shop, card):
        """补买重选或确认无高亮的需求摊位。首购核价不依赖角标。"""
        rx, ry = shop.layout.grid[5:7]
        x, y = card.pos
        return self._has_need(shop.image, x+rx, y+ry)

    def inspect(self, frame, *, for_retry=False):
        image = cv2.resize(frame, SIZE, interpolation=cv2.INTER_LINEAR)
        for layout in LAYOUTS:
            anchor = self._locate(image, layout.marker, layout.anchor, 45)
            if anchor:
                shop = self._shop(image, layout, anchor)
                if for_retry and not shop.problem and layout.payable:
                    self.read_cards(shop)
                return shop
        return None

    def _shop(self, image, layout, anchor):
        dx, dy = anchor[0]-layout.anchor[0], anchor[1]-layout.anchor[1]
        buy = self._locate(image, layout.button, (layout.buy[0]+dx, layout.buy[1]+dy), 12, .80)
        shop = Shop(layout, image, buy or (), [], (dx, dy))
        if not buy:
            shop.problem = "未核实购买按钮"
            return shop
        if layout.payable:
            # 召唤灵、药店直接读「消耗」或「总价」。首次购买不扫描商品列表。
            x, y = layout.payable
            shop.currency, shop.payable = self._coin(image, (x+dx, y+dy))
            if not shop.currency:
                shop.problem = "未确认应付币种"
        else:
            # 摆摊没有独立应付行，只有高亮行能确定本次支付的币种和金额。
            self.read_cards(shop)
            if not shop.problem:
                if not shop.selected:
                    shop.unselected_stall = True
                    shop.problem = "摆摊商品均未高亮，无法核实应付金额"
                else:
                    shop.currency = shop.selected.currency
        return shop

    def read_cards(self, shop):
        """只用于摆摊定位应付行，或首次购买未生效后的需求重选。"""
        image, layout = shop.image, shop.layout
        dx, dy = shop.offset
        if layout.quantity:
            x, y = layout.quantity
            if self.icons.get("quantity") is None:
                shop.problem = "缺少数量识别图，取消补买"
                return
            # 比较数量框内部的全部笔画，不能在 10、11 中局部匹配 1。
            crop = image[y+dy-15:y+dy+15, x+dx-26:x+dx+27]
            ink = (crop[:, :, 2] < 185).astype("uint8")
            one = (self.icons["quantity"][:, :, 2] < 185).astype("uint8")
            if not (0.60*one.sum() <= ink.sum() <= 1.5*one.sum() and
                    vision.match(cv2.copyMakeBorder(ink, 2, 2, 2, 2, cv2.BORDER_CONSTANT), one, .70)):
                shop.problem = "购买数量未确认是 1"
                return
        self._scan_cards(shop)

    def product_name(self, shop: Shop):
        """超限后只记录唯一高亮的商品，不套用补买数量要求，不改变核价结果。"""
        if shop.layout.payable and not shop.cards:
            shop = replace(shop, cards=[])
            self._scan_cards(shop)
        card = shop.selected
        if card and not shop.problem:
            result = accounts.recognize_line(cv2.resize(shop.name_image(card), None, fx=2, fy=2))
            if result and result[1] >= .85 and re.fullmatch(r"[\u4e00-\u9fff·]+", result[0].strip()):
                return result[0].strip()
        return None

    def _scan_cards(self, shop):
        image, layout = shop.image, shop.layout
        dx, dy = shop.offset
        x0, y0, col, row, rows, _, _, width = layout.grid
        for i in range(rows):
            for j in range(2):
                x, y = x0+dx+j*col, y0+dy+i*row
                bg = image[y-46:y-16, x+45:x+width-5]
                hsv = cv2.cvtColor(bg, cv2.COLOR_BGR2HSV)
                selected = bool(np.mean(cv2.inRange(hsv, (16, 95, 230), (28, 210, 255)) > 0) > .48)
                currency, coin = self._coin(image, (x, y))
                if selected and not currency:
                    shop.problem = "未识别到选中商品的币种"
                    return
                if currency:
                    shop.cards.append(Product(coin, currency, selected, width, (i, j)))
        selected = [c for c in shop.cards if c.selected]
        if not shop.cards:
            shop.problem = "未识别到商品"
        elif len(selected) > 1:
            shop.problem = "未确认唯一高亮的商品"
        elif selected and shop.currency and selected[0].currency != shop.currency:
            shop.problem = "应付金额的币种与商品不一致"
