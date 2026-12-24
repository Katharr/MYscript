"""经验链沿用自由点击的顺序和窗口轮转，单独管理每个窗口的购买次数。"""
from dataclasses import dataclass
from time import monotonic

from ..core import accounts, window as win
from ..core.experience_history import Record
from .base import register
from .freeclick import FreeClickTask
from .experience_afk import Search, screen_point
from .experience_scene import AFK_ICONS, marker
from .experience_shop import ASSETS, SIZE, Layout, Shop, ShopReader, same_name

STEPS = (("battle", "开始战斗"), ("chain", "经验任务链"), ("submit", "上交"))
CURRENCY = {"gold": "金币", "silver": "银币"}
RETRY_DELAY = 3.0


@dataclass
class UnselectedStall:
    shop: Shop
    since: float
    observations: int = 1
    close_at: float | None = None

    def matches(self, shop):
        return (shop.unselected_stall and shop.cards == self.shop.cards
                and shop.same_content(self.shop))


@dataclass
class Visit:
    layout: Layout
    attempts: int = 0
    before_click: Shop | None = None
    stable_since: float | None = None
    observations: int = 0
    absent: int = 0
    blocked: bool = False
    notice: str = ""
    stall: UnselectedStall | None = None
    exit_attempted: bool = False

    def report(self, ctx, message, level="warn"):
        if self.notice != message:
            ctx.log(message, level=level)
            self.notice = message

    def warn(self, ctx, message):
        self.report(ctx, message + "，继续匹配经验链。")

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


def over_limit(price, limit):
    return valid_limit(limit) and limit is not None and limit > 0 and price is not None and price > limit


def check_limit(currency, price, limit):
    unit = CURRENCY[currency]
    if not valid_limit(limit):
        return f"{unit}上限无效"
    if limit == 0:
        return f"{unit}单笔上限为 0，请自行购买"
    if limit is None:
        return ""
    if price is None:
        return f"{unit}金额未读准"
    if over_limit(price, limit):
        return f"{price:,} {unit}超过单笔上限 {limit:,}，请自行购买或前往地图获取"
    return ""


