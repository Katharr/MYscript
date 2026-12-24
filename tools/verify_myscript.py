"""Windows 真机验证。python -m tools.verify_myscript --help"""
import argparse
from contextlib import contextmanager
import ctypes
import ctypes.wintypes
import json
from pathlib import Path
import subprocess
import sys
import time

import cv2

from mhxy.core import accounts, config, emergency, vision, window as win, window_probe
from mhxy.core.context import TaskContext
from mhxy.core.runner import TaskRunner
from mhxy.qtui.shortcuts import FAILSAFE_CORNERS, _parse_stop_hotkey
from mhxy.tasks.experience import ExperienceTask
from mhxy.tasks.experience_scene import AFK_ICONS, main_visible, read_quest
from mhxy.tasks.experience_shop import SIZE, ShopReader
from tools.experience_evidence import Evidence, replay


@contextmanager
def exclusive():
    """同一 Windows 桌面只有一个光标。进程意外退出时系统也会关闭句柄。"""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel.CreateMutexW(None, False, "Local\\MYscript.Verify")
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    try:
        if error == 183:
            raise RuntimeError("另一个验证进程仍在运行")
        yield
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


def stop_requested(cfg):
    mods, key = _parse_stop_hotkey(cfg["hotkey_stop"])
    corner = cfg["failsafe_corner"]
    if key is None or corner not in FAILSAFE_CORNERS:
        raise ValueError("急停设置无效")
    cursor = emergency.get_cursor()
    if corner != "off" and None in cursor:
        raise RuntimeError("无法检查急停角落")
    return (all(emergency.vk_down(v) for v in [*mods, key])
            or emergency.in_failsafe_corner(*cursor, corner))


def gui_open():
    return any(v.title == "梦幻小助手" for v in win.gw.getAllWindows())


def revision():
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True,
                                       stderr=subprocess.DEVNULL, timeout=3).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def owns_point(hwnd, x, y):
    point = ctypes.wintypes.POINT(int(x), int(y))
    return win.toplevel_hwnd(win._user32.WindowFromPoint(point)) == hwnd


def prepare(cfg, live):
    targets = cfg["targets"]
    handles = targets.get("selected_hwnds")
    if not isinstance(handles, list) or len(handles) != 1 or type(handles[0]) is not int or handles[0] <= 0:
        raise ValueError("请在角色条明确选择一个测试窗口")
    if not cfg["window_title"] or not window_probe.parse_process_names(cfg["window_process"]):
        raise ValueError("缺少游戏标题或进程白名单")
    targets.update(window_handles=handles.copy(), multi=False)
    tc = cfg["tasks"]["experience"]
    if live and (tc.get("dry_run") is not False or tc.get("auto_afk") is not True):
        raise ValueError("实战要求原配置已启用经验链实战和超限挂机")
    tc["dry_run"] = not live
    return handles[0]


def target(cfg, live):
    configured_dry_run = cfg["tasks"]["experience"].get("dry_run", True)
    hwnd = prepare(cfg, live)
    ctx = TaskContext(cfg)
    wins = ctx.select_windows()
    if len(wins) != 1 or wins[0].hwnd() != hwnd or win._user32.IsIconic(hwnd):
        raise ValueError("选中窗口已失效或最小化，不改选其它窗口")
    window = wins[0]
    _, errors = ExperienceTask().preflight(ctx)
    errors += ShopReader().missing(AFK_ICONS)
    if errors:
        raise RuntimeError(" / ".join(errors))
    if stop_requested(cfg):
        raise RuntimeError("急停已触发")
    tc = ctx.task_cfg("experience")
    status = dict(hwnd=hwnd, rect=window.rect(), foreground=bool(win.foreground_evidence(window)),
                  admin=win.is_admin(), gui_open=gui_open(), hotkey=cfg["hotkey_stop"],
                  corner=cfg["failsafe_corner"], auto_afk=tc.get("auto_afk"),
                  timeout_buy=tc.get("timeout_buy") is True,
                  limits={k: tc[k + "_limit"] for k in ("gold", "silver")}, dry_run=tc["dry_run"],
                  configured_dry_run=configured_dry_run)
    if live and (status["gui_open"] or not status["admin"]):
        raise RuntimeError("实战需要独占桌面输入且与游戏同级权限，请关闭助手并使用管理员终端")
    return window, status


