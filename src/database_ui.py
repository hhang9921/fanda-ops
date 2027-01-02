from ui import *
from catalog import Browser
from db_toolbar import ToolStrip
from transfer import *
from store import uid
from sql_script import Report, Script, statements


def export_csv(parent, values):
    path = QFileDialog.getSaveFileName(parent, "导出已显示结果", "result.csv")[0]
    if path:
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f, quoting=csv.QUOTE_NOTNULL)
            writer.writerow(values[0])
            writer.writerows(values[1])


def current_sql(text, offset):
    import sqlparse

    if not text.strip():
        return ""
    start = 0
    statement = ""
    for statement in sqlparse.split(text):
        loc = text.find(statement, start)
        if loc < 0:
            raise ValueError("无法识别语句范围，请手动选择 SQL")
        start = loc + len(statement)
        if offset <= start:
            return statement
    return statement


class Highlight(QSyntaxHighlighter):
    def highlightBlock(self, text):
        for m in re.finditer(
            r"--.*|'(?:''|[^'])*'|\b(SELECT|FROM|WHERE|ORDER|BY|INSERT|INTO|VALUES|UPDATE|SET|DELETE|JOIN|AND|OR|LIMIT|GROUP|AS|CREATE|TABLE|ALTER|NULL|NOT|BEGIN|TRANSACTION|START|COMMIT|ROLLBACK|LOCAL|DEFAULT|EXPLAIN|DESC|ASC|HAVING|COUNT|SUM)\b",
            text,
            re.I,
        ):
            ink = (
                color("accent")
                if m[1]
                else (color("muted") if m[0].startswith("--") else color("green"))
            )
            self.setFormat(m.start(), len(m[0]), QColor(ink))