@register
class ExperienceTask(FreeClickTask):
    name = "experience"
    title = "经验链"
    searches: dict[int, Search] | None = None
    description = "按原顺序循环点击，按单笔上限购买当前选中商品"
    BUILTIN_TEMPLATES = {"exp_" + key: str(ASSETS / (key + ".png")) for key, _ in STEPS}
    CALIBRATION = {"regions": [], "templates": [
        ("exp_" + key, label, "已有内置图，需要替换时仅框文字") for key, label in STEPS
    ], "watchlist": False}

    @staticmethod
    def selected_items(tc):
        cls = ExperienceTask
        overrides = tc.get("templates") or {}
        return [{"name": label, "template": overrides.get(key) or cls.BUILTIN_TEMPLATES[key],
                 "override": key if overrides.get(key) else None}
                for key, label, _ in cls.CALIBRATION["templates"]]

    def _calib_size(self, ctx):
        # 内置三图与商店图均来自同一尺寸，专属标定另按自身尺寸组匹配。
        return list(SIZE)

    def _match_item(self, ctx, scene, item, template, threshold):
        if not item["override"]:
            hit = scene.match(template, threshold)
        else:
            from ..core.calibration_runtime import match_flag
            raw = scene.raw_image
            hit = match_flag(self.name, raw, template, item["override"], threshold, ctx)
            if hit:
                h, w = raw.shape[:2]
                hit = hit[0]*scene.img.shape[1]/w, hit[1]*scene.img.shape[0]/h, hit[2]
        # 上交或退出摆摊后点任务按钮可能立刻打开同一布局。用按钮帧确认旧店已关闭。
        if hit and self.visits:
            hwnd = self._window_key(ctx)
            visit = self.visits.get(hwnd)
            if (visit and (item["name"] == "上交" or
                           (visit.exit_attempted and item["name"] == "经验任务链"))
                    and self.reader.inspect(scene.raw_image) is None):
                self.visits.pop(hwnd)
        return hit

    def preflight(self, ctx):
        _, problems = super().preflight(ctx)
        tc = ctx.task_cfg(self.name)
        for key, unit in CURRENCY.items():
            if not valid_limit(tc.get(key + "_limit", -1)):
                problems.append(f"{unit}单笔上限无效，请重新设置")
        missing = ShopReader().missing(AFK_ICONS if tc.get("auto_afk") is True else ())
        if missing:
            problems.append("经验链识别图缺失：" + "、".join(missing))
        return not problems, problems

    def run(self, ctx):
        tc = ctx.task_cfg(self.name)
        self.limits = {key: tc.get(key + "_limit", -1) for key in CURRENCY}
        self.reader = ShopReader()
        self.visits = {}
        self.searches = {} if tc.get("auto_afk") is True else None
        self.returns: dict[int, Search] = {}
        self.timeout_buy = tc.get("timeout_buy") is True
        ctx.log("经验链单笔上限：" + "，".join(
            CURRENCY[k] + ("无上限" if v is None else str(v)) for k, v in self.limits.items()))
        try:
            return self._run_loop(ctx)
        finally:
            for group in (self.searches, self.returns):
                if group:
                    for search in group.values():
                        search.interrupt(ctx, monotonic())
                    group.clear()

    def _resolve_contexts(self, ctx, multi):
        contexts = super()._resolve_contexts(ctx, multi)
        # 仅用于显示。按原快照标注未知角色，不用序号选择或切换窗口。
        targets = ctx.cfg.get("targets", {})
        indices = targets.get("multi_indices") or []
        for i, wctx in enumerate(contexts):
            label = wctx.label if multi else ctx.window_labels([wctx.window])[0]
            if label == accounts.fallback_label(i):
                index = indices[i] if i < len(indices) else i
                if not multi:
                    index = targets.get("single_index", index)
                label = accounts.fallback_label(index) + "（角色未知）"
            wctx.label = label
        return contexts

    def _ensure_contexts(self, ctx, contexts, multi):
        if self.searches or self.returns:
            for wctx in contexts:
                if wctx.window.rect() is None:
                    hwnd = self._window_key(wctx)
                    search = self.searches.pop(hwnd, None) or self.returns.pop(hwnd, None)
                    if search:
                        search.interrupt(wctx, monotonic())
        active = super()._ensure_contexts(ctx, contexts, multi)
        if (self.searches or self.returns) and active is not contexts:
            # 重新枚举后移除失效的目标，防止句柄复用时继承旧环的报价。
            remaining = {self._window_key(wctx) for wctx in active}
            for group in (self.searches, self.returns):
                for hwnd in group.keys() - remaining:
                    group.pop(hwnd).interrupt(ctx, monotonic())
        return active

    def _click_one_round(self, ctx, items, regions, threshold, after_click, dry_run):
        # 购买页优先。直购和等待结果期间，不让背景流程图抢先改变画面。
        if ctx.should_stop():
            return 0
        hwnd = self._window_key(ctx)
        if self.searches and hwnd in self.searches:
            search = self.searches[hwnd]
            now = monotonic()
            if dry_run:
                return 0
            scene, shop = self._read(ctx)
            if not scene or ctx.should_stop():
                search.candidate = None
                if search.phase == "reopening":
                    search.pending(ctx, "复核时丢失窗口画面")
                return 0
            # NPC 菜单会遮住任务栏。所有寻物阶段（含待处理）逐轮匹配按钮，计时只约束后续步骤。
            if not shop:
                button = self._chain_button(ctx, scene, items, threshold)
                if button:
                    if ctx.should_stop() or ctx.mouse.click(*button) is False:
                        return 0
                    del self.searches[hwnd]
                    search.returned(ctx, now)
                    if search.quest:
                        self.returns[hwnd] = search
                    ctx.log("寻物期间已点击「经验任务链」按钮，恢复经验链。", level="hit")
                    self._interruptible_sleep(ctx, self._jitter(after_click, ctx))
                    return 1
            if shop and search.phase == "reopening":
                self._timeout_purchase(ctx, search, shop)
            elif now >= search.next_check and search.step(ctx, scene, shop, now, self.reader):
                del self.searches[hwnd]
                search.finish(ctx, now)
            return 0
        if self._purchase(ctx, dry_run):
            return 0
        hits = super()._click_one_round(ctx, items, regions, threshold, after_click, dry_run)
        if hits and not dry_run and not ctx.should_stop():
            self._purchase(ctx, dry_run, after_hit=True)
        return hits

    def _chain_button(self, ctx, scene, items, threshold):
        # 与常规流程使用同一帧的内置或专属标定尺度，不另设按钮位置。
        scaled = win.ScaledScene(scene.screen_rect, self._calib_size(ctx), img=scene.raw_image)
        for item, template in items:
            if item["name"] == "经验任务链":
                hit = self._match_item(ctx, scaled, item, template, threshold)
                if hit and not marker(scaled.img, self.reader.icons, "afk", 475, 146):
                    return scaled.to_screen(hit[0], hit[1])
        return None

    def _read(self, ctx, *, for_retry=False):
        rect = ctx.detection_rect(None)
        if not rect:
            return None, None
        # 商店识别器自行按宽高归一化，避免与流程图的尺寸组叠加缩放。
        scene = win.grab_scene(rect)
        image = scene.img
        if image is None:
            return None, None
        return scene, self.reader.inspect(image, for_retry=for_retry)

    @staticmethod
    def _click(ctx, scene, point):
        if ctx.should_stop():
            return False
        return ctx.mouse.click(*screen_point(scene, *point)) is not False

    @staticmethod
    def _window_key(ctx):
        return getattr(getattr(ctx.window, "_win", None), "_hWnd", None) or id(ctx.window)

    def _purchase(self, ctx, dry, *, after_hit=False):
        """购买、等待结果或处理无高亮摊位时返回 True，避免点击背景流程图。"""
        hwnd = self._window_key(ctx)
        scene, shop = self._read(ctx)
        if self.searches is not None and hwnd in self.returns:
            search = self.returns[hwnd]
            if shop:
                self.returns.pop(hwnd).interrupt(ctx, monotonic())
            elif scene is None:
                search.candidate = None
            elif not after_hit and not ctx.should_stop():
                if search.confirm_return(ctx, scene, self.reader.icons, monotonic()):
                    del self.returns[hwnd]
        visit = self.visits.get(hwnd)
        if visit and (not shop or not shop.unselected_stall):
            visit.stall = None
        if ctx.should_stop() or scene is None:
            if visit:
                visit.stable_since = None
            return
        if not shop:
            # 单帧遮挡不重置已花费的购买次数。
            if visit:
                visit.absent += 1
                visit.stable_since = None
                if visit.absent >= 2:
                    self.visits.pop(hwnd)
            return
        if visit:
            visit.absent = 0
        # 任务上交后可能直接出现另一种商店，中间没有两帧空白。
        # 只让完整识别的新布局接管，避免残缺帧重置旧商店的次数。
        if visit is None or (visit.layout != shop.layout and (not shop.problem or shop.unselected_stall)):
            visit = self.visits[hwnd] = Visit(shop.layout)
        if shop.unselected_stall:
            visit.stable_since = None
            self._unselected_stall(ctx, visit, scene, shop, dry)
            return True
        if visit.blocked:
            return
        if shop.problem:
            visit.stable_since = None
            visit.warn(ctx, shop.problem)
            return
        if not visit.attempts:
            self._buy(ctx, visit, shop, dry)
            return bool(visit.attempts) or bool(self.searches and hwnd in self.searches)
        if dry:
            return
        if not shop.unchanged_since(visit.before_click):
            visit.hold(ctx, "购买后商店画面已变化，停止补买")
            return
        now = monotonic()
        if visit.stable_since is None:
            visit.stable_since = now
            visit.observations = 0
        visit.observations += 1
        if now-visit.stable_since < RETRY_DELAY or visit.observations < 3:
            return True
        if visit.attempts >= 2:
            visit.hold(ctx, "补买后商店仍未关闭，请自行处理")
            return
        ctx.log("购买后商店画面持续未变，开始匹配「需求」标签。")
        self._retry(ctx, visit, shop)
        return True

    def _unselected_stall(self, ctx, visit, scene, shop, dry):
        # 商品可能已售出，也可能已买到。不能用剩余商品的标价推断成交或补买。
        stall = visit.stall
        now = monotonic()
        if visit.exit_attempted:
            if not stall or not stall.matches(shop):
                visit.stall = None
                visit.report(ctx, "退出后摊位画面已变化，请自行确认是否需要关店。")
                return
            if stall.close_at is None:
                visit.report(ctx, "摆摊仍未关闭，请自行关闭，脚本不会重复退出。")
                return
            if now - stall.close_at < 1 or dry or ctx.should_stop():
                return
            stall.close_at = None
            ctx.log("仍在同一无高亮摊位，尝试右键退出一次。")
            ctx.mouse.right_click(*screen_point(scene, 475, 385))
            return
        if not stall or not stall.matches(shop):
            visit.stall = UnselectedStall(shop, now)
            visit.report(ctx, shop.problem + "，暂不购买，等待复核。")
            return
        stall.observations += 1
        if now - stall.since < RETRY_DELAY or stall.observations < 3:
            return
        currency = shop.cards[0].currency
        limit = self.limits[currency]
        if (not valid_limit(limit) or limit == 0
                or any(c.currency != currency for c in shop.cards)
                or (visit.before_click and visit.before_click.currency != currency)):
            visit.report(ctx, "摆摊币种或上限不符合自动处理条件，请自行处理。")
            return
        # 重启时没有上次点击记录，只有需求摊位才可退出。角标本身不能证明上次购买失败。
        has_need = any(self.reader.has_need(shop, c) for c in shop.cards)
        if not visit.attempts and not has_need:
            visit.report(ctx, "未确认需求摊位，请自行选择商品或关闭摆摊。")
            return
        result = "仍有「需求」商品" if has_need else "未发现「需求」商品"
        if dry:
            visit.report(ctx, f"演练：摆摊持续无高亮，{result}，将退出摆摊，不购买。", level="info")
            return
        if ctx.should_stop():
            return
        visit.blocked = True
        visit.exit_attempted = True
        ctx.log(f"摆摊持续无高亮，{result}，尝试退出摆摊，不补买。")
        if ctx.send_hotkey("close_panel"):
            stall.close_at = monotonic()
        else:
            ctx.log("关闭面板快捷键未执行，请自行关闭摆摊。", level="warn")

    def _retry(self, ctx, visit, shop):
        if shop.layout.payable:
            self.reader.read_cards(shop)
            if shop.problem:
                visit.hold(ctx, shop.problem)
                return
        choices = []
        for card in shop.cards:
            if ctx.should_stop():
                return
            if card.currency != shop.currency or not self.reader.has_need(shop, card):
                continue
            price = shop.price(card)
            if not check_limit(card.currency, price, self.limits[card.currency]):
                choices.append((price, card))
        if not choices:
            visit.hold(ctx, "未找到符合币种和限额的「需求」商品，取消补买")
            return
        # 优先有明确价格的需求商品，同价时切到另一件，绕过已售出的商品。
        price, target = min(choices, key=lambda row: (row[0] is None, row[0], row[1].selected))
        scene, current = self._read(ctx, for_retry=True)
        if not current or current.cards != shop.cards or not current.unchanged_since(shop):
            visit.hold(ctx, "列表已变化，取消重选")
            return
        if not self.reader.has_need(current, target) or current.price(target) != price:
            visit.hold(ctx, "重选前需求标签或价格已变化")
            return
        name = current.name_patch(target)
        x, y = target.pos
        if not self._click(ctx, scene, (x+45, y-28)):
            visit.hold(ctx, "重选未执行")
            return
        self._interruptible_sleep(ctx, .4)
        if ctx.should_stop():
            return
        _, updated = self._read(ctx, for_retry=True)
        if (not updated or updated.problem or updated.layout != shop.layout or not updated.selected or
                updated.selected.slot != target.slot or updated.selected.currency != target.currency or
                (target.selected and not updated.unchanged_since(current)) or
                not same_name(name, updated.name_patch(updated.selected)) or
                not self.reader.has_need(updated, updated.selected)):
            visit.hold(ctx, "未确认重选结果，取消补买")
            return
        self._buy(ctx, visit, updated, False, expected_price=price)

    def _start_search(self, ctx, visit, shop, price, dry):
        unit = CURRENCY[shop.currency]
        _, latest = self._read(ctx)
        if (not latest or latest.problem or latest.layout != shop.layout
                or latest.currency != shop.currency or latest.price(latest.selected) != price):
            visit.recheck(ctx, "超限报价未确认")
            return
        name = self.reader.product_name(latest)
        message = f"{name or '商品名未读准'} 报价 {price:,} {unit}超过单笔上限"
        if dry:
            visit.warn(ctx, "演练：" + message + "，将退出商店挂机寻物")
            return
        if ctx.should_stop() or self.searches is None:
            return
        hwnd = self._window_key(ctx)
        now = monotonic()
        search = self.searches[hwnd] = Search(Record(ctx.label, name, shop.currency, price),
                                              shop.layout, now + 1, started_at=now,
                                              timeout_buy=self.timeout_buy)
        self.visits.pop(hwnd, None)
        ctx.log(message + "，暂停常规点击，退出商店寻物。")
        ctx.send_hotkey("close_panel")
        search.checkpoint(ctx, now)

    def _timeout_purchase(self, ctx, search, shop):
        """商店挡住任务栏，仅接受刚从该环打开、两帧一致的原商品。绝不进入普通补买。"""
        def quote(current):
            if (not current or current.problem or current.layout != search.layout
                    or current.currency != search.record.currency or not current.buy):
                return None
            if current.layout.payable:
                self.reader.read_cards(current)
            if (current.problem or not current.selected or not search.record.product
                    or self.reader.product_name(current) != search.record.product):
                return None
            return current.price(current.selected)

        if monotonic() >= search.reopen_until or not search.quest:
            search.pending(ctx, "未及时确认商品页面")
            return
        price = quote(shop)
        if not price or ctx.should_stop():
            search.pending(ctx, "未核实原商品、币种、购买按钮或最新应付金额")
            return
        scene, latest = self._read(ctx)
        if (quote(latest) != price or not latest.unchanged_since(shop)
                or not shop.selected.same_listing(latest.selected)
                or monotonic() >= search.reopen_until or ctx.should_stop()):
            search.pending(ctx, "点击前商品或报价未通过复核")
            return
        search.phase = "awaiting_result"
        search.candidate = None
        if not self._click(ctx, scene, latest.buy):
            search.pending(ctx, "超时购买点击未执行")
            return
        search.checkpoint(ctx, monotonic(), clicked_price=price, result="已点击，待确认")
        unit = CURRENCY[search.record.currency]
        ctx.log(f"第{search.quest.ring}环「{search.quest.item}」超时前寻物耗时 {search.timeout_elapsed} 秒，"
                f"{search.record.product} 原报价 {search.record.price:,} {unit}，最新 {price:,} {unit}，"
                "已点击超时购买，结果未确认，不重复购买。")

    def _buy(self, ctx, visit, shop, dry, expected_price=None):
        card = shop.selected
        price = shop.price(card)
        limit = self.limits[shop.currency]
        reason = check_limit(shop.currency, price, limit)
        if reason:
            if self.searches is not None and not visit.attempts and over_limit(price, limit):
                self._start_search(ctx, visit, shop, price, dry)
            elif visit.attempts:
                visit.hold(ctx, reason)
            else:
                visit.warn(ctx, reason)
            return
        if visit.attempts and limit is not None and price != expected_price:
            visit.hold(ctx, "重选后应付金额已变化，取消补买")
            return
        unit = CURRENCY[shop.currency]
        amount = f"{price:,} {unit}" if price else unit + "（无上限，金额未读准）"
        if dry:
            visit.report(ctx, f"演练：可购买商品，{amount}，不点击。", level="hit")
            return
        if ctx.should_stop():
            return
        # OCR 和切窗期间价格可能变化。以新截图核实，绝不沿用上次的点击位置。
        scene, latest = self._read(ctx, for_retry=bool(visit.attempts))
        if ctx.should_stop():
            return
        if not latest or latest.layout != shop.layout:
            visit.recheck(ctx, "点击前未确认同一商店")
            return
        if latest.problem:
            visit.recheck(ctx, "点击前" + latest.problem)
            return
        current = latest.selected
        if latest.currency != shop.currency:
            visit.recheck(ctx, "点击前应付币种发生变化")
            return
        if visit.attempts:
            if (not current or not card.same_listing(current) or not latest.unchanged_since(shop)
                    or not self.reader.has_need(latest, current)):
                visit.hold(ctx, "补买前商店画面或需求标签已变化，取消补买")
                return
        # 首购只复核币种和单笔上限，不比较商品名、列表、数量或标签。
        if limit is not None:
            verified = latest.price(current)
            if verified is None:
                visit.recheck(ctx, f"点击前{unit}金额未读准")
                return
            reason = check_limit(latest.currency, verified, limit)
            if reason:
                visit.recheck(ctx, reason)
                return
            if verified != price:
                visit.recheck(ctx, f"点击前{unit}金额从 {price:,} 变为 {verified:,}")
                return
        if not self._click(ctx, scene, latest.buy):
            visit.hold(ctx, "购买点击未执行")
            return
        visit.attempts += 1
        visit.before_click = latest
        visit.stable_since = monotonic()
        visit.observations = 0
        action = "购买" if visit.attempts == 1 else "补买"
        ctx.log(f"已点击{action}，{amount}。", level="hit")
