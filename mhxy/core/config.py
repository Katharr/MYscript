# -*- coding: utf-8 -*-
"""
配置读写。config.json 用 tasks.<任务名>.* 命名空间存放各任务自己的配置，
顶层只放跨任务共享项（窗口、输入后端、拟人化参数）。这样以后加新任务不会互相干扰。
"""

import os
import sys
import json
import copy
import time
import shutil
from pathlib import Path

# 数据根目录：config.json / templates / captures 都存这里。
#   - 源码运行：= 项目根（本文件向上三级 mhxy/core/config.py -> 项目根）。
#   - 打包成 exe（PyInstaller，sys.frozen=True）：= exe 所在目录。
#     绝不能用 __file__——onefile 模式下它在临时解压目录 %TEMP%\_MEIxxxx，
#     退出即清空，标定的配置和模板会全部丢失。改用 sys.executable 的所在目录，
#     于是配置/模板/截图都生成在 exe 同级，持久且集中在一个文件夹。
if getattr(sys, "frozen", False):
    DATA_ROOT = Path(sys.executable).resolve().parent
else:
    DATA_ROOT = Path(__file__).resolve().parents[2]

PROJECT_ROOT = DATA_ROOT          # 兼容别名：vision.py / gui/app.py 仍按此拼相对路径
CONFIG_PATH = DATA_ROOT / "config.json"
# 世代快照目录：每写一次盘就留一份带时间戳的旧版（内容不变则跳过），
# 出事故时能退到任意一个历史点。⚠ 别再退回「只留一份 .bak」——单份备份会被
# 「第一次写坏、第二次再写」的连环覆盖挤掉，那正是标定被抹光后无处可恢复的成因。
CONFIG_BACKUP_DIR = DATA_ROOT / "config_backups"
BACKUP_KEEP = 60                     # 世代快照保留份数（每份约 20KB）
TEMPLATES_DIR = DATA_ROOT / "templates"
CAPTURES_DIR = DATA_ROOT / "captures"


