"""Non-modal, per-table design tab with an inline SQL review step."""

import re
from contextlib import nullcontext
from PySide6.QtCore import QSignalBlocker, QPersistentModelIndex
from PySide6.QtWidgets import QListView
from ui import *
from db_toolbar import ToolStrip
from table_metadata import snapshot, section

TYPES = (
    "VARCHAR",
    "CHAR",
    "TEXT",
    "INT",
    "BIGINT",
    "SMALLINT",
    "DATE",
    "TIMESTAMP",
    "DECIMAL",
    "BOOLEAN",
    "JSON",
)
HEADERS = ["名", "类型", "长度", "小数点", "非空", "生成列", "键", "注释", "默认值"]


def field_row(r, keys):
    name, kind, required, generated, comment, default = r[:6]
    m = re.fullmatch(r"(.+?)\((\d+)(?:,(\d+))?\)(.*)", kind)
    dtype, length, scale = (m[1] + m[4], m[2], m[3] or "") if m else (kind, "", "")
    return [
        name,
        dtype,
        length,
        scale,
        "✓" if required else "",
        "✓" if generated else "",
        f"PK {keys.index(name)+1}" if name in keys else "",
        comment or "",
        default,
    ]


class TableDesign(QWidget):
    sections = ("索引", "外键", "触发器", "检查", "选项")

    def __init__(self, pane, obj):
        super().__init__()
        self.pane, self.obj, self.db = pane, tuple(obj), pane.d
        self.database = pane.browser.current if self.db.pg else obj[0]
        self.table_name = self.db.name(obj)
        self.title = tr("设计表") + " · " + ".".join(obj)
        self.busy = self.dirty = False
        self.version = 0
        self.snapshot = None
        self.review = None
        self.bar = ToolStrip()
        self.save_action = self.bar.tool("commit", "保存 · 预览 SQL", self.preview)
        self.add_action = self.bar.tool("insert", "新增字段", self.add_field)
        self.reset_action = self.bar.tool("undo", "撤销全部未保存修改", self.reset)
        self.remove_action = self.bar.tool(
            "remove", "移除选中的新增字段", self.remove_draft
        )
        self.bar.addSeparator()
        self.reload_action = self.bar.tool("refresh-cw", "刷新表结构", self.load)
        self.advanced_action = self.bar.tool(
            "square-pen", "编写 ALTER 语句", self.advanced
        )
        self.bar.addWidget(
            label("   " + pane.p["name"] + "  /  " + self.table_name, "muted")
        )
        self.pages = QTabWidget()
        style(
            self.pages,
            """
          QTabWidget::tab-bar{alignment:center}
          QTabBar::tab{padding:7px 13px;border:0;background:transparent}
          QTabBar::tab:selected{background:@tint;color:@accent;border-radius:5px}
          QHeaderView::section {padding:6px}
          QTableWidget::item:selected{color:@accent;background:@tint}
        """,
        )
        self.fields = table()
        self.fields.verticalHeader().setDefaultSectionSize(32)
        self.fields.horizontalHeader().setStretchLastSection(False)
        self.fields.setEditTriggers(
            QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
        )
        self.fields.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.pages.addTab(self.fields, "字段")
        self.extra = {}
        for title in self.sections:
            t = table()
            self.extra[self.pages.addTab(t, title)] = t
        self.comment = QPlainTextEdit()
        bind(self.comment, "填写表注释", "placeholderText")
        self.pages.addTab(
            box(label("表注释", "title"), (self.comment, 1), pad=16), "注释"
        )
        self.sql = editor()
        self.sql.setReadOnly(True)
        self.apply_button = btn("确认执行", self.apply, "primary")
        self.preview_index = self.pages.addTab(
            box(
                (self.sql, 1),
                row(
                    label("结构变更可能锁表，请先备份。", "muted"),
                    None,
                    btn("返回字段", lambda: self.pages.setCurrentIndex(0)),
                    self.apply_button,
                ),
                pad=10,
            ),
            "SQL 预览",
        )
        for index in range(self.pages.count()):
            i18n.tab(self.pages, index, self.pages.tabText(index))
        self.note = label("", "muted")
        self.note.setWordWrap(True)
        self.discard = btn("放弃修改并关闭", self.discard_close)
        self.discard.hide()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        layout.addWidget(self.bar)
        layout.addWidget(self.pages, 1)
        layout.addWidget(row((self.note, 1), self.discard, pad=5))
        self.fields.itemChanged.connect(self.changed)
        self.fields.currentCellChanged.connect(self.update_remove)
        self.comment.textChanged.connect(self.changed)
        self.pages.currentChanged.connect(self.show_section)
        QShortcut(QKeySequence.Save, self, activated=self.preview).setContext(
            Qt.WidgetWithChildrenShortcut
        )

    def alive(self):
        return not self.pane.closed and self.pane.tabs.indexOf(self) >= 0

    def load(self):
        if self.busy or self.dirty:
            return
        self.busy = True
        self.version += 1
        bind(self.note, "正在读取表结构…")
        self.pages.setEnabled(False)
        self.bar.setEnabled(False)

        def ready(result):
            if not self.alive():
                return
            self.busy = False
            self.bar.setEnabled(True)
            if isinstance(result, Exception):
                self.note.setText("读取失败，请刷新重试 · " + str(result)[:240])
                for action in self.bar.actions():
                    action.setEnabled(action == self.reload_action)
                return
            self.snapshot = result
            self.pages.setEnabled(True)
            self.writable = self.can_edit(result)
            self.comment.setReadOnly(not self.writable)
            self.add_action.setEnabled(self.writable)
            self.advanced_action.setEnabled(self.writable)
            self.reset()

        work(self.read_structure, ready, ready)

    def read_structure(self):
        return snapshot(self.db, self.obj)

    def can_edit(self, result):
        return not self.pane.p.get("readonly") and result[0][0][7] in (
            "BASE TABLE",
            "r",
            "p",
        )

    def reset(self):
        rows, keys = self.snapshot
        self.n = len(rows)
        self.pages.setCurrentIndex(0)
        with QSignalBlocker(self.fields), QSignalBlocker(self.comment):
            self.fields.setRowCount(0)
            fill(self.fields, HEADERS, [field_row(r, keys) for r in rows])
            for j, width in enumerate([158, 168, 66, 68, 56, 68, 62, 214, 132]):
                self.fields.setColumnWidth(j, width)
            for i in range(self.n):
                for j in range(len(HEADERS)):
                    item = self.fields.item(i, j)
                    if j or not self.writable:
                        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                    item.setToolTip(item.text())
                    if j in (4, 5, 6):
                        item.setTextAlignment(Qt.AlignCenter)
            self.comment.setPlainText(rows[0][6] or "")
        self.mark(False)
        self.update_remove()
        self.note.setText(
            f"{self.n} 个字段　"
            + (
                "双击名称重命名，点 ＋ 新增字段，保存前可预览 SQL。"
                if self.writable
                else "只读结构"
            )
        )

    def mark(self, dirty):
        self.dirty = dirty
        self.review = None
        self.reload_action.setEnabled(not dirty)
        self.save_action.setEnabled(self.writable)
        self.reset_action.setEnabled(dirty)
        self.apply_button.setEnabled(False)
        self.discard.hide()
        self.pane.tabs.setTabText(
            self.pane.tabs.indexOf(self), self.title + (" *" if dirty else "")
        )

    def changed(self):
        if not self.snapshot or self.busy:
            return
        rows = self.snapshot[0]
        self.mark(
            self.fields.rowCount() != self.n
            or self.comment.toPlainText() != (rows[0][6] or "")
            or any(self.fields.item(i, 0).text() != r[0] for i, r in enumerate(rows))
        )
        self.note.setText(
            "有未保存的修改，点保存预览 SQL。" if self.dirty else "无待保存修改"
        )

    def update_remove(self):
        self.remove_action.setEnabled(
            self.snapshot is not None and self.fields.currentRow() >= self.n
        )

    def remove_draft(self):
        i = self.fields.currentRow()
        if i >= self.n:
            self.fields.removeRow(i)
            self.changed()
            self.update_remove()

    def add_field(self):
        self.pages.setCurrentIndex(0)
        t = self.fields
        i = t.rowCount()
        kind = combo(TYPES)
        kind.setView(QListView())
        style(
            kind,
            "QComboBox{combobox-popup:0;padding:3px 6px} QListView::item{padding:5px}",
        )
        kind.setMaxVisibleItems(len(TYPES))
        kind.view().setMinimumWidth(180)
        with QSignalBlocker(t):
            t.insertRow(i)
            for j in range(len(HEADERS)):
                item = QTableWidgetItem("255" if j == 2 else "")
                if j not in (0, 2, 3):
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                t.setItem(i, j, item)
            t.setCellWidget(i, 1, kind)
            t.setRowHeight(i, 38)

        index = QPersistentModelIndex(t.model().index(i, 1))

        def type_changed(name):
            row_index = index.row()
            if row_index < self.n:
                return
            for j, value in [
                (
                    2,
                    (
                        "18"
                        if name == "DECIMAL"
                        else "255" if name in ("VARCHAR", "CHAR") else ""
                    ),
                ),
                (3, "2" if name == "DECIMAL" else ""),
            ]:
                t.item(row_index, j).setText(value)
            self.changed()

        kind.currentTextChanged.connect(type_changed)
        t.setCurrentCell(i, 0)
        t.scrollToItem(t.item(i, 0))
        self.changed()
        self.note.setText("填写字段名，选择类型并设置长度或小数位。新字段允许为空。")
        t.editItem(t.item(i, 0))

    def statements(self):
        clauses = []
        statements = []
        prefix = "ALTER TABLE " + self.table_name + " "
        rows = self.snapshot[0]
        seen = {r[0] for r in rows}
        for i in range(self.fields.rowCount()):
            name = self.fields.item(i, 0).text()
            if i < self.n and name == rows[i][0]:
                continue
            if not name.strip() or chr(0) in name or name in seen:
                raise ValueError(f"第 {i+1} 行字段名为空或重复")
            seen.add(name)
            if i < self.n:
                clauses.append(
                    "RENAME COLUMN " + self.db.q(rows[i][0]) + " TO " + self.db.q(name)
                )
                continue
            kind = self.fields.cellWidget(i, 1).currentText()
            length, scale = [self.fields.item(i, j).text().strip() for j in (2, 3)]
            if kind in ("VARCHAR", "CHAR", "DECIMAL"):
                if not re.fullmatch("[1-9][0-9]{0,5}", length):
                    raise ValueError("长度必须为正整数")
                if kind == "DECIMAL":
                    if not re.fullmatch("[0-9]{1,6}", scale) or int(scale) > int(
                        length
                    ):
                        raise ValueError("小数位须在 0 和精度之间")
                    kind += f"({length},{scale})"
                elif not scale:
                    kind += f"({length})"
                else:
                    raise ValueError("字符类型无需小数位")
            elif length or scale:
                raise ValueError("所选类型无需长度或小数位")
            clauses.append("ADD COLUMN " + self.db.q(name) + " " + kind + " NULL")
        comment = self.comment.toPlainText()
        if comment != (rows[0][6] or ""):
            if self.db.pg:
                from psycopg import sql

                statements.append(
                    "COMMENT ON TABLE "
                    + self.table_name
                    + " IS "
                    + sql.Literal(comment or None).as_string(self.db.raw)
                )
            else:
                clauses.append("COMMENT = " + self.db.raw.escape(comment))
        if clauses:
            statements.extend(
                prefix + c for c in (clauses if self.db.pg else [",\n  ".join(clauses)])
            )
        return statements

    def preview(self):
        if not self.busy and self.snapshot and self.pages.isEnabled():
            self.fields.setFocus()
            if self.pages.currentIndex() == self.preview_index:
                self.show_section(self.preview_index)
            else:
                self.pages.setCurrentIndex(self.preview_index)

    def show_section(self, index):
        if not self.snapshot or self.busy:
            return
        if index == self.preview_index:
            try:
                self.review = self.statements()
                self.sql.setPlainText(
                    ";\n".join(self.review) + ";" if self.review else "-- 无待保存修改"
                )
            except Exception as exc:
                self.review = None
                self.sql.setPlainText(str(exc))
            self.apply_button.setEnabled(bool(self.review))
        elif index in self.extra:
            version = self.version
            t = self.extra[index]
            t.clearContents()
            t.setRowCount(0)

            def ready(data):
                if not self.alive() or version != self.version:
                    return
                if isinstance(data, Exception):
                    fill(t, ["读取失败"], [[str(data)]])
                    return
                fill(t, *data)
                for i in range(t.rowCount()):
                    for j in range(t.columnCount()):
                        t.item(i, j).setToolTip(display(data[1][i][j]))

            work(lambda: section(self.db, self.obj, index), ready, ready)

    def advanced(self):
        self.pane.query("ALTER TABLE " + self.table_name + " ", database=self.database)

    def apply(self):
        if (
            self.busy
            or not self.review
            or self.pages.currentIndex() != self.preview_index
        ):
            return
        if (
            self.pane.app.jobs
            or self.pane.app.design_writes
            or self.db.manual
            or (self.obj in self.pane.tables and self.pane.tables[self.obj].pending)
        ):
            self.note.setText("请先结束任务和事务，提交或撤销此表数据修改")
            return
        self.db.writable()
        sql = list(self.review)
        self.busy = True
        self.pages.setEnabled(False)
        self.bar.setEnabled(False)
        self.discard.hide()
        self.note.setText("正在执行…")
        self.pane.app.design_writes += 1

        def done(result):
            self.pane.app.design_writes -= 1
            if self.pane.app.exiting:
                self.pane.app.close()
                return
            if not self.alive():
                return
            self.busy = False
            self.pages.setEnabled(True)
            self.bar.setEnabled(True)
            if isinstance(result, Exception):
                self.note.setText("执行失败 · " + str(result)[:240])
                return
            self.mark(False)
            self.load()
            b = self.pane.browser
            if (
                b.last
                and (self.db.pg or b.last[0] == self.obj[0])
                and b.last[1] == "表"
            ):
                name = b.last[0]
                b.last = None
                b.browse(name, focus=False)
            if self.obj in self.pane.tables:
                self.refresh_data(self.pane.tables[self.obj])

        work(lambda: self.execute_changes(sql), done, done)

    def execute_changes(self, sql):
        with self.db.lock:
            if self.db.manual or snapshot(self.db, self.obj) != self.snapshot:
                raise ValueError("表结构或事务状态已变化，请撤销草稿并刷新后重新核对")
            with self.db.transaction() if self.db.pg else nullcontext():
                for stmt in sql:
                    self.db.run(stmt)

    def refresh_data(self, page):
        page.refresh()

    def can_close(self):
        if self.busy:
            return False
        if self.fields.state() == QAbstractItemView.EditingState:
            self.fields.setFocus()
        if self.dirty:
            self.pane.tabs.setCurrentWidget(self)
            self.note.setText("有未保存修改。可继续编辑、保存或放弃修改。")
            self.discard.show()
            return False
        return True

    def discard_close(self):
        self.dirty = False
        self.pane.close_tab(self.pane.tabs.indexOf(self))
