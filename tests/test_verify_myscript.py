"""仅使用隔离配置和模拟输入，不访问桌面。"""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from mhxy.core.config import DEFAULT_CONFIG
from tools import verify_myscript as verify
from tools.experience_evidence import check


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.cfg = deepcopy(DEFAULT_CONFIG)
        self.cfg["targets"]["selected_hwnds"] = [42]

    def test_never_promote_dry_run_or_change_limits(self):
        tc = self.cfg["tasks"]["experience"]
        for live, auto in [(True, False), (False, True), (False, False)]:
            tc.update(dry_run=not live, auto_afk=auto)
            with self.assertRaises(ValueError):
                verify.prepare(self.cfg, True)
        tc.update(dry_run=False, auto_afk=True, gold_limit=123)
        self.assertEqual(verify.prepare(self.cfg, False), 42)
        self.assertTrue(tc["dry_run"])
        self.assertEqual(tc["gold_limit"], 123)
        self.assertEqual(self.cfg["targets"]["window_handles"], [42])

    def test_no_index_fallback(self):
        for handles in (None, [], [1, 2], [False], [0], ["1"]):
            self.cfg["targets"]["selected_hwnds"] = handles
            with self.assertRaises(ValueError):
                verify.prepare(self.cfg, False)

    @patch.object(verify.emergency, "get_cursor", return_value=(11, 10))
    @patch.object(verify.emergency, "in_failsafe_corner")
    @patch.object(verify.emergency, "vk_down")
    def test_hotkey_and_corner(self, down, corner, cursor):
        corner.return_value = False
        down.side_effect = {0x11, 0x12, 0x7b}.__contains__
        self.assertTrue(verify.stop_requested(self.cfg))
        down.side_effect = lambda key: False
        self.assertFalse(verify.stop_requested(self.cfg))
        corner.return_value = True
        self.assertTrue(verify.stop_requested(self.cfg))

    @patch.object(verify, "owns_point", return_value=True)
    def test_live_only_search_actions_and_single_npc_click(self, owns):
        ctx = Mock(hotkeys={"afk": ["alt", "g"], "close_panel": ["esc"]})
        task = verify.VerificationTask(Mock(), True, (42, (0, 0, 950, 770)), 99)
        task.safe = Mock(return_value=True)
        task.last_frame = "1.png"
        actions = verify.GuardedActions(task, ctx)
        self.assertFalse(actions.click(10, 20))
        self.assertFalse(actions.send_hotkey(["alt", "g"]))
        ctx.mouse.click.assert_not_called()
        ctx.mouse.send_hotkey.assert_not_called()
        task.searches = {42: SimpleNamespace(phase="closing")}
        self.assertTrue(actions.send_hotkey(["esc"]))
        self.assertFalse(actions.click(10, 20))
        task.searches[42].phase = "opening"
        self.assertFalse(actions.click(10, 20))
        task.searches[42].map_point = (30, 40)
        self.assertFalse(actions.click(10, 20))
        owns.return_value = False
        self.assertFalse(actions.click(30, 40))
        owns.return_value = True
        self.assertTrue(actions.click(30, 40))
        ctx.mouse.click.reset_mock()
        task.searches[42].map_point = None
        task.live = False
        self.assertFalse(actions.click(10, 20))
        task.live = True
        task.safe.return_value = False
        self.assertFalse(actions.click(10, 20))
        task.safe.return_value = True
        task.dispatched = 0
        task.return_ring, task.return_point = 76, (30, 40)
        self.assertFalse(actions.click(10, 20))
        self.assertTrue(actions.click(30, 40))
        self.assertFalse(actions.click(30, 40))
        ctx.mouse.click.assert_called_once_with(30, 40)

    def test_need_two_consistent_frames_and_progress(self):
        quest = dict(ring=76, stage="寻物", item="金兰花", owned=0, needed=1,
                     target="瑶池西", minutes=14)
        frame = dict(file="1.png", quest=quest, location="瑶池西")
        other = dict(frame, location="瑶池东")
        for rows in ([frame], [frame, other], [frame, {}, frame]):
            self.assertTrue(check(rows, "arrival")["problems"])
        self.assertFalse(check([frame, frame], "arrival")["problems"])
        self.assertTrue(check([frame, frame], "progress")["problems"])
        later = dict(frame, quest=dict(quest, ring=77))
        self.assertFalse(check([frame, frame, later, later], "progress")["problems"])
        reset = dict(frame, quest=dict(quest, minutes=20))
        self.assertTrue(check([frame, reset], None)["problems"])

    def test_timeout_replay_requires_consecutive_complete_readings_and_no_npc(self):
        quest = dict(ring=141, stage="寻物", item="金兰花", owned=0, needed=1,
                     target="", minutes=None, timeout_point=[845, 263])
        frame = dict(file="1.png", quest=quest, location="瑶池西")
        self.assertFalse(check([frame, frame], "timeout")["problems"])
        for other in [dict(frame, builtin_chain=True), dict(frame, quest=dict(quest, owned=1)),
                      dict(frame, quest=dict(quest, timeout_point=None)), {}]:
            self.assertTrue(check([frame, other, frame], "timeout")["problems"])

    def test_handoff_needs_one_accepted_click_and_visible_submit(self):
        quest = dict(ring=76, stage="寻物", item="金兰花", owned=1, needed=1,
                     target="", minutes=None)
        npc = dict(file="a.png", quest=quest, builtin_chain=True)
        rows = [npc, dict(npc, file="b.png"), dict(file="c.png", submit=True)]
        records = [dict(kind="frame"), dict(kind="frame"),
                   dict(kind="attempt", action="click", frame="b.png"),
                   dict(kind="dispatch", action="click", accepted=True),
                   dict(kind="frame", reason="after")]
        self.assertFalse(check(rows, "handoff", records)["problems"])
        self.assertTrue(check(rows, "progress", records)["problems"])
        self.assertTrue(check(rows, "handoff", records + records[2:4])["problems"])
        self.assertTrue(check(rows, "handoff")["problems"])
        records[3]["accepted"] = False
        self.assertTrue(check(rows, "handoff", records)["problems"])
        records[3]["accepted"] = True
        rows[-1]["submit"] = False
        self.assertTrue(check(rows, "handoff", records)["problems"])
