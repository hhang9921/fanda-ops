"""Responsive workspace frame. The page stack stays mounted while the rail folds."""

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import QWidget, QHBoxLayout, QPushButton, QSizePolicy, QLabel
import appearance
from ui import box, btn, tr


class Workspace(QWidget):
    def __init__(self, main):
        super().__init__()
        self.setObjectName("layoutGroup")
        self.main = main
        self.collapsed = False
        self.overlay = False
        self.current_layout = None
        self.stack = main.stack
        self.stack.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        layout = QHBoxLayout(self)
        layout.addWidget(self.stack)
        self.shade = QPushButton(self)
        self.shade.setFocusPolicy(Qt.NoFocus)
        self.shade.setObjectName("shade")
        self.shade.clicked.connect(self.dismiss)
        self.shade.hide()
        self.fold = btn("", self.toggle, "nav")
        self.fold.setAttribute(Qt.WA_LayoutUsesWidgetRect, True)
        self.rail = box(*main.rail, None, self.fold, pad=10, gap=5, name="rail")
        self.rail.setParent(self)
        self.arrow = QLabel(main.rail[3])
        self.arrow.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.escape = QShortcut(QKeySequence("Esc"), self, activated=self.dismiss)
        self.escape.setEnabled(False)

    def toggle(self):
        if self.width() < 1280:
            self.overlay = not self.overlay
        else:
            self.collapsed = not self.collapsed
        self.arrange(force=True)

    def dismiss(self):
        if self.overlay:
            self.overlay = False
            self.arrange(force=True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def arrange(self, force=False):
        width = self.width()
        narrow = width < 1280
        if not narrow:
            self.overlay = False
        compact = not self.overlay if narrow else self.collapsed
        side = 68 if compact else max(178, min(round(width * 0.15), 222))
        reserved = 68 if narrow else side
        self.rail.setGeometry(0, 0, side, self.height())
        self.shade.setGeometry(self.rect())
        geometry = (
            side,
            narrow,
            self.overlay,
            width < 1500,
            width - reserved - 8 < 1200,
        )
        if not force and geometry == self.current_layout:
            return
        self.current_layout = geometry
        self.layout().setContentsMargins(reserved, 0, 8, 8)
        self.main.head.setFixedHeight(58 if narrow else 64)
        self.main.head.layout().setContentsMargins(14 if compact else 20, 0, 16, 0)
        self.escape.setEnabled(self.overlay)
        self.shade.setVisible(self.overlay)
        self.rail.setStyleSheet(
            appearance.render(
                "QWidget#rail{background:@surface;border-right:1px solid @line}"
            )
            if self.overlay
            else ""
        )
        if self.overlay:
            self.shade.raise_()
            self.rail.raise_()
        self.update_buttons(compact, side)
        self.main.resize_cards(width - reserved - 8)
        widths = (116, 186, 133, 80, 106) if width < 1500 else (118, 246, 142, 78, 102)
        if getattr(self, "widths", None) != widths:
            self.widths = widths
            for j, v in zip((1, 3, 4, 5, 6), widths):
                self.main.recent.setColumnWidth(j, v)

    def update_buttons(self, compact, side):
        ink = appearance.nav_icon()
        fold_text = tr("展开侧栏" if compact else "收起侧栏")
        self.fold.setToolTip(fold_text)
        self.fold.setAccessibleName(fold_text)
        self.fold.setProperty("symbol", "panel-open" if compact else "panel-close")
        self.fold.setProperty("ink", "text")
        for button in [*self.main.rail, self.fold]:
            button.setFixedSize(side - 20, 46)
            button.setIconSize(QSize(18, 18))
            button.setText("" if compact else "   " + button.accessibleName())
            button.setIcon(
                appearance.svg_icon(
                    button.property("symbol"),
                    appearance.color("accent") if button.isChecked() else ink,
                )
            )
            align = (
                "text-align:center;padding:0"
                if compact
                else "text-align:left;padding:0 0 0 16px"
            )
            button.setStyleSheet("QPushButton#nav{" + align + "}")
        self.arrow.setPixmap(appearance.svg_icon("chevron-right", ink).pixmap(14, 14))
        self.arrow.setGeometry(side - 49, 16, 14, 14)
        self.arrow.setVisible(not compact)
