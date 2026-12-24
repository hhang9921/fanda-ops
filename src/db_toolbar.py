from i18n import bind, tr
from appearance import style, color, set_icon

"""Compact, keyboard-accessible actions for relational database tabs."""

from PySide6.QtWidgets import QToolBar
from ui import ROOT, QIcon, QSize, Qt, QKeySequence, guard


class ToolStrip(QToolBar):
    def __init__(self):
        super().__init__()
        self.setMovable(False)
        self.setIconSize(QSize(19, 19))
        self.setToolButtonStyle(Qt.ToolButtonIconOnly)
        style(
            self,
            """
            QToolBar { background:@surface; border:0; border-bottom:1px solid @line; padding:3px 5px; spacing:2px }
            QToolButton { background:transparent; border:0; padding:5px; border-radius:4px }
            QToolButton:hover,QToolButton:checked {background:@tint}
            QToolButton:pressed {background:@tint}
            QToolBar::separator {width:1px; background:@line; margin:5px}
        """,
        )
        self.buttons = {}

    def tool(self, icon, title, fn, shortcut=None):
        action = self.addAction(QIcon(str(ROOT / "icons" / (icon + ".svg"))), title)
        bind(action, title)
        action.setObjectName(icon)
        set_icon(action, icon)
        action.triggered.connect(lambda checked=False: guard(fn))
        if shortcut:
            seq = QKeySequence(shortcut)
            action.setShortcut(seq)
            action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            title += "  " + seq.toString(QKeySequence.NativeText)
        bind(action, title, "toolTip")
        button = self.widgetForAction(action)
        bind(button, title, "accessibleName")
        button.setCursor(Qt.PointingHandCursor)
        self.buttons[icon] = button
        return action
