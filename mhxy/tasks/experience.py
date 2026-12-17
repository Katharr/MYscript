"""经验链沿用自由点击的顺序和窗口轮转，单独管理每个窗口的购买次数。"""
from dataclasses import dataclass
from time import monotonic

from ..core import window as win
from .base import register
from .freeclick import FreeClickTask
from .experience_shop import ASSETS, SIZE, ShopReader, same_name

STEPS = (("battle", "开始战斗"), ("chain", "经验任务链"), ("submit", "上交"))
CURRENCY = {"gold": "金币", "silver": "银币"}
RETRY_DELAY = 3.0


@dataclass
class Visit:
    layout: object = None
    attempts: int = 0
    currency: str = ""
    name: object = None
    stable_since: float = 0
    observations: int = 0
    absent: int = 0
    blocked: bool = False
    notice: str = ""

    def warn(self, ctx, message):
        if self.notice != message:
            ctx.log(message + "，继续匹配经验链。", level="warn")
            self.notice = message

    def hold(self, ctx, message):
        self.blocked = True
        self.warn(ctx, message)

    def recheck(self, ctx, reason):
        # 首次尚未发出购买点击，不消耗次数。补买已经重选过，不能反复重选。
        if self.attempts:
            self.hold(ctx, reason + "，取消补买")
        else:
            self.warn(ctx, reason + "，下一轮重新核实")


def valid_limit(limit):
    return limit is None or (type(limit) is int and 0 <= limit <= 999_999_999)


def check_limit(currency, price, limit):
    unit = CURRENCY[currency]
    if not valid_limit(limit):
        return f"{unit}上限无效"
    if limit is None:
        return ""
    if price is None:
        return f"{unit}金额未读准"
    if price > limit:
        return f"{price:,} {unit}超过单笔上限 {limit:,}，请自行购买或前往地图获取"
    return ""