class TablePage(QWidget):
    def __init__(self, pane, obj):
        super().__init__()
        self.pane = pane
        self.app, self.p, self.d = pane.app, pane.p, pane.d
        self.obj = obj
        self.ch = self.p["kind"] == "ClickHouse"
        self.page_size = 100
        self.closed = False
        self.index = self.page_request = 0
        self.where = self.sort = None
        self.cols, self.keys, self.rows, self.pending = [], [], [], []
        self.t = table()
        self.msg = label("正在加载…", "muted")
        self.edits = label("", "ok")
        self.txlabel = label(
            "手动事务 · 整个连接" if self.d.manual else "自动提交", "muted"
        )
        if self.ch:
            bind(self.txlabel, "只读预览")
        else:
            self.t.cellDoubleClicked.connect(lambda i, j: guard(self.modify, "编辑"))
        self.t.horizontalHeader().sectionClicked.connect(self.order)
        self.table_bar = self.table_tools()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.table_bar)
        layout.addWidget(self.find_bar)
        layout.addWidget(self.t, 1)
        layout.addWidget(row(self.txlabel, self.edits, None, self.msg, pad=6))
        QShortcut(
            QKeySequence.Find, self, activated=self.filter_action.trigger
        ).setContext(Qt.WidgetWithChildrenShortcut)

    def table_tools(self):
        bar = self.pane.base_tools()
        bar.addSeparator()
        if not self.ch:
            self.commit_action = bar.tool("commit", "提交修改", self.submit)
            self.undo_action = bar.tool("undo", "撤销上次修改", self.undo)
            self.pending_changed()
            bar.addSeparator()
            for icon, mode in [
                ("insert", "新增"),
                ("square-pen", "编辑"),
                ("remove", "删除"),
            ]:
                bar.tool(
                    icon, mode + "记录", lambda mode=mode: self.modify(mode)
                ).setEnabled(not self.p.get("readonly"))
            bar.addSeparator()
        self.filter_action = bar.tool("filter", "快速筛选", self.filter)
        self.filter_action.setCheckable(True)
        bar.tool("sort", "排序", self.sort_menu)
        bar.tool("table", "设计表" if self.ch else "表结构", self.structure)
        bar.tool("refresh-cw", "刷新数据", self.refresh)
        bar.addSeparator()
        if self.ch:
            bar.tool("export", "导出已显示结果", self.export_page)
            for icon in ("filter", "sort", "refresh-cw", "export"):
                bar.buttons[icon].setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            size = combo(["100", "200", "500"])
            bind(size, "每页行数", "toolTip")
            size.currentTextChanged.connect(self.resize_page)
            bar.addWidget(size)
        else:
            bar.tool("import", "导入数据", lambda: self.exchange(True)).setEnabled(
                not self.p.get("readonly")
            )
            bar.tool("export", "导出数据", lambda: self.exchange(False))
            bar.addSeparator()
        bar.tool("previous", "上一页", lambda: self.turn(-1))
        bar.tool("next", "下一页", lambda: self.turn(1))
        self.find_col = combo([])
        self.find_col.setMinimumWidth(140)
        self.find_mode = choice(["包含", "等于", "不等于", "大于", "小于", "为空值"])
        self.find_mode.setMinimumWidth(108)
        self.find_text = edit("", "输入条件，按 Enter 查询")
        self.find_mode.currentTextChanged.connect(
            lambda op: self.find_text.setEnabled(
                self.find_mode.currentData() != "为空值"
            )
        )
        self.find_text.returnPressed.connect(lambda: guard(self.apply_filter))
        self.find_bar = row(
            self.find_col,
            self.find_mode,
            (self.find_text, 1),
            btn("查询", self.apply_filter, "primary"),
            btn("清除", self.clear_filter),
            pad=6,
            name="panel",
        )
        self.find_bar.hide()

        return bar

    def resize_page(self, value):
        self.page_size = int(value)
        self.index = 0
        self.refresh()

    def export_page(self):
        export_csv(self, (self.cols, self.rows))

    def pending_changed(self):
        self.commit_action.setEnabled(bool(self.pending))
        self.undo_action.setEnabled(bool(self.pending))

    def sort_menu(self):
        menu = QMenu(self)
        menu.addAction(tr("清除排序"), lambda: self.apply_sort(None))
        for col in self.cols:
            child = menu.addMenu(col)
            for desc in (False, True):
                child.addAction(
                    "降序" if desc else "升序",
                    lambda checked=False, c=col, d=desc: self.apply_sort([(c, d)]),
                )
        menu.exec(QCursor.pos())

    def apply_sort(self, order):
        self.sort = order
        self.index = 0
        self.refresh()

    def undo(self):
        if self.pending:
            self.pending.pop()
        self.pending_changed()
        bind(self.edits, "待提交 {n} 项", n=len(self.pending))

    def submit(self):
        if not self.pending:
            return
        actions = list(self.pending)
        if not confirm(
            self.p["name"]
            + " · 确认在事务中提交以下修改？\n"
            + "\n".join(
                self.d.name(obj)
                + "  "
                + ("删除" if values is None else "新增" if old is None else "修改")
                for obj, old, values in actions[:12]
            )
            + f"\n合计 {len(actions)} 项"
        ):
            return

        def do():
            with self.d.transaction():
                for obj, old, values in actions:
                    self.d.change(obj, old, values)

        def done(_):
            del self.pending[: len(actions)]
            self.pending_changed()
            bind(self.edits, "待提交 {n} 项", n=len(self.pending))
            self.refresh()

        self.pane.setEnabled(False)

        def complete(r):
            if self.closed or self.pane.closed:
                return
            self.pane.setEnabled(True)
            if isinstance(r, Exception):
                warn(r)
            else:
                done(r)

        work(do, complete, complete)

    def turn(self, inc):
        self.index = max(0, self.index + inc)
        self.refresh()

    def order(self, i):
        if self.d.redis or not self.obj or not hasattr(self, "cols"):
            return
        k = self.cols[i]
        self.sort = [(k, self.sort == [(k, False)])]
        self.index = 0
        self.refresh()

    def filter(self):
        self.find_bar.setVisible(self.filter_action.isChecked())
        if self.filter_action.isChecked():
            if not self.where and self.t.currentColumn() >= 0:
                self.find_col.setCurrentIndex(self.t.currentColumn())
            self.find_text.setFocus()
            self.find_text.selectAll()

    def clear_filter(self):
        self.find_text.clear()
        self.where = None
        self.index = 0
        self.refresh()

    def apply_filter(self):
        if self.find_col.currentIndex() < 0:
            return
        mode = self.find_mode.currentData()
        value = self.find_text.text()
        if not value and mode == "包含":
            self.clear_filter()
            return
        self.where = (self.find_col.currentText(), value, mode)
        self.index = 0
        self.refresh()

    def refresh(self):
        if not self.obj:
            return
        if self.ch:
            self.table_bar.buttons["next"].setEnabled(False)
            self.table_bar.buttons["previous"].setEnabled(False)
            bind(self.msg, "正在加载…")
        self.page_request += 1
        request = self.page_request
        obj = self.obj
        index = self.index
        order = self.sort
        where = self.where
        size = self.page_size
        self.rows = []
        self.t.setRowCount(0)

        def show(r):
            if self.closed or self.pane.closed or request != self.page_request:
                return
            if (obj, index, order, where) != (
                self.obj,
                self.index,
                self.sort,
                self.where,
            ):
                return
            (self.cols, self.rows), self.keys = r
            more = len(self.rows) > size if self.ch else len(self.rows) == size
            if self.ch:
                self.rows = self.rows[:size]
            fill(self.t, self.cols, self.rows, data_headers=True)
            if [
                self.find_col.itemText(i) for i in range(self.find_col.count())
            ] != list(self.cols):
                self.find_col.clear()
                self.find_col.addItems(list(self.cols))
            self.table_bar.buttons["previous"].setEnabled(index > 0)
            self.table_bar.buttons["next"].setEnabled(more)
            if self.ch:
                note = (
                    tr("未排序，跨页结果可能变化")
                    if not order
                    else ", ".join(c + (" ↓" if desc else " ↑") for c, desc in order)
                )
                self.msg.setText(
                    note
                    + "    "
                    + tr("第 {page} 页 · {n} 行", page=index + 1, n=len(self.rows))
                )
                return
            bind(
                self.msg,
                "{filter}第 {page} 页　 {n} 行　 ·　{key}{columns}",
                filter="已筛选　" if where else "",
                page=index + 1,
                n=len(self.rows),
                key="主键 " if self.keys else "无主键，仅浏览",
                columns=", ".join(self.keys),
                _translate=["filter", "key"],
            )

        def failed(error):
            if self.closed or self.pane.closed or request != self.page_request:
                return
            self.table_bar.buttons["previous"].setEnabled(index > 0)
            bind(self.msg, "执行失败")
            warn(error)

        def read():
            if self.ch:
                return self.d.page(obj, index, size=size, order=order, where=where), []
            return self.d.page(obj, index, order=order, where=where), self.d.pk(obj)

        work(read, show, failed)

    def modify(self, mode):
        self.d.writable()
        if not self.obj or not getattr(self, "keys", None):
            raise ValueError("请打开有主键的数据表")
        old = None
        i = self.t.currentRow()
        obj = self.obj
        if mode != "新增":
            if i < 0:
                raise ValueError("请选择数据行")
            old = dict(zip(self.cols, self.rows[i]))
        vals = None
        if mode != "删除":
            fields = []
            for k in self.cols:
                val = old.get(k) if old else None
                entry = edit(display(val) if val != None else "")
                fields.append(
                    (
                        k,
                        entry,
                        check("NULL", old is not None and val is None),
                        check("默认", old is None),
                    )
                )
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setMinimumHeight(350)
            sc.setWidget(
                box(*[row(raw_label(k), e, n, d) for k, e, n, d in fields], None)
            )
            if not form(mode + " · " + self.d.name(obj), [("", sc)], "检查修改", 650):
                return
            vals = {}
            for k, e, n, d in fields:
                if d.isChecked():
                    continue
                v = None if n.isChecked() else e.text()
                if not old or (v is None) != (old[k] is None) or v != display(old[k]):
                    vals[k] = v
            if not vals:
                return
        self.pending.append((obj, old, vals))
        self.pending_changed()
        self.edits.setText(f"待提交 {len(self.pending)} 项　最近操作 {mode} · {obj[1]}")

    def structure(self):
        if self.obj:
            self.pane.design_table(self.obj)

    def exchange(self, imp):
        if not self.obj:
            raise ValueError("请先打开数据表")
        obj = self.obj
        if imp:
            self.d.writable()
            path = QFileDialog.getOpenFileName(
                self, "选择数据文件", "", "数据文件 (*.csv *.json)"
            )[0]
            if not path:
                return

            def read_mapping():
                first = next(input_rows(path), {})
                if not first or not isinstance(first, dict):
                    raise ValueError("缺少可映射的数据")
                return first, [x[0] for x in self.d.columns(obj)]

            def mapped(result):
                if self.closed or self.pane.closed or self.app.exiting:
                    return
                self.setEnabled(True)
                if isinstance(result, Exception):
                    return warn(result)
                first, cols = result
                t = table()
                t.setMinimumSize(645, 270)
                fill(
                    t,
                    ["文件字段", "首行样本", "目标列"],
                    [[k, v, ""] for k, v in first.items()],
                )
                for i, k in enumerate(first):
                    t.setCellWidget(i, 2, combo(["（忽略）"] + cols, k))
                if not form(
                    "导入映射 · " + self.d.name(obj), [("", t)], "检查导入", 710
                ):
                    return
                mapping = {
                    k: (
                        t.cellWidget(i, 2).currentText()
                        if t.cellWidget(i, 2).currentIndex() > 0
                        else None
                    )
                    for i, k in enumerate(first)
                }
                chosen = [x for x in mapping.values() if x]
                if not chosen or len(set(chosen)) != len(chosen):
                    raise ValueError("映射为空或存在重复列")
                if not confirm(
                    f'向 {self.p["name"]} / {obj} 写入 {len(chosen)} 个字段？'
                ):
                    return
                self.run_exchange(obj, path, mapping)

            self.setEnabled(False)
            work(read_mapping, mapped, mapped)
        else:
            path = QFileDialog.getSaveFileName(
                self, "导出全表", obj[1] + ".csv", "数据文件 (*.csv *.json)"
            )[0]
            if not path:
                return
            self.run_exchange(obj, path)

    def run_exchange(self, obj, path, mapping=None):
        imp = mapping is not None
        self.app.job(
            ("导入 " if imp else "导出 ") + obj[1],
            lambda tick: (
                load_rows(self.d, obj, path, tick, mapping)
                if imp
                else dump_rows(self.d, obj, path, tick)
            ),
            self.refresh,
        )