DEFAULT_CONFIG = {
    # ---- 跨任务共享 ----
    "window_title": "梦幻西游",          # 游戏窗口标题关键字（模糊匹配）
    "window_process": "MyTabCtrl_x64r.exe,MyGame_x64r.exe",
                                         # 只认这些进程的窗口：标题会和终端/编辑器等撞，进程名才稳
                                         #   （类名是随机串无法白名单）。多个用逗号分隔；空串=退回纯标题匹配。
                                         #   2026-09 更新后可见窗口改由标签外壳 MyTabCtrl_x64r.exe 持有，
                                         #   MyGame_x64r.exe 只剩隐藏渲染窗口，两个都认以兼容新旧客户端。
                                         #   客户端 exe 再改名就改这里。见 core/window.set_game_process。
    "input_backend": "sendinput",        # sendinput(底层+拟人化, 推荐) / pyautogui / pydirectinput
    "game_dir": "",                      # 游戏安装目录（读角色名用；只读，不写游戏任何文件）。
                                         #   留空=自动从游戏窗口的进程 exe 路径反推，一般不用填。
                                         #   界面上「号1/号2」显示成真实角色名就是靠它下面的 LocalData。
                                         #   见 core/accounts 模块头（为什么只能从文件读、怎么对上窗口）。
    "window_offset": [0, 0],             # 整体点击偏移修正 [dx, dy]
    "hotkey_stop": "ctrl+alt+F12",       # 全局【急停】组合键：游戏前台也能按，按一下立刻停止一切正在跑的任务
                                         #   （鼠标被脚本拉着失控时随时叫停）。设置里可改修饰键(Ctrl/Alt/Shift)+主键。
    "failsafe_corner": "top_right",      # 失控急停：任务运行时把鼠标甩到屏幕哪个角即停（独立于鼠标后端，始终生效）。
                                         #   top_right/top_left/bottom_right/bottom_left/off(关闭)。设置里可改。
    "appearance": "light",               # 界面外观：light(白天) / dark(夜间)，设置页可切换

    # ---- 一键启动 / 登录（只保存本机启动器路径和目标角色，不保存账号密码/Cookie/Token）----
    "account_launch": {
        "launcher_path": "",            # 浏览…选择的启动器 EXE / LNK；自动检测只填候选，不静默覆盖
        "launcher_args": [],             # 可选启动参数
        "profiles": []                   # [{id,label,enabled,expected_role_id,expected_role_name}]
    },

    # ---- 悬浮日志窗（通用页「收起为悬浮日志窗」；纯界面偏好，跨任务共享）----
    "float_log": {
        "geometry": "",                  # 上次收起时的窗口位置+尺寸 "宽x高+x+y"；空/非法=默认落屏幕右上角
        "topmost": True                  # true=固定在前台（游戏窗口切到前台也不会被盖住，默认开）
    },

    # ---- 目标窗口选择（基础特性，跨任务共享）----
    #   所有任务都基于它确定「操作哪个号」：勾 1 个窗口=单开，勾多个=多开（轮流操作）。
    #   Qt 顶部是唯一选择入口；selected_hwnds 明确保存当前窗口集合（空=不选），
    #   captain_hwnd 是全局队长；window_handles 仅用于运行快照，缺目标不回退。
    #   以下序号字段兼容旧入口；Qt 按句柄同步派生 multi 和序号，不按窗口重排换号。
    "targets": {
        "multi": False,            # 【派生】True=多开(勾了多个号) / False=单开(只勾1个)；由窗口选择写入
        "single_index": 0,         # 单选/勾唯一的那个号的序号(左→右,从0起)；越界自动回退0
        "multi_indices": [],       # 勾选的序号列表；空=检测到的全部（勾满即存空）
        "max_windows": 3,          # 多开最多同时操作几个号(0=不限)
        "switch_delay_sec": 0.15,  # 号与号之间切换的停顿(秒,带抖动)，别太机械
        "base_size": None          # 【派生镜像字段】激活标定组的尺寸[w,h]，由 core/calib_profiles 统一同步写入
                                   #   （别手改；4 个任务跑的时候读它估窗口缩放，故字段与读取点一律不动）。
                                   #   None=尚未标定。真正的源是下面顶层的 calib_profiles。
    },

    # ---- 标定尺寸组（「胶囊组」）----
    #   一个「尺寸组」= 某一套标定图是在哪个游戏窗口尺寸下标定的。全局共用同一套模板图，
    #   只在各任务里用【指针】记录「这张图属于哪一组」（tasks.<task>.calib / templates_calib）。
    #   ⚠ 字段语义、读写入口、为什么 targets.base_size 只是镜像，见 core/calib_profiles.py 模块头（务必先读）。
    "calib_profiles": {
        "items": [],               # [{"id":1,"size":[w,h],"label":"①","at":"07-14 21:30"}]，最多 3 组
        "active": None             # 当前激活组 id；标定/切组都由 calib_profiles 维护
    },

    "humanize": {
        "speed": 2.0,             # 整体速度倍率：>1 更快(按比例缩短鼠标移动/按键的拟人化延迟)，<1 更慢更稳【标准抢货档】
        "snipe_speed": 5.0,       # 命中后「下单那一下」的额外速度倍率：只在抢的瞬间生效，越大越快越抢得到(也越不像人)【标准抢货档】
        "click_radius": 4,        # 落点随机半径(像素)
        "px_per_step": 12,        # 鼠标移动每步像素，越大步数越少→越快(但越不平滑)
        "interval_jitter": 0.4,   # 各种间隔的随机抖动比例
        "idle_chance": 0.0,       # 每轮“走神”停顿概率(抢货想快就调到 0)【标准抢货档：关闭走神】
        "idle_min_sec": 1.5,
        "idle_max_sec": 5.0
    },

    # ---- 游戏快捷键：脚本按「动作名」调用的语义映射（ctx.send_hotkey("open_bag")，键名列表）----
    #   ✅ 2026-06-22 已按用户提供的《时空》游戏内【快捷键预览截图】逐格核对/订正（图为权威来源）。
    #     ⚠ 之前那份文字情报有误：F8/O 实际是【未绑定】，活动其实是 Alt+C、聊天其实是 Alt+X。
    #     某项留空 [] 表示该入口没快捷键（个别任务会据此降级处理）。
    #     注：同一物理键在「功能页/战斗页」可能是不同功能，下面取的是【功能页(非战斗)】含义——
    #     脚本导航基本都在非战斗态发起。完整实测全表见顶层 game_hotkeys。
    "hotkeys": {
        "close_panel": ["esc"],          # 关闭面板/复位（Esc 游戏内未绑定，但通用关面板/退栈）
        "open_bag": ["alt", "e"],        # 包裹
        "open_task": ["alt", "y"],       # 任务（订正：旧种子 alt+q 错——时空 alt+q 是召唤灵/默认随机法术）
        "open_activity": ["alt", "c"],   # 活动（订正：实测 Alt+C；F8 其实未绑定，旧情报误把 F8 当活动）
        "open_character": ["alt", "w"],  # 人物
        "open_skill": ["alt", "s"],      # 技能（仅功能页；战斗页 alt+s 是默认法术）
        "open_summon": ["alt", "q"],     # 召唤灵（功能页）
        "open_team": ["alt", "t"],       # 队伍（功能页；战斗页 alt+t 是保护）
        "open_friend": ["alt", "f"],     # 好友
        "open_rank": ["alt", "r"],       # 排行（功能页；战斗页 alt+r 是召唤）
        "open_map": ["alt", "m"],        # 大地图
        "open_minimap": ["tab"],         # 小地图（功能页 Tab）
        "open_system": ["alt", "j"],     # 系统
        "open_mount": ["alt", "k"],      # 坐骑
        "open_guide": ["alt", "h"],      # 指引
        "open_shop": ["alt", "a"],       # 商城（功能页；战斗页 alt+a 是攻击）
        "open_welfare": ["alt", "d"],    # 福利（功能页；战斗页 alt+d 是防御）
        "open_strengthen": ["alt", "v"], # 强化
        "open_guild": ["alt", "b"],      # 帮派
        "open_home": ["alt", "n"],       # 家园
        "open_helper": ["alt", "z"],     # 助战（功能页；战斗页 alt+z 是特技）
        "open_chat": ["alt", "x"],       # 聊天（订正：实测 Alt+X；O 其实未绑定）
        "hide_ui": ["alt", "p"],         # 隐藏界面（功能页）
        "afk": ["alt", "g"],             # 挂机（功能页；战斗页 alt+g 是捕捉）
        "boss_key": ["alt", "l"],        # 老板键
        "pin_window": ["alt", "u"]       # 置顶客户端
    },

    # ---- 《时空》游戏内快捷键【实测全表】（用户 2026-06-22 截图核对，作为今后操控游戏的权威依据）----
    #   只读参考表：脚本实际调用走上面的语义 hotkeys，新增任务/战斗逻辑时来这查键位。
    #   只收录「已绑定」项（无绑定不列，故 F8/O/P/M(战斗) 等未绑定键不出现）。
    #   同一物理键在两页可能是不同功能，故分开记录；用 物理键 -> 功能 表示。
    "game_hotkeys": {
        "field": {                       # 功能页（非战斗）
            "f7": "横竖屏切换", "tab": "小地图",
            "alt+q": "召唤灵", "alt+w": "人物", "alt+e": "包裹", "alt+r": "排行",
            "alt+t": "队伍", "alt+y": "任务", "alt+u": "置顶客户端", "alt+p": "隐藏界面",
            "alt+a": "商城", "alt+s": "技能", "alt+d": "福利", "alt+f": "好友",
            "alt+g": "挂机", "alt+h": "指引", "alt+j": "系统", "alt+k": "坐骑", "alt+l": "老板键",
            "alt+z": "助战", "alt+x": "聊天", "alt+c": "活动", "alt+v": "强化",
            "alt+b": "帮派", "alt+n": "家园", "alt+m": "大地图"
        },
        "battle": {                      # 战斗页
            "f7": "横竖屏切换",
            "alt+q": "默认随机法术", "alt+w": "法术", "alt+e": "道具", "alt+r": "召唤",
            "alt+t": "保护", "alt+y": "任务", "alt+u": "置顶客户端",
            "alt+a": "攻击", "alt+s": "默认法术", "alt+d": "防御", "alt+f": "好友",
            "alt+g": "捕捉", "alt+h": "指引", "alt+j": "系统", "alt+k": "坐骑", "alt+l": "老板键",
            "alt+z": "特技", "alt+x": "聊天", "alt+c": "法宝", "alt+v": "强化",
            "alt+b": "帮派", "alt+n": "家园"
        }
    },

    # ---- 各任务独立配置 ----
    "tasks": {
        # 通用标定只保存共享资产；各活动通过 calibration 逐项解析，禁止把继承结果写回活动。
        "common": {
            "regions": {"scene": None, "activity_list": None},
            "templates": {
                "battle_indicator": None,
                "activity_join": None,
                "daily_activity": None,
                "dialog_confirm": None,
                "dialog_ok": None,
                "dialog_cancel": None,
            },
            "regions_calib": {},
            "templates_calib": {},
            "calibration_modes": {},
        },
        # ---- 活动页导航（所有活动入口共用，可选标定）----
        "activity": {
            "loop": {"match_threshold": 0.85, "after_click_wait_sec": 0.35},
            "regions": {},
            "templates": {"daily_activity": None},
        },

        # ---- 一键启动登录（启动器唯一：账号按队列严格串行，完成窗口角色核验后才启动下一个）----
        "launch_login": {
            "dry_run": True,             # 演练只识别当前已开窗口，不启动程序、不点击
            "place_corner": True,        # true=整批游戏窗口恢复尺寸后再摆到屏幕角落（见 corner_order）
            "launcher_size": None,       # 「开始游戏」模板标定时的启动器窗口尺寸 [w,h]
            "loop": {
                "match_threshold": 0.85,
                "launcher_timeout_sec": 120,
                "state_timeout_sec": 60,
                "recheck_previous_after_sec": 3.0,  # 进入某步后，多久才开始回查上一步
                "recheck_interval_sec": 2.5,        # 之后每隔多久再回查（用户拍板：反复回查本步+上一步）
                "recheck_max": 6,                   # 每步回查上一步的次数上限
                "switch_wait_min_sec": 2.0,      # 进入已登录首页后，点“切换”前先等的秒数（用户拍板 2~3 秒）
                "switch_wait_max_sec": 3.0,
                # 窗口归位（用户拍板顺序：左上→右上→右下→左下；多于 4 个号时循环）
                "corner_order": ["top_left", "top_right", "bottom_right", "bottom_left"],
                "corner_margin_px": 0,           # 距屏幕边缘留白
                "corner_settle_sec": 2.0,        # 点完角色后等多久再核验身份（等窗口稳定）
                # 按钮的「文字兜底」：模板连续认不出来多久后改用 OCR 认按钮文字，之后每隔多久试一次。
                # 启动器是远端网页（官方随时可能换外观），光靠模板会一夜失效，故留这条通道。
                "ocr_fallback_after_sec": 6.0,
                "ocr_fallback_interval_sec": 6.0
            },
            "regions": {},
            "templates": {
                "start_game": None,
                "enter_game": None,
                "switch_role": None,
                "existing_role": None
            }
        },

        "sniper": {
            "dry_run": True,
            "target_count": 1,           # 每个窗口独立购买额度；一次购买一件
            "loop": {
                "match_threshold": 0.85,
                "tick_interval_sec": 0.06,
                "shop_close_wait_sec": 0.25,
                "shelf_load_wait_sec": 0.6,
                "second_buy_load_wait_sec": 0.08,
                "second_buy_retry_interval_sec": 0.02,
                "second_buy_timeout_sec": 1.0,
                "purchase_timeout_sec": 3.0,
                "success_clear_timeout_sec": 5.0
            },
            "regions": {
                "listing": None,
                "purchase": None,
                "success": None
            },
            "templates": {
                "sniper_product": None,
                "sniper_buy": None,
                "sniper_buy_confirm": None,
                "sniper_interference_close": None,
                "sniper_success": None
            }
        },

        "experience": {
            "dry_run": True,
            "silver_limit": None,  # None 表示无上限，0 表示由玩家购买
            "gold_limit": 0,
            "auto_afk": False,
            "timeout_buy": False,
            "loop": {"match_threshold": 0.85, "after_click_wait_sec": 0.35,
                     "round_interval_sec": 0.8},
            "templates": {"exp_battle": None, "exp_chain": None, "exp_submit": None},
        },

        # ---- 自由点击（用户自己框一批截图当模板，按清单顺序循环识别、认到就点）----
        "freeclick": {
            "dry_run": True,             # true=演练：只识别 + 打日志，不点击（安全默认）
            "loop": {
                "match_threshold": 0.85,      # 模板匹配阈值
                "after_click_wait_sec": 0.35,  # 点完一项后的等待（带抖动），等画面反应再继续
                "round_interval_sec": 0.8      # 清单过完一整轮后的间隔（带抖动）
            },
            "regions": {
                "scene": None            # 识别区（相对游戏窗口 [x,y,w,h]）；留空=整窗检测（推荐）
            },
            "lists": [],                 # [{id, name, items}]；每份 items 的数组顺序 = 点击顺序
            "selected_list": None,        # 当前展开/运行的清单 id；旧版 items 会由 GUI 自动迁移
            "items": []                  # 兼容旧配置：首次进入自由点击页自动迁移到 lists
        },

        # ---- 刷副本·宝图（一次性两阶段状态机；游戏自带自动战斗全托管，脚本只导航+监控+关键点击）----
        "treasure_map": {
            "dry_run": True,             # true=演练：只识别+打日志，不发快捷键/不点关键操作/不真用图
            "skip_collect": False,       # true=已有宝图：跳过阶段A(开活动领宝图任务)，直接开背包挖包裹里的藏宝图
            "loop": {
                "time_limit_min": 30,        # 时间上限（分钟）安全网，0=不限；主终止是「背包挖空」
                "match_threshold": 0.85,     # 标志模板匹配阈值
                "battle_threshold": 0.80,    # 战斗小图标单独阈值，不降低道具识别要求
                "bag_open_timeout_sec": 5.0, # 发快捷键后等待背包固定标志出现
                "bag_close_timeout_sec": 2.0, # 关闭后确认界面消失，最多重试三次
                "bag_scan_batch_scrolls": 8, # 每次轮转预算；暂停续扫，不是整轮翻页上限
                "bag_scan_batch_sec": 3.0,
                "bag_scan_max_scrolls": 256, # 单轮完整扫描的独立安全上限（含回顶）
                "bag_scan_timeout_sec": 120.0,
                "bag_scroll_min_settle_sec": 0.16, # 先短等，再检测滚动画面落定
                "bag_scroll_settle_sec": 0.35, # 未变化时至少等够，避免旧帧误判到底
                "tick_interval_sec": 0.6,    # 每次「截图→判状态」的节拍（带抖动）
                "still_min_sec": 0.3,        # 帧差判静止：最短先等
                "still_wait_sec": 2.0,       # 帧差判静止：单次最长等/超时
                "still_diff": 8.0,           # 收集/挖宝判「人物静止」的整屏帧差阈值：低于此算静止。
                                             #   太小→待机动画/周围走动/特效让永远判不到静止→误超时；
                                             #   运行日志会实时打印真实帧差，照着设到静止<阈值<走动即可。
                "collect_idle_sec": 4.0,     # 收集阶段：人物连续静止这么久且非战斗非对话→判定收集完成
                "activity_timeout_sec": 30,  # 开活动→找到宝图入口的超时
                "dialog_timeout_sec": 30,    # 等 NPC 对话框出现的超时
                "collect_timeout_sec": 600,  # 整个收集阶段上限（自动战斗可能很久，给足）
                "dig_timeout_sec": 120,      # 单张挖宝（含战斗）超时
                "scroll_step": -3,           # 每次滚轮格数（负=向下翻）
                "scroll_max_tries": 8,       # 滑动找目标最多翻几屏，超了仍没找到→兜底
                "scroll_settle_sec": 0.35,   # 每滚一屏后等画面落定再重找的间隔（带抖动）。
                                             #   滚轮查找会在【同一个号】上一气呵成跑完（找到/翻完才轮转下个号），
                                             #   故这里要自等画面静止，别太小（否则截到滚动动画中途、漏识别）
                "scroll_reset_top": True,    # 翻找前先把列表滚到顶，保证向下扫一遍能覆盖整段(不漏上半截)
                "scroll_end_diff": 2.0,      # 滚一屏后该区域帧差<此值=列表滚不动了(到顶/到底)，据此判「整段翻完」；偏小更保守(动画/高亮时退回 max_tries)
                "scroll_reset_max": 20,      # 「滚到顶」最多上滚几屏的防死循环上限
                "activity_columns": 2,       # 活动列表每排几张卡片（限制从条目中心起的最大搜索跨度；
                                             #   不拿等分线猜卡片边界，见 core/list_row.py）
                "join_min_score": 0.7,       # 「参加」按钮的接受下限。参加是小字按钮，同一颗按钮因所在卡片底色/
                                             #   进度文字不同，分数会在 0.7~1.0 之间飘——故它【不照 match_threshold
                                             #   一刀切】，而是在「条目所在行的右侧」这条几何带里取【离条目最近】的那颗，
                                             #   只要 ≥ 本项就接受（认不出的那个号看日志里那行实得分再调它）。
                                             #   条目（卡片图标）本身仍照 match_threshold 卡，见 core/list_row.py。
                "join_reach_ratio": 12.0,    # 「参加」横向搜索范围：条目中心往右最多「条目模板宽 × 本值」
                                             #   （默认 12：同时受一个卡片跨度限制，避免本卡缺按钮时点到邻卡）。
                "join_band_ratio": 3.2,      # 「参加」纵向搜索带高 = 条目模板高 × 本值（罩住本卡、不探进上下邻卡）
                "max_stuck_recover": 3       # 连续卡死多少次就主动停
            },
            "regions": {                 # 相对游戏窗口 [x,y,w,h]，标定向导写入
                "scene": None,           # 主识别区（整窗或大半屏，所有 flag 都在这里找）
                "activity_list": None,   # 活动列表区域（滚轮在此找宝图任务条目）
                "bag_list": None         # 背包列表区域（滚轮在此找藏宝图）
            },
            "templates": {               # 状态标志模板路径（标定向导裁图写入，tm_ 前缀）
                "flag_treasure_entry": None, # 活动列表里「宝图任务」条目
                "flag_join": None,           # 「宝图任务」那一行右侧的「参加」按钮（按行匹配点它）
                "flag_tingting": None,       # 对话框「听听无妨」选项
                "flag_battle": None,         # 战斗界面独有标志（监控用，避免误判卡死）
                "flag_bag_open": None,       # 背包固定标志；空时复用整理背包的 sort_button
                "flag_next_map": None,       # 挖完弹出的「下一张使用」按钮
                "treasure_item": None        # 背包里藏宝图道具图标（双击用图靠它定位）
            }
        },

        # ---- 运镖（一次性循环押镖状态机；游戏自带自动寻路+自动战斗，脚本只导航+监控+关键点击）----
        "escort": {
            "dry_run": True,             # true=演练：只识别+打日志，不发快捷键/不点关键操作
            "loop": {
                "time_limit_min": 30,        # 时间上限（分钟）安全网，0=不限；主终止是「对话框不再弹出」
                "match_threshold": 0.85,     # 标志模板匹配阈值
                "tick_interval_sec": 0.5,    # 多开轮转节拍：所有号各推进一步后的间隔（带抖动）
                "max_escorts": 3,            # 押镖次数：做满即停（与「对话框不再弹出」互为保险）
                "done_idle_sec": 6.0,        # 已是最后一趟、「运镖中」标志消失且无新对话框，持续这么久→判定全部结束
                "dialog_timeout_sec": 60,    # 点「参加」后等首个「押送普通镖银」对话框的超时
                "confirm_timeout_sec": 10,   # 点「押送普通镖银」后等「确认」按钮的超时（超时容错继续）
                "escort_timeout_sec": 600,   # 单趟运镖（含自动战斗）超时，超了按本批结束处理
                "still_min_sec": 0.3,        # 帧差判静止：最短先等
                "still_wait_sec": 2.0,       # 帧差判静止：单次最长等/超时
                "scroll_step": -3,           # 每次滚轮格数（负=向下翻）
                "scroll_max_tries": 8,       # 滑动找「运镖」最多翻几屏
                "scroll_settle_sec": 0.35,   # 每滚一屏后等画面落定再重找的间隔（带抖动）；
                                             #   滚轮查找在同一个号上一气呵成跑完，故需自等画面静止
                "scroll_reset_top": True,    # 翻找前先把列表滚到顶，保证向下扫一遍能覆盖整段(不漏上半截)
                "scroll_end_diff": 2.0,      # 滚一屏后该区域帧差<此值=列表滚不动了(到顶/到底)，据此判「整段翻完」；偏小更保守(动画/高亮时退回 max_tries)
                "scroll_reset_max": 20,      # 「滚到顶」最多上滚几屏的防死循环上限
                "activity_columns": 2,       # 活动列表每排几张卡片（限制从条目中心起的最大搜索跨度；
                                             #   不拿等分线猜卡片边界，见 core/list_row.py）
                "join_min_score": 0.7,       # 「参加」按钮的接受下限。参加是小字按钮，同一颗按钮因所在卡片底色/
                                             #   进度文字不同，分数会在 0.7~1.0 之间飘——故它【不照 match_threshold
                                             #   一刀切】，而是在「条目所在行的右侧」这条几何带里取【离条目最近】的那颗，
                                             #   只要 ≥ 本项就接受（认不出的那个号看日志里那行实得分再调它）。
                                             #   条目（卡片图标）本身仍照 match_threshold 卡，见 core/list_row.py。
                "join_reach_ratio": 12.0,    # 「参加」横向搜索范围：条目中心往右最多「条目模板宽 × 本值」
                                             #   （默认 12：同时受一个卡片跨度限制，避免本卡缺按钮时点到邻卡）。
                "join_band_ratio": 3.2,      # 「参加」纵向搜索带高 = 条目模板高 × 本值（罩住本卡、不探进上下邻卡）
                "max_stuck_recover": 3       # 连续卡死多少次就主动停
            },
            "regions": {                 # 相对游戏窗口 [x,y,w,h]，标定向导写入
                "scene": None,           # 主识别区（整窗或大半屏，所有 flag 都在这里找）
                "activity_list": None    # 活动列表区域（滚轮在此找运镖条目）
            },
            "templates": {               # 状态标志模板路径（标定向导裁图写入，tm_ 前缀）
                "escort_entry": None,    # 活动列表里「运镖」条目
                "escort_join": None,     # 「运镖」那一行右侧的「参加」按钮（按行匹配点它）
                "escort_silver": None,   # 对话框「押送普通镖银」按钮
                "escort_confirm": None,  # 点押送后再弹出的「确认」按钮
                "escort_ongoing": None,  # 运镖途中常驻的「运镖中」标志（在=还在运镖、不停）
                "escort_battle": None    # 战斗界面独有标志（监控用，避免误判结束）
            }
        },

        # ---- 秘境降妖（一次性状态机；游戏自带自动战斗，脚本只导航+监控+关键点击）----
        "secret_realm": {
            "dry_run": True,             # true=演练：只识别+打日志，不发快捷键/不点关键操作
            "loop": {
                "time_limit_min": 45,        # 时间上限（分钟）安全网，0=不限；每轮主终止是 失败/离开 或 时长判超时。
                                             # ⚠ 必须 > battle_timeout_sec/60（单轮上限），否则多开时最后扛住的号永远等不到自己那轮自然结束就被总上限砍掉
                "match_threshold": 0.85,     # 标志模板匹配阈值
                "max_runs": 1,               # 每个号连跑几轮秘境（每轮=开活动→挑战→直到 失败/超时离开）
                "tick_interval_sec": 0.5,    # 多开轮转节拍：所有号各推进一步后的间隔（带抖动）
                "dialog_timeout_sec": 30,    # 点「参加」后等「秘境降妖」对话框出现的超时
                "dungeon_select_wait_sec": 6,  # 等「选择副本-进入」出现的短超时；没出现=本次无需选副本，跳过
                "step_timeout_sec": 20,      # 确定/继续挑战/挑战/离开 等每步按钮出现的超时（容错继续）
                "battle_timeout_sec": 1800,  # 单轮秘境「超时判定」时长：挂够这么久仍没结束就视为超时、点离开（按真实关卡时限调）
                "dungeon_enter_box": [0.0, 0.5, 0.55, 1.0],  # 「进入」按钮限定的左下角比例框 [x0,y0,x1,y1]（0~1）
                                             #   同款「进入」靠位置区分：只在 scene 这个左下角比例框里找
                "still_min_sec": 0.3,        # 帧差判静止：最短先等
                "still_wait_sec": 2.0,       # 帧差判静止：单次最长等/超时
                "scroll_step": -3,           # 每次滚轮格数（负=向下翻）
                "scroll_max_tries": 8,       # 滑动找卡片最多翻几屏
                "scroll_settle_sec": 0.35,   # 每滚一屏后等画面落定再重找的间隔（带抖动）；
                                             #   滚轮查找在同一个号上一气呵成跑完，故需自等画面静止
                "scroll_reset_top": True,    # 翻找前先把列表滚到顶，保证向下扫一遍能覆盖整段(不漏上半截)
                "scroll_end_diff": 2.0,      # 滚一屏后该区域帧差<此值=列表滚不动了(到顶/到底)，据此判「整段翻完」；偏小更保守(动画/高亮时退回 max_tries)
                "scroll_reset_max": 20,      # 「滚到顶」最多上滚几屏的防死循环上限
                "activity_columns": 2,       # 活动列表每排几张卡片（限制从条目中心起的最大搜索跨度；
                                             #   不拿等分线猜卡片边界，见 core/list_row.py）
                "join_min_score": 0.7,       # 「参加」按钮的接受下限。参加是小字按钮，同一颗按钮因所在卡片底色/
                                             #   进度文字不同，分数会在 0.7~1.0 之间飘——故它【不照 match_threshold
                                             #   一刀切】，而是在「条目所在行的右侧」这条几何带里取【离条目最近】的那颗，
                                             #   只要 ≥ 本项就接受（认不出的那个号看日志里那行实得分再调它）。
                                             #   条目（卡片图标）本身仍照 match_threshold 卡，见 core/list_row.py。
                "join_reach_ratio": 12.0,    # 「参加」横向搜索范围：条目中心往右最多「条目模板宽 × 本值」
                                             #   （默认 12：同时受一个卡片跨度限制，避免本卡缺按钮时点到邻卡）。
                "join_band_ratio": 3.2,      # 「参加」纵向搜索带高 = 条目模板高 × 本值（罩住本卡、不探进上下邻卡）
                "max_stuck_recover": 3       # 连续卡死多少次就主动停
            },
            "regions": {                 # 相对游戏窗口 [x,y,w,h]，标定向导写入
                "scene": None,           # 主识别区（整窗或大半屏，所有 flag 都在这里找）
                "activity_list": None    # 活动列表区域（滚轮在此找秘境降妖卡片）
            },
            "templates": {               # 状态标志模板路径（标定向导裁图写入，tm_ 前缀）
                "sr_entry": None,            # 活动列表里要点「参加」的那张卡片
                "sr_join": None,             # 那张卡片右侧的「参加」按钮（按行匹配点它）
                "sr_select": None,           # 对话框里「秘境降妖」选项
                "sr_dungeon_enter": None,    # 「选择副本」界面左下角的「进入」按钮（可选）
                "sr_confirm": None,          # 「确定」按钮
                "sr_continue": None,         # 「继续挑战」按钮
                "sr_challenge": None,        # 「挑战」按钮（点它开始自动战斗）
                "sr_enter_battle": None,     # 难度关卡的「进入战斗」按钮（监控期一出现就点）
                "sr_leave": None,            # 「离开」按钮（失败/超时/结束后点它退出秘境）
                "sr_fail": None,             # 「失败」标志（可选，判定该退出）
                "sr_battle": None            # 战斗界面独有标志（可选，仅日志诊断）
            }
        },

        # ---- 组队（全局共享资产；不是可运行任务，只存「组队」用到的标定+参数）----
        #   组队是跨窗口握手：队长建队→队员申请→队长接受→双方关窗。多个任务（刷副本/师门/帮派…）都会复用。
        #   故标定的模板/区域放这个共享命名空间 tasks.teaming，与具体任务解耦。
        #   「一键组队」（通用页）的角色参数也放这里：captain_index=谁当队长、dry_run=是否演练。
        #   Qt 从顶部全局队长同步各任务 captain_index，运行层保持旧索引接口。
        "teaming": {
            "dry_run": False,            # 一键组队默认直接组（不是只识别）——它是显式的手动动作
            "captain_index": 0,          # 一键组队：队长是所选多开窗口里的第几号（0 起），其余自动当队员
            "loop": {
                "match_threshold": 0.85,     # 标志模板匹配阈值
                "tick_interval_sec": 0.5,    # 多号轮转节拍：所有号各推进一步后的间隔（带抖动）
                "form_timeout_sec": 180,     # 组队整体超时（安全网）：到点仍没成形就降级结束
                "create_timeout_sec": 15,    # 队长等「创建队伍/申请」按钮出现的超时
                "accept_timeout_sec": 90,    # 队长等申请、点够人数的超时（每接受到一人会刷新计时）
                "find_leader_timeout_sec": 60,  # 队员在好友列表找队长ID的总超时
                "apply_timeout_sec": 15,     # 队员等「申请入队」按钮出现的超时
                "scroll_step": -3,           # 好友列表每次滚轮格数（负=向下翻）
                "scroll_max_tries": 10,      # 好友列表最多翻几屏找队长
                "scroll_settle_sec": 0.35,   # 每滚一屏后等画面落定再重找的间隔（带抖动）
                "scroll_reset_top": True,    # 翻找前先把列表滚到顶，保证向下扫一遍能覆盖整段(不漏上半截)
                "scroll_end_diff": 2.0,      # 滚一屏后该区域帧差<此值=列表滚不动了(到顶/到底)，据此判「整段翻完」；偏小更保守(动画/高亮时退回 max_tries)
                "scroll_reset_max": 20,      # 「滚到顶」最多上滚几屏的防死循环上限
                "arrow_band_w": 0,           # 找箭头的横向范围：从名字右边缘往右多宽；0=扫到该区域右缘(整行右半)
                "arrow_offset_x": 28,        # 箭头没匹配到时的兜底：点「名字右边缘 + 这么多像素」处
                "arrow_card_ratio": 2.0,     # 好友【卡片】高 ≈ 队长ID模板高的几倍（撑开找箭头的竖直带、覆盖整张卡片）
                "arrow_leader_pos": 0.4,     # 队长ID 在卡片内的纵向位置(从顶算占比，0.4=中上)；兜底点落到卡片纵向中心而非队长ID 的 Y
                "disband_timeout_sec": 60,   # 解散队伍整体超时（安全网）：到点仍没让所有号退完就结束
                "disband_quit_wait_sec": 3.0,# 退队状态确认等待（最少 3 秒）；未确认则重开面板，最多三次
                "max_stuck_recover": 3       # 连续卡死多少次就放弃该号
            },
            "regions": {                 # 相对游戏窗口 [x,y,w,h]，标定向导写入
                "team_panel": None,      # 队伍面板区（创建队伍/申请标签页/同意/退出队伍 都在这片找）
                "friend_list": None      # 好友列表区（滚轮在此翻找队长ID）
            },
            "templates": {               # 组队全局模板（标定向导裁图写入，tm_ 前缀）
                "team_create": None,         # 「创建队伍」按钮
                "team_apply": None,          # 「申请」标签页（点它切到队员入队申请列表）
                "team_accept": None,         # 「同意」按钮（切到申请页后，队员申请那行右侧，见即点）
                "team_apply_join": None,     # 队员点队长右侧箭头后弹出的「申请入队」按钮
                "friend_panel": None,        # 好友面板固定标题/页签：全号共享，用于关闭确认
                "team_arrow": None,          # 好友列表里队长ID右侧的箭头按钮（在命中右侧小范围内找，可选）
                "team_quit": None,           # 解散用：「退出队伍」按钮
                "leader_id": None            # 队长ID（队员据此在好友列表定位队长）。由 leader_history 维护：
                                             #   历史非空→恒指 templates/tm_leader_id.png，历史空→None
            },
            # 队长ID「当前+最近3历史」库（见 core/leader_history.py）。激活图永远是 tm_leader_id.png，
            #   切换=复制覆盖该文件；历史存 4 个固定槽 tm_leader_id_slot0..3.png，环形淘汰最旧。
            "leader_id_history": [],     # [{slot, label}, ...]，最新在前，最多4项（当前1+历史3）
            "leader_id_active": 0        # 指向 history 的下标（仅 UI 高亮；约定 history[active] 字节==激活图）
        },

        # ---- 整理背包（全局共享能力；像组队一样可单独一键运行，也可被任意流程穿插调用）----
        #   翻包裹找到用户标定的物品图，按各自动作逐个 使用/丢弃/出售。核心在 core.inventory.InventoryOrganizer。
        #   标定的区域/按钮模板/物品清单都放共享命名空间 tasks.organize_bag，与具体任务解耦。
        "organize_bag": {
            "dry_run": True,
            "auto_organize": False,              # true=「自动整理背包」：任何走多开轮转的任务流程(运镖/宝图/秘境/副本)
                                                 #   每轮检测一次背包满图标(bag_full_icon)，命中即自动整理一遍。
                                                 #   全局开关，通用页可勾。用整理背包自己的 dry_run 决定真整理/只识别。
            "loop": {
                "match_threshold": 0.85,
                "auto_check_interval_sec": 20,   # 自动整理：同一个号两次「检测背包满」之间的最小间隔(秒)，
                                                 #   避免每轮都截图匹配、也避免战斗/过场频繁打断
                "open_item_click": "left",       # 默认左键点物品；可显式选择 right/double
                                                 #   使用固定左键双击，丢弃/商会/摆摊出售固定左键，不看此项
                "step_wait_sec": 0.4,            # 出售/处理多步序列里两步之间的默认等待（如点「商会出售」后等出售窗弹出）
                "action_settle_sec": 0.4,        # 点物品后等操作菜单/面板出现
                "confirm_timeout_sec": 6,        # 等丢弃/出售确认弹窗的超时
                "organize_timeout_sec": 180,     # 总时长保护，在动作边界检查，仍会完成面板收尾
                "no_progress_max_tries": 3,      # 连续处理同一物品、画面却不变时停止
                "scroll_step": -3,
                "scroll_max_tries": 30,          # 仅限制翻页；处理物品和每屏一次局部回看不占预算
                "scroll_settle_sec": 0.35,
                "scroll_reset_top": True,
                "scroll_end_diff": 2.0,
                "scroll_reset_max": 20
            },
            "regions": {"bag_list": None},       # 背包列表区（留空=整窗检测）
            "templates": {
                # 「使用」=直接左键双击物品，无需任何按钮模板（见 core/inventory._ACTION_SPECS["use"]）。
                "discard_button": None,          # 「丢弃」按钮
                "more_button": None,             # 详情面板「更多」按钮（商会/摆摊出售前若有就点，展开更多选项；可不标）
                "shop_sell_button": None,        # 「商会出售」按钮
                "sell_full_button": None,        # 商会出售弹窗里把数量设满的「满」按钮
                "sell_confirm_button": None,     # 商会出售弹窗里最终确认的「出售」按钮
                "stall_sell_button": None,       # 「摆摊出售」按钮
                "stall_shelf_button": None,      # 摆摊出售的「本服上架」按钮
                "stall_full_notice": None,       # 摊位满后先处理其他物品，末尾仅再试一次摆摊
                "stall_notice_checkbox": None,   # 上架后可选提示：未勾选方框 +「7天不再提示」文字
                "stall_notice_confirm": None,    # 上架后提示框里的「确定」
                "sell_button": None,             # 旧·笼统「出售」单按钮（兼容旧配置；新建议用商会/摆摊出售）
                "confirm_button": None,          # 丢弃/旧出售的「确定」确认按钮
                "bag_full_icon": None            # 背包满时常驻屏幕上的「满」图标（自动整理靠它判背包满）
            },
            "items": []                          # [{name, template, action}]，action ∈ use/discard/shop_sell/stall_sell（兼容旧 sell）
                                                 # 物品图存 templates/ob_<name>.png
        },

        # ---- 刷副本（副本中枢：选一个已收录的副本来跑；副本本身的组队/流程都在该副本任务里）----
        #   本块只存中枢级选择；各副本的队长/演练实战/标定都在各副本自己的命名空间（如 tasks.taohaiqu）。
        #   "selected" = 当前选中的副本任务名（is_dungeon=True 的任务），刷副本页据此决定跑谁。
        "dungeon": {
            "selected": "taohaiqu"       # 默认选中蹈海去；以后收录更多副本后可在刷副本页下拉切换
        },

        # ---- 副本·蹈海去(50级)（先组队，再由队长跑整条剧情战斗流程，跑一遍即停）----
        #   组队的标定/参数走共享的 tasks.teaming；这里放本副本自己的角色参数(队长序号)+模板/区域+流程超时。
        "taohaiqu": {
            "dry_run": True,             # true=演练：不组队、不点，只识别副本+组队模板自检
            "skip_team": False,          # true=「已组队」：跳过组队握手，直接由队长跑副本流程
            "auto_disband": False,       # true=副本跑完后自动解散队伍（所有号退队）；用共享 teaming 的退队标定
            "captain_index": 0,          # 队长是「第几号」：所选多开窗口列表里的序号(0 起)；其余号自动当队员
            "loop": {
                "match_threshold": 0.85,     # 标志模板匹配阈值
                "npc_dialog_sec": 60,        # 点「参加」后等角色寻路到 NPC、弹出「选择副本」对话框的超时
                "step_timeout_sec": 30,      # 选副本/进入/马上传送/对话选项/小闹钟 等每步按钮出现的超时
                "daily_wait_sec": 1,         # 任务弹窗「日常」按钮的短等待：打开任务列表就有它，超这么久没检测到就直接点蹈海去任务
                "entry_skip_sec": 60,        # 「进入」后传送动画结束、首个「跳过剧情」出现的超时
                "battle_timeout_sec": 600,   # 单场战斗上限：挂够这么久仍没等到下一个「跳过剧情」就判超时中止(按真实关卡时长调)
                "enter_box": None,           # 蹈海去「进入」限定的比例框 [x0,y0,x1,y1](0~1)；None=整屏找。
                                             #   几个「进入」长得一样靠位置区分：点错就收窄到蹈海去那块(如 [0,0,1,0.5])
                "scroll_step": -3,           # 活动列表每次滚轮格数(负=向下翻)
                "scroll_max_tries": 8,       # 活动列表最多翻几屏找蹈海去卡片
                "scroll_settle_sec": 0.35,   # 每滚一屏后等画面落定再重找的间隔(带抖动)
                "scroll_reset_top": True,    # 翻找前先把列表滚到顶，保证向下扫一遍能覆盖整段(不漏上半截)
                "scroll_end_diff": 2.0,      # 滚一屏后该区域帧差<此值=列表滚不动了(到顶/到底)，据此判「整段翻完」；偏小更保守(动画/高亮时退回 max_tries)
                "scroll_reset_max": 20,      # 「滚到顶」最多上滚几屏的防死循环上限
                "activity_columns": 2,       # 活动列表每排几张卡片（限制从条目中心起的最大搜索跨度；
                                             #   不拿等分线猜卡片边界，见 core/list_row.py）
                "join_min_score": 0.7,       # 「参加」按钮的接受下限（小字按钮分数会飘，故不照 match_threshold 一刀切）
                "join_reach_ratio": 12.0,    # 「参加」横向搜索范围：条目中心往右最多「条目模板宽 × 本值」
                "join_band_ratio": 3.2       # 「参加」纵向搜索带高 = 条目模板高 × 本值（罩住本卡、不探进上下邻卡）
            },
            "regions": {                 # 相对游戏窗口 [x,y,w,h]，标定向导写入
                "scene": None,           # 主识别区(整窗或大半屏，所有 flag 都在这里找)
                "activity_list": None    # 活动列表区域(滚轮在此找蹈海去卡片)
            },
            "templates": {               # 副本标志模板路径(标定向导裁图写入，tm_thq_ 前缀)
                "thq_entry": None,           # 活动列表里「蹈海去」卡片
                "thq_join": None,            # 蹈海去卡片右侧的「参加」按钮
                "thq_select": None,          # 对话框「选择副本」按钮
                "thq_enter": None,           # 蹈海去下方的「进入」按钮(按位置区分)
                "thq_skip": None,            # 「跳过剧情动画」按钮(每场战斗前后都点，重现也用来判战斗结束)
                "thq_daily": None,           # 任务弹窗里的「日常」分类按钮(开任务弹窗后先点它才列出蹈海去任务)
                "thq_task": None,            # 任务列表里「蹈海去」任务条目(点「日常」后先点中它，传送才对应)
                "thq_teleport": None,        # 任务弹窗里的「马上传送」按钮
                "thq_opt1": None,            # 第1场对话「竖子尔敢！」
                "thq_opt2": None,            # 第2场对话「恕难从命」
                "thq_opt3": None,            # 第3场对话「与尔一战！」
                "thq_clock": None            # 结束「小闹钟」按钮
            }
        },

        # ---- 日常一条龙（只做串联：把下面 steps 里勾选的任务按顺序依次跑完）----
        #   完全沿用各子任务自身的流程/标定/演练实战/多开单开设置，本块只存「跑哪些、按什么顺序」。
        #   steps 是【有序】列表，每项 {task, enabled}；界面可勾选 + 上下调序。
        #   秒装备不在候选内（无限抢货、不会自己跑完，会卡死整条龙）。
        "daily": {
            "steps": [
                {"task": "treasure_map", "enabled": True},
                {"task": "escort", "enabled": True},
                {"task": "secret_realm", "enabled": True}
            ],
            "loop": {
                "time_limit_min": 0          # 整条龙的时间上限(分钟)安全网，0=不限；正常按各子任务自身条件跑完
            }
        }
    }
}