@register
class ExperienceTask(FreeClickTask):
    name = "experience"
    title = "经验链"
    description = "按原顺序循环点击，按单笔上限购买需求商品"
    BUILTIN_TEMPLATES = {"exp_" + key: str(ASSETS / (key + ".png")) for key, _ in STEPS}
    CALIBRATION = {"regions": [], "templates": [
        ("exp_" + key, label, "已有内置图，需要替换时仅框文字") for key, label in STEPS
    ], "watchlist": False}

    @classmethod
    def selected_items(cls, tc):
        overrides = tc.get("templates") or {}
        return [{"name": label, "template": overrides.get(key) or cls.BUILTIN_TEMPLATES[key],
                 "override": key if overrides.get(key) else None}
                for key, label, _ in cls.CALIBRATION["templates"]]

    def _calib_size(self, ctx):
        # 内置三图与商店图均来自同一尺寸，专属标定另按自身尺寸组匹配。
        return SIZE

    def _match_item(self, ctx, scene, item, template, threshold):
        if not item["override"]:
            return scene.match(template, threshold)
        from ..core.calibration_runtime import match_flag
        raw = scene.raw_image
        hit = match_flag(self.name, raw, template, item["override"], threshold, ctx)
        if not hit:
            return None
        h, w = raw.shape[:2]
        return hit[0]*scene.img.shape[1]/w, hit[1]*scene.img.shape[0]/h, hit[2]

    def preflight(self, ctx):
        _, problems = super().preflight(ctx)
        tc = ctx.task_cfg(self.name)
        for key, unit in CURRENCY.items():
            if not valid_limit(tc.get(key + "_limit", -1)):
                problems.append(f"{unit}单笔上限无效，请重新设置")
        missing = ShopReader().missing()
        if missing:
            problems.append("商店识别图缺失：" + "、".join(missing))
        return not problems, problems

    def run(self, ctx):
        tc = ctx.task_cfg(self.name)
        self.limits = {key: tc.get(key + "_limit", -1) for key in CURRENCY}
        self.reader = ShopReader()
        self.visits = {}
        ctx.log("经验链单笔上限：" + "，".join(
            CURRENCY[k] + ("无上限" if v is None else str(v)) for k, v in self.limits.items()))
        return self._run_loop(ctx)

    def _click_one_round(self, ctx, items, regions, threshold, after_click, dry_run):
        hits = super()._click_one_round(ctx, items, regions, threshold, after_click, dry_run)
        if not ctx.should_stop():
            self._purchase(ctx, dry_run)
        return hits

    def _read(self, ctx):
        rect = ctx.detection_rect(None)
        if not rect:
            return None, None
        # 商店识别器自行按宽高归一化，避免与流程图的尺寸组叠加缩放。
        scene = win.grab_scene(rect)
        image = scene.img
        if image is None:
            return None, None
        return scene, self.reader.inspect(image)

    @staticmethod
    def _click(ctx, scene, point):
        if ctx.should_stop():
            return False
        h, w = scene.img.shape[:2]
        x, y = point
        return ctx.mouse.click(*scene.to_screen(x*w/SIZE[0], y*h/SIZE[1])) is not False

    @staticmethod
    def _selected(shop):
        return next(c for c in shop.cards if c.selected)

    def _purchase(self, ctx, dry):
        hwnd = getattr(getattr(ctx.window, "_win", None), "_hWnd", None) or id(ctx.window)
        visit = self.visits.setdefault(hwnd, Visit())
        scene, shop = self._read(ctx)
        if ctx.should_stop() or scene is None:
            visit.stable_since = 0
            return
        if not shop:
            # 单帧遮挡不重置已花费的购买次数。
            visit.absent += 1
            visit.stable_since = 0
            if visit.absent >= 2:
                self.visits.pop(hwnd, None)
            return
        visit.absent = 0
        if visit.blocked:
            return
        if visit.layout and visit.layout != shop.layout:
            visit.hold(ctx, "商店已切换，停止本次购买")
            return
        visit.layout = shop.layout
        if shop.problem:
            visit.stable_since = 0
            visit.warn(ctx, shop.problem)
            return

        card = self._selected(shop)
        if visit.attempts:
            if card.currency != visit.currency or not same_name(visit.name, shop.name_patch(card)):
                visit.hold(ctx, "需求商品已变化，取消补买")
                return
            now = monotonic()
            if not visit.stable_since:
                visit.stable_since = now
                visit.observations = 1
                return
            visit.observations += 1
            if now-visit.stable_since < RETRY_DELAY or visit.observations < 3:
                return
            if visit.attempts >= 2:
                visit.hold(ctx, "补买后商店仍未关闭，请自行处理")
                return
            self._retry(ctx, visit, shop)
            return
        self._buy(ctx, visit, shop, card, dry)

    def _retry(self, ctx, visit, shop):
        choices = []
        for card in shop.cards:
            if ctx.should_stop():
                return
            if not same_name(visit.name, shop.name_patch(card)):
                continue
            price = shop.price(card)
            if price is None or card.currency != visit.currency:
                visit.hold(ctx, "同类需求商品无法可靠比价，取消补买")
                return
            choices.append((price, card))
        if not choices:
            visit.hold(ctx, "没有同类需求商品")
            return
        # 同价时优先切到另一件，绕过已售出的商品。
        price, target = min(choices, key=lambda row: (row[0], row[1].selected))
        reason = check_limit(target.currency, price, self.limits[target.currency])
        if reason:
            visit.hold(ctx, reason)
            return
        scene, current = self._read(ctx)
        if (not current or current.problem or current.layout != shop.layout or
                len(current.cards) != len(shop.cards) or
                not all(a.same_listing(b) for a, b in zip(current.cards, shop.cards))):
            visit.hold(ctx, "列表已变化，取消重选")
            return
        target = next(c for c in current.cards if c.slot == target.slot)
        if not same_name(visit.name, current.name_patch(target)) or current.price(target) != price:
            visit.hold(ctx, "重选前商品或价格已变化")
            return
        x, y = target.pos
        if not self._click(ctx, scene, (x+45, y-28)):
            visit.hold(ctx, "重选未执行")
            return
        self._interruptible_sleep(ctx, .4)
        if ctx.should_stop():
            return
        _, updated = self._read(ctx)
        if (not updated or updated.problem or updated.layout != shop.layout or
                self._selected(updated).slot != target.slot or self._selected(updated).currency != visit.currency or
                not same_name(visit.name, updated.name_patch(self._selected(updated)))):
            visit.hold(ctx, "未确认重选结果，取消补买")
            return
        self._buy(ctx, visit, updated, self._selected(updated), False)

    def _buy(self, ctx, visit, shop, card, dry):
        price = shop.price(card)
        limit = self.limits[card.currency]
        reason = check_limit(card.currency, price, limit)
        if reason:
            if price is None and not visit.attempts:
                visit.warn(ctx, reason)
            else:
                visit.hold(ctx, reason)
            return
        unit = CURRENCY[card.currency]
        amount = f"{price:,} {unit}" if price else unit + "（无上限，金额未读准）"
        if dry:
            message = f"演练：可购买需求商品，{amount}，不点击。"
            if visit.notice != message:
                ctx.log(message, level="hit")
                visit.notice = message
            return
        if ctx.should_stop():
            return
        # OCR 和切窗期间价格可能变化。以新截图核实，绝不沿用上次的点击位置。
        scene, latest = self._read(ctx)
        if ctx.should_stop():
            return
        if not latest or latest.layout != shop.layout:
            visit.recheck(ctx, "点击前未确认同一商店")
            return
        if latest.problem:
            visit.recheck(ctx, "点击前" + latest.problem)
            return
        current = self._selected(latest)
        if not card.same_listing(current):
            visit.recheck(ctx, "点击前选中位置或币种发生变化")
            return
        name = latest.name_patch(current)
        if not same_name(shop.name_patch(card), name):
            visit.recheck(ctx, "点击前未确认同一商品名称")
            return
        # 无上限时价格只用于日志。有限额时两帧的完整金额必须一致且均在上限内。
        if limit is not None:
            verified = latest.price(current)
            if verified is None:
                visit.recheck(ctx, f"点击前{unit}金额未读准")
                return
            reason = check_limit(current.currency, verified, limit)
            if reason:
                visit.hold(ctx, reason)
                return
            if verified != price:
                visit.recheck(ctx, f"点击前{unit}金额从 {price:,} 变为 {verified:,}")
                return
        visit.attempts += 1
        visit.currency = current.currency
        visit.name = name
        if not self._click(ctx, scene, latest.buy):
            visit.hold(ctx, "购买点击未执行")
            return
        visit.stable_since = monotonic()
        visit.observations = 0
        action = "购买" if visit.attempts == 1 else "补买"
        ctx.log(f"已点击{action}，{amount}。", level="hit")
