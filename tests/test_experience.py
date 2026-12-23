"""仅使用合成图、内置局部模板及模拟输入，不读写玩家配置。"""
import copy
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from mhxy.core import config
from mhxy.core.window import ScaledScene
from mhxy.tasks import get_task
from mhxy.tasks.experience import ExperienceTask, check_limit
from mhxy.tasks.experience_shop import LAYOUTS, SIZE, ShopReader, parse_amount, read_amount

SHOP = "mhxy.tasks.experience_shop."
TASK = "mhxy.tasks.experience."


class ExperienceTests(unittest.TestCase):
    def setUp(self):
        self.task = ExperienceTask()
        self.task.reader = ShopReader()
        self.task.limits = {"gold": 118, "silver": None}
        self.task.visits = {}
        self.ctx = SimpleNamespace(mouse=Mock(), should_stop=lambda: False, window=object(),
                                   log=Mock(), detection_rect=lambda region: [0, 0, *SIZE])
        self.frame = np.zeros((SIZE[1], SIZE[0], 3), dtype="uint8")
        self.scene = ScaledScene((0, 0, *SIZE), img=self.frame)
        grab = patch(TASK + "win.grab_scene", return_value=self.scene)
        grab.start()
        self.addCleanup(grab.stop)

    def put(self, key, center):
        image = self.task.reader.icons[key]
        h, w = image.shape[:2]
        x, y = center[0]-w//2, center[1]-h//2
        self.frame[y:y+h, x:x+w] = image

    def build(self, index=1, currency="gold", selected=0, count=1):
        self.frame[:] = 240
        layout = LAYOUTS[index]
        self.put(layout.marker, layout.anchor)
        self.put(layout.button, layout.buy)
        if layout.quantity:
            self.put("quantity", layout.quantity)
        if layout.payable:
            self.put(currency + "_coin", layout.payable)
        x0, y0, col, row, _, rx, ry, width = layout.grid
        for n in range(count):
            x, y = x0+col*(n % 2), y0+row*(n//2)
            self.put(currency + "_coin", (x, y))
            self.put(("silver_need", "gold_need", "shop_need")[index], (x+rx+15, y+ry+15))
            if n == selected:
                self.frame[y-46:y-16, x-12:x+width] = (113, 216, 253)
            self.frame[y-40:y-23, x:x+35:4] = 45
            self.frame[y, x+33] = 118-n

    def test_three_layouts_and_currency_independent_of_shop(self):
        self.assertEqual(self.task.reader.missing(), [])
        for index in range(3):
            for coin in ("gold", "silver"):
                self.build(index, coin)
                shop = self.task.reader.inspect(self.frame)
                self.assertFalse(shop.problem, (index, coin, shop.problem))
                self.assertEqual(shop.currency, coin)
                self.assertEqual(shop.payable, LAYOUTS[index].payable)

    @patch(SHOP + "read_amount", return_value=55)
    def test_demand_ribbon_survives_different_product_art(self, price):
        self.task.limits["gold"] = 300
        self.build()
        # 只换斜角标右下方的商品底图，保留需求文字、选中态和金币图标。
        badge = self.frame[255:286, 277:308]
        badge[np.indices(badge.shape[:2]).sum(axis=0) >= 40] = (45, 75, 32)
        shop = self.task.reader.inspect(self.frame)
        self.assertTrue(self.task.reader.has_need(shop, shop.selected))
        self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[1].buy)

    def test_stall_price_follows_coin_when_grid_is_offset(self):
        self.build()
        x, y = LAYOUTS[1].grid[:2]
        self.frame[y-16:y+16, x-16:x+150] = 240
        self.put("gold_coin", (x+2, y))
        self.frame[y, x+2+33] = 55
        with patch(SHOP + "read_amount", side_effect=lambda roi: int(roi[14, 16, 0])):
            self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[1].buy)

    @patch(SHOP + "read_amount", return_value=118)
    @patch(TASK + "monotonic", side_effect=range(20))
    def test_plain_corner_allows_direct_purchase_but_never_retry(self, clock, price):
        self.build()
        badge = self.frame[255:286, 277:308]
        badge[:] = (25, 180, 45)
        with patch.object(self.task.reader, "_has_need", wraps=self.task.reader._has_need) as need:
            for _ in range(3):
                self.task._purchase(self.ctx, False)
            need.assert_not_called()
            self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[1].buy)
            for _ in range(6):
                self.task._purchase(self.ctx, False)
            need.assert_called_once()
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[1].buy)
        self.ctx.mouse.scroll.assert_not_called()

    @patch(SHOP + "read_amount", side_effect=[136, 136, 15000, 15000])
    def test_direct_switch_stall_to_summon_without_empty_frames(self, price):
        self.task.limits = {"gold": 300, "silver": 15000}
        self.build()
        self.task._purchase(self.ctx, False)
        self.build(0, "silver", selected=3, count=6)
        with patch.object(self.task.reader, "_has_need") as need:
            self.task._purchase(self.ctx, False)
            need.assert_not_called()
        self.assertEqual([c.args for c in self.ctx.mouse.click.call_args_list],
                         [LAYOUTS[1].buy, LAYOUTS[0].buy])

    def summon_without_highlight(self):
        self.build(0, "silver", selected=None, count=6)
        # 65 级列表只有左侧等级高亮，商品格均无需求角标，底部有独立消耗行。
        self.frame[365:425, 70:250] = (113, 216, 253)
        x, y, col, row, rows, rx, ry, _ = LAYOUTS[0].grid
        for i in range(rows):
            for j in range(2):
                left, top = x+rx+j*col, y+ry+i*row
                self.frame[top:top+31, left:left+31] = 240
        x, y = LAYOUTS[0].payable
        self.frame[y, x+33] = 12

    @patch(TASK + "monotonic", side_effect=range(20))
    def test_offscreen_summon_buys_from_cost_before_scanning_demand(self, clock):
        self.summon_without_highlight()
        with patch(SHOP + "read_amount", side_effect=lambda roi: int(roi[14, 16, 0])*1000), \
                patch.object(self.task.reader, "_has_need", wraps=self.task.reader._has_need) as need:
            for _ in range(3):
                self.task._purchase(self.ctx, False)
            need.assert_not_called()
            self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[0].buy)
            self.assertIn("12,000 银币", self.ctx.log.call_args.args[0])
            for _ in range(5):
                self.task._purchase(self.ctx, False)
            self.assertTrue(need.called)
            self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[0].buy)

    @patch(SHOP + "read_amount", return_value=12000)
    def test_purchase_and_result_wait_take_priority_over_flow_clicks(self, price):
        self.summon_without_highlight()
        with patch(TASK + "FreeClickTask._click_one_round", return_value=0) as flow:
            for _ in range(2):
                self.task._click_one_round(self.ctx, [], {}, .85, .35, False)
            flow.assert_not_called()
            self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[0].buy)
            self.frame[:] = 0
            self.task._click_one_round(self.ctx, [], {}, .85, .35, False)
            flow.assert_called_once()

    @patch(SHOP + "read_amount", return_value=12000)
    @patch(TASK + "monotonic", side_effect=range(20))
    def test_summon_without_highlight_can_reselect_only_after_no_change(self, clock, price):
        self.build(0, "silver", selected=None)
        self.task._interruptible_sleep = Mock()
        def select(x, y):
            if (x, y) != LAYOUTS[0].buy:
                self.build(0, "silver")
        self.ctx.mouse.click.side_effect = select
        for _ in range(8):
            self.task._purchase(self.ctx, False)
        self.assertEqual([c.args for c in self.ctx.mouse.click.call_args_list],
                         [LAYOUTS[0].buy, (482, 240), LAYOUTS[0].buy])

    def test_offscreen_summon_requires_verified_cost_and_limit(self):
        self.summon_without_highlight()
        for limit, reads, clicks in [(0, [12000], 0), (11999, [12000], 0),
                                     (12000, [12000, 12000], 1), (None, [None], 1),
                                     (15000, [12000, 13000], 0), (12000, [12000, None], 0)]:
            with self.subTest(limit=limit, reads=reads):
                self.task.visits.clear()
                self.ctx.mouse.reset_mock()
                self.task.limits["silver"] = limit
                with patch(SHOP + "read_amount", side_effect=reads):
                    self.task._purchase(self.ctx, False)
                self.assertEqual(self.ctx.mouse.click.call_count, clicks)

    @patch(SHOP + "read_amount", return_value=12000)
    def test_direct_buy_uses_only_payment_row_without_reading_cards(self, price):
        self.task.limits = {"gold": 0, "silver": 12000}
        for index in (0, 2):
            with self.subTest(index=index):
                self.build(index, "gold", selected=None, count=2)
                layout = LAYOUTS[index]
                self.put("silver_coin", layout.payable)
                if layout.quantity:
                    self.frame[425:455, 763:816] = 255
                changed = self.frame.copy()
                changed[180:400, 60:850] = 0
                self.ctx.mouse.reset_mock()
                with self.scene_sequence(self.frame, changed), patch.object(self.task.reader, "read_cards") as cards:
                    self.task._purchase(self.ctx, False)
                    cards.assert_not_called()
                self.ctx.mouse.click.assert_called_once_with(*layout.buy)

    @patch(SHOP + "read_amount", return_value=12000)
    def test_unreadable_payment_or_missing_button_blocks_direct_purchase(self, price):
        for failure in ("missing_cost", "missing_coin", "button"):
            self.summon_without_highlight()
            if failure == "missing_cost":
                self.frame[610:649, 300:347] = 240
            elif failure == "missing_coin":
                self.frame[615:649, 353:386] = 240
            else:
                self.frame[620:680, 720:900] = 240
            self.task.visits.clear()
            self.task._purchase(self.ctx, False)
        price.assert_not_called()
        self.ctx.mouse.click.assert_not_called()

    @patch(SHOP + "read_amount", side_effect=[119, 15000])
    def test_blocked_visit_does_not_block_new_shop(self, price):
        self.build()
        self.task._purchase(self.ctx, False)
        self.build(0, "silver")
        self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[0].buy)

    @patch(SHOP + "read_amount", return_value=118)
    def test_submit_between_identical_shops_starts_new_visit(self, price):
        self.build()
        self.task._purchase(self.ctx, False)
        item = self.task.selected_items({})[-1]
        scene = Mock(raw_image=self.frame)
        scene.match.return_value = (10, 12, 1.)
        self.task._match_item(self.ctx, scene, item, None, .85)
        self.task._purchase(self.ctx, False)
        self.assertEqual(self.ctx.mouse.click.call_count, 1)
        scene.raw_image = np.zeros_like(self.frame)
        self.task._match_item(self.ctx, scene, item, None, .85)
        self.task._purchase(self.ctx, False)
        self.assertEqual(self.ctx.mouse.click.call_count, 2)

    @patch(SHOP + "read_amount", return_value=15000)
    @patch(TASK + "monotonic", side_effect=range(20))
    def test_balance_change_stops_retry_even_if_item_still_selected(self, clock, price):
        self.build(0, "silver")
        self.task._purchase(self.ctx, False)
        self.frame[662:675, 395:403] = 0
        with patch.object(self.task.reader, "_has_need") as need:
            for _ in range(6):
                self.task._purchase(self.ctx, False)
            need.assert_not_called()
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[0].buy)

    def test_pharmacy_total_change_counts_as_screen_change(self):
        self.build(2, "silver")
        before = self.task.reader.inspect(self.frame)
        self.frame[482:494, 710:723] = 0
        self.assertFalse(self.task.reader.inspect(self.frame).unchanged_since(before))

    @patch(SHOP + "read_amount", side_effect=[118, 118, 119])
    @patch(TASK + "monotonic", side_effect=range(20))
    def test_over_limit_demand_item_cannot_trigger_retry(self, clock, price):
        self.build()
        for _ in range(8):
            self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[1].buy)

    @patch(SHOP + "read_amount", return_value=118)
    @patch(TASK + "monotonic", side_effect=range(20))
    def test_closed_shop_never_scans_badges_or_buys_again(self, clock, price):
        self.build()
        with patch.object(self.task.reader, "_has_need") as need:
            self.task._purchase(self.ctx, False)
            self.frame[:] = 0
            for _ in range(5):
                self.task._purchase(self.ctx, False)
            need.assert_not_called()
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[1].buy)
        self.assertFalse(self.task.visits)

    @patch(SHOP + "read_amount", return_value=118)
    @patch(TASK + "monotonic", side_effect=range(20))
    def test_reselect_different_demand_item_even_with_background_animation(self, clock, price):
        def draw(selected):
            self.build(count=2, selected=selected)
            self.frame[255:286, 277:308] = 240
            self.frame[266:283, 657:692] = 45
        draw(0)
        def click(x, y):
            if (x, y) != LAYOUTS[1].buy:
                draw(1)
        self.ctx.mouse.click.side_effect = click
        self.task._interruptible_sleep = Mock()
        for n in range(10):
            self.frame[:80, :80] = n * 25
            self.task._purchase(self.ctx, False)
        self.assertEqual([c.args for c in self.ctx.mouse.click.call_args_list],
                         [LAYOUTS[1].buy, (702, 278), LAYOUTS[1].buy])

    @patch(TASK + "monotonic", side_effect=range(20))
    def test_no_retry_if_demand_disappears_before_final_click(self, clock):
        self.build()
        self.task._interruptible_sleep = Mock()
        def read_price(roi):
            if self.ctx.mouse.click.call_count == 2:
                self.frame[255:286, 277:308] = 240
            return 118
        with patch(SHOP + "read_amount", side_effect=read_price):
            for _ in range(8):
                self.task._purchase(self.ctx, False)
        self.assertEqual([c.args for c in self.ctx.mouse.click.call_args_list],
                         [LAYOUTS[1].buy, (408, 278)])

    @patch(SHOP + "read_amount", return_value=118)
    def test_recognition_failures_never_trigger_unchecked_purchase(self, price):
        for index in (0, 1, 2):
            self.build(index)
            x, y = LAYOUTS[index].payable or LAYOUTS[index].grid[:2]
            self.frame[y-16:y+16, x-16:x+16] = 240
            for _ in range(4):
                self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_not_called()
        self.ctx.mouse.scroll.assert_not_called()
        price.assert_not_called()

    @patch(SHOP + "read_amount", return_value=12000)
    def test_disabled_payment_currency_and_ambiguous_stall_never_buy(self, price):
        self.task.limits["gold"] = 0
        for index in (0, 2):
            self.build(index, "silver")
            self.put("gold_coin", LAYOUTS[index].payable)
            self.task._purchase(self.ctx, False)
        self.build(selected=None)
        self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_not_called()
        self.assertEqual(self.ctx.log.call_count, 3)

    def test_parse_price_and_require_consensus(self):
        for s in ("1.500", "1,500", "1500"):
            self.assertEqual(parse_amount(s), 1500)
        for s in ("", "0", "15 000", "1.,500", "1.5", "0,118", "-1", "12,34", "11O", "118金"):
            self.assertIsNone(parse_amount(s))
        with patch(SHOP + "accounts.recognize_line", side_effect=[("118", .99), ("1180", .99)]):
            self.assertIsNone(read_amount(self.frame[:20, :90]))
        with patch(SHOP + "accounts.recognize_line", return_value=("118", .42)):
            self.assertIsNone(read_amount(self.frame[:20, :90]))

    def test_borderline_ocr_requires_two_confident_matching_reads(self):
        roi = self.frame[:28, :160]
        reads = [("10.000", .849), ("10,000", .967), ("10,000", .981)]
        with patch(SHOP + "accounts.recognize_line", side_effect=reads):
            self.assertEqual(read_amount(roi), 10000)
        for conflict in [[("100,000", .849), *reads[1:]], [*reads[:2], ("10,000", .82)]]:
            with patch(SHOP + "accounts.recognize_line", side_effect=conflict):
                self.assertIsNone(read_amount(roi))

    @patch(SHOP + "read_amount", side_effect=[100, 119, 119, 119, 119, 118, 118])
    def test_over_limit_during_recheck_blocks_until_price_is_allowed(self, price):
        self.build()
        for _ in range(4):
            self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_not_called()
        self.assertIn("超过单笔上限", self.ctx.log.call_args.args[0])
        self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[1].buy)

    def test_per_purchase_boundaries(self):
        for price, limit, ok in [(118, 118, True), (118, 117, False), (118, 0, False),
                                 (None, None, True), (None, 500, False), (100, -1, False),
                                 (10, True, False), (10, "100", False)]:
            self.assertEqual(not check_limit("gold", price, limit), ok)

    @patch(SHOP + "read_amount", return_value=119)
    def test_over_limit_warns_once_and_keeps_three_steps(self, price):
        self.build()
        with patch(TASK + "FreeClickTask._click_one_round", return_value=2) as original:
            for _ in range(4):
                self.assertEqual(self.task._click_one_round(self.ctx, [], {}, .85, .35, False), 2)
        self.assertEqual(original.call_count, 4)
        self.ctx.mouse.click.assert_not_called()
        self.ctx.log.assert_called_once()
        self.assertIn("119", self.ctx.log.call_args.args[0])

    @patch(SHOP + "read_amount", return_value=118)
    def test_dry_stop_independent_windows_and_close(self, price):
        self.build()
        self.task._purchase(self.ctx, True)
        self.ctx.mouse.click.assert_not_called()
        self.task._purchase(self.ctx, False)
        first = self.ctx.window
        self.ctx.window = object()
        self.task._purchase(self.ctx, False)
        self.ctx.window = first
        self.frame[:] = 0
        self.task._purchase(self.ctx, False)
        self.task._purchase(self.ctx, False)
        self.build()
        self.task._purchase(self.ctx, False)
        self.assertEqual(self.ctx.mouse.click.call_count, 3)
        self.ctx.should_stop = lambda: True
        self.task._purchase(self.ctx, False)
        self.assertEqual(self.ctx.mouse.click.call_count, 3)

    @patch(SHOP + "read_amount", side_effect=[118, 119])
    def test_price_changed_before_click(self, price):
        self.build()
        self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_not_called()

    def scene_sequence(self, *frames):
        return patch(TASK + "win.grab_scene", side_effect=[
            ScaledScene((0, 0, *SIZE), img=frame) for frame in frames])

    @patch(SHOP + "read_amount", return_value=10000)
    def test_silver_shop_moves_one_pixel_before_click(self, price):
        self.build(0, "silver")
        shifted = np.roll(self.frame, 1, axis=0)
        with self.scene_sequence(self.frame, shifted):
            self.task._purchase(self.ctx, False)
        x, y = LAYOUTS[0].buy
        self.ctx.mouse.click.assert_called_once_with(x, y+1)

    @patch(SHOP + "read_amount", return_value=10000)
    def test_transient_missing_button_recovers_without_using_retry(self, price):
        self.build(0, "silver")
        partial = self.frame.copy()
        partial[625:673, 730:870] = 0
        with self.scene_sequence(self.frame, partial, self.frame, self.frame):
            self.task._purchase(self.ctx, False)
            self.ctx.mouse.click.assert_not_called()
            self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[0].buy)
        self.assertEqual(next(iter(self.task.visits.values())).attempts, 1)

    @patch(SHOP + "read_amount", side_effect=[10000, None])
    def test_unlimited_silver_does_not_depend_on_second_ocr(self, price):
        self.build(0, "silver")
        self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[0].buy)

    @patch(SHOP + "read_amount", side_effect=[118, None, 118, 118])
    def test_limited_amount_requires_fresh_pair_after_unreadable_frame(self, price):
        self.build()
        self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_not_called()
        self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[1].buy)

    @patch(SHOP + "read_amount", return_value=118)
    def test_changed_currency_does_not_use_old_approval(self, price):
        self.build()
        original = self.frame.copy()
        self.build(currency="silver")
        with self.scene_sequence(original, self.frame):
            self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_not_called()

    @patch(SHOP + "read_amount", return_value=118)
    def test_same_stall_price_needs_no_name_or_listing_match(self, price):
        self.build(count=2)
        original = self.frame.copy()
        self.build(count=2, selected=1)
        with self.scene_sequence(original, self.frame), patch(TASK + "same_name") as compare:
            self.task._purchase(self.ctx, False)
            compare.assert_not_called()
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[1].buy)

    @patch(SHOP + "read_amount", return_value=None)
    def test_unknown_price_only_allowed_for_unlimited(self, price):
        self.build()
        self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_not_called()
        self.build(2, "silver")
        self.ctx.window = object()
        self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[2].buy)

    @patch(TASK + "monotonic", side_effect=range(1, 30))
    @patch(SHOP + "read_amount", side_effect=lambda roi: int(roi[14, 16, 0]))
    def test_retry_cheapest_once_after_three_seconds(self, price, clock):
        self.build(count=3)
        def choose(x, y):
            if (x, y) != LAYOUTS[1].buy:
                self.assertEqual((x, y), (408, 373))
                self.build(count=3, selected=2)
        self.ctx.mouse.click.side_effect = choose
        self.task._interruptible_sleep = Mock()
        for _ in range(3):
            self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_called_once_with(*LAYOUTS[1].buy)
        for _ in range(9):
            self.task._purchase(self.ctx, False)
        self.assertEqual([c.args for c in self.ctx.mouse.click.call_args_list],
                         [LAYOUTS[1].buy, (408, 373), LAYOUTS[1].buy])

    def test_builtin_steps_are_independent(self):
        cfg = copy.deepcopy(config.DEFAULT_CONFIG)
        cfg["tasks"]["freeclick"]["items"] = [{"name": "其他清单"}]
        self.assertIs(get_task("experience"), ExperienceTask)
        items = self.task.selected_items(cfg["tasks"]["experience"])
        self.assertEqual([it["name"] for it in items], ["开始战斗", "经验任务链", "上交"])
        self.ctx.task_cfg = lambda name: cfg["tasks"][name]
        self.ctx.select_windows = lambda: [self.ctx.window]
        self.assertEqual(self.task.preflight(self.ctx), (True, []))
