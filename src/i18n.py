"""Translate UI-owned text only. Never scan editor contents or user data."""

import json
from pathlib import Path
from PySide6.QtCore import Qt, QLocale, QSignalBlocker
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QComboBox, QWidget, QTabWidget, QTreeWidget
from appearance import brand_label, set_icon


def load(code):
    data = json.loads(
        (Path(__file__).parent / "locales" / (code + ".json")).read_text(
            encoding="utf8"
        )
    )
    return {
        **data["common"],
        **data["ui"],
        **data["desktop"],
        "product": data["product"],
        "productLabel": data["productLabel"],
    }


zh = load("zh-CN")
en = load("en-US")
keys = {v: k for k, v in zh.items()}
language = "zh-CN"


def english():
    return language == "en-US"


def tr(source, **values):
    text = source
    if english() and source.strip() in keys:
        bare = source.strip()
        text = source.replace(bare, en.get(keys[bare], bare))
    return text.format(**values) if values else text


def bind(widget, source, prop="text", **values):
    widget.setProperty("args_" + prop, values or None)
    widget.setProperty("source_" + prop, source)
    show_bound(widget, prop)
    return widget


def show_bound(widget, prop):
    values = widget.property("args_" + prop) or {}
    for key in values.pop("_translate", []):
        values[key] = tr(values[key])
    text = tr(widget.property("source_" + prop), **values)
    widget.setProperty("shown_" + prop, text)
    widget.setProperty(prop, text)


def choice(items, current=None):
    box = QComboBox()
    box.setProperty("translateOptions", True)
    for item in items:
        box.addItem(tr(item), item)
    if current in items:
        box.setCurrentIndex(items.index(current))
    return box


def tab(bar, index, source):
    bar.setProperty("tabSource" + str(index), source)
    bar.setTabText(index, tr(source))


def headers(table, labels):
    table.setProperty("columnSources", list(labels))
    table.setHorizontalHeaderLabels([tr(x) for x in labels])


def translate_object(obj):
    if isinstance(obj, QTabWidget):
        for index in range(obj.count()):
            page = obj.widget(index)
            if page.property("queryKind"):
                obj.setTabText(
                    index,
                    tr(page.property("queryKind"))
                    + " · "
                    + (page.property("queryTarget") or tr("未选库")),
                )
    if obj.property("fileTypes"):
        for i in range(obj.rowCount()):
            item = obj.item(i, 2)
            if item and item.data(Qt.UserRole + 20):
                item.setText(tr(item.data(Qt.UserRole + 20)))
    if isinstance(obj, QTreeWidget) and obj.property("catalog"):
        for index in range(obj.topLevelItemCount()):
            root = obj.topLevelItem(index)
            for j in range(root.childCount()):
                db = root.child(j)
                for k in range(db.childCount()):
                    item = db.child(k)
                    if source := item.data(0, Qt.UserRole + 20):
                        item.setText(0, tr(source))
                        item.setToolTip(0, tr(source))
    for key in obj.dynamicPropertyNames():
        name = bytes(key).decode()
        if name.startswith("source_"):
            prop = name[7:]
            # A later business update may have replaced a loading hint or a status.
            if obj.property(prop) == obj.property("shown_" + prop):
                show_bound(obj, prop)
        elif name.startswith("tabSource"):
            obj.setTabText(int(name[9:]), tr(obj.property(name)))
        elif name == "columnSources":
            headers(obj, obj.property(name))
        elif name == "translateOptions":
            with QSignalBlocker(obj):
                for i in range(obj.count()):
                    obj.setItemText(i, tr(obj.itemData(i)))
        elif name == "brandKind":
            brand_label(obj, obj.property(name), english(), tr(zh["product"]))
        elif name == "symbol" and isinstance(obj, QAction):
            set_icon(obj, obj.property(name), obj.property("ink"))


def set_language(code, refresh=False):
    global language
    if (
        not refresh
        and language == code
        and QApplication.instance().property("fandaLanguage") == code
    ):
        return
    language = code
    locale = QLocale(code)
    QLocale.setDefault(locale)
    app = QApplication.instance()
    app.setProperty("fandaLanguage", code)
    app.setApplicationDisplayName(tr(zh["productLabel"]))
    for w in app.allWidgets():
        if w.isWindow():
            w.setLocale(locale)
        translate_object(w)
        for action in QWidget.actions(w):
            translate_object(action)