class Database(QWidget):
    def __init__(self, app, p, d):
        super().__init__()
        self.app = app
        self.p = p
        self.d = d
        self.closed = False
        self.obj = None
        self.pending_writes = 0
        self.script_page = None
        self.tables = {}
        self.tree = QTreeWidget()
        self.tree.setObjectName("databaseTree")
        style(
            self.tree,
            """
            QTreeWidget::item {padding:4px 1px}
            QTreeWidget::item:selected {color:@accent;background:@tint}
        """,
        )
        self.tree.setHeaderHidden(True)
        self.tree.itemDoubleClicked.connect(lambda item, col: guard(self.open, item))
        self.search = edit("", "筛选对象" if not d.redis else "匹配模式，如 user:*")
        self.search.returnPressed.connect(self.reload)
        self.tabs = WorkspaceTabs()
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.batch_close = btn("批量关闭 ▾", self.close_menu)
        bar = self.tabs.tabBar()
        bar.setContextMenuPolicy(Qt.CustomContextMenu)
        bar.customContextMenuRequested.connect(self.close_menu)
        if d.redis:
            self.t = table()
            self.msg = label("双击左侧对象打开", "muted")
            self.t.cellDoubleClicked.connect(
                lambda i, j: self.open(self.loaded_node.child(i))
            )
            i18n.tab(
                self.tabs,
                self.tabs.addTab(box((self.t, 1), self.msg, pad=10), ""),
                "数据",
            )
        self.browser = None if d.redis else Browser(self)
        if d.redis:
            self.redis_nodes = {}
            self.scan_request = 0
            self.catalog_request = 0
            self.db_label = label("", "title")
            self.scan_next = btn("扫描下一批", self.more)
            self.tree.setExpandsOnDoubleClick(False)
            self.tree.setIndentation(17)
            self.tree.itemExpanded.connect(self.choose_redis)
            self.tree.itemClicked.connect(self.choose_redis)
            create = btn("新建键", self.redis_create, "primary", "plus")
            create.setEnabled(not d.p.get("readonly"))
            self.tabs.setCornerWidget(
                row(
                    self.batch_close,
                    btn("控制台", self.query, icon="square-terminal"),
                    self.scan_next,
                    create,
                    gap=6,
                    pad=3,
                )
            )
            right = self.tabs
        else:
            right = self.tabs

            self.new_query = btn("＋", self.query)
            bind(self.new_query, "新建查询", "toolTip")
            bind(self.new_query, "新建查询", "accessibleName")
            self.tabs.setCornerWidget(
                row(self.new_query, self.batch_close, pad=3, gap=6)
            )
            self.tabs.currentChanged.connect(self.update_context)
            for key, fn in [
                ("Ctrl+Shift+Return", self.quick_query),
                ("Ctrl+N", self.query),
            ]:
                QShortcut(
                    QKeySequence(key), self, activated=lambda fn=fn: guard(fn)
                ).setContext(Qt.WidgetWithChildrenShortcut)
        left = box(
            self.db_label if d.redis else label("连接", "title"),
            self.search,
            (self.tree, 1),
            btn("刷新对象", self.reload),
            pad=9,
            name="panel",
        )
        l = QVBoxLayout(self)
        l.setContentsMargins(0, 0, 0, 0)
        l.addWidget(split(left, right, sizes=[245, 920]))
        self.reload()

    def base_tools(self):
        bar = ToolStrip()
        bar.tool("quick-query", "快速查询 · 预览前 100 行", self.quick_query)
        bar.tool("new-query", "新建空白查询", self.query)
        return bar

    def quick_query(self):
        obj = self.obj if isinstance(self.tabs.currentWidget(), TablePage) else None
        if self.tabs.currentWidget() == self.browser.page:
            i = self.browser.grid.currentRow()
            if 0 <= i < len(self.browser.targets):
                target = self.browser.targets[i]
                if isinstance(target, tuple):
                    obj = target
                elif isinstance(target, str):
                    self.browser.open_row(i)
                    return
        if not obj:
            self.query(database=getattr(self.tabs.currentWidget(), "database", None))
            return
        if not self.d.pg:
            self.browser.current = obj[0]
        self.query("SELECT * FROM " + self.d.name(obj) + " LIMIT 100;", quick=obj[1])

    def close_menu(self, pos=None):
        bar = self.tabs.tabBar()
        anchor = bar.tabAt(pos) if pos is not None else -1
        if anchor < 0:
            anchor = self.tabs.currentIndex()
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        pages = [self.tabs.widget(i) for i in range(1, self.tabs.count())]
        kind = "关闭全部键标签" if self.d.redis else "关闭全部表标签"
        data = (
            [w for w in pages if not hasattr(w, "script")]
            if self.d.redis
            else [w for w in pages if isinstance(w, TablePage)]
        )
        for title, targets in (
            (kind, data),
            ("关闭其他标签", [w for i, w in enumerate(pages, 1) if i != anchor]),
            ("关闭右侧标签", pages[anchor:]),
            ("关闭左侧标签", pages[: max(0, anchor - 1)]),
            ("关闭全部标签", pages),
        ):
            if title == "关闭全部标签":
                menu.addSeparator()
            action = menu.addAction(f"{tr(title)}　({len(targets)})")
            action.setEnabled(bool(targets))
            action.triggered.connect(
                lambda checked=False, items=targets: self.close_pages(items)
            )
        menu.popup(
            bar.mapToGlobal(pos)
            if pos is not None
            else self.batch_close.mapToGlobal(self.batch_close.rect().bottomLeft())
        )

    def close_pages(self, pages):
        targets = [w for w in pages if self.tabs.indexOf(w) > 0]
        if self.script_page in targets:
            self.tabs.setCurrentWidget(self.script_page)
            warn("脚本正在执行，请先停止")
            return
        dirty = 0
        for w in targets:
            if isinstance(w, TablePage):
                dirty += bool(w.pending)
            elif hasattr(w, "script"):
                dirty += w.script.document().isModified()
            elif self.d.redis:
                dirty += w.dirty()
            else:
                if w.busy:
                    self.tabs.setCurrentWidget(w)
                    self.msg_busy()
                    return
                w.fields.setFocus()
                dirty += w.dirty
        if dirty and not confirm(
            f"即将关闭 {len(targets)} 个标签，其中 {dirty} 个有未保存的编辑。放弃这些编辑并关闭？"
        ):
            return
        for w in reversed(targets):
            self.remove_page(w)

    def msg_busy(self):
        self.app.statusBar().showMessage("设计表正在处理中，请稍后再关闭", 4000)

    def remove_page(self, w):
        i = self.tabs.indexOf(w)
        if i <= 0:
            return
        if isinstance(w, TablePage):
            w.closed = True
            self.tables.pop(w.obj)
            if self.obj == w.obj:
                self.obj = next(reversed(self.tables), None)
        self.tabs.removeTab(i)
        w.deleteLater()

    def close_tab(self, i):
        if i <= 0 or i >= self.tabs.count():
            return
        w = self.tabs.widget(i)
        if w is self.script_page:
            warn("脚本正在执行，请先停止")
            return
        if isinstance(w, TablePage):
            if w.pending and not confirm("当前表还有未提交修改，放弃这些修改并关闭？"):
                return
        elif hasattr(w, "can_close"):
            if not w.can_close():
                return
        elif w.script.document().isModified() and not confirm("放弃未保存脚本？"):
            return
        self.remove_page(w)

    def shutdown(self):
        self.closed = True
        work(self.d.close)

    def reload(self, select_key=None):
        self.tree.clear()
        if not self.d.redis:
            self.browser.reload()
            return
        self.catalog_request += 1
        self.scan_request += 1
        request = self.catalog_request
        self.t.setRowCount(0)
        self.redis_nodes.clear()
        self.loaded_node = None
        self.loaded = set()
        self.scan_next.setEnabled(False)
        self.db_label.setText(f'{self.p["name"]} · db{self.d.redis_index}')
        bind(self.msg, "正在读取 Redis 逻辑库…")

        def show(counts):
            if self.closed or request != self.catalog_request:
                return
            index = self.d.redis_index
            if counts is None:
                counts = {index: None}
            for n, count in counts.items():
                text = (
                    f"db{n}  ({count:,})"
                    if count is not None
                    else f"db{n}  ·  无法列举其他库"
                )
                node = QTreeWidgetItem(self.tree, [text])
                node.setData(0, Qt.UserRole + 1, n)
                node.setIcon(0, appearance.icon("database"))
                node.setChildIndicatorPolicy(QTreeWidgetItem.ShowIndicator)
                self.redis_nodes[n] = node
            if index in counts:
                self.tree.setCurrentItem(self.redis_nodes[index])
                self.redis_nodes[index].setExpanded(True)
                if select_key is not None:
                    self.open_redis_key(select_key)
            elif counts:
                bind(self.msg, "db{db} 为空，点击左侧逻辑库查看键", db=index)
            else:
                bind(self.msg, "暂无非空逻辑库，可新建键后刷新")

        def fail(exc):
            if not self.closed and request == self.catalog_request:
                self.msg.setText("读取逻辑库失败 · " + str(exc))

        work(self.d.redis_databases, show, fail)

    def choose_redis(self, node, *_):
        index = node.data(0, Qt.UserRole + 1)
        if index is None:
            return
        if self.loaded_node is node:
            return
        if not node.isExpanded():
            node.setExpanded(True)
            return
        for other in self.redis_nodes.values():
            if other is not node:
                other.setExpanded(False)
                other.takeChildren()
        self.loaded_node = node
        self.tree.setCurrentItem(node)
        if index != self.d.redis_index:
            self.tabs.setCurrentIndex(0)
        self.d = self.d.redis_at(index)
        self.db_label.setText(f'{self.p["name"]} · db{index}')
        self.t.setRowCount(0)
        self.cursor = 0
        self.loaded = set()
        self.pattern = self.search.text() or "*"
        self.more()

    def more(self):
        node = self.loaded_node
        if node is None:
            return
        self.scan_request += 1
        request = self.scan_request
        db, pat, cur = self.d, self.pattern, self.cursor
        self.scan_next.setEnabled(False)
        bind(self.msg, "正在扫描 db{db}…", db=db.redis_index)

        def show(r):
            if self.closed or request != self.scan_request:
                return
            self.cursor, keys = r
            for k in keys:
                if k in self.loaded:
                    continue
                if len(self.loaded) >= 10000:
                    self.msg.setText("达到 10000 键，请缩小匹配范围")
                    return
                self.loaded.add(k)
                child = QTreeWidgetItem(node, [display(k)])
                child.setData(0, Qt.UserRole, k)
            self.scan_next.setEnabled(bool(self.cursor))
            fill(
                self.t,
                ["逻辑库", "键名"],
                [
                    (f"db{db.redis_index}", node.child(i).text(0))
                    for i in range(node.childCount())
                ],
            )
            bind(
                self.msg,
                "db{db} · 已加载 {n} 个键{tail}",
                db=db.redis_index,
                n=len(self.loaded),
                tail="，仍有更多" if self.cursor else "，本轮结束",
                _translate=["tail"],
            )

        def fail(exc):
            if not self.closed and request == self.scan_request:
                self.msg.setText(f"读取 db{db.redis_index} 失败 · {exc}")

        work(lambda: db.redis_keys(pat, cur), show, fail)

    def open(self, item):
        x = item.data(0, Qt.UserRole)
        if x is None:
            if self.browser:
                self.browser.select(item, True)
            return
        if self.d.redis:
            return self.open_redis_key(x)
        return self.open_table(x)

    def update_context(self, index):
        page = self.tabs.widget(index)
        if isinstance(page, TablePage):
            self.obj = page.obj
            if not self.d.pg:
                self.browser.current = page.obj[0]
        elif page is self.browser.page and self.browser.last:
            self.browser.current = self.browser.last[0]

    def open_table(self, x, focus=True):
        obj = tuple(x)
        page = self.tables.get(obj)
        if page is None:
            page = TablePage(self, obj)
            self.tables[obj] = page
            title = ".".join(obj)
            i = self.tabs.add_closable(
                page,
                title.replace("&", "&&"),
                appearance.icon("table"),
                "关闭数据表",
            )
            self.tabs.setTabToolTip(i, title)
            page.refresh()
        if focus:
            self.tabs.setCurrentWidget(page)
        return page

    def refresh(self):
        for page in self.tables.values():
            page.refresh()

    def query(self, text="", quick=None, database=None):
        sql = editor(text, self.app.store.prefs["font"])
        res = table()
        target = self.d
        ch = self.p["kind"] == "ClickHouse"
        running = None
        relational = not (target.redis or ch)
        if target.redis:
            database = f"db{target.redis_index}"
        elif database is None:
            database = (
                getattr(self.tabs.currentWidget(), "database", None) if ch else None
            )
            database = database or self.browser.current
        status = bind(
            label("", "muted"),
            "当前连接　{name} / {db}",
            name=self.p["name"],
            db=database,
        )
        if not self.d.redis:
            sql.highlight = Highlight(sql.document())

        def run_script(parts, menu=False):
            nonlocal running
            if not parts:
                return
            if self.script_page is not None:
                self.tabs.setCurrentWidget(self.script_page)
                return
            if not menu and any(not part.read for part in parts):
                title = tr(
                    "在 {name} / {db} 执行 {n} 条 SQL？",
                    name=self.p["name"],
                    db=database or tr("未选库"),
                    n=len(parts),
                )
                preview = "\n".join(part.sql for part in parts)
                if not confirm(
                    title + "\n" + preview[:900] + ("…" if len(preview) > 900 else "")
                ):
                    return
            self.script_page = w
            running = job = Script(parts)
            tools.buttons["run"].setEnabled(False)
            summary.setRowCount(0)
            messages.clear()
            res.setRowCount(0)
            res.setColumnCount(0)
            if hasattr(res, "values"):
                del res.values
            bind(status, "执行中…")
            start = time.monotonic()

            def finish(report):
                nonlocal running
                self.script_page = running = None
                tools.buttons["run"].setEnabled(True)
                state = "手动事务 · 整个连接" if target.manual else "自动提交"
                for page in self.tables.values():
                    bind(page.txlabel, state)
                for i in range(self.tabs.count()):
                    page = self.tabs.widget(i)
                    if hasattr(page, "transaction_label"):
                        bind(page.transaction_label, state)
                if target.pg:
                    self.browser.update_create_database()
                rows = [
                    (q, tr(msg), f"{seconds:.6f}s")
                    for q, msg, seconds in report.entries
                ]
                fill(
                    summary,
                    ["SQL 语句", "消息", "耗时"],
                    [
                        (
                            q.splitlines()[0] + (" …" if "\n" in q else ""),
                            msg.splitlines()[0],
                            duration,
                        )
                        for q, msg, duration in rows
                    ],
                )
                summary.setColumnWidth(0, max(300, output.width() // 2))
                messages.setPlainText(
                    "\n\n".join(
                        f"{i}. {q}\n{msg}  {duration}"
                        for i, (q, msg, duration) in enumerate(rows, 1)
                    )
                )
                ms = f"{(time.monotonic()-start)*1000:.1f}"
                if report.result:
                    res.values = report.result
                    fill(res, *report.result, data_headers=True)
                if report.error:
                    if not rows:
                        messages.setPlainText(tr(report.error))
                    if report.rollback:
                        messages.appendPlainText(tr(report.rollback))
                    messages.moveCursor(QTextCursor.End)
                    output.setCurrentWidget(messages)
                    bind(status, "执行失败")
                elif report.result:
                    output.setCurrentWidget(res)
                    bind(
                        status,
                        "返回 {n} 行 · {ms} ms　 查询最多显示 1000 行",
                        n=len(report.result[1]),
                        ms=ms,
                    )
                else:
                    output.setCurrentWidget(summary)
                    bind(status, "执行成功 · {ms} ms", ms=ms)

            self.app.write_async(
                self,
                lambda: job.run(target, None if menu else database),
                finish,
                lambda error: finish(Report(error=str(error))),
            )

        def complete():
            cursor = sql.textCursor()
            cursor.select(QTextCursor.WordUnderCursor)
            prefix = cursor.selectedText()
            words = set(
                "SELECT UPDATE DELETE WHERE FROM ORDER GROUP INSERT INTO LIMIT COUNT JOIN INNER LEFT DISTINCT VALUES SET ALTER CREATE INDEX RETURNING EXPLAIN".split()
            )
            if ch:
                words.update(
                    (
                        "MergeTree",
                        "PARTITION",
                        "ENGINE",
                        "PREWHERE",
                        "FINAL",
                        "toYYYYMM",
                        "uniqExact",
                        "currentDatabase",
                    )
                )
                words.update(
                    obj[1] for obj in self.browser.metadata if obj[0] == database
                )
            if self.obj in self.tables:
                words.update(self.tables[self.obj].cols)
            for i in range(self.tree.topLevelItemCount()):
                root = self.tree.topLevelItem(i)
                words.add(root.text(0))
                words.update(root.child(j).text(0) for j in range(root.childCount()))
            options = sorted(x for x in words if x.lower().startswith(prefix.lower()))[
                :60
            ]
            if not options:
                return
            menu = QMenu(sql)
            for word in options:
                menu.addAction(word)
            action = menu.exec(sql.mapToGlobal(sql.cursorRect().bottomLeft()))
            if action:
                cursor.insertText(action.text())

        def stop():
            if relational:
                if running:
                    job = running
                    job.stopped.set()
                    work(lambda: job.cancel(target))
            elif not ch:
                work(target.cancel)
            elif running:
                query_id = running
                work(lambda: target.cancel(query_id))

        def execute(explain=False, scope="auto"):
            nonlocal running
            if running:
                return
            selection = sql.textCursor().selectedText().replace("\u2029", "\n")
            if scope == "selection" and not selection.strip():
                raise ValueError("请先选择 SQL")
            stmt = (
                sql.toPlainText() if scope == "all" else selection or sql.toPlainText()
            ).strip()
            if scope == "current" or ((ch or explain) and not selection):
                prefix = (
                    sql.toPlainText()
                    .encode("utf-16-le")[: sql.textCursor().position() * 2]
                    .decode("utf-16-le", errors="ignore")
                )
                stmt = current_sql(sql.toPlainText(), len(prefix))
            if not stmt:
                return
            if explain:
                if not re.match(r"^select\b", stmt, re.I):
                    raise ValueError("请选择 SELECT 语句")
                if relational and len(statements(stmt)) != 1:
                    raise ValueError("请选中一条语句执行")
                stmt = "EXPLAIN " + stmt
            if relational:
                run_script(statements(stmt))
                return
            if (
                not self.d.redis
                and not re.match(r"^(select|show|describe|explain)\b", stmt, re.I)
                and not confirm("在 " + self.p["name"] + " 执行？\n" + stmt[:450])
            ):
                return
            if ch:
                running = uid()
                query_id = running
                res.clearContents()
                res.setRowCount(0)
                if hasattr(res, "values"):
                    del res.values
                selector.setEnabled(False)
            start = time.monotonic()
            bind(status, "执行中…")

            def done(r):
                nonlocal running
                running = None
                if self.closed or self.tabs.indexOf(w) < 0:
                    return
                if ch:
                    selector.setEnabled(True)
                heads, rows = r
                res.values = r
                if ch and not heads:
                    res.setColumnCount(0)
                    bind(
                        status,
                        "执行成功 · {ms} ms",
                        ms=round((time.monotonic() - start) * 1000),
                    )
                    return
                fill(res, heads, rows, data_headers=True)
                if ch and len(heads) == 1 and len(rows) == 1:
                    res.resizeRowsToContents()
                    res.setRowHeight(0, min(res.rowHeight(0), 340))
                bind(
                    status,
                    "返回 {n} 行 · {ms} ms　 查询最多显示 1000 行",
                    n=len(rows),
                    ms=f"{(time.monotonic()-start)*1000:.1f}",
                )

            def fail(e):
                nonlocal running
                running = None
                if self.closed or self.tabs.indexOf(w) < 0:
                    return
                if ch:
                    selector.setEnabled(True)
                bind(status, "执行失败")
                warn(e)

            def run():
                if target.redis:
                    return ["结果"], [(target.command(stmt),)]
                return target.query_in(stmt, database, query_id)

            work(run, done, fail)

        def save():
            path = QFileDialog.getSaveFileName(self, "保存脚本", "query.sql")[0]
            if path:
                Path(path).write_text(sql.toPlainText())
                sql.document().setModified(False)

        def fmt():
            import sqlparse

            sql.setPlainText(
                sqlparse.format(sql.toPlainText(), reindent=True, keyword_case="upper")
            )

        def load():
            path = QFileDialog.getOpenFileName(self, "选择本地脚本", "", "SQL (*.sql)")[
                0
            ]
            if path:
                self.query(Path(path).read_text(), database=database)

        def export():
            if not hasattr(res, "values") or not res.values[0]:
                return
            export_csv(self, res.values)

        def tx(action):
            run_script(statements(action), menu=True)

        def options():
            ops = QMenu(self)
            for key, fn in [
                ("补全字段与表名", complete),
                ("打开脚本", load),
                ("保存脚本", save),
                ("导出结果 CSV", export),
                ("开始事务", lambda: tx("BEGIN")),
                ("提交事务", lambda: tx("COMMIT")),
                ("回滚", lambda: tx("ROLLBACK")),
            ]:
                if ch and key in ("开始事务", "提交事务", "回滚"):
                    continue
                ops.addAction(tr(key), lambda checked=False, f=fn: guard(f))
            ops.exec(QCursor.pos())

        if self.d.redis:
            tools = row(btn("▶ 运行", execute, "primary"), None)
        else:
            tools = ToolStrip()
            tools.tool(
                "run",
                "运行选区或全部 SQL" if relational else "运行当前语句或选区",
                execute,
            )
            if relational:
                button = tools.buttons["run"]
                menu = QMenu(button)
                for title, scope in (
                    ("运行全部", "all"),
                    ("运行选区", "selection"),
                    ("运行当前语句", "current"),
                ):
                    action = menu.addAction(tr(title))
                    bind(action, title)
                    action.triggered.connect(
                        lambda checked=False, mode=scope: guard(execute, False, mode)
                    )
                button.setObjectName("scriptRun")
                button.setMenu(menu)
                button.setPopupMode(QToolButton.MenuButtonPopup)
                button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
                bind(button, "运行")
            tools.tool("stop", "停止查询", stop)
            tools.addSeparator()
            tools.tool(
                "new-query", "新建空白查询", lambda: self.query(database=database)
            )
            tools.tool("folder-open", "打开脚本", load)
            tools.tool("format", "格式化 SQL", fmt)
            tools.tool("plan", "执行计划", lambda: execute(True))
            tools.tool("export", "导出查询结果", export)
            tools.tool("settings", "文件" if ch else "文件与事务", options)
            if ch:
                from clickhouse_ui import DatabaseSelector

                for icon, title in (
                    ("run", "运行"),
                    ("stop", "停止"),
                    ("format", "格式化 SQL"),
                    ("plan", "执行计划"),
                ):
                    button = tools.buttons[icon]
                    button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
                    bind(button, title)
                selector = DatabaseSelector(self.browser, database)
                tools.addSeparator()
                tools.addWidget(label("数据库", "muted"))
                tools.addWidget(selector)
            else:
                tools.addWidget(label("  " + (database or "未选库"), "muted"))
        output = res
        if relational:
            transaction_label = bind(
                label("", "muted"),
                "手动事务 · 整个连接" if target.manual else "自动提交",
            )
            tools.addSeparator()
            tools.addWidget(transaction_label)
            output = QTabWidget()
            summary = table()
            messages = QPlainTextEdit()
            messages.setReadOnly(True)
            for title, page in (("结果", res), ("消息", messages), ("摘要", summary)):
                i18n.tab(output, output.addTab(page, ""), title)
        w = box(tools, (split(sql, output, vertical=True, sizes=[320, 360]), 1), status)
        if relational:
            w.transaction_label = transaction_label
            w.summary = summary
            w.messages = messages
            w.output = output
        w.script = sql
        w.tools = tools
        w.results = res
        w.database = database
        if not self.d.redis:
            QShortcut(
                QKeySequence("Ctrl+Space"), sql, activated=lambda: guard(complete)
            ).setContext(Qt.WidgetShortcut)
            QShortcut(
                QKeySequence("Ctrl+S"), sql, activated=lambda: guard(save)
            ).setContext(Qt.WidgetShortcut)
        QShortcut(
            QKeySequence("Ctrl+Return"), sql, activated=lambda: guard(execute)
        ).setContext(Qt.WidgetShortcut)
        kind = "快速查询" if quick else "控制台" if self.d.redis else "SQL 查询"
        w.setProperty("queryKind", kind)
        w.setProperty("queryTarget", quick or database)
        self.tabs.add_closable(
            w, tr(kind) + " · " + (quick or database or tr("未选库"))
        )
        if ch:

            def switch_database(name):
                nonlocal database
                database = w.database = name
                w.setProperty("queryTarget", quick or name)
                self.tabs.setTabText(
                    self.tabs.indexOf(w), tr(kind) + " · " + (quick or name)
                )
                bind(status, "当前连接　{name} / {db}", name=self.p["name"], db=name)
                res.setRowCount(0)
                res.setColumnCount(0)
                if hasattr(res, "values"):
                    del res.values

            def show_value(i, j):
                if not getattr(res, "values", None):
                    return
                value = editor(display(res.values[1][i][j]))
                value.setReadOnly(True)
                value.setMinimumHeight(280)
                form("查看完整内容", [("", value)], "关闭", 720)

            res.cellDoubleClicked.connect(show_value)
            w.selector = selector
            selector.currentTextChanged.connect(switch_database)
        self.tabs.setCurrentWidget(w)
        sql.setFocus()
        if quick:
            execute()

    def design_table(self, obj):
        from table_design import TableDesign

        for i in range(self.tabs.count()):
            page = self.tabs.widget(i)
            if isinstance(page, TableDesign) and page.obj == tuple(obj):
                self.tabs.setCurrentIndex(i)
                return page
        if self.p["kind"] == "ClickHouse":
            from clickhouse_design import ClickHouseDesign

            page = ClickHouseDesign(self, obj)
        else:
            page = TableDesign(self, obj)
        i = self.tabs.add_closable(
            page, page.title, appearance.icon("square-pen"), "关闭设计表"
        )
        self.tabs.setTabToolTip(i, page.table_name)
        self.tabs.setCurrentIndex(i)
        page.load()
        return page

    def open_redis_key(self, key):
        from redis_detail import RedisKey

        for i in range(1, self.tabs.count()):
            tab = self.tabs.widget(i)
            if (
                isinstance(tab, RedisKey)
                and tab.key == key
                and tab.db.redis_index == self.d.redis_index
            ):
                self.tabs.setCurrentWidget(tab)
                if not tab.dirty():
                    tab.load()
                return tab
        tab = RedisKey(self, key)
        i = self.tabs.add_closable(tab, tab.title(), appearance.icon("key"), "关闭键")
        self.tabs.setTabToolTip(i, display(key))
        self.tabs.setCurrentWidget(tab)
        tab.load()
        return tab

    def redis_create(self):
        self.d.writable()
        k, typ, fld, val = (
            edit(),
            combo(["string", "hash", "list", "set", "zset", "stream"]),
            edit(),
            editor(""),
        )
        if not form(
            f"新建键 · db{self.d.redis_index}",
            [
                ("键名", k),
                ("类型", typ),
                ("字段 / 成员", fld),
                ("值 / 分数", val),
                (
                    "",
                    label("Set 使用成员，List 使用值，Stream 追加单字段消息", "muted"),
                ),
            ],
            "新建",
        ):
            return
        key = k.text().encode()
        if not key:
            raise ValueError("请输入键名")
        kind, f, v = typ.currentText(), fld.text(), val.toPlainText()
        db = self.d

        def create():
            with db.raw.pipeline() as r:
                r.watch(key)
                if r.exists(key):
                    raise ValueError("键已存在")
                r.multi()
                if kind == "string":
                    r.set(key, v, nx=True)
                elif kind == "hash":
                    r.hset(key, f, v)
                elif kind == "list":
                    r.rpush(key, v)
                elif kind == "set":
                    r.sadd(key, f)
                elif kind == "zset":
                    r.zadd(key, {f: float(v)})
                else:
                    r.xadd(key, {f: v})
                r.execute()

        self.redis_write(
            create, lambda _: self.reload(select_key=key) if self.d is db else None
        )

    def redis_write(self, fn, done):
        if self.pending_writes:
            return
        self.setEnabled(False)

        def finished(result):
            self.setEnabled(True)
            if isinstance(result, Exception):
                warn(result)
            else:
                done(result)

        self.app.write_async(self, fn, finished, finished)

    def backup(self, database=None):
        from backup import utility, native_backup

        mode = combo(["备份", "恢复"])
        database = database or self.p["db"]
        if not database:
            raise ValueError("请先为连接指定数据库名称")
        if not form(
            "本机数据库工具",
            [("数据库", raw_label(database)), ("操作", mode)],
            "下一步",
        ):
            return
        restore = bool(mode.currentIndex())
        name = utility(self.d.pg, restore)
        tool = (
            shutil.which(
                name,
                path=os.pathsep.join(
                    [os.environ.get("PATH", ""), "/usr/local/bin", "/opt/homebrew/bin"]
                ),
            )
            or QFileDialog.getOpenFileName(self, "选择可信本机程序 " + name)[0]
        )
        if not tool:
            return
        filename = (
            QFileDialog.getOpenFileName(self, "选择可信备份")
            if restore
            else QFileDialog.getSaveFileName(
                self, "备份至", database + (".dump" if self.d.pg else ".sql")
            )
        )[0]
        if not filename:
            return
        if (
            restore
            and ask(
                "仅恢复来源可信且已检查的备份，可能覆盖数据或执行脚本。\n目标 "
                + self.p["host"]
                + " / "
                + database
                + "\n请键入目标库名确认"
            )
            != database
        ):
            return
        secret, remember = self.app.secret(self.p)
        if secret is None:
            return

        def finished():
            if remember and secret:
                self.app.update_secret(self.p, secret)
            self.reload()

        self.app.job(
            mode.currentText() + " " + database,
            lambda tick: native_backup(
                self.d, filename, secret, restore, tick, tool, database
            ),
            finished,
        )
