"""一次超限寻物只属于一个窗口。每轮最多发一个动作，不在窗口内等待。"""
from dataclasses import dataclass, replace
from typing import Literal

import cv2

from ..core.experience_history import AFK_SUCCESS, HISTORY_ERRORS, PURCHASE_SUCCESS, History, Record
from .experience_scene import Quest, current_map, main_visible, map_cards, marker, read_quest
from .experience_shop import SIZE, Layout

REOPEN_TIMEOUT = 15


def screen_point(scene, x, y):
    h, w = scene.img.shape[:2]
    return scene.to_screen(x*w/SIZE[0], y*h/SIZE[1])


@dataclass
class Search:
    record: Record
    layout: Layout
    next_check: float
    phase: Literal["closing", "fallback", "opening", "travelling", "watching", "pending",
                   "reopening", "awaiting_result"] = "closing"
    started_at: float = 0
    timeout_buy: bool = False
    reopen_until: float = 0
    timeout_elapsed: int = 0
    fulfilled: bool = False
    map_point: tuple | None = None
    origin: Quest | None = None
    quest: Quest | None = None
    candidate: Quest | None = None
    candidate_at: float = 0
    deadline: float | None = None
    page: tuple = ()
    before_turn: tuple = ()
    direction: str = "left"
    unchanged: int = 0
    turns: int = 0
    misses: int = 0
    waiting: int = 0
    read_problem: str = ""
    read_failures: int = 0
    afk_at: float | None = None
    save_failed: bool = False

    def checkpoint(self, ctx, now, **changes):
        seconds = self.record.afk_seconds
        if self.afk_at is not None:
            seconds = int(now - self.afk_at)
        self.record = replace(self.record, elapsed=int(now - self.started_at),
                              afk_seconds=seconds, **changes)
        try:
            History().save(self.record)
            self.save_failed = False
        except HISTORY_ERRORS as exc:
            if not self.save_failed:
                ctx.log(f"寻物记录保存失败，统计可能不完整。{exc}", level="error")
            self.save_failed = True

    def finish(self, ctx, now):
        if self.record.clicked_price is not None:
            self.checkpoint(ctx, now, result=PURCHASE_SUCCESS)
            ctx.log(f"第{self.record.ring}环已确认超时购买成功。", level="hit")
        elif self.record.afk_seconds is not None and not self.record.timed_out:
            self.checkpoint(ctx, now, result=AFK_SUCCESS)
            if not self.save_failed:
                ctx.log(f"第{self.record.ring}环挂机成功，已按原报价计入预计节省。", level="hit")
            else:
                ctx.log(f"第{self.record.ring}环挂机成功，记录未保存。", level="warn")
        else:
            self.checkpoint(ctx, now, result="已超时" if self.record.timed_out else "已推进，来源未知")

    def returned(self, ctx, now):
        self.candidate = None
        if self.record.timed_out:
            self.checkpoint(ctx, now)
        else:
            self.checkpoint(ctx, now, result="已点 NPC，待推进" if self.quest else "已点 NPC，环数未知")
        self.afk_at = None

    def confirm_return(self, ctx, scene, icons, now):
        """点击 NPC 后只观察，不再运行含输入的寻物步骤。"""
        image = cv2.resize(scene.img, SIZE)
        current = read_quest(image) if main_visible(image, icons) else None
        previous, self.candidate = self.candidate, current
        if not current or not current.matches(previous):
            return False
        if current.demand == self.quest.demand and current.confirms_timeout(previous):
            self.mark_timeout(ctx, now)
            return self.record.clicked_price is None
        bought = (self.record.clicked_price is not None and current.demand == self.quest.demand
                  and current.confirms_fulfillment(previous))
        if current.progressed_from(self.quest) or bought:
            self.finish(ctx, now)
            return True
        return False

    def mark_timeout(self, ctx, now):
        if not self.record.timed_out:
            self.checkpoint(ctx, now, timed_out=True, result="已超时")
            self.afk_at = None

    def interrupt(self, ctx, now):
        # 已经核实的超时和已发出的购买点击在停止后仍有意义。
        result = self.record.result if self.record.timed_out else "已中断"
        self.checkpoint(ctx, now, result=result)

    def wait_for_read(self, ctx, reason):
        self.candidate = None
        if self.phase in ("closing", "fallback"):
            if self.read_problem != reason:
                self.read_problem = reason
                self.read_failures = 0
            self.read_failures += 1
            if self.read_failures == 3:
                ctx.log(f"寻物等待：{reason}，请检查遮挡和任务栏，脚本将继续复核。", level="warn")
        return False

    def pending(self, ctx, reason):
        self.timeout_buy = False
        if self.phase != "pending":
            ctx.log(f"寻物待处理：{reason}，不自动超限购买。", level="warn")
            self.phase = "pending"

    def reopen(self, ctx, scene, current, now):
        self.timeout_buy = False
        if not self.record.product:
            self.pending(ctx, "原商品名未读准，无法关联本环报价")
            return
        self.phase = "reopening"
        self.reopen_until = now + REOPEN_TIMEOUT
        self.timeout_elapsed = int(now - self.started_at)
        self.next_check = now
        if ctx.should_stop() or ctx.mouse.click(*screen_point(scene, *current.timeout_point)) is False:
            self.pending(ctx, "右侧经验链点击未执行")
            return
        ctx.log(f"第{current.ring}环「{current.item}」确认寻物超时，已点击右侧经验链，等待重新核价。")

    def step(self, ctx, scene, shop, now, reader):
        """返回 True 表示已确认任务推进，下一轮可恢复常规点击。"""
        if self.phase == "reopening" and now >= self.reopen_until:
            self.pending(ctx, "未及时确认商品页面")
        if self.deadline is not None and now >= self.deadline and self.phase not in ("reopening", "awaiting_result"):
            if not self.timeout_buy:
                self.pending(ctx, "寻物时间已用尽，等待复核任务状态")
            elif self.phase != "pending":
                self.phase = "pending"
                ctx.log("本地计时结束，等待游戏确认寻物超时。", level="warn")
        if self.phase in ("watching", "pending", "awaiting_result"):
            self.next_check = now + 5
        if shop:
            self.candidate = None
            if self.phase == "awaiting_result":
                return False
            if shop.problem:
                return self.wait_for_read(ctx, "仍检测到商店，" + shop.problem)
            if self.phase == "closing" and shop.layout == self.layout and shop.currency == self.record.currency:
                if not ctx.should_stop():
                    if ctx.mouse.right_click(*screen_point(scene, 475, 385)) is False:
                        self.pending(ctx, "右键未执行")
                        return False
                    ctx.log("商店仍在，尝试右键退出。")
                    self.phase = "fallback"
                    self.next_check = now + 1
            else:
                self.pending(ctx, "商店未关闭或已变化")
            return False
        image = cv2.resize(scene.img, SIZE)
        if marker(image, reader.icons, "afk", 475, 146):
            self.candidate = None
            if self.phase == "reopening":
                self.pending(ctx, "重新进店时出现挂机面板")
            if (self.phase == "opening" and self.quest
                    and marker(image, reader.icons, "afk_controls", 204, 579)):
                self.choose_map(ctx, scene, image, now, reader.icons, self.quest.target)
            return False
        if not main_visible(image, reader.icons):
            if self.phase == "reopening":
                self.pending(ctx, "重新进店时未确认主界面或商店")
            return self.wait_for_read(ctx, "未确认非战斗主界面")
        current = read_quest(image)
        if ctx.should_stop():
            return False
        if not current:
            if self.phase == "reopening":
                self.pending(ctx, "重新进店时未读准任务")
            return self.wait_for_read(ctx, "未读准右侧经验链任务")
        self.read_failures = 0
        if self.phase == "travelling" and self.quest and current_map(image) == self.quest.target:
            self.phase = "watching"
            ctx.log(f"已到达{self.quest.target}，每轮匹配经验任务链按钮，约每 5 秒复核任务栏。")
            self.next_check = now + 5
        elif self.phase in ("opening", "travelling"):
            self.waiting += 1
            if self.waiting >= 8:
                self.pending(ctx, "未确认挂机面板或到达目标地图")
        return self.observe(ctx, current, now, scene)

    def click_map(self, ctx, scene, point):
        # 真机验证仅在本次调用内放行已定位的翻页或地图落点。
        self.map_point = screen_point(scene, *point)
        try:
            return not ctx.should_stop() and ctx.mouse.click(*self.map_point) is not False
        finally:
            self.map_point = None

    def choose_map(self, ctx, scene, image, now, icons, target):
        if self.deadline is None or now >= self.deadline:
            self.pending(ctx, "寻物时间已用尽")
            return
        cards = map_cards(image)
        left = marker(image, icons, "afk_left", 69, 360)
        right = marker(image, icons, "afk_right", 878, 360)
        page = (tuple((x, name) for x, y, name in cards), bool(left), bool(right))
        previous, self.page = self.page, page
        if ctx.should_stop():
            return
        if not cards or page != previous:
            self.misses += 1
            if self.misses >= 6:
                self.pending(ctx, "地图列表未读准")
            return
        self.misses = 0
        matches = [(x, y) for x, y, name in cards if name == target]
        if len(matches) == 1:
            if not self.click_map(ctx, scene, matches[0]):
                self.pending(ctx, "地图点击未执行")
                return
            self.phase = "travelling"
            self.afk_at = now
            self.checkpoint(ctx, now)
            self.waiting = 0
            ctx.log(f"已点击{target}，等待面板关闭并确认到达。")
            return
        if matches:
            self.pending(ctx, "地图名称重复")
            return
        # 同一页点两次仍未变化才认作边界。向右时允许经过起始页。
        names = tuple(name for x, y, name in cards)
        self.unchanged = self.unchanged + 1 if names == self.before_turn else 0
        if self.direction == "left" and (not left or self.unchanged >= 2 or self.turns >= 12):
            self.direction = "right"
            self.unchanged = 0
        arrow = left if self.direction == "left" else right
        if not arrow or self.unchanged >= 2 or self.turns >= 36:
            self.pending(ctx, f"未找到{target}，已停止翻页")
            return
        if ctx.should_stop():
            return
        if not self.click_map(ctx, scene, arrow):
            self.pending(ctx, "翻页点击未执行")
            return
        self.turns += 1
        self.before_turn = names
        self.page = ()
        self.next_check = now + .6
        ctx.log("挂机地图向" + ("左" if self.direction == "left" else "右") + "翻页。")

    def observe(self, ctx, current: Quest, now, scene):
        previous, self.candidate = self.candidate, current
        since, self.candidate_at = self.candidate_at, now
        confirmed = current.matches(previous)
        if self.phase == "reopening" and not current.confirms_timeout(previous):
            self.pending(ctx, "重新进店时寻物任务已变化")
        if self.origin is None and current.stage == "寻物":
            self.origin = current
        if current.progressed_from(self.origin):
            if confirmed:
                result = "超时购买后" if self.phase == "awaiting_result" else "寻物结束"
                if self.record.afk_seconds is not None and not self.record.timed_out:
                    result = "寻物成功"
                ctx.log(f"{result}，已推进至第{current.ring}环"
                        f"「{current.stage}」，恢复经验链。", level="hit")
                return True
            return False
        if (not self.origin or current.demand != self.origin.demand or
                (self.quest and current.target and current.target != self.quest.target)):
            if self.timeout_buy:
                self.pending(ctx, "寻物需求或地图与原任务不一致")
            return False
        if self.phase == "awaiting_result" and current.confirms_fulfillment(previous):
            ctx.log(f"第{current.ring}环超时购买后确认物品已齐，恢复经验链。", level="hit")
            return True
        if self.phase in ("reopening", "awaiting_result"):
            return False
        if self.timeout_buy and current.timeout_point:
            # 首次出现疑似超时后，下一轮立即复核，不能跨过遮挡或商店沿用候选。
            self.next_check = now
        if not previous or not confirmed:
            return False
        if current.minutes and previous.minutes:
            # 两次有效读数才收紧期限，按第一帧计时；跨分钟或切窗不会延长。
            if not 0 <= previous.minutes-current.minutes <= 1 + int((now-since)/60):
                return False
            end = min(since + min(20, previous.minutes)*60, now + current.minutes*60)
            self.deadline = min(self.deadline, end) if self.deadline is not None else end
            if now >= self.deadline and not self.timeout_buy:
                self.pending(ctx, "寻物时间已用尽")
        if self.timeout_buy and current.owned < current.needed:
            if not current.target and not current.confirms_timeout(previous):
                return self.wait_for_read(ctx, "寻物说明不完整，未确认超时")
            if current.target and not current.minutes:
                return self.wait_for_read(ctx, "地图仍在，等待复核倒计时")
        if self.quest is None:
            self.quest = current
            self.checkpoint(ctx, now, ring=current.ring, item=current.item, target=current.target)
            ctx.log(f"第{current.ring}环，需求「{current.item}」（拥有{current.owned}/{current.needed}），"
                    f"目标{current.target or '未读准'}，剩余"
                    + (f"{current.minutes}分钟。" if current.minutes is not None else "时间未读准。"))
        # 收齐后任务栏会撤掉地图和倒计时。等待 NPC 按钮或实际换环，不把收齐当作换环。
        if current.owned >= current.needed:
            if previous.owned == current.owned and not self.fulfilled:
                self.fulfilled = True
                self.timeout_buy = False
                self.checkpoint(ctx, now, result="已收齐，待推进")
                self.afk_at = None
                ctx.log(f"第{current.ring}环「{current.item}」物品已齐，等待任务推进。")
            return False
        if current.confirms_timeout(previous):
            self.mark_timeout(ctx, now)
            if self.timeout_buy:
                self.reopen(ctx, scene, current, now)
                return False
        if (not current.minutes and not previous.minutes) or not current.target:
            self.pending(ctx, "没有可用寻物时间或地图")
        elif (self.phase in ("closing", "fallback") and current.minutes and previous.minutes
              and not ctx.should_stop()):
            if ctx.send_hotkey("afk"):
                self.phase = "opening"
                self.next_check = now + 1
                ctx.log("已发送挂机快捷键，等待选图。")
            else:
                self.pending(ctx, "挂机快捷键未执行")
        return False
