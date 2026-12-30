"""SQL catalog and table selection within a data tool page."""

from types import SimpleNamespace

from PySide6.QtCore import QSignalBlocker
from ui import *


class SqlSide:
    def __init__(self, picker, selector, database, title):
        self.picker = picker
        self.page = picker.page
        self.app = self.page.app
        self.selector, self.database = selector, database
        self.request = None
        self.owner = None
        self.session = None
        self.tables = combo([])
        self.tables.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.tables.setMinimumContentsLength(8)
        self.reload = btn(
            "", lambda: self.load(self.database.currentText()), "flat", "refresh-cw"
        )
        bind(self.reload, "刷新对象", "toolTip")
        bind(self.reload, "刷新对象", "accessibleName")
        self.status = label("", "muted")
        self.status.setWordWrap(True)
        if self.page.mode == 0:
            self.tables.hide()
            self.widget = row((self.status, 1), self.reload)
        else:
            self.widget = box(
                row(label(title), (self.tables, 1), self.reload), self.status, gap=3
            )
        self.widget.hide()
        self.tables.currentIndexChanged.connect(lambda: picker.changed(self))
        database.currentIndexChanged.connect(self.switched)

    def switched(self):
        if self.picker.enabled() and self.database.currentText():
            guard(self.load, self.database.currentText())

    def release(self):
        self.request = None
        self.session = None
        if self.owner:
            old, self.owner = self.owner, None
            old.closed = True

            # A running job holds the endpoint until it finishes.
            def close():
                if self.app.jobs:
                    QTimer.singleShot(300, close)
                else:
                    work(old.d.close)

            close()

    def clear(self, message):
        self.session = None
        self.picker.reset()
        with QSignalBlocker(self.tables):
            self.tables.clear()
            bind(self.tables, "请选择", "placeholderText")
        self.tables.setEnabled(False)
        bind(self.status, message)

    def find(self, p, name):
        for w in [self.owner, *self.app.active.values()]:
            if (
                w
                and w.p["kind"] == p["kind"]
                and w.p["id"] == p["id"]
                and w.p.get("rev") == p.get("rev")
                and self.app.session_live(w)
                and (not name or not w.d.pg or w.d.raw.info.dbname == name)
            ):
                return w

    def load(self, name="", *, prompt=True, done=None):
        key = self.selector.currentData()
        p = self.page.profiles.get(key)
        if not p or not self.picker.enabled():
            self.release()
            with QSignalBlocker(self.database):
                self.database.clear()
            self.reload.setEnabled(False)
            self.clear("请选择连接")
            return
        self.reload.setEnabled(True)
        w = self.find(p, name)
        if not w and not prompt and name:
            w = self.find(p, "")
            name = ""
        if w is not self.owner:
            self.release()
        token = self.request = object()
        self.clear("正在读取…")
        if not w and not prompt:
            self.clear("点击刷新连接数据库")
            return

        def valid():
            return (
                self.request is token
                and self.page.isVisible()
                and not self.app.exiting
                and self.selector.currentData() == key
            )

        def fail(error):
            if valid():
                self.clear("读取失败，请刷新重试" if error else "请选择连接")
                if error:
                    self.status.setText(
                        tr("读取失败，请刷新重试") + " · " + tr(str(error))[:160]
                    )

        def loaded(rows):
            if not valid():
                return
            if not self.app.session_live(w) or (
                w.d.pg and w.d.raw.info.dbname != self.database.currentText()
            ):
                return fail("数据库不可用，请重新选择")
            self.session = w
            self.page.update_routes()
            with QSignalBlocker(self.tables):
                for r in rows:
                    obj = (
                        (r[0], r[1]) if w.d.pg else (self.database.currentText(), r[0])
                    )
                    self.tables.addItem(w.d.name(obj), obj)
                self.tables.setCurrentIndex(-1)
            self.tables.setEnabled(bool(rows))
            if rows:
                bind(self.status, "{n} 张可访问的表", n=len(rows))
            elif self.page.mode == 0 and self is self.picker.right:
                bind(self.status, "目标库暂无可见表，传输时将自动建表")
            else:
                bind(self.status, "当前库没有可访问的表，请检查表和权限")
            self.picker.ready()
            if done:
                done()

        def listed(names):
            if not valid():
                return
            dbname = name or (w.d.raw.info.dbname if w.d.pg else w.p.get("db"))
            if not dbname and not w.d.pg:
                dbname = getattr(getattr(w, "browser", None), "current", "") or (
                    names[0] if len(names) == 1 else ""
                )
            with QSignalBlocker(self.database):
                self.database.clear()
                self.database.addItems(names)
                self.database.setCurrentIndex(self.database.findText(dbname or ""))
            if not dbname:
                return self.clear("请选择数据库" if names else "没有可访问的数据库")
            if dbname not in names or (w.d.pg and dbname != w.d.raw.info.dbname):
                return fail("数据库不可用，请重新选择")
            work(lambda: w.d.catalog(dbname, "表"), loaded, fail)

        def read():
            if w.d.manual:
                return fail("请先结束手动事务")
            work(w.d.databases, listed, fail)

        if w:
            return read()
        saved = self.app.store.profiles.get(p["id"])
        if not saved or saved.get("rev") != p.get("rev"):
            return fail("配置已更新，请重新打开")
        target = dict(saved, db=name) if name else saved

        def connected(conn):
            nonlocal w
            if not valid():
                conn.close()
                return
            w = self.owner = SimpleNamespace(
                d=conn, p=target, closed=False, refresh=lambda: None
            )
            read()

        self.app.connect_profile(saved, target, connected, fail)


class SqlPicker:
    def __init__(self, page):
        self.page = page
        self.left = SqlSide(self, page.source, page.left, "来源表")
        self.right = SqlSide(self, page.target, page.right, "目标表")

    def enabled(self):
        kind = self.page.profiles.get(self.page.source.currentData(), {}).get("kind")
        return kind == "PostgreSQL" or (self.page.mode == 0 and kind == "MySQL")

    def reset(self):
        self.page.reset_objects()
        if self.page.mode == 0:
            self.page.wizard.reset()

    def ready(self):
        if self.page.mode == 0:
            self.page.hint()
        elif self.left.session and self.right.session:
            self.changed(self.left)

    def changed(self, side):
        if self.page.mode == 0:
            return
        a, b = self.left.tables, self.right.tables
        if side is self.left and a.currentIndex() >= 0:
            with QSignalBlocker(b):
                b.setCurrentIndex(b.findText(a.currentText()))
        self.page.pairs = (
            [(a.currentData(), b.currentData())]
            if a.currentData() and b.currentData()
            else []
        )
        self.page.reset_label()
        self.page.hint()

    def restore(self, pairs):
        if self.page.mode == 0:
            self.page.wizard.open(pairs)
            return
        if len(pairs) == 1:
            for side, obj in zip((self.left, self.right), pairs[0]):
                side.tables.setCurrentText(side.session.d.name(obj))
        if self.page.pairs != pairs:
            for side in (self.left, self.right):
                side.tables.setCurrentIndex(-1)
            self.reset()
            raise ValueError("数据库不可用，请重新选择")