def _clone_json(obj):
    """快速克隆 JSON 结构（dict/list/tuple/标量），避免 copy.deepcopy 的重度开销。"""
    t = type(obj)
    if t is str or t is int or t is float or t is bool or obj is None:
        return obj
    if t is dict:
        return {k: _clone_json(v) for k, v in obj.items()}
    if t is list:
        return [_clone_json(v) for v in obj]
    if t is tuple:
        return tuple(_clone_json(v) for v in obj)
    return copy.deepcopy(obj)


def _deep_merge(base, new):
    """单遍合并 base 与 new 并返回完全隔离的新 dict；用于补全旧配置缺失字段。"""
    new = new or {}
    out = {}
    for k, v in base.items():
        if k in new:
            nv = new[k]
            if isinstance(v, dict) and isinstance(nv, dict):
                out[k] = _deep_merge(v, nv)
            else:
                out[k] = _clone_json(nv)
        else:
            out[k] = _clone_json(v)
    for k, nv in new.items():
        if k not in out:
            out[k] = _clone_json(nv)
    return out


# 零重库依赖的轻量只读任务元数据，供 UI 启动与状态栏避免加载 tasks/cv2/numpy。
DAILY_CHAINABLE = ("treasure_map", "escort", "secret_realm", "dungeon")
DEFAULT_DUNGEON_NAMES = ("taohaiqu",)
DEFAULT_TEAM_TASKS = frozenset({"dungeon", "taohaiqu", "teaming"})


