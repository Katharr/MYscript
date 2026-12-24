# 选窗和停止

玩家决定由哪个窗口执行任务，并能在运行中停止。

## Sub-features

- window-target 核对唯一目标、前台和位置。
- window-stop 核对急停、失焦停止和线程退出。

## How to get to it (user POV)

打开梦幻小助手，点击顶部角色卡片、复选框或用键盘空格选择。到「设置」查看急停热键和角落。

## Driving it with verify_myscript

Preconditions: 已登录测试窗口，仅选一个，助手空闲。

- **核验** 运行 `& $py -m tools.verify_myscript doctor`，对照所选窗口与位置。选择入口变化后重新检查，空选或多选应报错。
- **演练** 运行 `$run = & $py -m tools.verify_myscript run --focus --seconds 15`，检查 `$frames = $run[0]` 中的 target 和 PNG。
- **停止** 在演练期间分别切离前台、按配置热键、甩至配置角落。每种方式单独运行，要求记录停止原因、thread_alive 为 false、无 dispatch。超时自然退出不能代替急停证据。

## Gotchas

手动输入会占用桌面，勿与其他脚本并跑。若配置关闭甩角，仅记录该项未启用。句柄变化要重新选窗，不按窗口序号兜底。
