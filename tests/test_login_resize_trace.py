"""回放新窗口初始布局与标签外壳回弹；不接触真实窗口。"""
import copy
import unittest
from unittest import mock

from mhxy.core import launcher, window
from mhxy.core.config import DEFAULT_CONFIG
from mhxy.tasks.launch_login import LaunchLoginTask


class ResizeTrace(unittest.TestCase):
    def setUp(self):
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        self.tc = cfg["tasks"]["launch_login"]
        self.tc["dry_run"] = False
        self.tc["loop"].update(switch_wait_min_sec=0, switch_wait_max_sec=0)
        self.ctx = mock.Mock(cfg=cfg)
        self.ctx.task_cfg.return_value = self.tc
        self.ctx.should_stop.return_value = False
        self.task = LaunchLoginTask()
        self.target = [952, 771]

    def test_one(self):
        self.replay(1)

    def test_three(self):
        self.replay(3)

    def replay(self, count):
        self.ctx.cfg["account_launch"]["profiles"] = [{"enabled": True} for _ in range(count)]
        wins = []
        now = 0

        class Game:
            def __init__(self):
                self._win = mock.Mock(_hWnd=len(wins) + 1)
                self.ready = now + 0.25
                self.sizes = [[1372, 1111]]
                self.activate = mock.Mock(return_value=True)
                self.move_to_corner = mock.Mock()

            def rect(self):
                # 客户端在窗口创建后完成自身布局，覆盖提前设置的尺寸。
                if self.ready and now >= self.ready:
                    self.ready = None
                    self.sizes.append([1440, 1166])
                return [0, 0, *self.sizes[-1]]

            def resize_to(self, width, height):
                self.sizes.append([width, height])
                return True

        def click(ctx, win, tpl, threshold, action):
            if action == "点击开始游戏":
                wins.append(Game())
            else:
                self.assertEqual(win.rect()[2:], self.target)
            return True

        def sleep(ctx, seconds):
            nonlocal now
            now += seconds

        with (mock.patch.object(launcher, "launch", return_value=(True, "")),
              mock.patch.object(self.task, "_wait_new_window"),
              mock.patch.object(self.task, "_interruptible_sleep", side_effect=sleep),
              mock.patch.object(self.task, "_click_template", side_effect=click),
              mock.patch.object(self.task, "_click_roster_role", return_value=True),
              mock.patch.object(self.task, "_verify_game_identity"),
              mock.patch("mhxy.tasks.launch_login.calib_profiles.active_size", return_value=self.target),
              mock.patch.object(window, "locate_all", side_effect=lambda *a, **kw: list(wins))):
            result = self.task.run(self.ctx)
        self.assertEqual([w.sizes for w in wins], [[[1372, 1111], [1440, 1166], self.target]] * count)
        self.assertEqual(result, "completed")
        for win in wins:
            win.move_to_corner.assert_called_once()

    def test_tab_shell_does_not_probe_programmatic_resize_before_drag(self):
        native = mock.Mock(_hWnd=123, isMinimized=False)
        win = window.GameWindow("测试").bind(native)
        widths = [1440]

        def resize(w, h):
            widths.append(w)
            return True

        def redraw(_seconds):
            widths.append(1440)  # 标签外壳拒绝程序设置的新宽度

        native.resizeTo.side_effect = resize
        with (mock.patch.object(window, "_proc_basename", return_value="mytabctrl_x64r.exe"),
              mock.patch.object(window.time, "sleep", side_effect=redraw),
              mock.patch.object(win, "rect", side_effect=lambda: [0, 0, widths[-1], 771]),
              mock.patch.object(win, "_drag_resize", side_effect=resize)):
            self.assertTrue(win.resize_to(*self.target))
        self.assertEqual(widths, [1440, 952])

    def test_ordinary_window_keeps_native_resize_and_skips_second_request(self):
        native = mock.Mock(_hWnd=123, isMinimized=False)
        win = window.GameWindow("测试").bind(native)
        with (mock.patch.object(window, "_proc_basename", return_value="mygame_x64r.exe"),
              mock.patch.object(window.time, "sleep"),
              mock.patch.object(win, "rect", side_effect=[[0, 0, 1440, 1166], [0, 0, 952, 771],
                                                        [0, 0, 954, 770]]),
              mock.patch.object(win, "_drag_resize") as drag):
            self.assertTrue(win.resize_to(*self.target))
            self.assertTrue(win.resize_to(*self.target))
        native.resizeTo.assert_called_once_with(*self.target)
        drag.assert_not_called()

    def test_finish_leaves_matching_window_untouched(self):
        win = mock.Mock()
        win.rect.return_value = [0, 0, 954, 770]
        with (mock.patch.object(window, "locate_all", return_value=[win]),
              mock.patch("mhxy.tasks.launch_login.calib_profiles.active_size", return_value=self.target)):
            self.task._finish_windows(self.ctx, {"place_corner": False}, [])
        win.resize_to.assert_not_called()
        win.activate.assert_not_called()

    def test_unstable_or_stopped_window_is_not_resized(self):
        for stopped in (True, False):
            with self.subTest(stopped=stopped):
                win = mock.Mock()
                win.rect.side_effect = lambda: [0, 0, 1200 + win.rect.call_count, 900]
                with mock.patch.object(self.task, "_interruptible_sleep") as sleep:
                    self.ctx.should_stop.side_effect = lambda: stopped and sleep.called
                    self.assertFalse(self.task._prepare_game_window(self.ctx, win, self.target))
                    self.assertEqual(sleep.call_count, 1 if stopped else 25)
                win.resize_to.assert_not_called()

    def test_shrink_does_not_treat_repeated_scale_factor_as_a_stall(self):
        for initial in ((1882, 1469), (1372, 1086), (1234, 983), (1226, 977)):
            with self.subTest(initial=initial):
                rect = [0, 0, *initial]
                native = mock.Mock(_hWnd=123, isMinimized=False)
                win = window.GameWindow("测试").bind(native)
                pressed = False
                moves = []

                def press(down):
                    nonlocal pressed
                    pressed = down

                def cursor(x, y):
                    if pressed:
                        width = x + win._GRIP_INSET
                        moves.append(width)
                        # 固定标题栏加等比内容区，变宽 4 像素时内容变高约 3 像素。
                        rect[2:] = [width, 57 + round(width * 0.75)]
                    return True

                with (mock.patch.object(window, "_user32") as desktop,
                      mock.patch.object(window, "_mouse_button", side_effect=press),
                      mock.patch.object(window.time, "sleep"),
                      mock.patch.object(win, "activate", return_value=True),
                      mock.patch.object(win, "rect", side_effect=lambda: rect.copy())):
                    desktop.GetSystemMetrics.side_effect = [0, 0, 2560, 1600]
                    desktop.SetCursorPos.side_effect = cursor
                    desktop.GetForegroundWindow.return_value = desktop.GetAncestor.return_value = 123
                    desktop.IsIconic.return_value = False
                    self.assertTrue(win._drag_resize(*self.target), (moves, rect[2:]))
                self.assertFalse(pressed)
                self.assertTrue(self.task._size_matches(rect, self.target))

    def test_partial_shrink_waits_and_retries_same_window_before_matching(self):
        game = mock.Mock()
        game._win._hWnd = 100
        rect = [0, 0, 1524, 1200]
        events = []
        progress = iter(((1234, 983), (952, 771)))

        def resize(w, h):
            rect[2:] = next(progress)
            events.append(tuple(rect[2:]))
            return rect[2:] == [w, h]

        def click(ctx, win, tpl, threshold, action):
            events.append(action)
            if win is game:
                self.ctx.should_stop.return_value = True
            return True

        game.rect.side_effect = lambda: rect.copy()
        game.resize_to.side_effect = resize
        self.ctx.cfg["account_launch"]["profiles"] = [{"enabled": True}]
        with (mock.patch.object(window, "foreground_evidence", return_value=True),
              mock.patch.object(launcher, "launch", return_value=(True, "")),
              mock.patch.object(self.task, "_wait_new_window"),
              mock.patch.object(self.task, "_existing_game_hwnds", return_value=set()),
              mock.patch.object(self.task, "_resolve_game_window", return_value=game),
              mock.patch.object(self.task, "_interruptible_sleep"),
              mock.patch.object(self.task, "_click_template", side_effect=click),
              mock.patch.object(self.task, "_finish_windows"),
              mock.patch("mhxy.tasks.launch_login.calib_profiles.active_size", return_value=self.target)):
            self.task.run(self.ctx)
        self.assertEqual(events, ["点击开始游戏", (1234, 983), (952, 771), "点击进入游戏"])

    def test_delayed_redraw_is_allowed_to_finish_without_another_drag(self):
        win = mock.Mock()
        win.rect.side_effect = [[0, 0, 1524, 1200]] + [
            [0, 0, 1234 - n * 10, 983 - n * 8] for n in range(20)
        ] + [[0, 0, 950, 770]] * 5
        win.resize_to.return_value = False
        with (mock.patch.object(self.task, "_interruptible_sleep"),
              mock.patch.object(window, "foreground_evidence", return_value=True)):
            self.assertTrue(self.task._restore_game_size(self.ctx, win, self.target))
        win.resize_to.assert_called_once()

    def test_resize_stops_on_no_progress_focus_loss_or_stop(self):
        for mode, attempts in (("stalled", 3), ("focus_lost", 1), ("stop", 1)):
            with self.subTest(mode=mode):
                win = mock.Mock()
                win.rect.return_value = [0, 0, 1226, 977]
                win.resize_to.return_value = False
                self.ctx.should_stop.side_effect = lambda: mode == "stop" and win.resize_to.called
                with (mock.patch.object(self.task, "_interruptible_sleep"),
                      mock.patch.object(window, "foreground_evidence", return_value=mode != "focus_lost")):
                    self.assertFalse(self.task._restore_game_size(self.ctx, win, self.target))
                self.assertEqual(win.resize_to.call_count, attempts)