def normalize_daily_steps(stored):
    """保留已存顺序与开关，过滤非法/重复项，缺项按 DAILY_CHAINABLE 补到末尾。"""
    steps, seen = [], set()
    for step in stored or []:
        if isinstance(step, dict) and step.get("task") in DAILY_CHAINABLE and step["task"] not in seen:
            steps.append({"task": step["task"], "enabled": bool(step.get("enabled", True))})
            seen.add(step["task"])
    steps.extend({"task": name, "enabled": True} for name in DAILY_CHAINABLE if name not in seen)
    return steps


def selected_dungeon_name(cfg):
    """读取副本中枢选中的副本名；不主动导入 mhxy.tasks，已加载时复用注册表。"""
    base_mod = sys.modules.get("mhxy.tasks.base")
    names = ()
    if base_mod is not None:
        dungeon_tasks = getattr(base_mod, "dungeon_tasks", None)
        if callable(dungeon_tasks):
            loaded = [c.name for c in dungeon_tasks()]
            if loaded:
                names = tuple(loaded)
    if not names:
        names = DEFAULT_DUNGEON_NAMES
    tasks_cfg = cfg.get("tasks") if isinstance(cfg, dict) else None
    dungeon_cfg = tasks_cfg.get("dungeon") if isinstance(tasks_cfg, dict) else None
    sel = dungeon_cfg.get("selected") if isinstance(dungeon_cfg, dict) else None
    if sel is None:
        sel = DEFAULT_CONFIG["tasks"].get("dungeon", {}).get("selected")
    return sel if sel in names else names[0]


