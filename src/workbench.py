"""Shared desktop workbench controls."""

from ui import *
from PySide6.QtWidgets import QHeaderView, QSizePolicy, QStyledItemDelegate

TOOLS = ("数据传输", "数据同步", "结构同步")
ICONS = ("arrow-left-right", "refresh-cw", "git-compare")


def icon(name):
    return appearance.icon(name)


def listing(widths, height=44):
    t = table()
    t.setShowGrid(False)
    style(
        t,
        """
        QTableWidget {background:@surface;border:1px solid @line;border-radius:12px;alternate-background-color:@surface}
        QTableWidget::item {padding-left:10px;border-bottom:1px solid @line}
        QTableWidget::item:selected {background:@tint;color:@accent}
        QHeaderView::section {background:@base;padding-left:14px;border:0;color:@muted;font-weight:600}
    """,
    )
    t.verticalHeader().setDefaultSectionSize(height)
    head = t.horizontalHeader()
    head.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    head.setStretchLastSection(False)
    t.setColumnCount(len(widths))
    for i, width in enumerate(widths):
        if width:
            t.setColumnWidth(i, width)
        else:
            head.setSectionResizeMode(i, QHeaderView.Stretch)
    return t


def card(title, caption, symbol, action, primary=False):
    button = btn("", action)
    bind(button, title, "accessibleName")
    button.setCursor(Qt.PointingHandCursor)
    button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    button.setFixedHeight(106)
    button.setMinimumWidth(284)
    button.setObjectName("hero" if primary else "card")
    style(
        button,
        """
        QPushButton {border:1px solid @line;border-radius:11px;background:@surface}
        QPushButton:hover, QPushButton:focus {border:2px solid @accent;background:@tint}
        QPushButton#hero {background:@primary;border-color:@primary}
        QPushButton#hero:hover {background:@primary-hover}
        QPushButton#hero:focus {border:2px solid @text}
        QLabel {font-size:13px;color:@muted}
        QLabel#brand {font-size:18px;color:@accent}
        QLabel#headline {font-size:18px;font-weight:700;color:@text}
        QLabel#tile {background:@tint;border-radius:13px}
        QPushButton#hero QLabel {color:@on-primary}
        QPushButton#hero QLabel#tile {background:rgba(255,255,255,40)}
    """,
    )
    image = label("", "tile")
    image.setFixedSize(56, 56)
    image.setAlignment(Qt.AlignCenter)
    image.setProperty("tileIcon", symbol)
    image.setProperty("tileRole", "on-primary" if primary else "accent")
    image.setPixmap(appearance.icon(symbol, image.property("tileRole")).pixmap(32, 32))
    arrow = label("↗", "brand")
    arrow.setAlignment(Qt.AlignTop)
    arrow.setFixedHeight(56)
    copy = box(label(title, "headline"), label(caption), gap=6)
    copy.setFixedHeight(58)
    body = row(image, (copy, 1), arrow, gap=9)
    body.setAttribute(Qt.WA_TransparentForMouseEvents)
    layout = QHBoxLayout(button)
    layout.setContentsMargins(14, 0, 14, 0)
    layout.addWidget(body)
    return button


def database_route(profile, profiles, session=None, *, multiline=False):
    """Show the configured SSH hop separately from the database endpoint."""
    tunnel = profile.get("tunnel")
    if not tunnel:
        return tr("直连")
    ssh = profiles.get(tunnel)
    if not ssh:
        return tr("SSH 隧道") + " · " + tr("SSH 配置不存在")
    host, port = ssh["host"], ssh["port"]
    transport = getattr(getattr(session, "d", None), "ssh", None)
    if transport is not None:
        try:
            host, port = transport.getpeername()[:2]
        except OSError:
            pass
    if ":" in host and not host.startswith("["):
        host = "[" + host + "]"
    sep = "\n" if multiline else " · "
    return f'{tr("SSH 隧道")} · {ssh["name"]}{sep}{host}:{port}'


