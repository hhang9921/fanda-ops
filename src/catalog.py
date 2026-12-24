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


class Browser:
    def __init__(self, w):
        self.w = w
        self.tree = w.tree
        self.tree.setProperty("catalog", True)
        self.db = w.d
        self.current = w.p.get("db") or ("postgres" if w.d.pg else "")
        self.version = 0
        self.grid = table()
        self.grid.horizontalHeader().setDefaultSectionSize(136)
        self.path = label("数据库", "title")
        self.note = label("", "muted")
        self.toolbar = w.base_tools()
        self.toolbar.addSeparator()
        self.toolbar.tool("refresh-cw", "刷新对象", w.reload)
        self.page = box(
            self.toolbar,
            row(self.path, None, pad=6),
            (self.grid, 1),
            self.note,
            pad=6,
        )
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
        icons = (ROOT / "icons").as_posix()
        style(
            self.tree,
            """
            QTreeWidget::item {padding:4px 1px}
            QTreeWidget::item:selected {color:@accent;background:@tint}
            QTreeView::branch:has-children:closed {image:url("%s/tree-closed.svg")}
            QTreeView::branch:has-children:open {image:url("%s/tree-open.svg")}
            """ % (icons, icons),
        )
        self.targets = []
        self.nodes = {}
        self.last = None

    def context_menu(self, view, pos):
        item = view.itemAt(pos)
        if not item:
            return
        view.setCurrentItem(item)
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
                action.setEnabled(not self.w.p.get("readonly"))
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

    def reload(self):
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
                    for group, icon in (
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
                    ):
                        self.node(item, group, "group", (name, group), icon)
            self.root.setExpanded(True)
            for k, p in self.w.app.store.profiles.items():
                if k != self.w.p["id"] and p["kind"] != "SSH":
                    self.node(self.tree, p["name"], "profile", k, "server")
            if self.current in self.nodes:
                self.browse(self.current)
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

    def browse(self, name, group="表", focus=True):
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
            if self.db.pg:
                headers = ["名称", "Schema", "类型", "注释"]
            elif group == "函数":
                headers = ["名称", "类型", "返回类型", "创建日期", "修改日期"]
                note = ""
            elif group == "事件":
                headers = ["名称", "状态", "类型", "创建日期", "修改日期"]
                note = ""
            for r in data:
                if self.db.pg:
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
                    child.setToolTip(0, values[-1] or child.text(0))
            self.render(headers, rows, targets, note if rows else "没有匹配的对象")

        self.request(lambda: self.db.catalog(name, group), loaded)
