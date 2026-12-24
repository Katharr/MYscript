"""沿用真实轮转、商店模板与输入接口，只替换窗口、时钟、截图和 OCR。"""
import copy
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from mhxy.core.accounts import TextBox
from mhxy.core.config import DEFAULT_CONFIG
from mhxy.core.context import TaskContext
from mhxy.core.experience_history import History, summarize
from mhxy.core.window import ScaledScene
from mhxy.tasks.experience import ExperienceTask
from mhxy.tasks.experience_shop import ASSETS, ShopReader, SIZE


class AfkTests(unittest.TestCase):
    now: float
    index: int
    image: np.ndarray

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        config_path = patch("mhxy.core.config.CONFIG_PATH", Path(directory.name) / "config.json")
        config_path.start()
        self.addCleanup(config_path.stop)
        self.cfg = copy.deepcopy(DEFAULT_CONFIG)
        self.cfg["tasks"]["experience"].update(auto_afk=True, dry_run=False, gold_limit=4000)
        self.cfg["hotkeys"].update(close_panel=["f3"], afk=["f4"])
        self.cfg["targets"]["multi"] = False
        self.icons = ShopReader().icons
        self.actions = []
        self.logs = []
        self.shop = self.frame(gold_title=(467, 150), gold_buy=(782, 656),
                               gold_coin=(363, 306), chain=(824, 260))
        self.shop[260:290, 351:491] = (113, 216, 253)
        price = patch("mhxy.tasks.experience_shop.read_amount", return_value=4607)
        self.price = price.start()
        self.addCleanup(price.stop)
        product = patch("mhxy.core.accounts.recognize_line", return_value=("火属性吸收", .98))
        self.line = product.start()
        self.addCleanup(product.stop)
        self.main = self.frame(task_tab=(800, 171), mall=(32, 236), chain=(822, 261))
        self.rows = {}

    def quest(self, ring=54, minutes=18, location="两界山", stage="寻物", body=None):
        # 任务栏只显示「经验链」，「经验任务链」按钮在 NPC 菜单中才出现。
        frame = self.frame(task_tab=(800, 171), mall=(32, 236))
        lines = body if body is not None else [
            "帮毛驴张找到魔兽要诀（", "拥有0/1），在瑶池西击败",
            "怪物有概率获得任务物", f"品，剩余时间{minutes}分钟。",
        ]
        boxes = [(f"经验链-{stage}（{ring}/200）", .99, 105, 26, 175, 19)]
        boxes.extend((s, .99, 104, 52+i*17, 170, 17) for i, s in enumerate(lines))
        self.rows[id(frame)] = (location, boxes)
        return frame

    def frame(self, **icons):
        image = np.full((771, 951, 3), 240, dtype="uint8")
        for key, (x, y) in icons.items():
            icon = self.icons[key]
            assert icon is not None
            h, w = icon.shape[:2]
            image[y-h//2:y-h//2+h, x-w//2:x-w//2+w] = icon
        return image

    def panel(self, names=("瑶池东", "瑶池西", "瑶池南", "瑶池北")):
        image = self.frame(afk=(475, 146), afk_controls=(204, 579),
                           afk_left=(69, 360), afk_right=(878, 360))
        boxes = []
        for x, name in zip((90, 276, 460, 645, 780), names):
            boxes.append((name, .99, x, 28, 60, 21))
            boxes.append(("88~91级", .99, x, 61, 64, 17))
        self.rows[id(image)] = ("", boxes)
        return image

    def play(self, *frames, stop_during_ocr=False, map_confidence=.99, product_at=None,
             labels=("甲", "乙")):
        mouse = Mock()
        ctx = TaskContext(self.cfg, lambda msg, level: self.logs.append(msg), mouse=mouse)
        steps = iter(frames)

        def activate(index):
            try:
                self.now, self.image = next(steps)
                self.index = index
            except StopIteration:
                ctx.stop()
                return False
            return True

        def record(*args):
            stamp = (self.index, self.now) if self.cfg["targets"]["multi"] else self.now
            self.actions.append((stamp, *args))
            return True

        def boxes(roi):
            if stop_during_ocr and self.now == 2:
                ctx.stop()
            return [TextBox(*row) for row in self.rows.get(id(self.image), ("", []))[1]]

        mouse.send_hotkey.side_effect = lambda keys: record(*keys)
        mouse.right_click.side_effect = lambda x, y: record("right", x, y)
        mouse.click.side_effect = record
        rect = (10, 20, *SIZE)
        count = 2 if self.cfg["targets"]["multi"] else 1
        windows = [SimpleNamespace(activate=lambda n=i: activate(n), rect=lambda: rect,
                                   _win=SimpleNamespace(_hWnd=i+1)) for i in range(count)]
        ctx.select_windows = lambda: windows
        ctx.window_labels = lambda wins: labels
        with (patch("mhxy.core.window.grab_scene", side_effect=lambda *a: ScaledScene(rect, img=self.image)),
              patch("mhxy.core.accounts.recognize_boxes", side_effect=boxes),
              patch("mhxy.tasks.experience.monotonic", side_effect=lambda: self.now),
              patch("mhxy.tasks.base.time") as clock):
            def line(roi):
                entry = self.rows.get(id(self.image))
                if not entry and product_at:
                    return product_at(self.now)
                return (entry[0], map_confidence) if entry else ("火属性吸收", .99)

            self.line.side_effect = line
            clock.time.side_effect = iter(range(10000))
            self.assertEqual(ExperienceTask().run(ctx), "stopped", self.logs)

    def unselected_stall(self):
        return self.frame(gold_title=(467, 150), gold_buy=(782, 656),
                          gold_coin=(363, 306), gold_need=(292, 270))

    def afk_start(self):
        local = self.quest(location="瑶池西")
        return [(0, self.shop), (1, local), (2, local), (3, self.panel()), (4, self.panel()), (5, local)]

    def test_unidentified_selected_window_keeps_global_number_in_history(self):
        self.cfg["targets"].update(single_index=1, multi_indices=[1], window_handles=[1])
        self.play((0, self.shop), labels=("号1",))
        row, = History().read()
        self.assertEqual(row.role, "号2（角色未知）")
        self.assertIn(row.role, "".join(self.logs))

    def test_backward_ring_cannot_prove_afk_or_purchase(self):
        backward = self.quest(ring=4, stage="上交", body=[])
        self.play(*self.afk_start(), (10, backward), (15, backward))
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        expired = self.expired()
        self.play((0, self.shop), (1, expired), (2, expired), (3, self.shop),
                  (4, backward), (9, backward))
        self.assertEqual([r.spent for r in History().read()], [None, None])

    def test_afk_history_counts_from_map_click_until_confirmed_progress(self):
        advanced = self.quest(ring=55)
        self.play(*self.afk_start(), (10, advanced), (15, advanced), (20, advanced))
        row, = History().read()
        self.assertEqual((row.role, row.ring, row.item, row.product, row.target),
                         ("甲", 54, "魔兽要诀", "火属性吸收", "瑶池西"))
        self.assertEqual((row.elapsed, row.afk_seconds, row.result, row.spent), (15, 11, "挂机成功", 0))
        self.assertEqual(summarize([row]).saved["gold"], 4607)

    def test_timeout_seen_after_npc_is_read_only_and_excludes_later_savings(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        expired, advanced = self.expired(), self.quest(ring=55)
        self.play(*self.afk_start(), (6, self.main), (7, expired), (8, expired),
                  (9, advanced), (10, advanced))
        row, = History().read()
        self.assertEqual((row.result, row.spent, summarize([row]).rate), ("已超时", None, 0))
        self.assertEqual(self.actions[3:], [(6, 832, 281)])

    def test_timeout_history_freezes_afk_time_and_only_charges_after_confirmation(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        expired = self.expired()
        complete = self.quest(body=["帮毛驴张找到魔兽要诀（拥有1/1）"])
        self.price.side_effect = [4607, 4607, 4756, 4756] * 2
        self.play(*self.afk_start(), (10, expired), (11, expired), (12, self.shop), (13, complete))
        pending, = History().read()
        self.assertEqual((pending.afk_seconds, pending.clicked_price, pending.spent), (7, 4756, None))
        self.assertEqual(summarize([pending]).rate, 0)
        self.play((0, self.shop), (1, expired), (2, expired), (3, self.shop),
                  (4, complete), (9, complete))
        bought, previous = History().read()
        self.assertEqual(previous, pending)
        self.assertEqual((bought.afk_seconds, bought.price, bought.spent), (None, 4607, 4756))
        total = summarize([bought, previous])
        self.assertEqual((total.attempts, total.successes, total.spent["gold"]), (1, 0, 4756))

    def test_broken_history_warns_without_interrupting_or_repeating_purchase(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        History().path.write_bytes(b"broken history")
        expired = self.expired()
        self.play((0, self.shop), (1, expired), (2, expired), (3, self.shop),
                  (4, self.shop), (10, self.shop))
        self.assertEqual(self.actions, [(0, "f3"), (2, 855, 283), (3, 792, 676)])
        self.assertIn("寻物记录保存失败", "".join(self.logs))
        self.assertEqual(History().path.read_bytes(), b"broken history")

    def test_unsaved_afk_success_does_not_claim_it_was_counted(self):
        History().path.write_bytes(b"broken history")
        advanced = self.quest(ring=55)
        self.play(*self.afk_start(), (10, advanced), (15, advanced))
        self.assertIn("寻物记录保存失败", "".join(self.logs))
        self.assertNotIn("计入预计节省", "".join(self.logs))

    def test_stop_and_dry_run_never_credit_afk_or_invent_a_cost(self):
        local = self.quest(location="瑶池西")
        self.play(*self.afk_start(), (19, local))
        self.cfg["tasks"]["experience"]["dry_run"] = True
        self.play((0, self.shop))
        row, = History().read()
        self.assertEqual((row.afk_seconds, row.result, row.spent), (15, "已中断", None))
        self.assertIsNone(summarize([row]).rate)

    def test_npc_click_waits_for_two_progress_frames_while_normal_steps_resume(self):
        advanced = self.quest(ring=55)
        for end in ([], [(10, advanced), (11, advanced)]):
            self.actions.clear()
            self.play(*self.afk_start(), (6, self.main), (7, self.frame(submit=(450, 500))),
                      (8, advanced), (9, self.frame()), *end)
            self.assertEqual(self.actions[3:], [(6, 832, 281), (7, 460, 520)])
            rows = History().read()
            self.assertEqual(summarize(rows).saved["gold"], 4607 if end else 0)
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[0].afk_seconds, rows[0].spent, rows[1].spent), (2, 0, None))

    def test_stall_loses_selection_after_buy_then_resumes_chain_without_rebuy(self):
        self.price.return_value = 280
        stall = self.unselected_stall()
        self.play((0, self.shop), (1, stall), (2, stall), (3, stall), (4, stall),
                  (5, self.main))
        self.assertEqual(self.actions, [(0, 792, 676), (4, "f3"), (5, 832, 281)])
        self.assertEqual(self.price.call_count, 2)
        logs = "".join(self.logs)
        self.assertLess(logs.index("已点击购买"), logs.index("仍有「需求」商品"))

    def test_transient_unselected_stall_still_buys_before_checking_demand(self):
        self.price.return_value = 280
        stall = self.unselected_stall()
        with patch.object(ShopReader, "has_need") as need:
            self.play((0, stall), (1, stall), (2, self.shop), (3, self.frame()))
        need.assert_not_called()
        self.assertEqual(self.actions, [(2, 792, 676)])

    def test_restart_on_unselected_demand_stall_never_buys_or_repeats_close(self):
        stall = self.unselected_stall()
        self.play(*[(t, stall) for t in range(8)])
        self.assertEqual(self.actions, [(3, "f3"), (4, "right", 485, 405)])
        self.assertEqual("".join(self.logs).count("摆摊仍未关闭"), 1)
        self.price.assert_not_called()

    def test_stall_refresh_before_highlight_loss_does_not_prevent_exit(self):
        self.price.return_value = 280
        refreshed = self.shop.copy()
        refreshed[295:310, 390:410] = 0
        stall = self.unselected_stall()
        self.play((0, self.shop), (1, refreshed), *[(t, stall) for t in range(2, 6)],
                  (6, self.main))
        self.assertIn((5, "f3"), self.actions)
        self.assertFalse(any(action[1] == "right" for action in self.actions))

    def test_no_stall_fallback_after_changed_screen(self):
        stall = self.unselected_stall()
        changed = stall.copy()
        changed[295:310, 390:410] = 0
        self.play(*[(t, stall) for t in range(4)], (4, changed), (5, stall))
        self.assertEqual(self.actions, [(3, "f3")])

    def test_unselected_stall_dry_run_plans_exit_without_input(self):
        self.cfg["tasks"]["experience"]["dry_run"] = True
        stall = self.unselected_stall()
        self.play(*[(t, stall) for t in range(7)])
        self.assertFalse(self.actions)
        self.assertEqual("".join(self.logs).count("将退出摆摊"), 1)

    def test_unselected_stall_requires_continuous_frames_and_enabled_currency(self):
        stall = self.unselected_stall()
        plain = self.frame(gold_title=(467, 150), gold_buy=(782, 656), gold_coin=(363, 306))
        self.play((0, stall), (1, stall), (2, self.frame()), (3, stall), (4, stall),
                  *[(t, plain) for t in range(5, 11)])
        self.assertFalse(self.actions)
        self.cfg["tasks"]["experience"]["gold_limit"] = 0
        self.play(*[(t, stall) for t in range(6)])
        self.assertFalse(self.actions)

    def test_confirm_over_limit_close_then_right_click_only_if_shop_persists(self):
        self.play((0, self.shop), (.3, self.shop), (2, self.shop), (4, self.frame()))
        self.assertEqual(self.actions, [(0, "f3"), (2, "right", 485, 405)])
        self.assertIn("火属性吸收", "".join(self.logs))
        self.assertIn("4,607 金币", "".join(self.logs))

    def test_price_change_during_close_cannot_stall_forever(self):
        self.price.side_effect = [4607, 4607, 4700, 4700]
        self.play((0, self.shop), (1, self.shop), (2, self.shop))
        self.assertIn("寻物待处理", "".join(self.logs))
        self.assertEqual(self.actions, [(0, "f3"), (1, "right", 485, 405)])

    def test_pharmacy_logs_highlighted_product_even_without_single_quantity(self):
        pharmacy = self.frame(total=(635, 487), shop_buy=(750, 600),
                              silver_coin=(672, 487), silver_card=(190, 262))
        pharmacy[216:246, 178:286] = (113, 216, 253)
        self.cfg["tasks"]["experience"]["silver_limit"] = 3000
        self.play((0, pharmacy))
        self.assertIn("火属性吸收 报价 4,607 银币", "".join(self.logs))

    def test_confirm_only_own_quest_on_main_screen_before_afk(self):
        adjacent = self.quest(body=["帮毛驴张找到魔兽要诀（", "拥有0/1）",
                                    "玄武-战备（3/10）", "在瑶池北击败怪物，剩余时间12分钟"])
        self.play((0, self.shop), (1, adjacent), (2, self.frame()), (3, self.quest()),
                  (4, self.quest()))
        self.assertEqual(self.actions, [(0, "f3"), (4, "f4")])
        for word in ["第54环", "魔兽要诀", "0/1", "瑶池西", "18分钟"]:
            self.assertIn(word, "".join(self.logs))
        self.assertNotIn("瑶池北", "".join(self.logs))

    def test_low_confidence_origin_allows_departure_but_never_confirms_arrival(self):
        body = ["帮金銮殿守卫找到追星", "踏月(拥有0/1),在瑶池", "西击败怪物有概率获得",
                "任务物品,剩余时间18分", "钟。", "玄武-战备(3/10)"]
        origin = self.quest(ring=70, location="建邺城", body=body)
        dest = self.quest(ring=70, location="瑶池西", body=body)
        self.play((0, self.shop), (1, origin), (2, origin), (3, self.panel()), (4, self.panel()),
                  (5, dest), (6, dest), map_confidence=.74)
        self.assertEqual(self.actions, [(0, "f3"), (2, "f4"), (4, 353, 488)])
        self.assertIn("第70环，需求「追星踏月」（拥有0/1），目标瑶池西，剩余18分钟", "".join(self.logs))
        self.assertNotIn("已到达", "".join(self.logs))

    def test_repeated_missing_controls_or_quest_warns_once_and_recovers(self):
        covered = self.quest()
        covered[200:270, :70] = 0  # 左侧商城不可见，仍能读出任务也不能发送挂机键。
        unreadable = self.frame(task_tab=(800, 171), mall=(32, 236))
        self.play((0, self.shop), *((t, covered) for t in range(1, 6)),
                  *((t, unreadable) for t in range(6, 11)), (11, self.quest()), (12, self.quest()))
        self.assertEqual(self.actions, [(0, "f3"), (12, "f4")])
        self.assertEqual("".join(self.logs).count("未确认非战斗主界面"), 1)
        self.assertEqual("".join(self.logs).count("未读准右侧经验链任务"), 1)

    def test_ocr_period_after_owned_count_still_starts_correct_map(self):
        frame = self.quest(ring=66, location="须弥海", body=[
            "帮云乐游找到九转回魂", "丹(拥有0/1).在瑶池西", "击败怪物有概率获得任",
            "务物品,剩余时间18分钟", "玄武-战备(3/10)",
        ])
        self.play((0, self.shop), (1, frame), (2, frame), (3, self.panel()), (4, self.panel()))
        self.assertEqual(self.actions, [(0, "f3"), (2, "f4"), (4, 353, 488)])
        self.assertIn("第66环，需求「九转回魂丹」（拥有0/1），目标瑶池西，剩余18分钟", "".join(self.logs))

    def test_next_heading_without_progress_cannot_supply_map_or_time(self):
        other = self.quest(body=["帮毛驴张找到魔兽要诀（", "拥有0/1）", "每日活动",
                                 "在瑶池北击败怪物，剩余时间12分钟"])
        self.play((0, self.shop), (1, other), (2, other))
        self.assertEqual(self.actions, [(0, "f3")])
        self.assertNotIn("瑶池北", "".join(self.logs))

    def test_same_map_still_starts_once_and_waits_for_panel_to_close(self):
        local = self.quest(location="瑶池西")
        panel = self.panel()
        self.play((0, self.shop), (1, local), (2, local), (3, panel), (4, panel),
                  (6, panel), (7, local), (8, local))
        self.assertEqual(self.actions, [(0, "f3"), (2, "f4"), (4, 353, 488)])
        self.assertIn("已到达瑶池西", "".join(self.logs))

    def test_scroll_left_then_right_after_boundary_and_only_click_complete_name(self):
        start = self.panel(["瑶池东", "瑶池南", "瑶池北", "瑶池西侧", "瑶池西"])
        left = self.panel(["两界山", "长安城", "建邺城", "花果山"])
        self.play((0, self.shop), (1, self.quest()), (2, self.quest()),
                  (3, start), (4, start), (5, left), (6, left), (7, left), (8, left),
                  (9, left), (10, left), (11, start), (12, start),
                  (13, self.panel()), (14, self.panel()))
        self.assertEqual(self.actions[2:], [(4, 79, 380), (6, 79, 380), (8, 79, 380),
                                            (10, 888, 380), (12, 888, 380), (14, 353, 488)])

    def test_stuck_list_ends_pending_without_buying(self):
        page = self.panel(["瑶池东", "瑶池南", "瑶池北"])
        self.play((0, self.shop), (1, self.quest()), (2, self.quest()),
                  *((t, page) for t in range(3, 26)), (30, self.shop))
        self.assertEqual([xy for t, *xy in self.actions[2:]],
                         [[79, 380], [79, 380], [888, 380], [888, 380]])
        self.assertIn("未找到瑶池西", "".join(self.logs))

    def test_one_missing_arrow_does_not_change_direction(self):
        page = self.panel(["瑶池东", "瑶池南", "瑶池北"])
        masked = page.copy()
        masked[320:400, 45:95] = 0
        self.rows[id(masked)] = self.rows[id(page)]
        self.play((0, self.shop), (1, self.quest()), (2, self.quest()),
                  (3, page), (4, masked), (5, page), (6, page))
        self.assertEqual([action[1:] for action in self.actions[2:]], [(79, 380)])

    def test_npc_chain_button_resumes_before_next_ocr_even_when_count_is_covered(self):
        local = self.quest(location="瑶池西")
        menu = self.frame(task_tab=(800, 171), mall=(32, 236), chain=(765, 395))
        self.rows[id(menu)] = ("东海湾", [("经验链-寻物(54/200)", .99, 105, 26, 175, 19),
                                         ("帮毛驴张找到魔兽要诀(拥", .97, 105, 53, 180, 20)])
        self.play((0, self.shop), (1, self.quest()), (2, self.quest()),
                  (3, self.panel()), (4, self.panel()), (5, local),
                  (6, menu), (7, self.frame(submit=(450, 500))))
        self.assertEqual(self.actions[3:], [(6, 775, 415), (7, 460, 520)])
        self.assertIn("恢复经验链", "".join(self.logs))

    def test_npc_after_arrival_and_missing_map_preempts_pending_timer(self):
        origin = self.quest(ring=107, minutes=19)
        local = self.quest(ring=107, location="瑶池西", minutes=19)
        menu = self.frame(chain=(765, 395))
        for owned in (0, 1):
            with self.subTest(owned=owned):
                self.actions.clear()
                self.logs.clear()
                returning = self.quest(ring=107, location="长安城", body=[
                    "帮金銮殿守卫找到魔兽", f"要诀(拥有{owned}/1)"])
                self.play((0, self.shop), (1, origin), (2, origin), (3, self.panel()),
                          (4, self.panel()), (5, local), (280, returning), (285, returning),
                          (286, menu), (287, self.frame(submit=(450, 500))))
                self.assertEqual(self.actions[3:], [(286, 775, 415), (287, 460, 520)])
                self.assertEqual("".join(self.logs).count("寻物待处理"), 1 - owned)
                self.assertEqual("".join(self.logs).count("恢复经验链"), 1)

    def test_npc_button_preempts_close_fallback_open_and_travel_delays(self):
        menu = self.frame(chain=(765, 395))
        opening = [(1, self.quest()), (2, self.quest())]
        for steps, at in [([], .3), ([(1, self.shop)], 1.3), (opening, 2.3),
                          (opening + [(3, self.panel()), (4, self.panel())], 4.3)]:
            with self.subTest(at=at):
                self.actions.clear()
                self.play((0, self.shop), *steps, (at, menu))
                self.assertEqual(self.actions[-1], (at, 775, 415))

    def test_return_uses_only_configured_chain_template_and_skips_open_panels(self):
        # 用另一张内置小图代替专属标定，避免依赖玩家的模板文件。
        self.cfg["tasks"]["experience"]["templates"]["exp_chain"] = str(ASSETS / "gold_title.png")
        local = self.quest(location="瑶池西")
        panel = self.frame(afk=(475, 146), gold_title=(750, 390))
        menu = self.frame(gold_title=(750, 390))
        self.play((0, self.shop), (1, self.quest()), (2, self.quest()),
                  (3, self.panel()), (4, self.panel()), (5, panel), (6, local),
                  (7, self.main), (8, self.shop), (9, menu))
        self.assertEqual(self.actions[3:], [(9, 760, 410)])

    def test_advance_needs_two_checks_and_resumes_only_on_next_round(self):
        local = self.quest(location="瑶池西", minutes=17)
        for advanced in [self.quest(ring=55), self.quest(stage="上交", body=[])]:
            self.actions.clear()
            self.logs.clear()
            self.play((0, self.shop), (1, self.quest()), (2, self.quest()),
                      (3, self.panel()), (4, self.panel()), (6, local),
                      (7, advanced), (8, advanced), (11, advanced), (16, self.frame()),
                      (21, local), (26, advanced), (31, advanced), (32, self.main))
            self.assertEqual(self.actions[3:], [(32, 832, 281)])
            self.assertEqual("".join(self.logs).count("寻物成功"), 1)

    def test_deadline_starts_at_first_read_and_never_extends(self):
        local = self.quest(location="瑶池西", minutes=20)
        self.play((0, self.shop), (1, self.quest()), (2, self.quest()),
                  (90, self.panel()), (91, self.panel()), (100, local), (1081, self.frame()),
                  (1090, self.shop))
        self.assertIn("寻物待处理", "".join(self.logs))
        self.assertEqual(len(self.actions), 3)

    def test_progress_during_close_never_sends_old_quote_to_new_quest(self):
        for first, advanced in [(self.quest(), self.quest(ring=55)),
                                (self.quest(stage="上交"), self.quest(stage="上交"))]:
            self.actions.clear()
            self.play((0, self.shop), (1, first), (2, advanced), (3, advanced), (4, self.main))
            self.assertNotIn((3, "f4"), self.actions)
            self.assertIn((4, 832, 281), self.actions)

    def test_missing_time_rechecked_then_pending_and_no_purchase(self):
        expired = self.quest(body=["帮毛驴张找到魔兽要诀（", "拥有0/1）"])
        self.play((0, self.shop), (1, expired), (2, expired), (8, self.shop))
        self.assertEqual(self.actions, [(0, "f3")])
        self.assertIn("寻物待处理", "".join(self.logs))

    def expired(self, **kwargs):
        return self.quest(body=["帮毛驴张找到魔兽要诀（", "拥有0/1）"], **kwargs)

    def test_expired_on_first_view_opens_right_quest_only_after_two_good_reads(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        expired = self.expired()
        partial = self.quest(body=["帮毛驴张找到魔兽要诀（", "拥有0/1），剩余时间1分钟"])
        self.play((0, self.shop), (1, expired), (2, self.frame()), (3, expired),
                  (4, partial), (5, expired), (6, expired), (7, expired))
        self.assertEqual(self.actions, [(0, "f3"), (6, 855, 283)])

    def test_timeout_rejects_filtered_or_separated_continuation(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        for y, height in [(86, 9), (94, 17)]:
            self.actions.clear()
            incomplete = self.expired()
            self.rows[id(incomplete)][1].append(("在瑶池西击败怪物，剩余时间1分钟", .99, 104, y, 170, height))
            self.play((0, self.shop), (1, incomplete), (2, incomplete), (3, self.shop))
            self.assertNotIn((2, 855, 283), self.actions)

    def test_timeout_cannot_bridge_shop_or_obstruction_between_checks(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        local = self.quest(location="瑶池西")
        expired = self.expired()
        for interruption in [self.shop, self.frame()]:
            self.actions.clear()
            self.play((0, self.shop), (1, local), (2, local), (3, self.panel()), (4, self.panel()),
                      (5, local), (10, expired), (11, interruption), (15, expired), (16, self.shop))
            self.assertFalse(any(t >= 10 for t, *_ in self.actions))

    def test_timeout_recovers_from_short_countdown_and_ring_ocr_errors(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        local = self.quest(location="瑶池西")
        missing = self.quest(body=["帮毛驴张找到魔兽要诀（拥有0/1），在瑶池西击败怪物"])
        expired = self.expired()
        self.play((0, self.shop), (1, local), (2, local), (3, self.panel()), (4, self.panel()),
                  (5, local), (10, missing), (15, missing), (20, self.quest(ring=55)),
                  (25, local), (30, local), (35, expired), (40, expired))
        self.assertEqual(self.actions[-1], (40, 855, 283))

    def test_timeout_early_fulfillment_reported_once_without_buying(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        complete = self.quest(body=["帮毛驴张找到魔兽要诀（拥有1/1）"])
        self.play((0, self.shop), (1, self.quest()), (2, self.quest()), (3, complete),
                  (4, complete), (5, complete), (6, self.main))
        self.assertEqual("".join(self.logs).count("物品已齐"), 1)
        self.assertEqual(self.actions, [(0, "f3"), (2, "f4"), (6, 832, 281)])

    def test_fulfilled_before_map_click_finishes_without_credit_after_npc(self):
        complete = self.quest(body=["帮毛驴张找到魔兽要诀（拥有1/1）"])
        advanced = self.quest(ring=55)
        self.play((0, self.shop), (1, self.quest()), (2, self.quest()), (3, complete),
                  (4, complete), (6, self.main), (7, advanced), (8, advanced))
        row, = History().read()
        self.assertEqual((row.result, row.afk_seconds, row.spent), ("已推进，来源未知", None, None))

    def test_timeout_requotes_once_waits_through_delayed_shop_and_resumes_on_progress(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        local = self.quest(minutes=1, location="瑶池西")
        expired = self.expired()
        advanced = self.quest(ring=55)
        self.price.side_effect = [4607, 4607, 5210, 5210]
        self.play((0, self.shop), (1, local), (2, local), (3, self.panel()), (4, self.panel()),
                  (5, local), (10, expired), (15, local), (61, local), (66, expired),
                  (71, expired), (72, expired), (74, self.shop), (76, self.shop), (80, self.shop),
                  (85, expired), (90, expired), (95, advanced), (100, advanced), (101, self.main))
        self.assertEqual(self.actions, [(0, "f3"), (2, "f4"), (4, 353, 488), (71, 855, 283),
                                        (74, 792, 676), (101, 832, 281)])
        self.assertEqual(self.cfg["tasks"]["experience"]["gold_limit"], 4000)
        for text in ("4,607 金币", "5,210 金币", "寻物耗时 71 秒", "结果未确认", "已推进至第55环"):
            self.assertIn(text, "".join(self.logs))

    def test_timeout_revoked_on_changed_item_panel_progress_or_stale_quote(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        expired = self.expired()
        changed = self.quest(body=["帮毛驴张找到金兰花（拥有0/1）"])
        for frames in [
            [(1, changed), (2, expired), (3, expired)],
            [(1, expired), (2, expired), (3, self.panel())],
            [(1, expired), (2, expired), (3, self.quest(ring=55))],
            [(1, expired), (2, expired), (3, self.frame())],
            [(1, expired), (2, expired), (18, expired)],
        ]:
            with self.subTest(at=frames[-1][0]):
                self.actions.clear()
                self.play((0, self.shop), *frames, (frames[-1][0] + 1, self.shop))
                self.assertFalse(any(action[1:] == (792, 676) for action in self.actions))

    def test_timeout_isolated_by_window_lower_price_and_unconfirmed_result(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        self.cfg["targets"]["multi"] = True
        expired = self.expired()
        other = self.quest(ring=140)
        self.price.side_effect = [4607, 4607, 4607, 4607, 3900, 3900]
        self.play((0, self.shop), (0, self.shop), (1, expired), (1, other),
                  (2, expired), (2, other), (3, self.shop), (3, self.panel()),
                  (8, self.shop), (8, self.panel()), (13, expired), (13, self.frame()),
                  (18, expired), (18, self.frame()), (23, self.shop), (23, self.frame()))
        self.assertEqual(self.actions, [((0, 0), "f3"), ((1, 0), "f3"), ((0, 2), 855, 283),
                                        ((1, 2), "f4"), ((0, 3), 792, 676), ((1, 8), 353, 488)])
        self.assertNotIn("成功", "".join(self.logs))

    def test_timeout_rejects_inconsistent_quotes_missing_button_and_currency_change(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        expired = self.expired()
        no_button = self.frame(gold_title=(467, 150), gold_coin=(363, 306))
        silver = self.frame(silver_cost=(327, 632), silver_buy=(801, 649), silver_coin=(369, 632))
        for shop, prices in [(self.shop, [5100, 5101]), (self.shop, [None]), (no_button, []), (silver, [])]:
            self.price.side_effect = [4607, 4607, *prices]
            self.actions.clear()
            self.play((0, self.shop), (1, expired), (2, expired), (3, shop), (10, self.shop))
            self.assertEqual(self.actions, [(0, "f3"), (2, 855, 283)])

    def test_timeout_rejects_changed_or_unreadable_product_even_if_price_matches(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        expired = self.expired()
        for product in [lambda t: None, lambda t: ("鬼魂" if t else "火属性吸收", .99)]:
            self.actions.clear()
            self.play((0, self.shop), (1, expired), (2, expired), (3, self.shop),
                      (10, self.shop), product_at=product)
            self.assertNotIn((3, 792, 676), self.actions)
            self.assertNotIn((10, 792, 676), self.actions)

    def test_timeout_silver_uses_payable_row_and_zero_stays_manual(self):
        silver = self.frame(silver_cost=(327, 632), silver_buy=(801, 649),
                            silver_coin=(369, 632), silver_card=(437, 268))
        silver[222:252, 425:561] = (113, 216, 253)
        expired = self.expired()
        for limit in [0, 4000]:
            self.actions.clear()
            self.cfg["tasks"]["experience"].update(timeout_buy=True, silver_limit=limit)
            self.play((0, silver), (1, expired), (2, expired), (3, silver))
            self.assertEqual(self.actions, [(0, "f3"), (2, 855, 283), (3, 811, 669)] if limit else [])

    def test_timeout_never_pays_after_map_failure_dry_run_or_stop(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        page = self.panel(["瑶池东", "瑶池南", "瑶池北"])
        expired = self.expired()
        self.play((0, self.shop), (1, self.quest()), (2, self.quest()),
                  *((t, page) for t in range(3, 20)), (25, expired), (30, expired), (35, self.shop))
        self.assertIn("未找到瑶池西", "".join(self.logs))
        self.assertFalse(any(t >= 25 for t, *_ in self.actions))
        self.actions.clear()
        self.play((0, self.shop), (1, expired), (2, expired), (3, self.shop), stop_during_ocr=True)
        self.assertEqual(self.actions, [(0, "f3")])
        self.actions.clear()
        self.cfg["tasks"]["experience"]["dry_run"] = True
        self.play((0, self.shop), (1, expired), (2, expired), (3, self.shop))
        self.assertFalse(self.actions)

    def test_timeout_confirmed_fulfillment_records_result_before_npc(self):
        self.cfg["tasks"]["experience"]["timeout_buy"] = True
        expired = self.expired()
        complete = self.quest(body=["帮毛驴张找到魔兽要诀（拥有1/1）"])
        self.play((0, self.shop), (1, expired), (2, expired), (3, self.shop),
                  (4, complete), (9, complete), (10, self.main))
        self.assertIn("超时购买后确认物品已齐", "".join(self.logs))
        self.assertEqual(self.actions[-1], (10, 832, 281))

    def test_transient_short_time_needs_confirmation(self):
        self.play((0, self.shop), (1, self.quest(minutes=1)), (2, self.quest()),
                  (3, self.quest()), (62, self.panel()), (63, self.panel()))
        self.assertIn((63, 353, 488), self.actions)
        self.assertNotIn("寻物待处理", "".join(self.logs))

    def test_other_window_buys_at_silver_limit_while_first_is_searching(self):
        self.cfg["targets"]["multi"] = True
        self.cfg["tasks"]["experience"]["silver_limit"] = 4607
        silver = self.frame(silver_cost=(327, 632), silver_buy=(801, 649), silver_coin=(369, 632))
        self.play((0, self.shop), (0, silver), (1, self.quest()), (1, self.frame()),
                  (2, self.quest()), (2, self.main), (3, self.panel()), (3, self.main),
                  (4, self.panel()), (4, self.main))
        self.assertEqual(self.actions[:3], [((0, 0), "f3"), ((1, 0), 811, 669), ((0, 2), "f4")])
        self.assertIn(((0, 4), 353, 488), self.actions)
        self.assertIn(((1, 4), 832, 281), self.actions)
        self.assertTrue(any("[甲]" in line and "4,607 金币" in line for line in self.logs))

    def test_dry_and_emergency_stop_during_recognition(self):
        self.cfg["tasks"]["experience"]["dry_run"] = True
        self.play((0, self.shop))
        self.assertFalse(self.actions)
        self.assertIn("演练：火属性吸收", "".join(self.logs))
        self.cfg["tasks"]["experience"]["dry_run"] = False
        self.play((0, self.shop), (1, self.quest()), (2, self.quest()), stop_during_ocr=True)
        self.assertEqual(self.actions, [(0, "f3")])

    def test_only_confirmed_over_limit_triggers_search(self):
        silver = self.frame(silver_cost=(327, 632), silver_buy=(801, 649), silver_coin=(369, 632))
        for limit, amounts, actions in [(0, [4607], []), (4000, [None], []),
                                        (4000, [4607, None], []), (4000, [4607, 4608], []),
                                        (4607, [4607, 4607], [(0, 811, 669)]),
                                        (None, [None], [(0, 811, 669)]),
                                        (4000, [4607, 4607], [(0, "f3")])]:
            self.cfg["tasks"]["experience"]["silver_limit"] = limit
            self.price.side_effect = amounts
            self.actions.clear()
            self.play((0, silver))
            self.assertEqual(self.actions, actions)
        self.actions.clear()
        self.play((0, self.frame(silver_cost=(327, 632), silver_buy=(801, 649))))
        self.assertFalse(self.actions)