def task_dry_run(cfg, task_name):
    """零深拷贝只读查询任务是否处于演练模式。"""
    tasks_cfg = cfg.get("tasks") if isinstance(cfg, dict) else None
    tc = tasks_cfg.get(task_name) if isinstance(tasks_cfg, dict) else None
    if isinstance(tc, dict) and "dry_run" in tc:
        return bool(tc["dry_run"])
    default_tc = DEFAULT_CONFIG["tasks"].get(task_name, {})
    return bool(default_tc.get("dry_run", True))


# ---------------------------------------------------------------------------
# 配置写盘护栏（开发侧约定，界面无感）
# ---------------------------------------------------------------------------
# 踩过两次的坑：某处把一个「残缺的 dict」写进了 config.json，此后界面上任何一次保存
# 都会走 load_config()、用默认值把缺失字段补全 —— 用户花很久标好的 regions/templates
# 全被抹成空，而旧实现只留一份 .bak，会被「第一次写坏、第二次再写」连环挤掉，无处可恢复。
# 所以写盘只留 save_config 这一个出口，出口处做三件事：
#   ① 顶层键不齐 = 调用方传了残缺配置 → 拒；
#   ② 标定项比磁盘现版少一半以上 → 拒（挡住「补默认值把标定抹平」这条链）；
#   ③ 测试进程不许写真实 config.json → 拒（含 discover -s tests 这类绕过式跑法）。
# 拒绝时把待写内容留档到 config_backups/REJECTED-*.json 再抛异常，绝不静默丢弃。
# 通过后先留一份带时间戳的世代快照，再原子写。真要重置配置就传 force=True。
# ⚠ 恢复方式：把 config_backups/config-<时间戳>.json 复制回 config.json 即可（见 CLAUDE.md）。
_REAL_CONFIG_PATH = CONFIG_PATH          # 模块加载时的真实路径：测试进程不许写它
_CALIB_FIELDS = ("regions", "templates", "watchlist", "items", "leader_id_history")
_MIN_LOST = 8                            # 标定缩水判定：丢的项数至少这么多才可能算事故
_LOST_RATIO = 0.5                        # 且剩余不足原来的一半（绝对下限避免小配置误伤）


