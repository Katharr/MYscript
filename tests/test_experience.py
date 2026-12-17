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
            if index == 0:
                self.put("silver_cost", (327, 632))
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
                self.assertEqual(shop.cards[0].currency, coin)
                self.assertEqual(shop.payable, LAYOUTS[index].payable)

    @patch(SHOP + "read_amount", return_value=55)
    def test_demand_ribbon_survives_different_product_art(self, price):
        self.task.limits["gold"] = 300
        self.build()
        # 只换斜角标右下方的商品底图，保留需求文字、选中态和金币图标。
        badge = self.frame[255:286, 277:308]
        badge[np.indices(badge.shape[:2]).sum(axis=0) >= 40] = (45, 75, 32)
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

    def test_plain_red_corner_without_demand_text_is_not_a_product(self):
        self.build()
        badge = self.frame[255:286, 277:308]
        diagonal = np.indices(badge.shape[:2]).sum(axis=0)
        badge[(diagonal >= 13) & (diagonal < 40)] = (25, 45, 235)
        self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_not_called()

    def test_unverified_quantity_wrong_coin_or_no_selection_never_buy(self):
        self.build(2, "silver")
        self.frame[425:455, 763:816] = 255
        self.task._purchase(self.ctx, False)
        self.build(0, "gold")
        self.ctx.window = object()
        self.put("silver_coin", LAYOUTS[0].payable)
        self.task._purchase(self.ctx, False)
        self.build(selected=None)
        self.ctx.window = object()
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

    @patch(SHOP + "read_amount", side_effect=[100, 119])
    def test_over_limit_during_recheck_stays_blocked(self, price):
        self.build()
        for _ in range(4):
            self.task._purchase(self.ctx, False)
        self.ctx.mouse.click.assert_not_called()
        self.ctx.log.assert_called_once()
        self.assertIn("超过单笔上限", self.ctx.log.call_args.args[0])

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
    def test_changed_selection_or_currency_does_not_use_old_approval(self, price):
        self.build(count=2)
        original = self.frame.copy()
        for options in (dict(count=2, selected=1), dict(currency="silver")):
            self.ctx.window = object()
            self.build(**options)
            with self.scene_sequence(original, self.frame):
                self.task._purchase(self.ctx, False)
            self.ctx.mouse.click.assert_not_called()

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
