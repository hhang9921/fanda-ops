"""Shared Fanda theme, preference-independent UI assets and window background."""

import math
import re
from pathlib import Path
from functools import lru_cache

from PySide6.QtCore import Qt, QRectF, QSize
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPalette,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QMainWindow

ROOT = Path(__file__).parent
BRAND = ROOT / "brand"
css = (BRAND / "theme.css").read_text(encoding="utf8")


def tokens(source):
    return dict(re.findall(r"--([\w-]+):\s*(#[\da-fA-F]{6})", source))


light, dark = css.split(":root.dark")
THEMES = {"light": tokens(light), "dark": {**tokens(light), **tokens(dark)}}
colors = THEMES["light"]
theme = "light"


def color(role):
    return colors[role]


def render(source):
    return re.sub(r"@([a-z-]+)", lambda m: color(m[1]), source)


def style(widget, template):
    widget.setProperty("themeTemplate", template)
    widget.setStyleSheet(render(template))


@lru_cache(maxsize=128)
def svg_icon(name, ink):
    raw = (ROOT / "icons" / (name + ".svg")).read_bytes()
    svg = QSvgRenderer(re.sub(b"#[0-9A-Fa-f]{6}", ink.encode(), raw))
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    with QPainter(pix) as painter:
        svg.render(painter)
    return QIcon(pix)


def icon(name, role="accent"):
    return svg_icon(name, color(role))


def set_icon(widget, name, role="accent"):
    widget.setProperty("symbol", name)
    widget.setProperty("ink", role)
    widget.setIcon(icon(name, role))


def brand_file(kind, english=False):
    if kind == "icon":
        return BRAND / ("icon-dark.svg" if theme == "dark" else "icon.svg")
    return BRAND / (
        ("label-" if kind == "label" else "")
        + ("Fanda-" if english else "")
        + theme
        + ".svg"
    )


def logo_icon():
    return QIcon(str(brand_file("icon")))


def brand_label(widget, kind, english, title):
    widget.setProperty("brandKind", kind)
    widget.setAccessibleName(title)
    svg = QSvgRenderer(str(brand_file(kind, english)))
    size = svg.defaultSize()
    size.scale(
        136 if kind != "header" else 180,
        36 if kind == "header" else 40,
        Qt.KeepAspectRatio,
    )
    pix = QPixmap(size * 2)
    pix.fill(Qt.transparent)
    with QPainter(pix) as painter:
        svg.render(painter)
    pix.setDevicePixelRatio(2)
    widget.setPixmap(pix)


class Frame(QMainWindow):
    def paintEvent(self, e):
        dark = theme == "dark"
        w, h = self.width(), self.height()
        angle = math.radians(25 if dark else 22)
        x, y = math.cos(angle), math.sin(angle)
        length = (w * x + h * y) / 2
        grad = QLinearGradient(
            w / 2 - x * length,
            h / 2 - y * length,
            w / 2 + x * length,
            h / 2 + y * length,
        )
        stops = (
            [(0, "#1e1929"), (0.6, "#18151f"), (1, "#22233c")]
            if dark
            else [(0.12, "#faf9ff"), (0.6, "#f6f6ff"), (1, "#e9edff")]
        )
        for pos, c in stops:
            grad.setColorAt(pos, QColor(c))
        with QPainter(self) as p:
            p.fillRect(self.rect(), grad)
            p.scale(w * (0.55 if dark else 0.52), h * (0.65 if dark else 0.68))
            glow = QRadialGradient(0 if dark else 0.02 / 0.52, 0, 1)
            c = QColor("#382852" if dark else "#eee8ff")
            glow.setColorAt(0, c)
            c.setAlpha(0)
            glow.setColorAt(0.85, c)
            p.fillRect(QRectF(0, 0, 2, 2), glow)


def nav_icon():
    return color("text") if theme == "dark" else "#817d99"


def stylesheet():
    base = (ROOT / "theme.qss").read_text(encoding="utf8")
    ink = color("text") if theme == "dark" else "#696580"
    active = QColor(color("accent"))
    base += f"""
    QPushButton#nav,QComboBox#language {{color:{ink};font-weight:400}}
    QPushButton#nav:checked {{color:@accent;background:rgba({active.red()},{active.green()},{active.blue()},23);font-weight:600}}
    """
    arrow = (ROOT / "icons" / ("down-" + theme + ".svg")).as_posix()
    base += 'QComboBox::down-arrow {width:14px;height:14px;image:url("' + arrow + '")}'
    base += f"""
    QToolButton#scriptRun::menu-button {{border:0;background:transparent;width:14px}}
    QToolButton#scriptRun::menu-arrow {{width:12px;height:12px;image:url("{arrow}")}}
    """
    suffix = "-light" if theme == "light" else ""
    for state in ("open", "closed"):
        path = (ROOT / "icons" / f"tree-{state}{suffix}.svg").as_posix()
        base += f'QTreeView#databaseTree::branch:has-children:{state} {{image:url("{path}")}}'
    return render(base)


def apply_theme(value):
    global theme, colors
    if value == theme and QApplication.instance().property("fandaTheme") == value:
        return
    theme = value
    colors = THEMES[value]
    app = QApplication.instance()
    palette = QPalette()
    for key, role in dict(
        Window="base",
        WindowText="text",
        Base="surface",
        AlternateBase="surface",
        Button="surface",
        ButtonText="text",
        Text="text",
        Highlight="tint",
        HighlightedText="accent",
        ToolTipBase="surface",
        ToolTipText="text",
        PlaceholderText="muted",
        Link="accent",
    ).items():
        palette.setColor(getattr(QPalette, key), QColor(color(role)))
    app.setProperty("fandaTheme", value)
    app.setPalette(palette)
    app.setStyleSheet(stylesheet())
    for obj in app.allWidgets():
        template = obj.property("themeTemplate")
        if template:
            obj.setStyleSheet(render(template))
        if obj.property("symbol"):
            set_icon(obj, obj.property("symbol"), obj.property("ink"))
        if obj.property("tileIcon"):
            obj.setPixmap(
                icon(obj.property("tileIcon"), obj.property("tileRole")).pixmap(32, 32)
            )
        obj.update()