def connection_method(profile, profiles, session=None):
    if session is not None:
        profile = session.p
        transport = getattr(getattr(session, "d", None), "ssh", None)
        if transport is not None:
            try:
                return "SSH 隧道  ·  " + transport.getpeername()[0]
            except OSError:
                pass
    tunnel = profile.get("tunnel")
    if not tunnel:
        return "直连"
    return "SSH 隧道  ·  " + profiles.get(tunnel, {}).get("host", "服务器未知")


class OpenAction(QStyledItemDelegate):
    def paint(self, painter, option, index):
        if appearance.theme != "dark":
            return super().paint(painter, option, index)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(color("primary")))
        rect = option.rect.adjusted(9, 10, -9, -10)
        painter.drawRoundedRect(rect, 5, 5)
        painter.setPen(QColor(color("on-primary")))
        painter.drawText(rect, Qt.AlignCenter, index.data())
        painter.restore()


def homepage(w):
    w.recent = listing([0, 118, 0, 246, 142, 78, 102], 49)
    w.recent.setItemDelegateForColumn(6, OpenAction(w.recent))
    style(
        w.recent.verticalScrollBar(),
        """
        QScrollBar:vertical {width:9px;background:@surface;border:0;margin:2px}
        QScrollBar::handle:vertical {background:@line;border-radius:3px;min-height:25px}
        QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
        QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent}
    """,
    )
    w.session_timer = timer(w, 1000, w.update_recent_status)
    w.recent.cellDoubleClicked.connect(
        lambda i, j: guard(w.open_recent, i) if j != 6 else None
    )
    w.recent.cellClicked.connect(
        lambda i, j: guard(w.open_recent, i) if j == 6 else None
    )
    w.search = edit("", "搜索连接名称或地址")
    w.search.setFixedWidth(310)
    w.search_icon = w.search.addAction(icon("search"), QLineEdit.LeadingPosition)
    w.search.setToolTip("⌘ K" if sys.platform == "darwin" else "Ctrl+K")
    w.search.returnPressed.connect(
        lambda: guard(w.open_recent, max(0, w.recent.currentRow()))
    )
    w.filter = QTabBar()
    w.filter.setDrawBase(False)
    w.filter.setExpanding(False)
    w.filter.setObjectName("filter")
    for title in ["全部", "服务器", "数据库"]:
        i18n.tab(w.filter, w.filter.addTab(""), title)
    w.search.textChanged.connect(w.refresh_recent)
    w.filter.currentChanged.connect(w.refresh_recent)
    w.empty = label("暂无最近连接，可通过上方快捷操作新建连接。", "muted")
    w.empty.setAlignment(Qt.AlignCenter)
    tools = [label("数据工具", "title")]
    for i, title in enumerate(TOOLS):
        tools.append(btn("  " + title, lambda i=i: w.sync(mode=i), "flat", ICONS[i]))
        if i < 2:
            tools.append(label("│", "muted"))
    return box(
        label("快捷操作", "brand"),
        row(
            (
                card(
                    "新建 SSH 连接",
                    "连接远程服务器",
                    "square-terminal",
                    lambda: w.profile(1),
                    True,
                ),
                1,
            ),
            (
                card(
                    "新建数据库连接",
                    "MySQL · PostgreSQL · Redis · ClickHouse",
                    "database",
                    lambda: w.profile(2),
                ),
                1,
            ),
            (card("新建查询", "编写和执行 SQL", "new-query", w.new_query), 1),
            gap=18,
        ),
        row(*tools, None, gap=20),
        row(label("最近连接", "brand"), w.filter, None, w.search, gap=22),
        (w.recent, 1),
        (w.empty, 1),
        gap=18,
        pad=26,
    )


def recent_time(value):
    from datetime import datetime

    if not value:
        return "—"
    stamp = datetime.fromtimestamp(value)
    now = datetime.now()
    elapsed = (now - stamp).total_seconds()
    if elapsed < 60:
        return tr("刚刚")
    if elapsed < 3600:
        return tr("{n} 分钟前", n=int(elapsed // 60))
    days = (now.date() - stamp.date()).days
    return stamp.strftime(
        tr("今天") + " %H:%M"
        if not days
        else tr("昨天") + " %H:%M" if days == 1 else "%m-%d %H:%M"
    )
