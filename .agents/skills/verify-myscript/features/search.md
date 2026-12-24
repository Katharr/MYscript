# 挂机寻物和到达

玩家期望脚本在任务剩余时间内找到完整匹配的地图，并持续跟踪该环。

## Sub-features

- search-quest 只读右侧同一个经验链条目。
- search-panel 核对正确地图、翻页及同图发起。
- search-arrival 核对面板关闭和当前地图。
- search-timeout 核对连续两帧同环仍缺物且地图、时间同时消失。

## How to get to it (user POV)

从[超限商品](shop.md)进入，或在已挂机角色的主界面展开右侧任务栏，仅观察剩余阶段。

## Driving it with verify_myscript

Preconditions: 右侧「经验链-寻物」显示环数、需要物品、数量、目标和时间。采样期间应至少两次看见可操作主界面。

- **任务栏** 用 Drive 采集，执行 `& $py -m tools.verify_myscript replay $frames --expect quest`。逐帧对照原图和相邻任务，商品、需求类别分列核对，同环倒计时不能增加。
- **选图** 查看商店实战目录中的 attempt、dispatch、panel 和原图。只在主界面发配置的挂机键。比较翻页前后卡片，完整区分瑶池东、西、南、北，已在目标地图也应发起一次。没有面板和实际点击证据时不能说选图通过。
- **到达** 执行 `& $py -m tools.verify_myscript replay $frames --expect arrival`。至少两帧主界面左上地图与右侧目标完全相同。核对约 5 秒复核、战斗遮挡时无输入和到时待处理，再看[返回](return.md)。

- **寻物超时** 执行 `& $py -m tools.verify_myscript replay $frames --expect timeout`。对照原图检查同环、物品与数量、完整条目末尾和标题落点。该检查仅证明画面满足超时条件。重新进店、核价和购买用离线序列测试，真机工具禁止购买。

## Gotchas

战斗时挂机快捷键可能是捕捉，禁止直接发送按键。arrival 只能证明当前所在地图。缺翻页、同图或找不到地图的现场，单列未验证项，用 `& $py -m unittest tests.test_experience_afk -v` 单独检查模拟序列。
