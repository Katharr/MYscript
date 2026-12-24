# 单笔上限和退出商店

玩家为金币、银币分别设定最高价格，超限后可以改走挂机寻物。

## Sub-features

- shop-limits 核对价格、币种、商品和独立上限。
- shop-close 两次超限后退出，仍在同店时允许右键一次。

## How to get to it (user POV)

进入「单项任务 → 经验链」，查看「超限时自动挂机寻物」、两种单笔上限和「无上限」。游戏中进入经验链需求商品的摆摊、召唤灵或药店页面。

## Driving it with verify_myscript

Preconditions: 已在需求商品页，启用寻物且对应上限为正。三种布局分别取证。

- **演练** 按 Drive 采样后执行 `& $py -m tools.verify_myscript replay $frames --expect quote`。对照两帧的应付金额、币种和高亮商品及任务日志，要求无派发。等于上限、0、无上限、读数不明或关闭开关时不能出现退出寻物计划，用 `& $py -m unittest tests.test_experience tests.test_experience_afk -v` 核对边界。
- **实战** 仅在获得退出商店和挂机的授权、原配置允许且演练确认超限后，用 `$run = & $py -m tools.verify_myscript run --focus --live --hwnd $doctor.hwnd --seconds 1250`。检查 `$frames = $run[0]` 的原图、日志、close_panel 快捷键和下一帧。未确认商店仍在不得右键，不能购买、补买或立即重开。接着核对[挂机寻物](search.md)。

## Gotchas

裸截图目录没有当时的上限，不能证明 quote。界面设置持久化要另在隔离配置中验证，不写用户的 config.json。缺商店帧时只记录后续阶段。
