"""Relational connection tree and lazy per-database object list."""

from ui import *
from PySide6.QtCore import QSignalBlocker

NODE = Qt.UserRole + 1


def size_text(n):
    if n is None:
        return "—"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unit == "TiB":
            return f"{n:,.1f} {unit}" if n % 1 else f"{int(n):,} {unit}"
        n /= 1024


class CreateDatabaseDialog(QDialog):
    def __init__(self, browser):
        super().__init__(browser.w)
        self.browser = browser
        self.busy = False
        self.finished.connect(self.mark_finished)
        self.dismissed = False
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(tr("新建数据库"))
        self.setMinimumWidth(520)
        self.name = QLineEdit()
        self.charset = combo([])
        self.collation = combo([])
        self.submit = btn("创建", self.create, "primary")
        self.submit.setDefault(True)
        self.submit.setEnabled(False)
        self.note = label("正在读取…", "muted")
        self.note.setWordWrap(True)
        layout = QFormLayout(self)
        layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        layout.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        layout.setSpacing(14)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.addRow(tr("数据库名"), self.name)
        if browser.db.pg:
            bind(
                self.note,
                "将在连接「{name}」中创建，使用服务器默认设置。",
                name=browser.w.p["name"],
            )
        else:
            layout.addRow(tr("字符集"), self.charset)
            layout.addRow(tr("排序规则"), self.collation)
        layout.addRow(self.note)
        layout.addRow(row(None, btn("取消", self.reject), self.submit))
        self.charset.currentTextChanged.connect(self.update_collations)
        self.name.textChanged.connect(self.validate)

    def mark_finished(self, _):
        self.dismissed = True

    def load(self):
        self.open()
        self.name.setFocus()
        if not self.browser.db.pg:
            work(self.browser.db.mysql_collations, self.loaded, self.failed)

    def loaded(self, choices):
        if self.browser.w.closed or self.dismissed:
            return
        if not choices:
            self.failed(tr("未找到可用的排序规则"))
            return
        # Leave room for padding and the drop-down arrow, even on macOS.
        for field, values in (
            (self.charset, choices),
            (self.collation, (v for group in choices.values() for v in group)),
        ):
            measure = field.fontMetrics().horizontalAdvance
            field.setMinimumWidth(max(map(measure, values)) + 56)
        self.choices = choices
        self.charset.addItems(list(choices))
        self.charset.setCurrentText("utf8mb4")
        self.note.hide()

    def update_collations(self, charset):
        self.collation.clear()
        self.collation.addItems(self.choices[charset])
        if charset == "utf8mb4":
            self.collation.setCurrentText("utf8mb4_unicode_ci")
        self.validate()

    def validate(self):
        self.submit.setEnabled(
            bool(
                self.name.text().strip()
                and (self.browser.db.pg or self.collation.count())
            )
        )

    def reject(self):
        if not self.busy:
            super().reject()

    def failed(self, error):
        if self.browser.w.closed or self.dismissed:
            return
        self.busy = False
        self.setEnabled(True)
        self.note.setTextFormat(Qt.PlainText)
        bind(self.note, str(error))
        self.note.show()

    def create(self):
        name = self.name.text().strip()
        charset = self.charset.currentText()
        collation = self.collation.currentText()
        self.busy = True
        self.setEnabled(False)
        work(
            lambda: self.browser.db.create_database(name, charset, collation),
            lambda _: self.created(name),
            self.failed,
        )

    def created(self, name):
        if self.browser.w.closed:
            return
        self.accept()
        self.browser.w.search.clear()
        if self.browser.db.pg:
            # PostgreSQL 的连接不能原地切库。仅选中新库，双击另开连接。
            self.browser.reload(select_database=name)
        else:
            self.browser.current = name
            self.browser.reload()


