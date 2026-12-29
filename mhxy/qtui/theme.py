"""Qt 4.0 双主题语义色板、控件尺寸与原生勾选框绘制。"""

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QApplication, QProxyStyle, QStyle, QStyleFactory, QStyleOption

FONT_FAMILY = "Microsoft YaHei UI"
FONT_SIZE = 13  # logical pixels; never interpreted as points
SPACE_SM = 8
SPACE_MD = 16
SPACE_LG = 24
BUTTON_HEIGHT = 36
ROW_HEIGHT = 62
NAV_WIDTH = 176
FLEET_WIDTH = 240
TASK_RAIL_WIDTH = 188
CMD_BAR_HEIGHT = 62
WINDOW_SIZE = (1380, 820)
MIN_WINDOW_SIZE = (800, 640)
LOG_MIN_WIDTH = 260
LOG_MAX_WIDTH = 800
LOG_HANDLE_WIDTH = 8
LOG_PADDING = 12
SCRIPT_COMFORT_WIDTH = 520

TASK_TONES = {
    "treasure_map": ("#B45309", "#FEF3C7"),
    "escort": ("#0369A1", "#E0F2FE"),
    "secret_realm": ("#6D28D9", "#EDE9FE"),
    "dungeon": ("#047857", "#D1FAE5"),
}

TASK_ICON_TONES = {
    "light": {
        "daily": ("#2563EB", "#EFF6FF"),
        "treasure_map": ("#B45309", "#FEF3C7"),
        "escort": ("#0369A1", "#E0F2FE"),
        "secret_realm": ("#6D28D9", "#EDE9FE"),
        "dungeon": ("#047857", "#D1FAE5"),
        "sniper": ("#BE185D", "#FCE7F3"),
        "experience": ("#0F766E", "#CCFBF1"),
        "freeclick": ("#4338CA", "#E0E7FF"),
        "general": ("#334155", "#E2E8F0"),
        "tools": ("#334155", "#E2E8F0"),
    },
    "dark": {
        "daily": ("#38BDF8", "#102B3D"),
        "treasure_map": ("#FBBF24", "#2E230C"),
        "escort": ("#60A5FA", "#122640"),
        "secret_realm": ("#C084FC", "#27183B"),
        "dungeon": ("#34D399", "#0D2B22"),
        "sniper": ("#F472B6", "#331628"),
        "experience": ("#2DD4BF", "#0E2D2B"),
        "freeclick": ("#818CF8", "#1A2142"),
        "general": ("#CBD5E1", "#202A3A"),
        "tools": ("#CBD5E1", "#202A3A"),
    },
}

