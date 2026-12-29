# CLAUDE.md

- 用中文交流，代码标识与命令保持英文；用户主要通过 GUI 操作，优先一键可用。
- 本项目通过截屏识别与模拟输入操作游戏；不读内存、不注入游戏进程、不抓包。
- 默认 `dry_run=true`；保留拟人化输入、全局急停、前台确认与固定运行目标保护，测试不执行真实游戏输入。
- 配置写盘只走 `mhxy/core/config.py` 的 `save_config`，保留完整性检查、世代备份与原子写；测试不得写真实用户配置。
- 回归从项目根运行 `python -m unittest discover -t . -v`，由 `tests/__init__.py` 隔离真实配置和桌面窗口，需要窗口的用例显式提供假窗口。真实游戏与视觉验收需单独说明。
- Git 提交信息用中文；不得包含身份、账号、角色、设备、联系方式、本机路径及可识别截图等隐私信息。
- 修改界面、选窗、标定或日志：先读 `docs/specs/README.md`，按索引查对应契约；UI 4.0 视觉与布局以 [视觉设计规范](docs/specs/ui-v4-design.md) 和 GitHub Issue `#5` 为准，术语以 `GLOSSARY.md` 为准。
- 新增或修改任务、输入、识别与窗口逻辑：先读 `docs/development.md` 的对应入口。
- 续做经验链工单、排查购买或挂机寻物、核对验收时，先读 [经验链规则与验收记录](docs/specs/experience.md)，真机验证使用 `$verify-myscript`。
- 新增功能或修复问题收尾时，主动检查是否产生用户确认的长期约定或已验证的复发风险：跨任务且无法从代码直接查出的规则，用一句话写入此文件；局部规则更新对应文档或 docstring，必要时补“何时读 + 路径”的入口。无新规则则不追加，已有规则优先合并或替换。
- 此文件只留跨任务规则与阅读入口；进度与历史归规格验收记录或 Git。`delete/` 仅供显式历史回溯。

## Agent skills

### Issue tracker

工单和需求规格使用 GitHub Issues。详见 `docs/agents/issue-tracker.md`。

### Triage labels

工单分诊使用五个默认标签。详见 `docs/agents/triage-labels.md`。

### Domain docs

采用单一领域布局，共用根目录术语表和架构决策记录。详见 `docs/agents/domain.md`。
