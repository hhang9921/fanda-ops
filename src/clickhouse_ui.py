"""ClickHouse object details and MergeTree creation tab."""

from ui import *
from PySide6.QtCore import QSignalBlocker
from clickhouse_db import DATES, TYPES, create_sql


class Details(QWidget):
    def __init__(self, browser):
        super().__init__()
        self.browser = browser
        self.obj = None
        self.title = label("", "title")
        self.keys = label("", "muted")
        self.keys.setWordWrap(True)
        self.fields = table()
        self.fields.horizontalHeader().setDefaultSectionSize(178)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(
            row(
                self.title,
                None,
                btn("查看数据", lambda: browser.w.open_table(self.obj), "flat", "eye"),
                btn(
                    "查看建表 SQL",
                    lambda: browser.w.query(
                        "SHOW CREATE TABLE " + browser.db.name(self.obj),
                        quick=self.obj[1],
                        database=self.obj[0],
                    ),
                    "flat",
                    "code",
                ),
            )
        )
        layout.addWidget(self.fields)
        layout.addWidget(self.keys)
        self.hide()
        browser.grid.currentCellChanged.connect(self.select)

    def select(self, index, *_):
        b = self.browser
        if (
            index < 0
            or index >= len(b.targets)
            or not isinstance(b.targets[index], tuple)
        ):
            self.obj = None
            self.hide()
            return
        obj = self.obj = b.targets[index]
        self.title.setText(obj[1])
        self.keys.setText(
            tr("排序键")
            + "  "
            + (b.metadata[obj][0] or "—")
            + "      "
            + tr("分区键")
            + "  "
            + (b.metadata[obj][1] or "—")
        )
        self.fields.setRowCount(0)
        self.show()
        version = b.version

        def loaded(rows):
            if b.w.closed or b.version != version or obj != self.obj:
                return
            if isinstance(rows, Exception):
                self.keys.setText(str(rows))
                return
            fill(self.fields, ["字段名", "类型", "默认值", "注释"], rows)

        work(lambda: b.db.columns(obj), loaded, loaded)


