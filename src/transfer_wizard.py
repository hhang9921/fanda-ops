"""Table selection and final review for SQL data transfers."""

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QStackedWidget
from ui import *
from workbench import listing


class TransferWizard:
    def __init__(self, page, first):
        self.page = page
        self.steps = QStackedWidget()
        self.steps.addWidget(first)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setMinimumWidth(275)
        self.tree.itemChanged.connect(self.collect)
        self.search = edit("", "搜索来源表")
        self.search.textChanged.connect(self.filter)
        self.count = label("", "muted")
        self.next = btn("下一步  →", self.review, "primary")
        style(
            self.next,
            "QPushButton#primary:disabled{background:@tint;color:@muted;border-color:@line}",
        )
        self.summary = label("", "title")
        self.preview = listing([0, 0], 38)
        self.policy = choice(
            ["删除同名目标表并重建", "保留目标表，追加数据（跳过重复主键）"]
        )
        self.policy.currentIndexChanged.connect(self.collect)
        self.warning = label("", "title")
        self.warning.setWordWrap(True)
        self.banners = []
        for step in (2, 3):
            sides = [(label("", "title"), label("", "muted")) for _ in range(2)]
            for name, route in sides:
                name.setWordWrap(True)
                route.setWordWrap(True)
                name.setTextFormat(Qt.PlainText)
                route.setTextFormat(Qt.PlainText)
            banner = row(
                (box(*sides[0]), 1), label("→", "brand"), (box(*sides[1]), 1), gap=22
            )
            self.banners.append(sides)
            if step == 2:
                title = "2 / 3   选择数据库对象"
                content = box(
                    row(
                        (self.search, 1),
                        btn("全选", lambda: self.select(True)),
                        btn("取消全选", lambda: self.select(False)),
                    ),
                    (self.tree, 1),
                    row(label("已有目标表"), (self.policy, 1)),
                )
                footer = row(
                    btn("保存方案", page.save),
                    self.count,
                    None,
                    btn("上一步", self.back),
                    self.next,
                )
            else:
                title = "3 / 3   确认传输"
                content = box(
                    self.summary,
                    (self.preview, 1),
                    self.warning,
                )
                self.begin = btn("开始传输", self.commit, "primary")
                footer = row(
                    btn("保存方案", page.save),
                    None,
                    btn("上一步", lambda: self.steps.setCurrentIndex(1)),
                    self.begin,
                )
            self.steps.addWidget(
                box(label(title, "brand"), banner, (content, 1), footer, pad=24, gap=16)
            )
        self.reset()

    def reset(self):
        self.steps.setCurrentIndex(0)
        self.items = {}
        self.mapping = {}
        self.confirmed = None
        with QSignalBlocker(self.tree):
            self.tree.clear()
        self.search.clear()

    def back(self):
        self.steps.setCurrentIndex(0)

    def endpoints(self):
        a, b = self.page.endpoints()
        if self.page.scope() != self.scope or a is not self.a or b is not self.b:
            raise ValueError("数据库不可用，请重新选择")
        return a, b

    def open(self, pairs=None):
        p = self.page
        a, b = p.endpoints()
        if pairs is None and self.items:
            self.endpoints()
            self.steps.setCurrentIndex(1)
            return
        self.reset()
        self.scope = p.scope()
        self.a, self.b = a, b
        for sides in self.banners:
            for (name, detail), w, db, route, title in zip(
                sides,
                (a, b),
                (self.scope[1], self.scope[3]),
                p.routes,
                ("来源数据库", "目标数据库"),
            ):
                name.setText(f'{tr(title)}   ·   {w.p["name"]} / {db}')
                detail.setText(route.text())
        src = p.sql.left.tables
        dest = p.sql.right.tables
        self.targets = {dest.itemData(i) for i in range(dest.count())}
        saved = dict(pairs or [])
        with QSignalBlocker(self.tree):
            self.root = QTreeWidgetItem(self.tree, [tr("表")])
            self.root.setFlags(
                self.root.flags() | Qt.ItemIsAutoTristate | Qt.ItemIsUserCheckable
            )
            for i in range(src.count()):
                x = src.itemData(i)
                y = x if a.d.pg else (self.scope[3], x[1])
                item = QTreeWidgetItem(self.root, [src.itemText(i)])
                item.setData(0, Qt.UserRole, x)
                item.setToolTip(0, src.itemText(i))
                item.setCheckState(0, Qt.Checked if x in saved else Qt.Unchecked)
                self.items[x] = item
                self.mapping[x] = y
            self.root.setExpanded(True)
        if saved.keys() - self.items.keys() or any(
            self.mapping.get(x) != y for x, y in (pairs or [])
        ):
            self.reset()
            p.reset_objects()
            raise ValueError("数据库不可用，请重新选择")
        self.tree.setCurrentItem(self.root.child(0))
        self.collect()
        self.steps.setCurrentIndex(1)

    def filter(self, text):
        for item in self.items.values():
            item.setHidden(text.casefold() not in item.text(0).casefold())

    def select(self, value):
        with QSignalBlocker(self.tree):
            for item in self.items.values():
                if not item.isHidden():
                    item.setCheckState(0, Qt.Checked if value else Qt.Unchecked)
        self.collect()

    def collect(self):
        if not self.items:
            return
        selected = [x for x, i in self.items.items() if i.checkState(0) == Qt.Checked]
        missing = [x for x in selected if self.mapping[x] not in self.targets]
        with QSignalBlocker(self.tree):
            self.root.setText(0, f'{tr("表")}  ({len(selected)}/{len(self.items)})')
        bind(
            self.count,
            (
                "已选 {n} 张表，将新建 {m} 张，重建 {r} 张"
                if self.policy.currentIndex() == 0
                else "已选 {n} 张表，将新建 {m} 张，追加 {r} 张"
            ),
            n=len(selected),
            m=len(missing),
            r=len(selected) - len(missing),
        )
        self.page.pairs = [(x, self.mapping[x]) for x in selected]
        self.next.setEnabled(bool(self.page.pairs))
        self.page.reset_label()

    def review(self):
        a, b = self.endpoints()
        pairs = self.page.pairs
        if not pairs:
            raise ValueError("请选择来源表和目标表")
        if len({y for _, y in pairs}) != len(pairs):
            raise ValueError("多张来源表不能写入同一目标表")
        self.confirmed = tuple(pairs)
        self.selected_policy = self.policy.currentIndex()
        self.replace = frozenset(
            y for _, y in pairs if y in self.targets and self.selected_policy == 0
        )
        self.summary.setText(self.count.text())
        bind(
            self.warning,
            (
                "重建将删除原表及其数据，按来源重新建表并复制注释。外键、非主键索引、触发器和原表授权不会保留。"
                if self.replace
                else "缺少同名表时自动建表并写入。已有表仅追加，跳过重复主键。"
            ),
        )
        style(
            self.warning,
            "QLabel{color:@red}" if self.replace else "QLabel{color:@muted}",
        )
        fill(
            self.preview,
            ["来源表", "目标表"],
            [
                (
                    a.d.name(x),
                    b.d.name(y)
                    + "   ·   "
                    + tr(
                        "删除并重建"
                        if y in self.replace
                        else "追加数据" if y in self.targets else "新建并写入"
                    ),
                )
                for x, y in pairs
            ],
        )
        self.steps.setCurrentIndex(2)

    def commit(self):
        self.endpoints()
        if (
            self.steps.currentIndex() != 2
            or not self.confirmed
            or tuple(self.page.pairs) != self.confirmed
            or self.selected_policy != self.policy.currentIndex()
        ):
            raise ValueError("请重新确认传输")
        if self.replace:
            target = self.b.p["name"] + " / " + self.scope[3]
            if not confirm(
                tr(
                    "确认删除并重建目标库 {db} 中选中的 {n} 张同名表？原有数据将丢失。",
                    db=target,
                    n=len(self.replace),
                )
            ):
                return
            self.endpoints()
        self.page.start(
            confirmed=True,
            rebuild=self.replace,
            create=frozenset(y for _, y in self.confirmed if y not in self.targets),
        )
        self.back()
