"""A key tab stays bound to its original Redis database."""

import json
import uuid
from PySide6.QtGui import QTextOption
from PySide6.QtWidgets import QHeaderView
from ui import *


def tool(icon, title, fn):
    b = btn("", fn, "keyAction", icon)
    b.setFixedSize(30, 30)
    bind(b, title, "toolTip")
    bind(b, title, "accessibleName")
    b.setCursor(Qt.PointingHandCursor)
    return b


def readable(v):
    return not isinstance(v, bytes) or display(v).encode() == v


def write_member(db, key, kind, old, value=None, field=""):
    """Compare before editing. Removing a list element must not remove equal siblings."""
    db.writable()
    with db.raw.pipeline() as p:
        p.watch(key)
        if p.type(key).decode() != kind:
            raise ValueError("键已过期或类型已改变，请刷新")
        if old is not None:
            name, before = old
            if kind == "string":
                actual = p.get(key)
            elif kind == "list":
                actual = p.lindex(key, name)
            elif kind == "hash":
                actual = p.hget(key, name)
            elif kind == "zset":
                actual = p.zscore(key, name)
            elif kind == "set":
                actual = "" if p.sismember(key, name) else None
                if (
                    value is not None
                    and value.encode() != name
                    and p.sismember(key, value)
                ):
                    raise ValueError("成员已存在")
            else:
                actual = before if p.xrange(key, name, name) else None
            if actual != before:
                raise ValueError("数据已变化，请刷新后重试")
        elif (
            kind == "hash"
            and p.hexists(key, field)
            or kind == "zset"
            and p.zscore(key, field) is not None
        ):
            raise ValueError("成员已存在，请使用编辑")
        p.multi()
        if value is None:
            if kind == "list":
                marker = uuid.uuid4().bytes
                p.lset(key, name, marker)
                p.lrem(key, 1, marker)
            else:
                {"hash": p.hdel, "set": p.srem, "zset": p.zrem, "stream": p.xdel}[kind](
                    key, name
                )
        elif kind == "string":
            p.set(key, value, xx=True, keepttl=True)
        elif kind == "list":
            if old is None:
                p.rpush(key, value)
            else:
                p.lset(key, name, value)
        elif kind == "hash":
            p.hset(key, field if old is None else name, value)
        elif kind == "zset":
            p.zadd(key, {field if old is None else name: float(value)})
        elif kind == "set":
            if old is not None:
                p.srem(key, name)
            p.sadd(key, value)
        elif kind == "stream" and old is None:
            p.xadd(key, {field: value})
        else:
            raise ValueError("该类型不支持修改")
        p.execute()