class ConfigWriteRejected(RuntimeError):
    """写盘被护栏拦下：这次写入会抹掉既有标定/档案，或调用方传了残缺配置。"""


def _calib_count(cfg):
    """数一份配置里的「用户产物」（标定区域、模板、清单）—— 这些是花时间标出来的。"""
    if not isinstance(cfg, dict):
        return 0
    count = 0
    for task in (cfg.get("tasks") or {}).values():
        if not isinstance(task, dict):
            continue
        for field in _CALIB_FIELDS:
            block = task.get(field)
            if isinstance(block, dict):
                count += sum(1 for value in block.values() if value)
            elif isinstance(block, list):
                count += sum(1 for value in block if value)
    return count


def _is_test_process():
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        return True
    name = os.path.basename(sys.argv[0] or "").lower()
    return any(token in name for token in ("test", "unittest", "pytest"))


def _stamp():
    """快照/留档文件名用的时间戳。带毫秒：同一秒内连写两次不会互相覆盖。"""
    return time.strftime("%Y%m%d-%H%M%S") + "-%03d" % (int(time.time() * 1000) % 1000)


def _reject_write(cfg, why):
    dest = None
    try:
        CONFIG_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        dest = CONFIG_BACKUP_DIR / ("REJECTED-%s.json" % _stamp())
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2, default=str)
    except (OSError, TypeError, ValueError):
        dest = None
    raise ConfigWriteRejected("%s（待写内容已留档：%s）" % (why, dest))