class DropDatabaseDialog(QDialog):
    def __init__(self, browser, name):
        super().__init__(browser.w)
        self.browser, self.name = browser, name
        self.busy = False
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(tr("删除数据库"))
        self.setMinimumWidth(520)
        p = browser.w.p
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.setSpacing(14)
        layout.addWidget(label("删除数据库", "title"))
        target = raw_label(
            f'{p["name"]}  ·  {p["kind"]}  ·  {p["host"]}:{p["port"]}', "muted"
        )
        target.setWordWrap(True)
        layout.addWidget(target)
        warning = label("库内的表和数据将一并删除，此操作无法撤销。请先确认备份。")
        warning.setWordWrap(True)
        style(warning, "color:@red")
        layout.addWidget(warning)
        if name == p.get("db"):
            hint = label("这是连接的默认库。删除后请修改连接配置中的默认数据库。")
            hint.setWordWrap(True)
            layout.addWidget(hint)
        layout.addWidget(label("请输入以下完整库名以确认删除"))
        title = raw_label(name, "title")
        title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        title.setWordWrap(True)
        layout.addWidget(title)
        self.entry = edit("", "数据库名")
        self.entry.setMaxLength(max(len(name) * 2, 256))
        layout.addWidget(self.entry)
        self.note = raw_label("")
        self.note.setWordWrap(True)
        self.note.hide()
        layout.addWidget(self.note)
        self.submit = btn("删除数据库", self.drop)
        self.submit.setAutoDefault(False)
        self.submit.setEnabled(False)
        style(
            self.submit,
            "QPushButton:enabled {background:@red;color:@surface;border-color:@red}",
        )
        cancel = btn("取消", self.reject)
        cancel.setAutoDefault(False)
        layout.addWidget(row(None, cancel, self.submit))
        self.entry.textChanged.connect(
            lambda text: self.submit.setEnabled(text == name)
        )
        self.entry.setFocus()

    def reject(self):
        if not self.busy:
            super().reject()

    def drop(self):
        if self.busy or self.entry.text() != self.name:
            return
        b = self.browser
        b.check_drop(self.name)
        self.busy = True
        self.setEnabled(False)
        self.note.setText(tr("正在删除数据库…"))
        self.note.show()
        b.w.app.design_writes += 1

        def finish(result):
            app = b.w.app
            app.design_writes -= 1
            if app.exiting:
                app.close()
                return
            if b.w.closed:
                return
            self.busy = False
            if isinstance(result, Exception):
                self.setEnabled(True)
                self.entry.clear()
                self.note.setText(tr(str(result))[:500])
                self.entry.setFocus()
                return
            self.accept()
            if b.current == self.name:
                b.current = b.db.database if b.ch else ""
            b.reload()
            app.statusBar().showMessage(tr("已删除数据库 {name}", name=self.name), 5000)

        work(lambda: b.db.drop_database(self.name), finish, finish)