class RedisKey(QWidget):
    def __init__(self, pane, key):
        super().__init__()
        self.pane, self.db, self.key = pane, pane.d, key
        self.readonly = bool(self.db.p.get("readonly"))
        self.kind = None
        self.pages = [0]
        self.serial = 0
        style(
            self,
            """
        QPushButton#keyAction {padding:0;border:0;background:transparent}
        QPushButton#keyAction:hover {background:@tint}
        QLabel#redisType {background:@tint;color:@accent;font-weight:600;padding:9px 13px;border-radius:5px}
        QTreeWidget::item {padding:3px}
        QTableWidget::item:selected {background:@tint;color:@accent}
        """,
        )
        self.badge = label("Redis", "redisType")
        self.name = edit(display(key))
        self.name.setMinimumWidth(100)
        self.name.setReadOnly(self.readonly or not readable(key))
        self.rename = tool("commit", "保存键名", self.rename_key)
        self.rename.setEnabled(False)
        self.name.textChanged.connect(
            lambda s: self.rename.setEnabled(
                not self.name.isReadOnly() and bool(s) and s != display(self.key)
            )
        )
        self.ttl = edit()
        self.ttl.setFixedWidth(98)
        self.ttl.setReadOnly(self.readonly)
        bind(self.ttl, "过期时间（秒），-1 表示永久", "toolTip")
        self.apply_ttl = tool("commit", "应用 TTL", self.change_ttl)
        self.apply_ttl.setEnabled(False)
        self.ttl.textEdited.connect(
            lambda _: self.apply_ttl.setEnabled(not self.readonly)
        )
        self.ttl.returnPressed.connect(self.apply_ttl.click)
        self.remove = tool("trash", "删除键", self.delete)
        self.remove.setEnabled(not self.readonly)
        self.refresh = tool("refresh-cw", "刷新键", self.load)
        self.copy_key = tool("copy", "复制键名", lambda: self.copy(display(self.key)))
        head = row(
            self.badge,
            (self.name, 1),
            self.rename,
            label("  TTL", "muted"),
            self.ttl,
            self.apply_ttl,
            self.remove,
            self.refresh,
            self.copy_key,
            gap=5,
        )

        self.grid = table()
        self.grid.setShowGrid(False)
        self.grid.horizontalHeader().sectionClicked.connect(self.sort_page)
        self.grid.setWordWrap(False)
        self.grid.verticalHeader().setDefaultSectionSize(34)
        self.grid.cellDoubleClicked.connect(
            lambda i, j: guard(self.open_row, i) if j != 2 else None
        )
        self.filter = edit("", "搜索本页成员或值")
        self.filter.setMaximumWidth(235)
        self.filter.textChanged.connect(self.filter_rows)
        self.count = label("", "muted")
        self.add = btn("新增成员", lambda: self.open_row(None), "primary", "plus")
        self.add.setEnabled(not self.readonly)
        self.prev = tool("previous", "上一批成员", lambda: self.load(self.pages[:-1]))
        self.next = tool(
            "next", "下一批成员", lambda: self.load(self.pages + [self.cursor])
        )
        self.page = label("", "muted")
        members = box(
            row(self.add, self.count, None, self.filter),
            (self.grid, 1),
            row(None, self.prev, self.page, self.next),
        )

        self.text = editor("", pane.app.store.prefs["font"])
        self.text.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.text.setWordWrapMode(QTextOption.WrapAnywhere)
        style(self.text, self.text.styleSheet() + "padding:14px;")
        self.text.textChanged.connect(self.changed)
        self.tree = QTreeWidget()
        self.tree.setObjectName("databaseTree")
        self.tree.setHeaderHidden(True)
        self.tree.setWordWrap(True)
        self.tree.setIndentation(21)
        self.views = QStackedWidget()
        self.views.addWidget(self.text)
        self.views.addWidget(self.tree)
        self.format = choice(["原文", "JSON"])
        self.format.setMinimumWidth(108)
        self.format.currentIndexChanged.connect(self.change_format)
        self.fold = btn("全部折叠", self.toggle_fold)
        self.bytes = label("", "muted")
        self.back = btn("返回列表", self.back_to_grid)
        self.field = edit()
        self.field.setMaximumWidth(240)
        self.save = btn("保存", self.save_value, "primary")
        self.copy_value = btn(
            "复制", lambda: self.copy(self.current_text()), icon="copy"
        )
        value = box(
            row(
                self.back,
                self.field,
                self.format,
                self.bytes,
                self.copy_value,
                None,
                self.fold,
            ),
            (self.views, 1),
            row(None, self.save),
        )
        self.stack = QStackedWidget()
        self.stack.addWidget(members)
        self.stack.addWidget(value)
        self.stack.hide()
        self.note = label("正在读取…", "muted")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 8)
        layout.setSpacing(12)
        layout.addWidget(head)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self.note)

    def title(self):
        name = display(self.key)
        return (name[:24] + "…" if len(name) > 25 else name).replace(
            "&", "&&"
        ) + f" · db{self.db.redis_index}"

    def alive(self):
        return not self.pane.closed and self.pane.tabs.indexOf(self) >= 0

    def can_close(self):
        return not self.dirty() or confirm("放弃当前键未保存的编辑？")

    def dirty(self):
        return (
            self.name.text() != display(self.key)
            or self.ttl.isModified()
            or self.stack.currentIndex() == 1
            and (self.text.document().isModified() or self.field.isModified())
        )

    def copy(self, s):
        QApplication.clipboard().setText(s)
        self.note.setText("已复制到剪贴板")

    def load(self, pages=None, force=False):
        if not force and not self.can_close():
            return
        self.serial += 1
        serial = self.serial
        db, key = self.db, self.key
        pages = pages or [0]
        self.note.setText("正在读取…")
        self.stack.setEnabled(False)
        self.name.setEnabled(False)
        self.remove.setEnabled(False)
        self.rename.setEnabled(False)
        self.ttl.setEnabled(False)
        self.apply_ttl.setEnabled(False)

        def read():
            kind, ttl, rows, cursor = db.redis_page(key, pages[-1])
            total = None
            if kind != "string":
                r = db.raw
                total = {
                    "list": r.llen,
                    "hash": r.hlen,
                    "set": r.scard,
                    "zset": r.zcard,
                    "stream": r.xlen,
                }[kind](key)
            return kind, ttl, rows, cursor, total

        def failed(exc):
            if self.alive() and serial == self.serial:
                self.stack.hide()
                self.note.setText("读取失败 · " + str(exc))

        def done(data):
            if not self.alive() or serial != self.serial:
                return
            self.kind, ttl, self.rows, self.cursor, total = data
            self.pages = pages
            self.badge.setText({"zset": "ZSet"}.get(self.kind, self.kind.capitalize()))
            self.name.setText(display(self.key))
            self.name.setEnabled(True)
            self.remove.setEnabled(not self.readonly)
            self.ttl.setEnabled(True)
            self.ttl.setText(str(ttl))
            self.apply_ttl.setEnabled(False)
            self.stack.setEnabled(True)
            self.stack.show()
            self.note.setText(
                f"db{db.redis_index}　·　"
                + ("永久有效" if ttl == -1 else f"剩余 {ttl} 秒")
            )
            if self.kind == "string":
                self.open_row(0)
            else:
                self.count.setText(f"共 {total:,} 项")
                self.page.setText(f"第 {len(pages)} 批")
                self.prev.setEnabled(len(pages) > 1)
                self.next.setEnabled(self.cursor is not None)
                self.grid.horizontalHeader().setSortIndicatorShown(False)
                self.render_rows()

        work(read, done, failed)

    def sort_page(self, column):
        if column == 2:
            return
        header = self.grid.horizontalHeader()
        desc = (
            header.isSortIndicatorShown()
            and header.sortIndicatorSection() == column
            and header.sortIndicatorOrder() == Qt.AscendingOrder
        )
        header.setSortIndicator(
            column, Qt.DescendingOrder if desc else Qt.AscendingOrder
        )
        header.setSortIndicatorShown(True)

        def order(record):
            value = record[column]
            return (
                value if isinstance(value, (float, int)) else display(value).casefold()
            )

        self.rows.sort(key=order, reverse=desc)
        self.render_rows()

    def render_rows(self):
        self.stack.setCurrentIndex(0)
        t = self.grid
        t.setRowCount(0)
        heads = {
            "list": ["下标", "值"],
            "set": ["成员", ""],
            "hash": ["字段", "值"],
            "zset": ["成员", "分数"],
            "stream": ["消息 ID", "内容"],
        }[self.kind]
        fill(t, heads + ["操作"], self.rows)
        header = t.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.Interactive)
        wide = 0 if self.kind in ("set", "zset") else 1
        header.setSectionResizeMode(wide, QHeaderView.Stretch)
        t.setColumnHidden(1, self.kind == "set")
        t.setColumnWidth(1 - wide, 85 if self.kind == "list" else 185)
        t.setColumnWidth(2, 152)
        for i, record in enumerate(self.rows):
            copy = tool("copy", "复制", lambda i=i: self.copy(self.row_text(i)))
            change = tool("square-pen", "编辑", lambda i=i: self.open_row(i, True))
            change.setEnabled(
                not self.readonly
                and self.kind != "stream"
                and all(map(readable, record))
            )
            delete = tool("trash", "删除成员", lambda i=i: self.delete_row(i))
            delete.setEnabled(not self.readonly)
            view = tool("code", "查看完整内容", lambda i=i: self.open_row(i))
            t.setCellWidget(i, 2, row(copy, change, delete, view, None, gap=4))
        self.filter_rows()

    def filter_rows(self):
        term = self.filter.text().casefold()
        for i, record in enumerate(self.rows):
            self.grid.setRowHidden(
                i, bool(term) and not any(term in display(v).casefold() for v in record)
            )

    def row_text(self, i):
        return display(self.rows[i][0 if self.kind == "set" else 1])

    def open_row(self, i, editing=False):
        self.old = None if i is None else self.rows[i]
        self.stack.setCurrentIndex(1)
        self.back.setVisible(self.kind != "string")
        self.field.setVisible(
            self.kind in ("hash", "zset") or (self.kind == "stream" and i is None)
        )
        self.field.setPlaceholderText("成员名称" if self.kind == "zset" else "字段名称")
        self.field.setText("" if i is None else display(self.old[0]))
        self.field.setReadOnly(i is not None)
        binary = i is not None and not all(map(readable, self.old))
        locked = self.readonly or binary or (self.kind == "stream" and i is not None)
        self.text.setReadOnly(locked)
        self.save.setVisible(not locked)
        self.original = "" if i is None else self.row_text(i)
        self.text.setPlainText(self.original)
        source = self.old[0 if self.kind == "set" else 1] if self.old else None
        length = (
            len(source) if isinstance(source, bytes) else len(self.original.encode())
        )
        self.bytes.setText(f"{length:,} B")
        self.text.document().setModified(False)
        self.save.setEnabled(i is None)
        self.format.blockSignals(True)
        self.format.setCurrentIndex(0)
        self.format.blockSignals(False)
        self.change_format(0)
        if (
            not editing
            and len(self.original) < 262144
            and self.original.lstrip().startswith(("{", "["))
        ):
            self.format.setCurrentIndex(1)
        if binary:
            self.note.setText("二进制内容 · Base64 只读")
        if editing or i is None:
            self.text.setFocus()

    def current_text(self):
        return (
            self.text.toPlainText()
            if self.text.document().isModified()
            else self.original
        )

    def changed(self):
        self.bytes.setText(f"{len(self.text.toPlainText().encode()):,} B")
        self.save.setEnabled(True)

    def change_format(self, index):
        self.tree.clear()
        if index:
            try:
                parsed = json.loads(self.current_text())
                budget = 10000

                def add(parent, key, v):
                    nonlocal budget
                    budget -= 1
                    if budget < 0:
                        raise OverflowError()
                    obj = isinstance(v, (dict, list))
                    val = (
                        (f"{{ {len(v)} }}" if isinstance(v, dict) else f"[ {len(v)} ]")
                        if obj
                        else json.dumps(v, ensure_ascii=False)
                    )
                    node = QTreeWidgetItem(parent, [key + val])
                    node.setForeground(
                        0,
                        QColor(
                            color("accent")
                            if obj
                            else color("green") if isinstance(v, str) else color("text")
                        ),
                    )
                    if obj:
                        for k, item in (
                            v.items() if isinstance(v, dict) else enumerate(v)
                        ):
                            add(node, str(k) + " :  ", item)

                add(self.tree, "", parsed)
            except (ValueError, OverflowError, RecursionError):
                self.note.setText("无法预览 JSON，已显示原文")
                self.format.setCurrentIndex(0)
                return
            self.tree.expandToDepth(2)
            self.fold.setProperty("collapsed", False)
            bind(self.fold, "全部折叠")
        self.views.setCurrentIndex(index)
        self.fold.setVisible(bool(index))

    def toggle_fold(self):
        if not self.fold.property("collapsed"):
            self.tree.collapseAll()
            self.fold.setProperty("collapsed", True)
            bind(self.fold, "全部展开")
        else:
            self.tree.expandAll()
            self.fold.setProperty("collapsed", False)
            bind(self.fold, "全部折叠")

    def back_to_grid(self):
        if self.can_close():
            self.stack.setCurrentIndex(0)

    def save_value(self):
        value = self.current_text()
        if not confirm(f"确认写入 db{self.db.redis_index} / {display(self.key)}？"):
            return
        db, key, kind, old, field = (
            self.db,
            self.key,
            self.kind,
            self.old,
            self.field.text(),
        )
        self.pane.redis_write(
            lambda: write_member(db, key, kind, old, value, field),
            lambda _: self.load(self.pages, force=True),
        )

    def delete_row(self, i):
        if not confirm(f"从 {display(self.key)} 删除此成员？"):
            return
        db, key, kind, old = self.db, self.key, self.kind, self.rows[i]

        def remove():
            write_member(db, key, kind, old)
            return db.raw.exists(key)

        self.pane.redis_write(
            remove, lambda exists: self.load(force=True) if exists else self.removed()
        )

    def rename_key(self):
        self.db.writable()
        new = self.name.text().encode()
        for i in range(self.pane.tabs.count()):
            tab = self.pane.tabs.widget(i)
            if (
                isinstance(tab, RedisKey)
                and tab.key == new
                and tab.db.redis_index == self.db.redis_index
            ):
                raise ValueError("请先关闭同名键的标签页")
        if not new:
            raise ValueError("目标键已存在或名称为空")
        db, key = self.db, self.key

        def renamed(ok):
            if not ok:
                raise ValueError("目标键已存在或名称为空")
            self.key = new
            self.rename.setEnabled(False)
            self.pane.tabs.setTabText(self.pane.tabs.indexOf(self), self.title())
            self.pane.tabs.setTabToolTip(self.pane.tabs.indexOf(self), display(new))
            self.pane.reload()

        self.pane.redis_write(lambda: db.raw.renamenx(key, new), renamed)

    def change_ttl(self):
        self.db.writable()
        n = int(self.ttl.text())
        if n != -1 and n <= 0:
            raise ValueError("请输入正整数或 -1（永久）")
        db, key = self.db, self.key

        def apply():
            if n == -1:
                db.raw.persist(key)
            elif not db.raw.expire(key, n):
                raise ValueError("键已过期")

        def updated(_):
            self.ttl.setModified(False)
            self.apply_ttl.setEnabled(False)
            self.note.setText("已永久保存" if n == -1 else f"已设置 TTL · {n} 秒")

        self.pane.redis_write(apply, updated)

    def delete(self):
        self.db.writable()
        if confirm(f"确认删除 db{self.db.redis_index} / {display(self.key)}？"):
            db, key = self.db, self.key
            self.pane.redis_write(lambda: db.raw.delete(key), lambda _: self.removed())

    def removed(self):
        self.pane.tabs.removeTab(self.pane.tabs.indexOf(self))
        self.deleteLater()
        self.pane.reload()