PALETTES = {
    "light": dict(
        # 既有兼容键
        BG="#EEF2F6", SIDEBAR="#F8FAFC", SURFACE="#FFFFFF", INPUT="#FFFFFF",
        BORDER="#CBD5E1", DIVIDER="#E2E8F0", TEXT="#0F172A", TEXT_DIM="#475569",
        ACCENT="#2563EB", ON_ACCENT="#FFFFFF", BUTTON_HOVER="#EFF4FA",
        SELECTION="#E8F0FE", DISABLED="#475569", DISABLED_BG="#F1F5F9",
        SUCCESS="#047857", WARNING="#B45309", ERROR="#B91C1C",
        AUX_SURFACE="#F3F6FA", ROLE_SELECTED="#F5F9FF", ROLE_BORDER="#2563EB",
        # UI 4.0 语义扩展令牌
        BG_APP="#EEF2F6", BG_RAIL="#F8FAFC", BG_SUB="#F3F6FA",
        BG_CARD="#FFFFFF", BG_CHIP="#F1F5F9", BG_HOVER="#EFF4FA",
        BORDER_HOVER="#94A3B8", TEXT_SUBTLE="#475569",
        ACCENT_HOVER="#1D4ED8", ACCENT_SOFT="#EFF6FF", ACCENT_BORDER="#BFDBFE",
        OK_BG="#ECFDF5", OK_FG="#047857", OK_BD="#A7F3D0", OK_DOT="#10B981", OK_SOLID="#047857",
        WARN_BG="#FFFBEB", WARN_FG="#B45309", WARN_BD="#FDE68A", WARN_DOT="#F59E0B", WARN_SOLID="#B45309",
        ERR_BG="#FEF2F2", ERR_FG="#B91C1C", ERR_BD="#FECACA", ERR_DOT="#EF4444", ERR_SOLID="#B91C1C",
        CMD_DRY_BG="#FFFBEB", CMD_DRY_BD="#FCD34D",
        CMD_LIVE_BG="#ECFDF5", CMD_LIVE_BD="#6EE7B7",
        CMD_RUN_BG="#FEF2F2", CMD_RUN_BD="#FCA5A5",
        SW_OFF="#CBD5E1", CAP_BG="#DBEAFE", CAP_FG="#1E40AF", CAP_BD="#93C5FD",
        SCROLL_THUMB="#CBD5E1",
    ),
    "dark": dict(
        # 既有兼容键
        BG="#0B0F17", SIDEBAR="#111722", SURFACE="#151C28", INPUT="#0E141E",
        BORDER="#2F3C51", DIVIDER="#222C3C", TEXT="#E6EDF3", TEXT_DIM="#94A3B8",
        ACCENT="#06B6D4", ON_ACCENT="#041318", BUTTON_HOVER="#1E293B",
        SELECTION="#142A3A", DISABLED="#8091A8", DISABLED_BG="#1B2434",
        SUCCESS="#34D399", WARNING="#FBBF24", ERROR="#F87171",
        AUX_SURFACE="#0E141E", ROLE_SELECTED="#132433", ROLE_BORDER="#06B6D4",
        # UI 4.0 语义扩展令牌
        BG_APP="#0B0F17", BG_RAIL="#111722", BG_SUB="#0E141E",
        BG_CARD="#151C28", BG_CHIP="#1B2434", BG_HOVER="#1E293B",
        BORDER_HOVER="#485B78", TEXT_SUBTLE="#94A3B8",
        ACCENT_HOVER="#0891B2", ACCENT_SOFT="#102836", ACCENT_BORDER="#155E75",
        OK_BG="#0C2922", OK_FG="#34D399", OK_BD="#135244", OK_DOT="#10B981", OK_SOLID="#047857",
        WARN_BG="#2B200B", WARN_FG="#FBBF24", WARN_BD="#6B4E11", WARN_DOT="#F59E0B", WARN_SOLID="#B45309",
        ERR_BG="#2D1316", ERR_FG="#F87171", ERR_BD="#6E2329", ERR_DOT="#EF4444", ERR_SOLID="#B91C1C",
        CMD_DRY_BG="#241B0B", CMD_DRY_BD="#785816",
        CMD_LIVE_BG="#0C241E", CMD_LIVE_BD="#176350",
        CMD_RUN_BG="#2C1215", CMD_RUN_BD="#7F252C",
        SW_OFF="#334155", CAP_BG="#3A2C0E", CAP_FG="#FCD34D", CAP_BD="#7C5E1A",
        SCROLL_THUMB="#334155",
    ),
}

_CURRENT_APPEARANCE = "light"
globals().update(PALETTES["light"])
_QSS_CACHE: dict[tuple[str, int], str] = {}
_PALETTE_CACHE: dict[str, QPalette] = {}


class _ThemeEvents(QObject):
    changed = Signal()


def current_appearance() -> str:
    app = QApplication.instance()
    if app is not None:
        val = app.property("appearance")
        if val in PALETTES:
            return val
    return _CURRENT_APPEARANCE


def current_palette() -> dict:
    return PALETTES[current_appearance()]


def events():
    app = QApplication.instance()
    if not hasattr(app, "_mhxy_theme_events"):
        app._mhxy_theme_events = _ThemeEvents(app)
    return app._mhxy_theme_events


def set_role(widget, role):
    widget.setProperty("role", role)
    if role == "page":
        widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def set_tone(widget, tone):
    if widget.property("tone") == tone:
        return
    widget.setProperty("tone", tone)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def log_color(level):
    return {
        "debug": TEXT_DIM, "hit": SUCCESS, "success": SUCCESS,
        "warn": WARNING, "warning": WARNING, "error": ERROR,
    }.get(str(level).lower(), TEXT)