class GuardedActions:
    """只向已有 SessionMouse 转交超限寻物所需的动作。不暴露原始后端。"""
    def __init__(self, task, ctx):
        self.task, self.ctx, self.mouse = task, ctx, ctx.mouse

    def maybe_idle(self):
        return self.mouse.maybe_idle()

    def send_hotkey(self, keys):
        return self.perform("send_hotkey", keys)

    def click(self, x, y):
        return self.perform("click", x, y)

    def right_click(self, x, y):
        return self.perform("right_click", x, y)

    def perform(self, action, *args):
        task, ctx = self.task, self.ctx
        phase = task.phase()
        hotkeys = ctx.hotkeys
        allowed = (
            (action == "right_click" and phase == "closing") or
            (action == "click" and phase == "opening" and
             getattr(task.searches[task.identity[0]], "map_point", None) == args) or
            (action == "send_hotkey" and (
                (phase == "closing" and args[0] == hotkeys.get("close_panel")) or
                (phase in ("closing", "fallback") and args[0] == hotkeys.get("afk"))))
        )
        if task.return_ring:
            allowed = (action == "click" and task.return_point == args and not task.dispatched)
        if allowed and action in ("click", "right_click"):
            allowed = owns_point(task.identity[0], *args)
        task.proof.event("attempt", action=action, args=args, phase=phase, frame=task.last_frame)
        if not task.live or not allowed or not task.last_frame or not task.safe(ctx):
            task.finish(ctx, "输入被拦截：" + action)
            return False
        task.dispatched += 1
        ok = getattr(self.mouse, action)(*args)
        task.proof.event("dispatch", action=action, accepted=ok)
        if not ok:
            task.finish(ctx, "输入会话拒绝动作")
        task.after_action = True
        return ok


class VerificationTask(ExperienceTask):
    """运行原任务。实战仅从超限商店进入，在恢复常规循环之前停止。"""
    def __init__(self, proof, live, identity, deadline, return_ring=None):
        self.proof, self.live, self.identity, self.deadline = proof, live, identity, deadline
        self.reason = self.last_frame = None
        self.after_action = False
        self.next_sample = 0
        self.return_ring = return_ring
        self.candidate = self.return_point = None
        self.dispatched = 0

    def phase(self):
        search = (self.searches or {}).get(self.identity[0])
        return search.phase if search else "normal"

    def finish(self, ctx, reason):
        self.reason = self.reason or reason
        ctx.stop()

    def safe(self, ctx):
        if ctx.should_stop() or time.monotonic() >= self.deadline or stop_requested(ctx.cfg):
            return False
        if win.foreground_evidence(ctx.window) != self.identity:
            return False
        if self.live and (gui_open() or not ctx.select_windows()):
            return False
        return True

    def _prepare_window(self, wctx, multi):
        # 首次置前后不抢回焦点。仅在已处于前台时沿用原任务的激活和会话核验。
        if not self.safe(wctx) or not super()._prepare_window(wctx, multi):
            self.finish(wctx, "急停、超时或目标窗口变化")
            return False
        if not isinstance(wctx.mouse, GuardedActions):
            wctx.mouse = wctx.keyboard = GuardedActions(self, wctx)
        return True

    def _read(self, ctx, **kwargs):
        scene, shop = super()._read(ctx, **kwargs)
        if not scene or win.foreground_evidence(ctx.window) != self.identity:
            self.finish(ctx, "丢失目标画面")
            return None, None
        now = time.monotonic()
        if self.return_ring or self.after_action or now >= self.next_sample or (
                self.live and self.phase() != "watching"):
            reason = "after" if self.after_action else "sample"
            self.last_frame = self.proof.frame(scene.raw_image, reason, self.phase())
            self.after_action = False
            self.next_sample = now + (5 if self.phase() == "watching" else 2)
        return scene, shop

    def _return_once(self, ctx, items, regions, threshold, after_click, dry_run):
        # 已经返回 NPC 才能从此入口接手。绝不伪造 Search、报价或到达状态。
        scene, shop = self._read(ctx)
        if not scene or shop or ctx.should_stop():
            self.finish(ctx, "未确认 NPC 对话")
            return 0
        image = cv2.resize(scene.raw_image, SIZE)
        button = self._chain_button(ctx, scene, items, threshold)
        builtin = vision.match(image, self.reader.icons["chain"], .85)
        x, y, w, h = self.identity[1]
        quest = read_quest(image) if main_visible(image, self.reader.icons) else None
        if (not button or not quest or quest.ring != self.return_ring or quest.stage != "寻物"
                or quest.owned != quest.needed or not quest.item
                or not builtin or abs((button[0] - x) * SIZE[0] / w - builtin[0]) > 12
                or abs((button[1] - y) * SIZE[1] / h - builtin[1]) > 12):
            self.finish(ctx, "未确认指定环、物品已齐和经验任务链按钮")
            return 0
        candidate = (button, quest)
        self.proof.event("npc", ring=quest.ring, item=quest.item, owned=quest.owned,
                         needed=quest.needed, button=button)
        if self.candidate is None:
            self.candidate = candidate
            return 0
        if candidate != self.candidate:
            self.finish(ctx, "NPC 画面不稳定")
            return 0
        # OCR 期间画面可能变化。用最新截图再次核验同一按钮。
        latest, shop = self._read(ctx)
        if not latest or shop or self._chain_button(ctx, latest, items, threshold) != button:
            self.finish(ctx, "点击前按钮变化")
            return 0
        if dry_run:
            self.finish(ctx, "返回演练通过")
            return 0
        self.return_point = button
        if not ctx.mouse.click(*button):
            return 0
        self._interruptible_sleep(ctx, 1.2)
        if ctx.should_stop():
            return 1
        after, shop = self._read(ctx)
        if not after or shop or self._chain_button(ctx, after, items, threshold):
            self.finish(ctx, "点击后未确认菜单关闭")
        else:
            self.finish(ctx, "NPC 菜单关闭")
        return 1

    def _click_one_round(self, ctx, *args):
        if self.return_ring:
            return self._return_once(ctx, *args)
        before = self.phase()
        hits = super()._click_one_round(ctx, *args)
        after = self.phase()
        if before != after:
            self.proof.event("phase", previous=before, current=after)
        if self.live and after in ("normal", "pending"):
            if before == "normal":
                self.finish(ctx, "未确认超限商店，不能进入寻物")
            else:
                self.finish(ctx, "任务推进" if after == "normal" else "寻物待处理")
        return hits


