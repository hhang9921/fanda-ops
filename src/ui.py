from PySide6.QtCore import (
    QEvent,
    QObject,
    QPointF,
    QSize,
    QStandardPaths,
    QTime,
    QTimer,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTimeEdit,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFontDatabase,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QShortcut,
    QSyntaxHighlighter,
    QTextCursor,
    Qt,
)
import sys, threading, traceback, weakref
from pathlib import Path
from store import display
from store import APP

ROOT = Path(__file__).parent
import appearance
from appearance import color, style, set_icon, logo_icon
import i18n
from i18n import tr, bind, choice


def box(*items, h=False, pad=0, name="", gap=8):
    w = QWidget()
    w.setObjectName(name or "layoutGroup")
    l = (QHBoxLayout if h else QVBoxLayout)(w)
    l.setContentsMargins(pad, pad, pad, pad)
    l.setSpacing(gap)
    for x in items:
        if x is None:
            l.addStretch()
        elif isinstance(x, tuple):
            l.addWidget(*x)
        else:
            l.addWidget(x)
    return w


def row(*a, **kw):
    return box(*a, h=True, **kw)


def raw_label(t, name=""):
    x = QLabel(t)
    x.setTextFormat(Qt.PlainText)
    x.setObjectName(name)
    return x


def label(t, name=""):
    widget = raw_label(t, name)
    if t.strip() in i18n.keys:
        bind(widget, t)
    return widget


def edit(value="", hint=""):
    x = QLineEdit(str(value))
    if hint:
        bind(x, hint, "placeholderText")
    return x


class TabClose(QAbstractButton):
    def __init__(self, description):
        super().__init__()
        self.setFixedSize(26, 18)
        bind(self, description, "toolTip")
        bind(self, description, "accessibleName")
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(
            QPen(QColor(color("text") if self.underMouse() else color("muted")), 1.5)
        )
        painter.drawLine(7, 5, 15, 13)
        painter.drawLine(15, 5, 7, 13)
        painter.end()


class WorkspaceTabs(QTabWidget):
    """Keep fixed pages plain and put the same close control on every document."""

    def add_closable(self, page, title, icon=None, description="关闭标签页"):
        index = self.addTab(page, icon or QIcon(), title)
        close = TabClose(description)

        def request_close():
            # Other tabs may have closed or moved since this button was created.
            current = self.indexOf(page)
            if current >= 0:
                self.tabCloseRequested.emit(current)

        close.clicked.connect(request_close)
        self.tabBar().setTabButton(index, QTabBar.RightSide, close)
        return index


