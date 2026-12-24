---
name: verify-myscript
description: 在 Windows 真机验证 MYscript 梦幻小助手的 Qt 启动、选窗、经验链脚本和游戏画面。复现超限挂机寻物、NPC 返回、识别卡住或验证修复时使用，支持受限输入和本地截图回放。
---

先读 [功能索引](features/README.md)。所有命令都在项目根目录的 PowerShell 执行。仅操作用户授权的测试角色。只用窗口截图、现有 OCR 和输入会话，不读游戏内存、不注入、不抓包。测试套件只做离线验证。

## Launch

使用 `启动.bat` 优先选择的环境。没有随附运行时就先确认 PATH 中的 Python 为 3.10–3.12，缺依赖时用 `& $py -m pip install -r requirements-dev.txt`。不支持系统默认的 Python 3.14 跑本项目 OCR。

```powershell
$py = "$env:LOCALAPPDATA\MHXYHelper\runtime\python311\python.exe"
if (!(Test-Path $py)) { $py = (Get-Command python).Source }
$env:PYTHONUTF8 = '1'
$root = Join-Path $PWD 'captures\verify'
New-Item -ItemType Directory -Force $root | Out-Null
$smoke = Join-Path $root ("launch-" + (Get-Date -Format yyyyMMdd-HHmmssfff) + ".json")
& $py -m mhxy.qtui.main --smoke-report $smoke
Get-Content $smoke
```

诊断进程创建真实 Qt 页面，报告写完后自动退出。要求退出 0、status 为 ok、pages 有 experience、ocr_ready 为 true。首次无配置时用 `& $py start.py` 打开「角色与窗口」，由用户登录测试角色，顶部仅勾选一个已登录的游戏窗口，在「单项任务 → 经验链」核对开关、标定、两种限额和快捷键。新环境默认演练，内置图无需重标。缺真实账号、选择或对应游戏场景时记录阻塞，不填造数据、不改选其它窗口。

## Doctor

```powershell
$doctor = & $py -m tools.verify_myscript doctor | ConvertFrom-Json
$doctor
if ($LASTEXITCODE -ne 0) { throw $doctor.problems }
```

先查退出码、revision、ocr、hwnd、rect、配置与实际演练模式、hotkey 和 corner。只读，不置前。空选、多选、最小化、模板丢失或急停中均先处理。foreground 为 false 时仅在明确可切窗时使用 --focus。单桌面不能并行控制，若助手有任务运行或停止中则不要置前。验证进程互斥，实战还要求 GUI 已退出、管理员终端及配置已显式开启经验链实战与超限挂机。不要为验证改用户配置，也不要自动提权或处理 UAC。配置中的 Ctrl+Alt+F12 与右上角为默认急停，实际以 doctor 为准，终端 Ctrl+C 也可停止。

## Drive

```powershell
$before = (Get-FileHash config.json).Hash
$run = & $py -m tools.verify_myscript run --focus --seconds 15
$run
$frames = $run[0]
if ($LASTEXITCODE -ne 0) { throw "先检查 $frames 中的停止原因" }
& $py -m tools.verify_myscript replay $frames
```

run 默认强制演练，仅在内存覆盖 dry_run 和固定运行目标。按[商店](features/shop.md)、[寻物](features/search.md)、[返回](features/return.md)的场景核对前置条件。先在截图中确认对应任务与角色，再看日志。演练可能置前，绝不能有 dispatch。只在已授权的实战范围内添加 --live 和刚查到的 --hwnd。时限 1–1250 秒，到时停止，不自动重试。商店入口只放行退出、挂机、翻页和选图，遇普通点击或购买即停。返回入口只放行一次复核过的经验任务链按钮。任何失焦、尺寸变化、急停、门禁拒绝或读图异常，先查证据并重新 doctor。

## Evidence

每次 run 或 replay 的首行是独立目录，位于 `captures/verify/`。保留 PNG 和 events.jsonl，含相对时间、构建、目标、阶段、日志、尝试、输入会话返回与停止结果。截图和本机信息仅留本地，勿上传或提交。回放只读原帧，结果另存。退出 2 或 problems 非空表示失败，普通 run 退出 0 只说明完成采样。用 --expect 检查连续帧，并查看原图、前后变化、实际按键或坐标及可见任务结果。dispatch 仅证明调用了会话，不能证明游戏接受。战斗或遮挡可为 unknown，不能据此宣称已到达或已换环。

复现时固定原始目录、入口和期望，保存失败帧及上下文，修复后重放同样的命令，再跑同一真机入口。回放可以验证识别，输入、时间和轮转还需离线序列回归与真机动作。禁止伪造任务状态充当验收。

## Cleanup

run 在成功、失败、超时或中断时请求停止并等待工作线程退出，互斥句柄随进程释放。只关闭自己为诊断启动的窗口，不关闭用户游戏或按进程名清理。保留证据。对每次运行检查以下结果，拒绝把缺少 after 帧的动作判成功。

```powershell
$events = Get-Content (Join-Path $frames events.jsonl) | ConvertFrom-Json
$events | Where-Object kind -In 'attempt','dispatch','stopped','result'
Get-ChildItem $frames -Filter *.png
(Get-FileHash config.json).Hash -eq $before
```

要求 stopped.thread_alive 为 false，演练派发数为零，配置哈希相同。预检拒绝时无工作线程，查 result 中的原因。

## Helpers

`& $py -m tools.verify_myscript --help` 列出入口。识别和证据模块由 replay 调用。回归用 `& $py -m unittest tests.test_verify_myscript tests.test_experience tests.test_experience_afk -v`，全量用 `& $py -m unittest discover -t . -v`。两者均从根目录导入 tests 包以隔离真实配置。