class RecordedRunner(TaskRunner):
    def _log(self, msg, level="info"):
        super()._log(msg, level)
        self.task.proof.event("log", level=level, message=msg)


def drive(cfg, proof, args):
    window, status = target(cfg, args.live)
    proof.event("target", **status, return_ring=args.return_ring)
    if args.live and args.hwnd != status["hwnd"]:
        raise RuntimeError("实战必须通过 --hwnd 指定已选中的同一窗口")
    if not status["foreground"] and (not args.focus or not window.activate()):
        raise RuntimeError("目标不在前台，可用 --focus 置前一次")
    identity = win.foreground_evidence(window)
    if not identity or identity != (status["hwnd"], tuple(status["rect"])):
        raise RuntimeError("目标或尺寸变化")
    deadline = time.monotonic() + args.seconds
    task = VerificationTask(proof, args.live, identity, deadline, args.return_ring)
    runner = RecordedRunner(task, cfg)
    reason = ""
    try:
        ok, problems = runner.start()
        if not ok:
            raise RuntimeError(" / ".join(problems))
        while runner.is_running():
            if stop_requested(cfg):
                reason = "急停"
                break
            if win.foreground_evidence(window) != identity:
                reason = "窗口失焦或移动"
                break
            if time.monotonic() >= deadline:
                reason = "实战观察超时" if args.live else ""
                break
            runner.thread.join(.04)
    finally:
        runner.stop()
        if runner.thread and runner.thread.ident:
            runner.thread.join()
        proof.event("stopped", outcome=runner.outcome, reason=task.reason or reason,
                    thread_alive=runner.is_running())
    problems = []
    if runner.outcome != "stopped" or not proof.count:
        problems.append("任务异常或没有有效截图")
    if reason or (task.reason and task.reason not in ("任务推进", "NPC 菜单关闭", "返回演练通过")):
        problems.append(task.reason or reason)
    if args.return_ring and not task.reason:
        problems.append("未完成返回核验")
    return dict(frames=proof.count, reason=task.reason or reason, dispatched=task.dispatched,
                problems=problems)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="只读检查，不置前")
    run = commands.add_parser("run", help="有时限的经验链演练")
    run.add_argument("--focus", action="store_true", help="允许置前一次")
    run.add_argument("--live", action="store_true", help="仅限已开启实战的超限寻物，禁止购买")
    run.add_argument("--hwnd", type=int, help="实战复核窗口句柄")
    run.add_argument("--return-ring", type=int, help="从指定环的 NPC 菜单接手，最多点击一次")
    run.add_argument("--seconds", type=int, default=15)
    play = commands.add_parser("replay", help="离线重读目录中的原图")
    play.add_argument("source", type=Path)
    play.add_argument("--expect", choices=["quote", "quest", "arrival", "timeout", "npc", "handoff", "progress"])
    args = parser.parse_args()
    if args.command == "run" and not 1 <= args.seconds <= 1250:
        parser.error("时限必须在 1 到 1250 秒之间")
    if args.command == "run" and args.return_ring is not None and not 1 <= args.return_ring <= 200:
        parser.error("环数必须在 1 到 200 之间")
    proof = None if args.command == "doctor" else Evidence(args.command)
    try:
        if accounts._get_ocr_engine() is None:
            raise RuntimeError(accounts.ocr_status())
        version = dict(python=sys.version.split()[0], ocr=accounts.ocr_status(), revision=revision())
        if proof:
            proof.event("build", **version)
        if args.command == "replay":
            result = replay(args.source, proof, args.expect)
        else:
            win.set_dpi_aware()
            cfg = config.load_config()
            with exclusive():
                if args.command == "doctor":
                    _, result = target(cfg, False)
                    result.update(version)
                else:
                    result = drive(cfg, proof, args)
    except (Exception, KeyboardInterrupt) as exc:
        result = dict(problems=[f"{type(exc).__name__}: {exc}"])
    if proof:
        proof.event("result", **result)
    print(json.dumps(result, ensure_ascii=False))
    return 2 if result.get("problems") else 0


if __name__ == "__main__":
    sys.exit(main())