class PasswordEdit(QLineEdit):
    def __init__(self):
        super().__init__()
        self.eye = QToolButton(self)
        self.eye.setFixedSize(28, 26)
        self.eye.setIconSize(QSize(19, 19))
        self.eye.setCheckable(True)
        self.eye.setCursor(Qt.PointingHandCursor)
        style(
            self.eye,
            """
            QToolButton {border:none;background:transparent;padding:0}
            QToolButton:hover {background:@tint}
        """,
        )
        self.setTextMargins(0, 0, 30, 0)
        self.eye.toggled.connect(self.reveal)
        self.reveal(False)
        self.textChanged.connect(self.reset_empty)

    def reveal(self, visible):
        self.setEchoMode(QLineEdit.Normal if visible else QLineEdit.Password)
        icon = "eye-off.svg" if visible else "eye.svg"
        set_icon(self.eye, icon[:-4])
        title = "隐藏密码" if visible else "显示密码"
        bind(self.eye, title, "toolTip")
        bind(self.eye, title, "accessibleName")
        if self.eye.hasFocus():
            self.setFocus()

    def reset_empty(self, text):
        if not text:
            self.eye.setChecked(False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.eye.move(
            self.width() - self.eye.width() - 4,
            (self.height() - self.eye.height()) // 2,
        )

    def hideEvent(self, event):
        self.eye.setChecked(False)
        super().hideEvent(event)


def combo(items, current=None):
    x = QComboBox()
    x.addItems(list(items))
    if current != None:
        x.setCurrentText(str(current))
    return x


def check(title, value=False):
    x = bind(QCheckBox(), title)
    x.setChecked(bool(value))
    return x


def warn(msg):
    QMessageBox.warning(QApplication.activeWindow(), tr(APP), tr(str(msg))[:1600])


def confirm(msg):
    return (
        QMessageBox.question(
            QApplication.activeWindow(),
            tr(APP),
            tr(msg),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        == QMessageBox.Yes
    )


def ask(t, v="", password=False):
    if password:
        field = PasswordEdit()
        field.setText(v)
        accepted = form(tr(APP), [(t, field)])
        value = field.text() if accepted else None
        field.clear()
        return value
    text, ok = QInputDialog.getText(
        QApplication.activeWindow(),
        tr(APP),
        t,
        QLineEdit.Normal,
        v,
    )
    return text if ok else None


def guard(fn, *a):
    try:
        return fn(*a)
    except Exception as e:
        warn(str(e) or type(e).__name__)


def btn(title, fn, name="", icon=""):
    b = QPushButton(title)
    if title.strip() in i18n.keys:
        bind(b, title)
    b.setObjectName(name)
    b.clicked.connect(lambda: guard(fn))
    if icon:
        set_icon(
            b,
            icon,
            (
                "text"
                if name == "nav"
                else "on-primary" if name == "primary" else "accent"
            ),
        )
    return b


def form(title, fields, ok="确定", width=460):
    dlg = QDialog(QApplication.activeWindow())
    dlg.setWindowTitle(tr(title))
    dlg.setMinimumWidth(width)
    l = QFormLayout(dlg)
    l.setSpacing(14)
    l.setContentsMargins(22, 22, 22, 22)
    for t, x in fields:
        if t:
            l.addRow(tr(t), x)
        else:
            l.addRow(x)
    actions = QHBoxLayout()
    actions.setSpacing(8)
    actions.addStretch()
    actions.addWidget(btn("取消", dlg.reject))
    actions.addWidget(btn(ok, dlg.accept, "primary"))
    l.addRow(actions)
    result = dlg.exec() == QDialog.Accepted
    for _, widget in fields:
        widget.setParent(None)
    dlg.deleteLater()
    return result


def split(*items, vertical=False, sizes=None):
    w = QSplitter(Qt.Vertical if vertical else Qt.Horizontal)
    for x in items:
        w.addWidget(x)
    if sizes:
        w.setSizes(sizes)
    return w


def table():
    t = QTableWidget()
    t.horizontalHeader().setStretchLastSection(True)
    t.verticalHeader().hide()
    t.setAlternatingRowColors(True)
    t.verticalHeader().setDefaultSectionSize(37)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.horizontalHeader().setDefaultSectionSize(165)
    t.setContextMenuPolicy(Qt.ActionsContextMenu)
    copy = bind(QAction(t), "复制所选行")
    copy.setShortcut(QKeySequence.Copy)
    copy.setShortcutContext(Qt.WidgetShortcut)
    copy.triggered.connect(
        lambda: QApplication.clipboard().setText(
            "\t".join(x.text() for x in t.selectedItems())
        )
    )
    t.addAction(copy)
    return t


def fill(t, heads, rows, *, data_headers=False):
    t.setUpdatesEnabled(False)
    t.clearContents()
    t.setRowCount(len(rows))
    t.setColumnCount(len(heads))
    if data_headers:
        t.setHorizontalHeaderLabels(list(heads))
    else:
        i18n.headers(t, heads)
    for i, r in enumerate(rows):
        for j, v in enumerate(r):
            s = display(v)
            item = QTableWidgetItem(s[:2048] + ("…" if len(s) > 2048 else ""))
            if v is None:
                item.setForeground(QColor(color("muted")))
            t.setItem(i, j, item)
    t.setUpdatesEnabled(True)


def font(size):
    f = QFontDatabase.systemFont(QFontDatabase.FixedFont)
    f.setPixelSize(size)
    return f


def editor(text="", size=14):
    w = QPlainTextEdit()
    style(w, "font-family:Menlo,Consolas,monospace;font-size:%dpx;" % size)
    w.setPlainText(text)
    w.setLineWrapMode(QPlainTextEdit.NoWrap)
    return w


class Bridge(QObject):
    done = Signal(object, object)

    def __init__(self):
        super().__init__()
        self.done.connect(self.receive, Qt.QueuedConnection)

    @Slot(object, object)
    def receive(self, fn, value):
        guard(fn, value)


bridge = Bridge()


def work(fn, done=lambda _: None, error=warn):
    def run():
        try:
            value = fn()
        except Exception as e:
            bridge.done.emit(error, e)
        else:
            bridge.done.emit(done, value)

    threading.Thread(target=run, daemon=True).start()


def timer(w, ms, fn):
    t = QTimer(w)
    t.timeout.connect(fn)
    t.start(ms)
    return t