def _check_write(cfg, force, allow_shrink=False):
    if not isinstance(cfg, dict):
        _reject_write(cfg, "配置不是字典")
    if force:
        return
    if Path(CONFIG_PATH) == _REAL_CONFIG_PATH and _is_test_process():
        _reject_write(cfg, "测试进程试图写真实 config.json")
    missing = sorted(set(DEFAULT_CONFIG) - set(cfg))
    if missing:
        _reject_write(cfg, "配置残缺，缺顶层键：%s" % "、".join(missing))
    if allow_shrink:
        return
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            before = json.load(f)
    except (json.JSONDecodeError, OSError):
        return
    old, new = _calib_count(before), _calib_count(cfg)
    # 只补不夺的正常改动（改开关、加一件装备、删两个模板）一律放行：要「丢够 8 项」
    # 且「剩不到一半」才判为事故。真要把配置清空重来，用 force=True。
    if old - new >= _MIN_LOST and new < old * _LOST_RATIO:
        _reject_write(cfg, "这次写盘会把标定/模板从 %d 项砍到 %d 项" % (old, new))


def snapshot_config():
    """给当前 config.json 留一份带时间戳的世代快照；内容与最新一份相同则跳过。

    比单份 .bak 可靠：任何一次事故都能退到具体某个历史点。太旧的自动清掉。"""
    if not CONFIG_PATH.exists():
        return None
    try:
        CONFIG_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        current = CONFIG_PATH.read_bytes()
        snaps = sorted(CONFIG_BACKUP_DIR.glob("config-*.json"),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        if snaps and snaps[0].read_bytes() == current:
            return None
        dest = CONFIG_BACKUP_DIR / ("config-%s.json" % _stamp())
        dest.write_bytes(current)
        for old in snaps[BACKUP_KEEP - 1:]:
            try:
                old.unlink()
            except OSError:
                pass
        return dest
    except OSError:
        return None


def _normalize_sniper(cfg):
    """仅迁移秒装备：保留旧首个商品模板和有效点位，弃用导航/确认流程。"""
    tc = cfg.get("tasks", {}).get("sniper")
    if not isinstance(tc, dict):
        return cfg
    legacy_mode = "watchlist" in tc or "category_button" in tc.get("regions", {})
    legacy = tc.pop("watchlist", [])
    if legacy_mode:
        tc["dry_run"] = True
    templates = tc.setdefault("templates", {})
    if not templates.get("sniper_product") and legacy:
        templates["sniper_product"] = legacy[0].get("template")
    for key in ("category_button", "product_entry", "confirm_button", "refresh_button", "buy_button"):
        tc.setdefault("regions", {}).pop(key, None)
    for key in ("refresh_interval_sec", "shelf_load_min_sec", "after_buy_cooldown_sec"):
        tc.setdefault("loop", {}).pop(key, None)
    return cfg


_CONFIG_CACHE = (None, None)


def load_config():
    global _CONFIG_CACHE
    try:
        st = CONFIG_PATH.stat()
    except OSError:
        return _clone_json(DEFAULT_CONFIG)
    cache_key = (str(CONFIG_PATH), st.st_mtime_ns, st.st_size)
    if _CONFIG_CACHE[0] == cache_key and _CONFIG_CACHE[1] is not None:
        return _clone_json(_CONFIG_CACHE[1])
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user_cfg = json.load(f)
    except (json.JSONDecodeError, OSError):
        return _clone_json(DEFAULT_CONFIG)
    merged = _normalize_sniper(_deep_merge(DEFAULT_CONFIG, user_cfg))
    _CONFIG_CACHE = (cache_key, merged)
    return _clone_json(merged)


def save_config(cfg, force=False, *, allow_shrink=False):
    """写配置的唯一出口：先过护栏，再留世代快照，最后原子写。

    ⚠ 别绕过它自己 open(config.json, "w")—— 绕过就等于把护栏、快照、原子写全丢了，
    也正是「标定被抹掉却无处可恢复」的成因。确实要重置配置（会触发护栏）时传 force=True；
    配置包整组覆盖导入可传 allow_shrink=True，仅放行标定数量缩水检查，保留测试禁写与完整性检查。
    """
    global _CONFIG_CACHE
    _check_write(cfg, force, allow_shrink=allow_shrink)
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    snapshot_config()
    if CONFIG_PATH.exists():
        # 老习惯的最近一版备份保留；真正的安全网是上面的世代快照。
        try:
            shutil.copyfile(CONFIG_PATH, CONFIG_PATH.with_name(CONFIG_PATH.name + ".bak"))
        except OSError:
            pass
    tmp = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)
    _CONFIG_CACHE = (None, None)


def task_config(cfg, task_name):
    """取某任务的配置块，缺失则用默认补。"""
    default = DEFAULT_CONFIG["tasks"].get(task_name, {})
    return _deep_merge(default, cfg.get("tasks", {}).get(task_name, {}))


def set_task_config(cfg, task_name, task_cfg):
    cfg.setdefault("tasks", {})[task_name] = task_cfg
    return cfg
