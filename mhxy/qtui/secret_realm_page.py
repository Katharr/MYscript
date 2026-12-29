"""秘境参数页；轮数、时限和运行流程沿用 secret_realm 命名空间。"""

from ..tasks.secret_realm import SecretRealmTask, _REQUIRED_FLAGS
from .treasure_map_page import _ActivityPage


class SecretRealmPage(_ActivityPage):
    TASK_NAME = "secret_realm"
    TITLE = "秘境降妖"
    LOG_SOURCE = "秘境"
    START_TEXT = "开始秘境"
    CALIB_CARD_TITLE = "秘境标定自检清单"
    TASK_CLASS = SecretRealmTask
    REQUIRED_TEMPLATES = tuple(_REQUIRED_FLAGS)
    PARAMETERS = (
        ("max_runs", "每号秘境轮数", "每个选中角色连续挑战的秘境轮数", 1, 1, True, " 轮"),
        ("time_limit_min", "时间上限", "秘境整体运行上限，0 = 不限", 45, 0, False, " 分钟"),
        ("battle_timeout_sec", "单轮战斗超时上限", "防止关卡灭队或卡死导致无限等待", 1800, 1, False, " 秒"),
    )