class _ReadableStyle(QProxyStyle):
    """统一勾选框与箭头绘制；滚动条几何改由纯 C++ QSS 控制，避免 Python 虚函数回调风暴。"""

    def drawPrimitive(self, element, option, painter, widget=None):
        directions = {
            QStyle.PrimitiveElement.PE_IndicatorArrowUp: ((-4, 2), (0, -2), (4, 2)),
            QStyle.PrimitiveElement.PE_IndicatorArrowDown: ((-4, -2), (0, 2), (4, -2)),
            QStyle.PrimitiveElement.PE_IndicatorArrowLeft: ((2, -4), (-2, 0), (2, 4)),
            QStyle.PrimitiveElement.PE_IndicatorArrowRight: ((-2, -4), (2, 0), (-2, 4)),
        }
        if element in directions:
            group = QPalette.ColorGroup.Active if option.state & QStyle.StateFlag.State_Enabled else QPalette.ColorGroup.Disabled
            color = QApplication.instance().palette().color(group, QPalette.ColorRole.Text)
            center = QRectF(option.rect).center()
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(color, 1.8, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            path = QPainterPath()
            for index, (x, y) in enumerate(directions[element]):
                (path.moveTo if index == 0 else path.lineTo)(center.x() + x, center.y() + y)
            painter.drawPath(path)
            painter.restore()
            return
        if element not in (QStyle.PrimitiveElement.PE_IndicatorCheckBox,
                           QStyle.PrimitiveElement.PE_IndicatorItemViewItemCheck):
            return super().drawPrimitive(element, option, painter, widget)
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        group = QPalette.ColorGroup.Active if enabled else QPalette.ColorGroup.Disabled
        palette = QApplication.instance().palette()
        checked = bool(option.state & (QStyle.StateFlag.State_On | QStyle.StateFlag.State_NoChange))
        border = palette.color(group, QPalette.ColorRole.Highlight if checked else QPalette.ColorRole.Mid)
        fill = palette.color(group, QPalette.ColorRole.Highlight if checked else QPalette.ColorRole.Base)
        if enabled and option.state & QStyle.StateFlag.State_MouseOver:
            border = palette.color(group, QPalette.ColorRole.Highlight)
        rect = QRectF(option.rect).adjusted(1, 1, -1, -1)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(border, 2))
        painter.setBrush(fill)
        if widget is not None and widget.property("role") == "captain":
            painter.setBrush(QColor(INPUT))
            painter.drawEllipse(rect)
            if checked:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(border)
                painter.drawEllipse(rect.adjusted(5, 5, -5, -5))
            painter.restore()
            return
        painter.drawRoundedRect(rect, 3, 3)
        if checked:
            painter.setPen(QPen(palette.color(group, QPalette.ColorRole.HighlightedText), 2.4,
                                Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            x, y, width, height = rect.x(), rect.y(), rect.width(), rect.height()
            path = QPainterPath()
            if option.state & QStyle.StateFlag.State_NoChange:
                path.moveTo(x + width * .25, y + height * .5)
                path.lineTo(x + width * .75, y + height * .5)
            else:
                path.moveTo(x + width * .2, y + height * .5)
                path.lineTo(x + width * .42, y + height * .73)
                path.lineTo(x + width * .8, y + height * .28)
            painter.drawPath(path)
        painter.restore()


def _style_sheet(font_height):
    content_height = max(BUTTON_HEIGHT - 12, font_height)
    p = PALETTES[_CURRENT_APPEARANCE]
    return f"""
    QWidget {{ color: {TEXT}; font-family: "{FONT_FAMILY}"; font-size: {FONT_SIZE}px; }}
    QMainWindow, QWidget#shell {{ background: {p['BG_APP']}; }}
    QDialog, QWidget[role="page"] {{ background: {SURFACE}; }}
    QWidget[role="page"] {{ border-radius: 0; }}
    QWidget#workspace {{ background: {p['BG_APP']}; }}

    /* UI 4.0 四段式主工作台精确对象名作用域 */
    QFrame#fleetRail {{ background: {p['BG_RAIL']}; border-right: 1px solid {p['DIVIDER']}; }}
    QFrame#brandBar {{ background: {p['BG_RAIL']}; border-bottom: 1px solid {p['DIVIDER']}; }}
    QFrame#sysBox {{ background: {p['BG_RAIL']}; border-top: 1px solid {p['DIVIDER']}; }}
    QFrame#taskRail {{ background: {p['BG_SUB']}; border-right: 1px solid {p['DIVIDER']}; }}
    QFrame#navSep {{ background: {p['DIVIDER']}; border: none; }}
    QFrame#cmdBar {{ background: {p['BG_CARD']}; border-bottom: 1px solid {p['DIVIDER']}; }}
    QLabel#logoBox {{ background: {p['ACCENT']}; color: {p['ON_ACCENT']}; border-radius: 7px; font-size: 13px; font-weight: 800; }}
    QLabel#brandLbl {{ color: {p['TEXT']}; font-size: 14.5px; font-weight: 700; }}
    QLabel#selectionCount {{ color: {p['TEXT_DIM']}; font-size: 12px; font-weight: 700; }}
    QLabel#sysHdr {{ color: {p['TEXT_SUBTLE']}; font-size: 11.5px; font-weight: 700; padding: 2px 4px; }}
    QLabel#taskRailHdr {{ color: {p['TEXT_SUBTLE']}; font-size: 11.5px; font-weight: 700; padding: 0 4px 4px; }}
    QLabel#cmdTitle {{ color: {p['TEXT']}; font-size: 15px; font-weight: 700; }}
    QLabel#cmdReason {{ color: {p['TEXT_DIM']}; font-size: 12px; }}
    QLabel#cmdDailyNote {{ background: {p['BG_CARD']}; color: {p['TEXT_DIM']}; border: 1px solid {p['BORDER']}; border-radius: 6px; padding: 4px 9px; font-size: 12px; font-weight: 600; }}
    QScrollArea#cleanScroll, QWidget#cleanHost {{ background: transparent; border: none; }}

    /* UI 4.0 卡片与原子控件（精确对象名，避免污染子控件边框） */
    QFrame#protoCard {{ background: {p['BG_CARD']}; border: 1px solid {p['DIVIDER']}; border-radius: 10px; }}
    QFrame#cardHdr {{ border: none; border-bottom: 1px solid {p['DIVIDER']}; background: transparent; }}
    QFrame#cardHdr[folded="true"] {{ border-bottom: none; }}
    QToolButton#cardFoldBtn {{
        border: none; border-radius: 6px; background: transparent; color: {p['TEXT']};
        font-size: 13.5px; font-weight: 700; padding: 2px 6px; min-height: 24px; text-align: left;
    }}
    QToolButton#cardFoldBtn:hover:enabled {{ background: {p['BG_HOVER']}; color: {p['TEXT']}; }}
    QToolButton#cardFoldBtn:focus {{ border: 1px solid {p['ACCENT']}; }}
    QFrame#settingsFooter {{ background: {p['BG_CARD']}; border-top: 1px solid {p['DIVIDER']}; }}
    QWidget#cardBody {{ background: transparent; border: none; }}
    QFrame#fieldRow {{ border: none; border-bottom: 1px solid {p['DIVIDER']}; background: transparent; }}
    QFrame#fieldRow[last="true"] {{ border-bottom: none; }}
    QFrame#modeSeg {{ background: {p['BG_SUB']}; border: 1px solid {p['BORDER']}; border-radius: 8px; }}
    QFrame#roleCard {{ background: {p['BG_CARD']}; border: 1px solid {p['DIVIDER']}; border-radius: 9px; }}
    QFrame#roleCard[selected="true"] {{ background: {p['ROLE_SELECTED']}; border: 1px solid {p['ACCENT']}; }}
    QFrame#roleCard:focus {{ border-color: {p['ACCENT']}; }}
    QFrame#taskNavItem {{ background: transparent; border: 1px solid transparent; border-radius: 9px; }}
    QFrame#taskNavItem[active="true"] {{ background: {p['BG_CARD']}; border: 1px solid {p['ACCENT_BORDER']}; }}
    QFrame#taskNavItem:hover {{ background: {p['BG_HOVER']}; }}
    QFrame#taskNavItem[active="true"]:hover {{ background: {p['BG_CARD']}; }}
    QWidget[role="v4page"], QWidget#v4PageBody {{ background: {p['BG_APP']}; }}
    QLabel#cardTitle {{ color: {p['TEXT']}; font-size: 13.5px; font-weight: 700; border: none; background: transparent; }}
    QLabel#fieldTitle {{ color: {p['TEXT']}; font-size: 13px; font-weight: 600; border: none; background: transparent; }}
    QLabel#fieldDesc {{ color: {p['TEXT_DIM']}; font-size: 12px; border: none; background: transparent; }}
    QLabel#fieldDesc[tone="error"] {{ color: {p['ERROR']}; }}
    QLabel#fieldDesc[tone="warning"] {{ color: {p['WARNING']}; }}
    QLabel#fieldDesc[tone="success"] {{ color: {p['SUCCESS']}; }}
    QLabel[role="badge"] {{ border-radius: 10px; padding: 2px 8px; font-size: 12px; font-weight: 600; }}
    QLabel[role="badge"][badgeTone="ok"] {{ background: {p['OK_BG']}; color: {p['OK_FG']}; border: 1px solid {p['OK_BD']}; }}
    QLabel[role="badge"][badgeTone="warn"] {{ background: {p['WARN_BG']}; color: {p['WARN_FG']}; border: 1px solid {p['WARN_BD']}; }}
    QLabel[role="badge"][badgeTone="err"] {{ background: {p['ERR_BG']}; color: {p['ERR_FG']}; border: 1px solid {p['ERR_BD']}; }}
    QLabel[role="badge"][badgeTone="info"] {{ background: {p['ACCENT_SOFT']}; color: {p['ACCENT']}; border: 1px solid {p['ACCENT_BORDER']}; }}
    QLabel[role="badge"][badgeTone="neutral"] {{ background: {p['BG_CHIP']}; color: {p['TEXT_DIM']}; border: 1px solid {p['DIVIDER']}; }}
    QFrame#dailyRow {{ background: {p['BG_SUB']}; border: 1px solid {p['DIVIDER']}; border-radius: 9px; }}
    QLabel#dailyNum {{ color: {p['TEXT_DIM']}; font-size: 12px; font-weight: 700; border: none; background: transparent; }}
    QLabel#dailyRowTitle {{ color: {p['TEXT']}; font-size: 13px; font-weight: 700; border: none; background: transparent; }}
    QLabel#dailyRowDetail {{ color: {p['TEXT_DIM']}; font-size: 12px; border: none; background: transparent; }}
    QPushButton[role="orderBtn"] {{ min-height: 24px; padding: 0; border-radius: 6px; font-weight: 700; }}
    QPushButton[role="rowAction"] {{ min-height: 24px; padding: 3px 9px; font-size: 12px; border-radius: 6px; }}
    QPushButton[role="rowDanger"] {{ min-height: 24px; padding: 3px 9px; font-size: 12px; border-radius: 6px; background: {p['ERR_BG']}; color: {p['ERR_FG']}; border: 1px solid {p['ERR_BD']}; font-weight: 600; }}
    QPushButton[role="rowDanger"]:hover:enabled {{ background: {p['ERR_SOLID']}; color: #FFFFFF; border-color: {p['ERR_SOLID']}; }}
    QFrame#infoBanner {{ background: {p['BG_SUB']}; border: 1px solid {p['DIVIDER']}; border-radius: 8px; }}
    QFrame#infoBanner[tone="warn"] {{ background: {p['WARN_BG']}; border-color: {p['WARN_BD']}; }}
    QFrame#infoBanner[tone="err"] {{ background: {p['ERR_BG']}; border-color: {p['ERR_BD']}; }}
    QLabel#infoBannerText {{ color: {p['TEXT']}; font-size: 12px; border: none; background: transparent; }}
    QLabel#infoBannerText[tone="warn"] {{ color: {p['WARN_FG']}; }}
    QLabel#infoBannerText[tone="err"] {{ color: {p['ERR_FG']}; }}
    QFrame#statBox {{ background: {p['BG_SUB']}; border: 1px solid {p['DIVIDER']}; border-radius: 8px; }}
    QLabel#statLabel {{ color: {p['TEXT_DIM']}; font-size: 12px; border: none; background: transparent; }}
    QLabel#statValue {{ color: {p['TEXT']}; font-size: 15px; font-weight: 700; border: none; background: transparent; }}
    QLabel#statValue[tone="ok"] {{ color: {p['OK_FG']}; }}
    QLabel#statValue[tone="warn"] {{ color: {p['WARN_FG']}; }}
    QLabel#statValue[tone="err"] {{ color: {p['ERR_FG']}; }}
    QTableWidget#checkTable {{
        background: {p['BG_CARD']}; color: {p['TEXT']};
        border: 1px solid {p['DIVIDER']}; border-radius: 8px; outline: none;
        selection-background-color: {p['BG_HOVER']}; selection-color: {p['TEXT']};
    }}
    QTableWidget#checkTable::item {{ border-bottom: 1px solid {p['DIVIDER']}; padding: 4px 8px; }}
    QTableView#v4Table {{
        background: {p['BG_CARD']}; color: {p['TEXT']};
        border: 1px solid {p['DIVIDER']}; border-radius: 8px; outline: none;
        alternate-background-color: {p['BG_SUB']};
        selection-background-color: {p['BG_HOVER']}; selection-color: {p['TEXT']};
    }}
    QTableView#v4Table::item {{ border-bottom: 1px solid {p['DIVIDER']}; padding: 4px 8px; }}
    QWidget#cellWrap {{ background: transparent; border: none; }}

    QFrame#navigation, QWidget#navigationBody {{ background: {SIDEBAR}; }}
    QFrame#navigation {{ border-right: 1px solid {DIVIDER}; }}
    QLabel[role="brand"] {{ font-size: 16px; font-weight: 700; }}
    QLabel[role="heading"] {{ font-size: 22px; font-weight: 600; }}
    QLabel[role="section"] {{ font-weight: 600; }}
    QLabel[role="muted"] {{ color: {TEXT_DIM}; }}
    QLabel[tone="success"] {{ color: {SUCCESS}; }}
    QLabel[tone="warning"] {{ color: {WARNING}; }}
    QLabel[tone="error"] {{ color: {ERROR}; }}
    QPushButton, QToolButton {{
        min-height: {content_height}px; padding: 5px 12px;
        border: 1px solid {BORDER}; border-radius: 6px; background: {SURFACE};
    }}
    QPushButton:hover, QToolButton:hover {{ background: {BUTTON_HOVER}; border-color: {p['BORDER_HOVER']}; }}
    QPushButton:focus, QToolButton:focus {{ border-color: {ACCENT}; }}
    QPushButton[role="primary"] {{ background: {ACCENT}; color: {ON_ACCENT}; border-color: {ACCENT}; font-weight: 600; }}
    QPushButton[role="primary"]:hover {{ background: {p['ACCENT_HOVER']}; border-color: {p['ACCENT_HOVER']}; }}
    QPushButton[role="danger"] {{ background: {p['ERR_BG']}; color: {p['ERR_FG']}; border-color: {p['ERR_BD']}; font-weight: 600; }}
    QPushButton[role="danger"]:hover:enabled {{ background: {p['ERR_SOLID']}; color: #FFFFFF; border-color: {p['ERR_SOLID']}; }}
    QPushButton[role="dangerSolid"] {{ background: {p['ERR_SOLID']}; color: #FFFFFF; border: 1px solid {p['ERR_SOLID']}; font-weight: 700; }}
    QPushButton#cmdActionBtn {{ border: 2px solid transparent; border-radius: 8px; padding: 0 14px; font-size: 12.5px; font-weight: 700; }}
    QPushButton#cmdActionBtn:focus {{ border-color: {p['ACCENT']}; }}
    QPushButton#cmdActionBtn[cmdTone="stop"] {{ background: {p['ERR_SOLID']}; color: #FFFFFF; }}
    QPushButton#cmdActionBtn[cmdTone="stop"]:hover:enabled {{ background: #991B1B; }}
    QPushButton#cmdActionBtn[cmdTone="primary"] {{ background: {p['ACCENT']}; color: {p['ON_ACCENT']}; }}
    QPushButton#cmdActionBtn[cmdTone="primary"]:hover:enabled {{ background: {p['ACCENT_HOVER']}; }}
    QPushButton#cmdActionBtn[cmdTone="dry"] {{ background: {p['WARN_SOLID']}; color: #FFFFFF; }}
    QPushButton#cmdActionBtn[cmdTone="dry"]:hover:enabled {{ background: #92400E; }}
    QPushButton#cmdActionBtn[cmdTone="live"] {{ background: {p['OK_SOLID']}; color: #FFFFFF; }}
    QPushButton#cmdActionBtn[cmdTone="live"]:hover:enabled {{ background: #065F46; }}
    QPushButton#cmdActionBtn[cmdTone="disabled"] {{ background: {p['BG_CHIP']}; color: {p['TEXT_SUBTLE']}; border-color: {p['DIVIDER']}; }}
    QPushButton[role="ghost"] {{ background: transparent; color: {TEXT_DIM}; border: 1px solid transparent; padding: 3px 8px; min-height: 24px; }}
    QPushButton[role="ghost"]:hover:enabled {{ background: {p['BG_CHIP']}; color: {TEXT}; border-color: {DIVIDER}; }}
    QPushButton[role="sysNav"] {{
        text-align: left; background: transparent; color: {TEXT_DIM};
        border: 1px solid transparent; border-radius: 7px; padding: 6px 10px; min-height: 22px; font-weight: 500;
    }}
    QPushButton[role="sysNav"]:hover {{ background: {p['BG_HOVER']}; color: {TEXT}; }}
    QPushButton[role="sysNav"]:checked {{
        background: {p['ACCENT_SOFT']}; color: {ACCENT}; border: 1px solid {p['ACCENT_BORDER']}; font-weight: 700;
    }}
    QPushButton[role="navigation"] {{ text-align: left; border-color: transparent; background: transparent; }}
    QPushButton[role="navigation"]:hover {{ background: {BUTTON_HOVER}; }}
    QPushButton[role="navigation"]:checked {{
        background: {SELECTION}; color: {ACCENT}; border-color: transparent; border-left: 3px solid {ACCENT}; font-weight: 600;
    }}
    QPushButton[role="profile"] {{
        background: {p['BG_SUB']}; color: {p['TEXT']}; border: 1px solid {p['BORDER']};
        border-radius: 7px; padding: 5px 12px; font-weight: 500;
    }}
    QPushButton[role="profile"]:hover:enabled {{ background: {p['BG_HOVER']}; border-color: {p['BORDER_HOVER']}; }}
    QPushButton[role="profile"]:checked {{
        background: {p['ACCENT_SOFT']}; color: {p['ACCENT']};
        border: 1px solid {p['ACCENT']}; font-weight: 700;
    }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
        min-height: {content_height}px; padding: 5px 10px;
        border: 1px solid {BORDER}; border-radius: 6px; background: {INPUT};
        selection-background-color: {ACCENT}; selection-color: {ON_ACCENT};
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {ACCENT}; }}
    QComboBox {{ padding-right: 30px; }}
    QComboBox::drop-down {{ width: 26px; border: none; }}
    QComboBox::down-arrow {{ image: none; }}
    QAbstractSpinBox QLineEdit {{ min-height: 0; padding: 0; border: none; background: transparent; }}
    QToolButton[role="stepButton"] {{ min-height: 0; padding: 0; border: none; border-radius: 4px; background: transparent; }}
    QToolButton[role="stepButton"]:hover {{ background: {BUTTON_HOVER}; }}
    QToolButton[role="stepButton"]:focus {{ border: 1px solid {ACCENT}; }}
    QToolButton[role="stepButton"]:disabled {{ color: {DISABLED}; background: transparent; }}
    QComboBox QAbstractItemView {{
        background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER};
        selection-background-color: {SELECTION}; selection-color: {TEXT}; padding: 4px;
    }}
    QComboBox QAbstractItemView::item {{ min-height: 28px; padding: 4px 8px; }}
    QCheckBox {{ min-height: 32px; spacing: 10px; padding: 0 2px; border: 1px solid transparent; }}
    QCheckBox:focus {{ border-color: {ACCENT}; border-radius: 4px; }}
    QCheckBox::indicator, QAbstractItemView::indicator {{ width: 20px; height: 20px; }}
    QTableView, QListWidget, QTextBrowser, QPlainTextEdit {{
        background: {INPUT}; color: {TEXT}; border: 1px solid {DIVIDER};
        selection-background-color: {SELECTION}; selection-color: {TEXT};
        alternate-background-color: {BG}; gridline-color: {DIVIDER};
    }}
    QTextBrowser, QPlainTextEdit {{ padding: 8px; border-radius: 6px; }}
    QWidget#logSidebar {{ background: {p['BG_CARD']}; border-radius: 0; border-left: 1px solid {DIVIDER}; }}
    QWidget#logSidebar QPlainTextEdit {{ border: none; padding: 0; background: {p['BG_CARD']}; }}
    QWidget#logSidebar QToolButton, QWidget#logSidebar QPushButton {{ padding: 4px 7px; min-height: 24px; }}
    QSplitter#logSplitter::handle {{ background: {BG}; }}
    QSplitter#logSplitter::handle:hover {{ background: {DIVIDER}; }}
    QToolButton#logRailButton {{ padding: 6px 2px; }}
    QTableView::item {{ padding: 6px; }}
    QHeaderView::section {{
        background: {p['BG_SUB']}; color: {TEXT_DIM}; padding: 8px;
        border: none; border-bottom: 1px solid {DIVIDER};
    }}
    QListWidget::item {{ min-height: 26px; padding: 8px 10px; border-bottom: 1px solid {DIVIDER}; }}
    QListWidget::item:hover {{ background: {BUTTON_HOVER}; }}
    QListWidget::item:selected {{ background: {SELECTION}; color: {TEXT}; }}
    QScrollArea {{ border: none; background: transparent; }}
    QWidget#taskBody, QWidget#activityBody, QWidget#sniperBody,
    QWidget#settingsBody, QWidget#windowBody, QWidget#profileBody {{ background: {SURFACE}; }}
    QFrame#toolGroup {{ background: {SURFACE}; border: 1px solid {DIVIDER}; border-radius: 8px; }}
    QFrame#activityCard {{ background: {SURFACE}; border: 1px solid {DIVIDER}; border-radius: 8px; }}
    QScrollArea#roleStrip, QWidget#roleStripBody {{ background: transparent; border: none; }}
    QPushButton:disabled, QToolButton:disabled, QLineEdit:disabled, QComboBox:disabled,
    QSpinBox:disabled, QDoubleSpinBox:disabled {{
        color: {DISABLED}; background: {DISABLED_BG}; border-color: {DIVIDER};
    }}
    QCheckBox:disabled {{ color: {DISABLED}; }}
    QPushButton[role="link"], QToolButton[role="link"] {{ border: 1px solid transparent; background: transparent; padding: 2px 6px; min-height: 22px; }}
    QPushButton[role="toolbar"] {{ color: {TEXT}; padding: 3px 9px; min-height: 26px; }}
    QPushButton[role="toolbar"]:checked {{ color: {ACCENT}; background: {p['ACCENT_SOFT']}; border-color: {p['ACCENT_BORDER']}; font-weight: 600; }}
    QPushButton:pressed, QToolButton:pressed {{ background: {SELECTION}; }}
    QPushButton[role="link"] {{ color: {ACCENT}; font-weight: 600; }}
    QPushButton[role="toolbar"]:hover, QPushButton[role="link"]:hover {{ background: {BUTTON_HOVER}; }}
    QPushButton[role="toolbar"]:focus, QPushButton[role="link"]:focus {{ border-color: {ACCENT}; }}
    QLabel[role="avatar"] {{ background: {SELECTION}; color: {TEXT_DIM}; border-radius: 4px; font-size: 17px; }}
    QListWidget#dailySteps {{ border: 1px solid {DIVIDER}; border-radius: 8px; background: {SURFACE}; }}
    QListWidget#dailySteps::item {{ padding: 0; border-bottom: 1px solid {DIVIDER}; }}
    QTabBar#taskTabs {{ background: {SURFACE}; }}
    QTabBar#taskTabs::tab {{ background: transparent; padding: 10px 14px; border: none; }}
    QTabBar#taskTabs::tab:selected {{ color: {ACCENT}; }}
    QTabBar#taskTabs::tab:focus {{ background: {SELECTION}; }}
    QTabBar#taskTabs::tab:disabled {{ color: {DISABLED}; }}
    QStatusBar {{ background: {SIDEBAR}; color: {TEXT_DIM}; border-top: 1px solid {DIVIDER}; }}
    QStatusBar::item {{ border: none; }}
    QToolTip {{ color: {TEXT}; background: {SURFACE}; border: 1px solid {BORDER}; padding: 6px; }}
    QScrollBar:vertical {{ background: {BG}; width: 24px; margin: 24px 0 24px 0; border: none; }}
    QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 5px; margin: 1px 4px; min-height: 40px; }}
    QScrollBar::handle:vertical:hover, QScrollBar::handle:vertical:pressed {{ background: {TEXT_DIM}; }}
    QScrollBar::sub-line:vertical {{ background: {SIDEBAR}; height: 24px; width: 24px; subcontrol-position: top; subcontrol-origin: margin; border-radius: 4px; }}
    QScrollBar::add-line:vertical {{ background: {SIDEBAR}; height: 24px; width: 24px; subcontrol-position: bottom; subcontrol-origin: margin; border-radius: 4px; }}
    QScrollBar::sub-line:vertical:hover, QScrollBar::add-line:vertical:hover {{ background: {BUTTON_HOVER}; }}
    QScrollBar:horizontal {{ background: {BG}; height: 24px; margin: 0 24px 0 24px; border: none; }}
    QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 5px; margin: 4px 1px; min-width: 40px; }}
    QScrollBar::handle:horizontal:hover, QScrollBar::handle:horizontal:pressed {{ background: {TEXT_DIM}; }}
    QScrollBar::sub-line:horizontal {{ background: {SIDEBAR}; width: 24px; height: 24px; subcontrol-position: left; subcontrol-origin: margin; border-radius: 4px; }}
    QScrollBar::add-line:horizontal {{ background: {SIDEBAR}; width: 24px; height: 24px; subcontrol-position: right; subcontrol-origin: margin; border-radius: 4px; }}
    QScrollBar::sub-line:horizontal:hover, QScrollBar::add-line:horizontal:hover {{ background: {BUTTON_HOVER}; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical, QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
    """


def apply_theme(app: QApplication, appearance="light") -> None:
    global _CURRENT_APPEARANCE
    appearance = "light" if appearance == "light" else "dark"
    if (getattr(app, "_mhxy_theme_applied", None) == appearance
            and app.property("appearance") == appearance
            and app.styleSheet()):
        return
    _CURRENT_APPEARANCE = appearance
    globals().update(PALETTES[appearance])
    if not hasattr(app, "_mhxy_readable_style"):
        app._mhxy_readable_style = _ReadableStyle(QStyleFactory.create("Fusion"))
        app.setStyle(app._mhxy_readable_style)
    if not hasattr(app, "_mhxy_font_applied"):
        font = QFont(FONT_FAMILY)
        font.setPixelSize(FONT_SIZE)
        font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        app.setFont(font)
        app._mhxy_font_applied = QFontMetrics(font).height()
    palette = _PALETTE_CACHE.get(appearance)
    if palette is None:
        palette = QPalette()
        roles = {
            "Window": SURFACE, "Base": INPUT, "AlternateBase": BG,
            "Text": TEXT, "WindowText": TEXT, "ButtonText": TEXT, "Button": SURFACE,
            "Mid": BORDER, "Dark": BORDER, "Highlight": ACCENT, "HighlightedText": ON_ACCENT,
            "ToolTipBase": SURFACE, "ToolTipText": TEXT, "PlaceholderText": TEXT_DIM,
        }
        for role, color in roles.items():
            palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
        for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
            palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(DISABLED))
        for role in (QPalette.ColorRole.Base, QPalette.ColorRole.Button):
            palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(DISABLED_BG))
        palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Highlight, QColor(DISABLED))
        palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.HighlightedText, QColor(DISABLED_BG))
        _PALETTE_CACHE[appearance] = palette
    qss_key = (appearance, app._mhxy_font_applied)
    qss = _QSS_CACHE.get(qss_key)
    if qss is None:
        qss = _style_sheet(app._mhxy_font_applied)
        _QSS_CACHE[qss_key] = qss
    frozen = [w for w in app.topLevelWidgets() if w.isVisible() and w.updatesEnabled()]
    for w in frozen:
        w.setUpdatesEnabled(False)
    try:
        app.setPalette(palette)
        app.setStyleSheet(qss)
        app.setProperty("appearance", appearance)
        app._mhxy_theme_applied = appearance
        events().changed.emit()
    finally:
        for w in frozen:
            w.setUpdatesEnabled(True)