class Browser:
    def __init__(self, w):
        self.w = w
        self.tree = w.tree
        self.tree.setProperty("catalog", True)
        self.db = w.d
        self.ch = w.p["kind"] == "ClickHouse"
        self.current = (
            w.d.database if self.ch else w.p.get("db") or ("postgres" if w.d.pg else "")
        )
        self.version = 0
        self.grid = table()
        self.grid.horizontalHeader().setDefaultSectionSize(136)
        self.path = label("数据库", "title")
        self.note = label("", "muted")
        self.toolbar = w.base_tools()
        self.toolbar.addSeparator()
        self.toolbar.tool("refresh-cw", "刷新对象", w.reload)
        heading = row(self.path, None, pad=6)
        if self.db.pg:
            self.new_database = btn(
                "新建数据库", self.create_database, "primary", "plus"
            )
            heading.layout().addWidget(self.new_database)
            self.update_create_database()
        self.page = box(
            self.toolbar,
            heading,
            (self.grid, 1),
            self.note,
            pad=6,
        )
        if self.ch:
            from clickhouse_ui import Details

            self.metadata = {}
            self.details = Details(self)
            self.page.layout().insertWidget(3, self.details, 1)
            self.new_table = btn(
                "新建表", lambda: self.create_table(self.current), "primary", "plus"
            )
            self.new_table.setEnabled(not self.db.readonly)
            heading.layout().addWidget(self.new_table)
        i18n.tab(w.tabs, w.tabs.addTab(self.page, ""), "对象")
        self.grid.cellDoubleClicked.connect(lambda i, j: guard(self.open_row, i))
        for view in (self.tree, self.grid):
            view.setContextMenuPolicy(Qt.CustomContextMenu)
            view.customContextMenuRequested.connect(
                lambda pos, view=view: guard(self.context_menu, view, pos)
            )
        self.tree.itemClicked.connect(lambda item, col: guard(self.select, item))
        self.tree.itemExpanded.connect(lambda item: guard(self.expand, item))
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setIndentation(17)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setUniformRowHeights(True)
        self.targets = []
        self.nodes = {}
        self.last = None

    def update_create_database(self):
        self.new_database.setEnabled(
            not self.db.p.get("readonly") and not self.db.manual
        )

    def create_database(self):
        self.db.writable()
        if self.db.manual:
            raise ValueError(tr("请先结束手动事务"))
        CreateDatabaseDialog(self).load()

    def create_table(self, database):
        from clickhouse_ui import CreateTable

        self.db.writable()
        page = CreateTable(self.w, database)
        self.w.tabs.add_closable(
            page, tr("新建表") + " · " + database, appearance.icon("plus")
        )
        self.w.tabs.setCurrentWidget(page)
        page.name.setFocus()
        return page

    def refresh_database(self, database):
        self.current = database
        self.reload()

    def check_drop(self, name):
        reason = self.db.drop_blocker(name)
        if reason:
            raise ValueError(tr(reason))
        if name not in self.nodes:
            raise ValueError(tr("数据库列表已变化，请刷新后重试"))
        if self.w.app.jobs or self.w.app.design_writes:
            raise ValueError(tr("请等待当前任务或结构变更完成"))
        for i in range(1, self.w.tabs.count()):
            page = self.w.tabs.widget(i)
            obj = getattr(page, "obj", None)
            if getattr(page, "database", None) == name or (obj and obj[0] == name):
                raise ValueError(tr("请先保存并关闭此数据库的表、设计和查询标签页"))

    def confirm_drop(self, name):
        self.check_drop(name)
        DropDatabaseDialog(self, name).open()

    def context_menu(self, view, pos):
        item = view.itemAt(pos)
        if not item:
            return
        view.setCurrentItem(item)
        if self.w.p["kind"] in ("ClickHouse", "MySQL"):
            database = None
            is_database = False
            if view is self.tree:
                kind, value = item.data(0, NODE) or ("", None)
                if kind == "db":
                    database = value
                    is_database = True
                elif self.ch and kind == "group":
                    database = value[0]
                elif self.ch and kind == "root":
                    database = self.current
            elif isinstance(self.targets[item.row()], str):
                database = self.targets[item.row()]
                is_database = True
            if database:
                menu = QMenu(view)
                menu.setAttribute(Qt.WA_DeleteOnClose)
                if self.ch:
                    menu.addAction(
                        tr("新建表"), lambda: guard(self.create_table, database)
                    ).setEnabled(not self.db.readonly)
                menu.addAction(tr("新建查询"), lambda: self.w.query(database=database))
                menu.addAction(tr("刷新对象"), lambda: self.refresh_database(database))
                if view is self.grid:
                    menu.addActions(self.grid.actions())
                if is_database:
                    menu.addSeparator()
                    action = menu.addAction(
                        appearance.icon("trash", "red"),
                        tr("删除数据库") + "…",
                        lambda: guard(self.confirm_drop, database),
                    )
                    reason = self.db.drop_blocker(database)
                    if reason:
                        action.setEnabled(False)
                        action.setToolTip(tr(reason))
                        menu.setToolTipsVisible(True)
                menu.popup(view.viewport().mapToGlobal(pos))
                return
        if (
            view is self.tree
            and item is self.root
            and self.w.p["kind"] in ("MySQL", "PostgreSQL")
        ):
            menu = QMenu(view)
            menu.setAttribute(Qt.WA_DeleteOnClose)
            action = menu.addAction(
                tr("新建数据库") + "…", lambda: guard(self.create_database)
            )
            action.setEnabled(not self.w.p.get("readonly") and not self.db.manual)
            menu.popup(view.viewport().mapToGlobal(pos))
            return
        if view is self.tree:
            obj = item.data(0, Qt.UserRole)
            if not obj:
                return
            group = item.parent().data(0, NODE)[1][1]
        else:
            obj = self.targets[item.row()]
            group = self.last[1] if self.last else None
        menu = QMenu(view)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        if isinstance(obj, tuple):
            menu.addAction(
                tr("打开表" if group == "表" else "打开视图"),
                lambda: guard(self.w.open_table, obj),
            )
            if group == "表":
                action = menu.addAction(
                    appearance.icon("square-pen"),
                    tr("设计表"),
                    lambda: guard(self.w.design_table, obj),
                )
                action.setEnabled(self.ch or not self.w.p.get("readonly"))
            if self.ch:
                menu.addAction(
                    tr("查看建表 SQL"),
                    lambda: self.w.query(
                        "SHOW CREATE TABLE " + self.db.name(obj),
                        quick=obj[1],
                        database=obj[0],
                    ),
                )
        if view is self.grid:
            if menu.actions():
                menu.addSeparator()
            menu.addActions(self.grid.actions())
        if menu.actions():
            menu.popup(view.viewport().mapToGlobal(pos))
        else:
            menu.deleteLater()

    def node(self, parent, title, kind, value, icon):
        item = QTreeWidgetItem(parent, [title])
        item.setData(0, NODE, (kind, value))
        item.setIcon(0, appearance.icon(icon))
        if kind == "group":
            item.setData(0, Qt.UserRole + 20, title)
            item.setText(0, tr(title))
        item.setToolTip(0, item.text(0))
        return item

    def start(self, title, focus=True):
        self.version += 1
        if self.db.pg:
            self.new_database.setVisible(title == "可用数据库")
            self.update_create_database()
        self.targets = []
        bind(self.path, title)
        bind(self.note, "正在读取…")
        self.grid.setRowCount(0)
        if focus:
            self.w.tabs.setCurrentWidget(self.page)
        return self.version

    def request(self, fn, done):
        version = self.version

        def finish(result):
            if self.w.closed or self.version != version:
                return
            if isinstance(result, Exception):
                self.last = None
                self.note.setText("读取失败 · " + str(result)[:200])
                return
            done(result)

        work(fn, finish, finish)

    def render(self, headers, rows, targets, note):
        self.targets = targets
        fill(self.grid, headers, rows)
        self.grid.setColumnWidth(0, 195)
        self.grid.setColumnWidth(1, 100)
        if headers[-1] == "注释":
            for i, values in enumerate(rows):
                self.grid.item(i, len(headers) - 1).setToolTip(values[-1])
        if len(headers) == 8:
            for index, width in enumerate([158, 108, 82, 72, 155, 155, 164, 154]):
                self.grid.setColumnWidth(index, width)
        bind(self.note, "{n} 项　{hint}", n=len(rows), hint=note, _translate=["hint"])
        for i, t in enumerate(targets):
            if isinstance(t, tuple):
                self.grid.item(i, 0).setIcon(appearance.icon("table"))
            elif isinstance(t, str):
                self.grid.item(i, 0).setIcon(appearance.icon("database"))

    def reload(self, select_table=None, *, select_database=None):
        self.tree.clear()
        self.nodes = {}
        self.last = None
        self.root = self.node(self.tree, self.w.p["name"], "root", "", "server")
        self.start("可用数据库")
        self.names = []

        def loaded(names):
            self.names = names
            for name in names:
                item = self.node(self.root, name, "db", name, "database")
                self.nodes[name] = item
                if not self.db.pg or name == self.current:
                    groups = (
                        [("表", "table"), ("视图", "eye")]
                        + (
                            []
                            if self.db.pg
                            else [("函数", "square-terminal"), ("事件", "refresh-cw")]
                        )
                        + [
                            ("查询", "square-pen"),
                            ("备份", "backup"),
                            ("传输 / 同步", "arrow-left-right"),
                        ]
                    )
                    if self.ch:
                        groups = [("表", "table"), ("视图", "eye"), ("查询", "code")]
                    for group, icon in groups:
                        self.node(item, group, "group", (name, group), icon)
            self.root.setExpanded(True)
            for k, p in self.w.app.store.profiles.items():
                if k != self.w.p["id"] and p["kind"] != "SSH":
                    self.node(self.tree, p["name"], "profile", k, "server")
            if select_database in self.nodes:
                self.listing()
                self.tree.setCurrentItem(self.nodes[select_database])
                self.grid.selectRow(self.targets.index(select_database))
            elif self.current in self.nodes:
                self.browse(self.current, select_table=select_table)
            else:
                self.listing()

        self.request(self.db.databases, loaded)

    def listing(self):
        self.start("可用数据库")
        self.last = None
        key = self.w.search.text().strip().casefold()
        names = [n for n in self.names if key in n.casefold()]
        self.render(
            ["名称", "类型"],
            [(n, self.w.p["kind"]) for n in names],
            names,
            "双击数据库查看对象",
        )

    def expand(self, item):
        kind, value = item.data(0, NODE) or ("", None)
        if kind == "db":
            self.browse(value)
        if kind == "group":
            self.browse(*value)

    def select(self, item, double=False):
        kind, value = item.data(0, NODE) or ("", None)
        if kind == "root":
            if self.names:
                self.listing()
            if double:
                item.setExpanded(not item.isExpanded())
        elif kind == "profile" and double:
            self.w.app.open_profile(value)
        elif kind == "db":
            if self.db.pg and self.current != value:
                if double:
                    self.w.app.open_profile(self.w.p["id"], database=value)
            else:
                self.browse(value)
        elif kind == "group":
            name, group = value
            if group in ("查询", "备份", "传输 / 同步"):
                if double:
                    if group == "查询":
                        self.w.query(database=name)
                    elif group == "备份":
                        self.w.backup(database=name)
                    else:
                        self.w.app.database_sync(self.w, name)
            else:
                self.browse(name, group)

    def open_row(self, i):
        if i < 0 or i >= len(self.targets):
            return
        target = self.targets[i]
        if isinstance(target, str):
            self.select(self.nodes[target], True)
        elif target:
            self.w.open_table(target)

    def browse(self, name, group="表", focus=True, select_table=None):
        self.current = name
        item = self.nodes[name]
        key = self.w.search.text().strip().casefold()
        signature = (name, group, key)
        if self.last == signature:
            self.w.tabs.setCurrentWidget(self.page)
            return
        self.last = signature
        self.start("", focus)
        bind(self.path, "{db}  /  {group}", db=name, group=group, _translate=["group"])
        with QSignalBlocker(self.tree):
            item.setExpanded(True)
        folder = next(
            item.child(i)
            for i in range(item.childCount())
            if item.child(i).data(0, NODE) == ("group", (name, group))
        )
        self.tree.setCurrentItem(folder)
        folder.takeChildren()

        def loaded(data):
            rows = []
            targets = []
            note = "双击打开数据，右键设计表" if group == "表" else "双击打开数据"
            headers = [
                "名称",
                "行数（估算）",
                "数据长度",
                "引擎",
                "创建日期",
                "修改日期",
                "排序规则",
                "注释",
            ]
            if self.ch:
                self.metadata = {}
                headers = [
                    "表名" if group == "表" else "名称",
                    "引擎",
                    "行数（估算）",
                    "磁盘占用",
                    "修改日期",
                ]
                note = "双击打开数据，右键设计表" if group == "表" else "双击打开数据"
            elif self.db.pg:
                headers = ["名称", "Schema", "类型", "注释"]
            elif group == "函数":
                headers = ["名称", "类型", "返回类型", "创建日期", "修改日期"]
                note = ""
            elif group == "事件":
                headers = ["名称", "状态", "类型", "创建日期", "修改日期"]
                note = ""
            for r in data:
                if self.ch:
                    title, engine, count, size, modified, sort, partition = r
                    target = (name, title)
                    self.metadata[target] = (sort, partition)
                    values = (
                        title,
                        engine,
                        count if count is not None else "—",
                        size_text(int(size) if size is not None else None),
                        modified,
                    )
                elif self.db.pg:
                    schema, title, kind, comment = r
                    values = (title, schema, kind, comment or "")
                    target = (schema, title)
                elif group in ("表", "视图"):
                    title = r[0]
                    values = (
                        title,
                        r[1] if r[1] != None else "—",
                        size_text(r[2]),
                        *(str(v) if v is not None else "—" for v in r[3:7]),
                        r[7] or "",
                    )
                    target = (name, title)
                else:
                    title = r[0]
                    values = r
                    target = None
                if (
                    key
                    and key
                    not in (name + "." + ".".join(target or (title,))).casefold()
                ):
                    continue
                rows.append(values)
                targets.append(target)
                if target:
                    child = QTreeWidgetItem(
                        folder, [".".join(target) if self.db.pg else title]
                    )
                    child.setData(0, Qt.UserRole, target)
                    if self.ch:
                        child.setIcon(
                            0, appearance.icon("table" if group == "表" else "eye")
                        )
                        if target == select_table:
                            with QSignalBlocker(self.tree):
                                folder.setExpanded(True)
                            self.tree.setCurrentItem(child)
                    child.setToolTip(
                        0, child.text(0) if self.ch else values[-1] or child.text(0)
                    )
            self.render(headers, rows, targets, note if rows else "没有匹配的对象")

            if self.ch and targets:
                self.grid.setColumnWidth(1, 185)
                self.grid.setCurrentCell(
                    targets.index(select_table) if select_table in targets else 0, 0
                )

        self.request(lambda: self.db.catalog(name, group), loaded)
