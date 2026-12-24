# 物品已齐和返回 NPC

角色获得物品后自动返回。NPC 菜单和任务真正换环是两个不同的验收点。

## Sub-features

- return-npc 识别「经验任务链」按钮，确认物品已齐。
- return-once 单次点击后停止。
- return-progress 核对新环或后续阶段。

## How to get to it (user POV)

在「单项任务 → 经验链」观察挂机后的自动返回。遇 NPC 对话时看右侧拥有数量和「经验任务链-寻物」按钮。游戏也可能直接推进。

## Driving it with verify_myscript

Preconditions: 先按 Drive 采样并查看原图。以下用首例第 76 环，复测其他环时换成画面实际环数。

- **返回** 运行 `& $py -m tools.verify_myscript replay $frames --expect npc`，两帧均需同环、物品已齐和内置按钮命中。再执行 `& $py -m tools.verify_myscript run --focus --return-ring 76 --seconds 18`，要求返回演练通过、dispatched 为 0。
- **单次点击** 只有已授权此点击时才运行 `$run = & $py -m tools.verify_myscript run --focus --live --hwnd $doctor.hwnd --return-ring 76 --seconds 18`。检查 `$frames = $run[0]`，仅一条被接受的点击，原菜单消失，检查 after 帧实际出现的对话或上交界面。不点上交或购买。
- **上交界面** 单次点击应进入物品选择时，执行 `& $py -m tools.verify_myscript replay $frames --expect handoff`。核对两帧 NPC、一次点击及会话响应、随后原菜单消失和上交按钮出现，目视复核选中物品。
- **自动推进** 对从寻物开始的连续采样执行 `& $py -m tools.verify_myscript replay $frames --expect progress`。应看见后续两帧一致的新环或新阶段，检查日志是否恢复且没有重复操作。

## Gotchas

右侧拥有数被遮住时单次点击入口拒绝执行，保留现场。收齐 1/1、按钮消失或超时停止均不能代替推进证据。单次入口只验证返回动作，不能证明长循环已恢复。