class CreateTable(QWidget):
    def __init__(self, pane, database):
        super().__init__()
        mark = ROOT / "icons" / "remember-check.svg"
        style(
            self,
            """
            QCheckBox::indicator {width:16px;height:16px;border:1px solid @muted;border-radius:4px;background:@surface}
            QCheckBox::indicator:checked {background:@primary;image:url("%s");border-color:@primary}
        """ % mark.as_posix(),
        )
        self.pane = pane
        self.database = database
        self.busy = False
        self.name = edit("", "表名")
        self.name.setMinimumWidth(125)
        self.fields = table()
        self.fields.setAlternatingRowColors(False)
        self.fields.setContextMenuPolicy(Qt.NoContextMenu)
        self.fields.setColumnCount(5)
        i18n.headers(self.fields, ["字段名", "类型", "可空", "默认值", "注释"])
        self.fields.verticalHeader().setDefaultSectionSize(46)
        for i, width in enumerate([163, 220, 70, 138, 152]):
            self.fields.setColumnWidth(i, width)
        self.order = edit("", "按顺序选择字段")
        self.order.setReadOnly(True)
        self.order_names = []
        self.unordered = check("无排序键")
        self.partition = combo([])
        self.partition.setMinimumWidth(176)
        self.preview = editor()
        self.preview.setReadOnly(True)
        from database_ui import Highlight

        self.preview.highlight = Highlight(self.preview.document())
        self.note = label("", "muted")
        self.note.setWordWrap(True)
        self.submit = btn("创建表", self.create, "primary")
        self.choose = btn("选择排序键", self.select_key)
        layout = QVBoxLayout(self)
        self.open_button = btn("在查询中打开", self.open_sql, "flat", "code")
        layout.addWidget(
            row(
                raw_label(database + "  /  " + tr("新建表"), "title"),
                None,
                self.open_button,
            )
        )
        layout.addWidget(
            row(label("表名"), (self.name, 1), label("表引擎"), combo(["MergeTree"]))
        )
        layout.addWidget(
            row(
                label("字段定义", "title"),
                None,
                btn("添加字段", self.add_field, "flat", "plus"),
                btn("移除", self.remove_field, "flat", "remove"),
            )
        )
        layout.addWidget(self.fields, 3)
        layout.addWidget(
            row(
                self.choose,
                (self.order, 1),
                self.unordered,
                label("按月分区"),
                self.partition,
            )
        )
        layout.addWidget(label("预览 SQL", "title"))
        layout.addWidget(self.preview, 2)
        layout.addWidget(
            row(
                (self.note, 1),
                btn("取消", lambda: pane.close_tab(pane.tabs.indexOf(self))),
                self.submit,
            )
        )
        self.name.textChanged.connect(self.update_sql)
        self.partition.currentIndexChanged.connect(self.update_sql)
        self.unordered.toggled.connect(self.update_sql)
        self.add_field()
        self.dirty = False

    def add_field(self):
        i = self.fields.rowCount()
        self.fields.insertRow(i)
        inputs = [edit(), combo(TYPES), check(""), edit("", "值或 now()"), edit()]
        for col, widget in enumerate(inputs):
            self.fields.setCellWidget(i, col, widget)
            widget.installEventFilter(self)
            signal = (
                widget.toggled
                if col == 2
                else widget.currentTextChanged if col == 1 else widget.textChanged
            )
            signal.connect(self.update_sql)
        self.fields.setCurrentCell(i, 0)
        self.fields.scrollToBottom()
        self.update_sql()
        inputs[0].setFocus()

    def eventFilter(self, widget, event):
        if event.type() == QEvent.FocusIn:
            index = self.fields.indexAt(widget.pos())
            if index.isValid():
                self.fields.setCurrentIndex(index)
        return super().eventFilter(widget, event)

    def remove_field(self):
        i = self.fields.currentRow()
        if i >= 0:
            self.fields.removeRow(i)
            self.update_sql()

    def values(self):
        for i in range(self.fields.rowCount()):
            name, kind, null, default, comment = [
                self.fields.cellWidget(i, j) for j in range(5)
            ]
            yield name.text().strip(), kind.currentText(), null.isChecked(), default.text(), comment.text()

    def select_key(self):
        menu = QMenu(self)
        for name, _, nullable, *_ in self.values():
            if name and not nullable:
                action = menu.addAction(name.replace("&", "&&"))
                action.setData(name)
                action.setCheckable(True)
                action.setChecked(name in self.order_names)
        clear = menu.addAction(tr("清除排序"))
        action = menu.exec(self.choose.mapToGlobal(self.choose.rect().bottomLeft()))
        if action is clear:
            self.order_names.clear()
        elif action:
            key = action.data()
            if key in self.order_names:
                self.order_names.remove(key)
            else:
                self.order_names.append(key)
        self.update_sql()

    def update_sql(self):
        self.dirty = True
        fields = list(self.values())
        valid = [name for name, _, nullable, *_ in fields if name and not nullable]
        self.order_names = [key for key in self.order_names if key in valid]
        self.order.setText(", ".join(self.order_names))
        unordered = self.unordered.isChecked()
        self.choose.setEnabled(not unordered)
        self.order.setEnabled(not unordered)
        prior = self.partition.currentData()
        self.partition.blockSignals(True)
        self.partition.clear()
        self.partition.addItem(tr("不分区"), "")
        for name, kind, *_ in fields:
            if name and kind in DATES:
                self.partition.addItem(name, name)
        self.partition.setCurrentIndex(max(0, self.partition.findData(prior)))
        self.partition.blockSignals(False)
        try:
            sql = create_sql(
                self.database,
                self.name.text().strip(),
                fields,
                self.order_names,
                self.partition.currentData(),
                unordered,
            )
        except ValueError as e:
            self.note.setText(tr(str(e)))
            sql = ""
        else:
            self.note.clear()
        self.preview.setPlainText(sql)
        self.submit.setEnabled(bool(sql))
        self.open_button.setEnabled(bool(sql))

    def open_sql(self):
        if self.preview.toPlainText():
            self.pane.query(self.preview.toPlainText(), database=self.database)

    def can_close(self):
        return not self.busy and (not self.dirty or confirm("放弃未保存的表定义？"))

    def create(self):
        d = self.pane.d
        d.writable()
        sql = self.preview.toPlainText()
        if not sql or self.busy:
            return
        name = self.name.text().strip()
        self.busy = True
        self.pane.app.design_writes += 1
        self.setEnabled(False)
        bind(self.note, "执行中…")

        def finish(result):
            self.pane.app.design_writes -= 1
            if self.pane.closed:
                return
            self.busy = False
            self.setEnabled(True)
            if isinstance(result, Exception):
                self.note.setText(str(result)[:350])
                return
            self.pane.remove_page(self)
            b = self.pane.browser
            b.w.search.clear()
            b.current = self.database
            b.reload(select_table=(self.database, name))

        work(lambda: d.query_in(sql, self.database), finish, finish)


class DatabaseSelector(QComboBox):
    """Keep a query's target fixed while refreshing the available databases."""

    def __init__(self, browser, database):
        super().__init__()
        self.browser = browser
        self.addItem(database)
        self.setMinimumWidth(138)
        self.setMaximumWidth(230)
        bind(self, "数据库", "accessibleName")

    def showPopup(self):
        current = self.currentText()
        with QSignalBlocker(self):
            self.clear()
            self.addItems(list(dict.fromkeys([current, *self.browser.names])))
            self.setCurrentText(current)
        super().showPopup()
