"""Database tools. Pages hold session IDs, never credentials or open cursors."""

from PySide6.QtCore import QDate, QSignalBlocker
import time
from ui import *
from sql_picker import SqlPicker
from transfer_wizard import TransferWizard
from transfer_progress import TransferDetails, active_transfer
from store import uid
from workbench import TOOLS, ICONS, icon, listing, database_route


class ToolPage(QWidget):
    def __init__(self, app, mode):
        super().__init__()
        self.app, self.mode = app, mode
        self.area = f"tool_presets_{mode}"
        self.title = TOOLS[mode]
        self.pairs = []
        self.profiles = {}
        self.links = {}
        self.pending = None
        self.page = 0
        self.source, self.target, self.left, self.right = [combo([]) for _ in range(4)]
        for c in (self.source, self.target, self.left, self.right):
            c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            c.setMinimumContentsLength(9)
            bind(c, "请选择", "placeholderText")
        self.source.currentIndexChanged.connect(self.source_changed)
        self.target.currentIndexChanged.connect(self.target_changed)
        self.sql = SqlPicker(self)
        for side in (self.sql.left, self.sql.right):
            side.selector.activated.connect(
                lambda _, side=side: guard(self.connect_side, side)
            )
        self.left.currentIndexChanged.connect(self.reset_objects)
        self.right.currentIndexChanged.connect(self.reset_objects)
        self.objects = btn("选择对象", self.choose)
        self.strategy = choice(
            [
                ["跳过已有记录"],
                ["新增和更新", "仅新增", "逐项选择（含删除）"],
                ["字段和普通索引", "仅字段", "仅普通索引"],
            ][mode]
        )
        self.strategy.currentIndexChanged.connect(self.hint)
        self.pattern = edit("*")
        self.exclude = edit("session:*,token:*,lock:*")
        self.redis_fields = row(
            label("匹配模式"), (self.pattern, 1), label("排除模式"), (self.exclude, 1)
        )
        self.fields = row(
            label(["传输对象", "同步对象", "结构对象"][mode]), (self.objects, 1)
        )
        self.note = label("", "muted")
        self.action = btn(
            ["下一步  →", "预览差异  →", "比对结构  →"][mode], self.start, "primary"
        )
        style(
            self.action,
            "QPushButton#primary:disabled{background:@tint;color:@muted;border-color:@line}",
        )
        self.db_link = btn("打开数据库连接", self.open_connections, "flat", "database")
        self.redis_fields.hide()

        self.filters = choice(
            [
                "全部状态",
                "已执行" if mode == 2 else "已完成",
                "仅预览",
                "无差异",
                "失败",
                "已取消",
                "待核验",
                "运行中",
                "比对中",
            ]
        )
        self.period = choice(["近 30 天", "近 7 天", "今天", "全部时间"])
        self.filters.setMinimumWidth(150)
        self.period.setMinimumWidth(150)
        self.search = edit("", "搜索记录")
        self.search.addAction(icon("search"), QLineEdit.LeadingPosition)
        self.search.setFixedWidth(240)
        self.filters.currentIndexChanged.connect(self.reset_history)
        self.period.currentIndexChanged.connect(self.reset_history)
        self.search.textChanged.connect(self.reset_history)
        self.headers = (
            ["执行时间", "来源 → 目标"]
            + [
                ["传输对象", "写入数量", "耗时"],
                ["数据表 / 键", "新增", "更新", "耗时"],
                ["对象", "变更内容"],
            ][mode]
            + ["状态", "操作"]
        )
        self.history = listing(
            [148, 0]
            + [[138, 112, 90], [128, 84, 84, 80], [136, 186]][mode]
            + [115, 124],
            39,
        )
        self.history.cellClicked.connect(
            lambda i, j: (
                guard(self.details, i)
                if j == len(self.headers) - 1
                or (self.mode == 0 and self.records[i]["state"] == "运行中")
                else None
            )
        )
        self.history.cellDoubleClicked.connect(
            lambda i, j: guard(self.details, i) if j != len(self.headers) - 1 else None
        )
        self.total = label("", "muted")
        self.prev = btn("‹", lambda: self.turn(-1))
        self.next = btn("›", lambda: self.turn(1))
        self.number = label("")
        symbol = label("")
        symbol.setPixmap(icon(ICONS[mode]).pixmap(30, 30))
        arrow = label("→", "brand")
        style(arrow, "color:@accent")
        self.routes = [label("", "muted"), label("", "muted")]
        for route in self.routes:
            route.setWordWrap(True)
        self.strategy_row = row(
            label(["冲突处理", "同步策略", "比对范围"][mode]), (self.strategy, 1)
        )
        panel = box(
            row(
                (
                    box(
                        label("来源数据库", "title"),
                        (
                            box(
                                row(label("连接"), (self.source, 1)),
                                row(label("数据库"), (self.left, 1)),
                            )
                            if mode == 0
                            else row((self.source, 1), (self.left, 1))
                        ),
                        self.routes[0],
                        self.sql.left.widget,
                    ),
                    1,
                ),
                arrow,
                (
                    box(
                        label("目标数据库", "title"),
                        (
                            box(
                                row(label("连接"), (self.target, 1)),
                                row(label("数据库"), (self.right, 1)),
                            )
                            if mode == 0
                            else row((self.target, 1), (self.right, 1))
                        ),
                        self.routes[1],
                        self.sql.right.widget,
                    ),
                    1,
                ),
                gap=22,
            ),
            row(
                (self.fields, 1),
                (self.redis_fields, 1),
                (self.strategy_row, 1),
                gap=56,
            ),
            row(self.note, self.db_link, None, btn("保存方案", self.save), self.action),
            name="toolPanel",
            pad=20,
            gap=16,
        )
        style(
            panel,
            "QWidget#toolPanel{background:@surface;border:1px solid @line;border-radius:10px}",
        )
        body = box(
            row(
                btn("工作台", lambda: app.nav(0), "flat"),
                label(" /    数据工具    /    " + self.title, "muted"),
                None,
            ),
            row(
                symbol,
                label(self.title, "brand"),
                None,
                btn("已保存的方案", self.presets, "", "folder-open"),
            ),
            panel,
            row(
                label(self.title + "记录", "brand"),
                None,
                self.filters,
                self.period,
                self.search,
            ),
            (self.history, 1),
            row(self.total, None, self.prev, self.number, self.next),
            pad=22,
            gap=12,
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        if mode == 0:
            self.wizard = TransferWizard(self, body)
            layout.addWidget(self.wizard.steps)
            self.live_timer = QTimer(self)
            self.live_timer.timeout.connect(self.update_running)
            self.live_timer.start(500)
        else:
            layout.addWidget(body)

    def open_connections(self):
        self.app.nav(2)
        self.app.tabs[2].setCurrentIndex(0)

    def pane(self, selector):
        return self.app.active.get(self.links.get(selector.currentData()))

    def connect_side(self, side):
        if self.sql.enabled():
            side.load(side.database.currentText())
        else:
            self.ensure_ready()

    def hideEvent(self, event):
        self.sql.left.release()
        self.sql.right.release()
        super().hideEvent(event)

    def redis(self):
        return self.profiles.get(self.source.currentData(), {}).get("kind") == "Redis"

    def populate(self, selector, selected=None, source=None):
        profiles = self.app.store.profiles
        with QSignalBlocker(selector):
            selector.clear()
            first = -1
            for key, p in self.profiles.items():
                if source is not None and (
                    key == source
                    or p["kind"] != self.profiles[source]["kind"]
                    or p.get("readonly")
                ):
                    continue
                selector.addItem(icon("database"), p["name"], key)
                index = selector.count() - 1
                selector.setItemData(
                    index,
                    p["host"] + " · " + p["kind"] + " · " + database_route(p, profiles),
                    Qt.ToolTipRole,
                )
                if key in self.links and first < 0:
                    first = index
            # A single SQL profile can supply two distinct databases.
            if source is not None:
                p = self.profiles[source]
                if self.sql.enabled() and not p.get("readonly"):
                    selector.addItem(icon("database"), p["name"], source)
                    selector.setItemData(
                        selector.count() - 1,
                        p["host"]
                        + " · "
                        + p["kind"]
                        + " · "
                        + database_route(p, profiles),
                        Qt.ToolTipRole,
                    )
            index = selector.findData(selected)
            selector.setCurrentIndex(index if index >= 0 else first)

    def activate(self, current=None, database=None):
        if self.mode == 0:
            self.wizard.reset()
        self.set_pending(None)
        old = self.scope()
        pairs = self.pairs
        self.profiles.clear()
        self.links.clear()
        selected = old[0]
        kinds = (
            {"MySQL", "PostgreSQL"}
            if self.mode == 2
            else {"MySQL", "PostgreSQL", "Redis"}
        )
        for k, w in self.app.active.items():
            if w.p["kind"] in kinds and self.app.session_live(w):
                key = f'{w.p["id"]}:{w.p.get("rev")}'
                if key in self.profiles:
                    if w.d.pg or (self.mode == 0 and not w.d.redis):
                        if w is not current:
                            continue
                    else:
                        key = k
                self.profiles[key] = w.p
                self.links[key] = k
                if w is current:
                    selected = key
        for p in self.app.store.profiles.values():
            if p["kind"] in kinds:
                self.profiles.setdefault(f'{p["id"]}:{p.get("rev")}', p)
        self.populate(self.source, selected)
        same = self.source.currentData() == old[0]
        if self.sql.enabled() and current and current.d.pg:
            database = database or current.d.raw.info.dbname
        self.source_changed(
            target=old[2] if same else None,
            left=database or (old[1] if same else ""),
            right=old[3] if same else "",
        )
        if not self.sql.enabled():
            if same:
                self.left.setCurrentText(old[1])
                self.right.setCurrentText(old[3])
            if database:
                self.left.setCurrentText(database)
            if old == self.scope():
                self.pairs = pairs
        self.reset_label()
        self.hint()
        self.reset_history()

    def scope(self):
        return (
            self.source.currentData(),
            self.left.currentText(),
            self.target.currentData(),
            self.right.currentText(),
        )

    def databases(self, w, c, names=None):
        c.clear()
        if w:
            if w.d.redis:
                c.addItem(f"db{w.d.redis_index}")
            else:
                c.addItems(names if names is not None else w.browser.names)
                c.setCurrentText(w.d.raw.info.dbname if w.d.pg else w.browser.current)
            if c.currentIndex() < 0:
                c.setCurrentIndex(0)

    def populate_databases(self, side, preferred=""):
        side.widget.setVisible(self.sql.enabled())
        side.release()
        if self.sql.enabled():
            with QSignalBlocker(side.database):
                side.database.clear()
            side.load(preferred, prompt=False)
        else:
            self.databases(self.pane(side.selector), side.database)

    def source_changed(self, *, target=None, left="", right=""):
        self.populate_databases(self.sql.left, left)
        if self.source.currentData() is None:
            self.target.clear()
        else:
            self.populate(self.target, target, self.source.currentData())
        self.fields.setVisible(not self.redis() and not self.sql.enabled())
        self.redis_fields.setVisible(self.redis())
        self.strategy_row.setVisible(self.mode != 0 or not self.sql.enabled())
        if self.mode == 1:
            self.strategy.model().item(2).setEnabled(not self.redis())
            if self.redis() and self.strategy.currentIndex() == 2:
                self.strategy.setCurrentIndex(0)
        self.target_changed(
            preferred=right if target == self.target.currentData() else ""
        )

    def update_routes(self):
        profiles = self.app.store.profiles
        for side, label_ in zip((self.sql.left, self.sql.right), self.routes):
            p = self.profiles.get(side.selector.currentData())
            label_.setVisible(bool(p))
            if p:
                w = side.session if self.sql.enabled() else self.pane(side.selector)
                method = database_route(p, profiles, w)
                label_.setText(f'{p["kind"]}  ·  {method}  →  {p["host"]}:{p["port"]}')
                label_.setToolTip(label_.text())

    def target_changed(self, *, preferred=""):
        self.populate_databases(self.sql.right, preferred)
        self.update_routes()
        self.reset_objects()
        self.hint()

    def set_pending(self, token):
        self.pending = token
        for widget in (self.source, self.left, self.target, self.right):
            widget.setEnabled(token is None)
        self.hint()

    def ensure_ready(self, resume=None, wanted=None):
        """Resolve the selected sessions in order, keeping authentication dialogs serial."""
        if self.sql.enabled():
            if wanted:
                left, right = self.sql.left, self.sql.right
                target_request = right.request
                target_key = self.target.currentData()

                def load_target():
                    if (
                        right.request is not target_request
                        or self.target.currentData() != target_key
                    ):
                        return
                    source_request = left.request

                    def restore():
                        if resume and left.request is source_request:
                            resume()

                    right.load(wanted[1], done=restore)

                left.load(wanted[0], done=load_target)
                return False
            return bool(self.sql.left.session and self.sql.right.session)
        if self.pending is not None:
            return False
        if resume and (
            self.source.currentData() is None or self.target.currentData() is None
        ):
            raise ValueError("请选择同类型的来源和可写目标，离线时自动连接")
        sides = [(self.source, self.left), (self.target, self.right)]
        names = wanted or [c.currentText() for _, c in sides]
        if resume and (
            self.app.jobs
            or any(self.pane(s) and self.pane(s).d.manual for s, _ in sides)
        ):
            raise ValueError("请先完成任务和手动事务")
        if wanted is None and all(
            self.pane(s) and self.app.session_live(self.pane(s)) and c.currentText()
            for s, c in sides
        ):
            return True
        token = object()
        self.set_pending(token)

        def valid():
            return self.pending is token and self.isVisible() and not self.app.exiting

        def fail(error):
            if self.pending is token:
                self.set_pending(None)
                if error and self.isVisible():
                    warn(error)

        def step(index):
            if not valid():
                return fail(None)
            if index == len(sides):
                self.set_pending(None)
                if resume:
                    guard(resume)
                return
            selector, c = sides[index]
            key = selector.currentData()
            if key is None:
                return step(index + 1)
            p = self.profiles[key]
            name = names[index]
            w = self.pane(selector)

            def loaded(values=None):
                if not valid():
                    return fail(None)
                with QSignalBlocker(c):
                    self.databases(w, c, values)
                    if name:
                        c.setCurrentIndex(c.findText(name, Qt.MatchExactly))
                if not c.currentText():
                    self.reset_objects()
                    return fail(tr("数据库不可用，请重新选择"))
                step(index + 1)

            def refresh():
                if not w.d.redis and not w.browser.names:
                    work(w.d.databases, loaded, fail)
                else:
                    loaded()

            if w and self.app.session_live(w):
                return refresh()
            saved = self.app.store.profiles.get(p["id"])
            if not saved or saved.get("rev") != p.get("rev"):
                return fail(tr("配置已更新，请重新打开"))
            target = saved
            if name and p["kind"] == "Redis":
                target = dict(saved, db=name.removeprefix("db"))

            def connected(conn):
                nonlocal w
                if not valid():
                    conn.close()
                    return fail(None)
                self.links[key] = self.app.attach(target, conn, background=True)
                w = self.pane(selector)
                refresh()

            self.app.connect_profile(saved, target, connected, fail)

        step(0)
        return False

    def hint(self):
        ready = bool(self.left.currentText() and self.right.currentText())
        if self.sql.enabled():
            ready = bool(
                self.sql.left.session
                and self.sql.right.session
                and (self.sql.left.tables.count() if self.mode == 0 else self.pairs)
            )
        self.db_link.setVisible(
            not ready and not self.sql.enabled() and self.pending is None
        )
        self.action.setEnabled(ready and self.pending is None)
        self.objects.setEnabled(ready and self.pending is None)
        text = [
            "仅追加数据，保留目标库已有记录",
            "保留目标库独有记录",
            "先预览 SQL，确认后再执行",
        ][self.mode]
        if self.mode == 1 and self.strategy.currentIndex() == 2:
            text = "目标独有记录默认保留，勾选后将删除"
        if not ready:
            text = (
                "请选择来源表和目标表"
                if self.sql.enabled()
                else "请选择同类型的来源和可写目标，离线时自动连接"
            )
        if self.mode == 0 and self.sql.enabled():
            text = "1 / 3   选择来源和目标数据库"
        if self.pending is not None:
            text = "正在连接并加载数据库…"
        bind(self.note, text)

    def reset_objects(self):
        self.pairs = []
        self.reset_label()
        self.hint()

    def reset_label(self):
        self.objects.setProperty("source_text", None)
        self.objects.setText(
            (
                tr("已选择 {n} 张表", n=len(self.pairs))
                if len(self.pairs) > 1
                else (
                    " → ".join(x[1] for x in self.pairs[0])
                    if self.pairs
                    else tr("未选择")
                )
            )
            + "     ·     "
            + tr("选择对象")
        )

    def endpoints(self):
        if self.sql.enabled():
            a, b = self.sql.left.session, self.sql.right.session
        else:
            a, b = self.pane(self.source), self.pane(self.target)
        if (
            not a
            or not b
            or (
                a is b
                and (a.d.pg or self.left.currentText() == self.right.currentText())
            )
            or not all(self.app.session_live(w) for w in (a, b))
        ):
            raise ValueError("请重新选择两个在线会话")
        if self.app.jobs or a.d.manual or b.d.manual:
            raise ValueError("请先完成任务和手动事务")
        if a.d.redis and (self.left.currentText(), self.right.currentText()) != (
            f"db{a.d.redis_index}",
            f"db{b.d.redis_index}",
        ):
            raise ValueError("Redis 逻辑库已切换，请重新选择来源和目标")
        if a.d.pg and (a.d.raw.info.dbname, b.d.raw.info.dbname) != (
            self.left.currentText(),
            self.right.currentText(),
        ):
            raise ValueError("数据库不可用，请重新选择")
        b.d.writable()
        return a, b

    def choose(self, *, retry=True):
        if self.sql.enabled():
            if self.mode == 0:
                return self.wizard.open()
            return self.sql.left.tables.setFocus()
        if not self.ensure_ready(lambda: self.choose(retry=False)):
            return
        a, b = self.endpoints()
        scope = self.scope()

        def tables(w, name):
            return [
                (r[0], r[1]) if w.d.pg else (name, r[0])
                for r in w.d.catalog(name, "表")
            ]

        def ready(result):
            if self.scope() != scope or not self.isVisible():
                return
            left, right = result
            if not left or not right:
                raise ValueError("请确认两端均有可访问的表")
            src = combo(map(a.d.name, left))
            dst = combo(map(b.d.name, right))

            def match(i):
                dst.setCurrentIndex(
                    next(
                        (
                            j
                            for j, x in enumerate(right)
                            if x == left[i] or not a.d.pg and x[1] == left[i][1]
                        ),
                        -1,
                    )
                )

            src.currentIndexChanged.connect(match)
            match(0)
            fields = [("来源表", src), ("目标表", dst)]
            if self.pairs:
                x, y = self.pairs[0]
                if x in left and y in right:
                    src.setCurrentIndex(left.index(x))
                    dst.setCurrentIndex(right.index(y))
            if not form("选择表", fields, "确定", 540):
                return
            pairs = (
                [(left[src.currentIndex()], right[dst.currentIndex()])]
                if dst.currentIndex() >= 0
                else []
            )
            if not pairs:
                raise ValueError("请选择来源和目标表")
            self.pairs = pairs
            self.reset_label()

        def failed(error):
            if self.scope() != scope or not self.isVisible():
                return
            # Idle sockets can look live until the first catalog read.
            if retry and not all(self.app.session_live(w) for w in (a, b)):
                return self.choose(retry=False)
            warn(error)

        work(lambda: (tables(a, scope[1]), tables(b, scope[3])), ready, failed)

    def save(self):
        if not self.ensure_ready(self.save):
            return
        a, b = self.endpoints()
        if not self.redis() and not self.pairs:
            raise ValueError("请先选择对象")
        name = (ask("方案名称") or "").strip()
        if (
            not name
            or self.app.store.get(self.area, name)
            and not confirm("覆盖同名方案？")
        ):
            return
        self.app.store.put(
            self.area,
            name,
            dict(
                endpoints=[
                    [w.p["id"], w.p.get("rev"), c.currentText()]
                    for w, c in ((a, self.left), (b, self.right))
                ],
                pairs=self.pairs,
                pattern=self.pattern.text(),
                exclude=self.exclude.text(),
                strategy=self.strategy.currentIndex(),
                rebuild=self.mode == 0
                and self.sql.enabled()
                and self.wizard.policy.currentIndex() == 0,
            ),
        )
        self.app.statusBar().showMessage("方案已保存", 3000)

    def presets(self):
        data = self.app.store.all(self.area)
        if not data:
            return QMessageBox.information(self, tr(APP), "暂无已保存的方案")
        names = combo(data)
        remove = check("删除所选方案")
        if form("已保存的方案", [("方案", names), ("", remove)]):
            name = names.currentText()
            if remove.isChecked():
                if confirm("删除方案 " + name + "？"):
                    self.app.store.drop(self.area, name)
            else:
                self.load(data[name])

    def load(self, preset):
        if self.pending is not None:
            return
        self.reset_objects()
        for (pid, rev, db), selector, c in zip(
            preset["endpoints"], (self.source, self.target), (self.left, self.right)
        ):
            for i in range(selector.count()):
                key = selector.itemData(i)
                p = self.profiles[key]
                if p["id"] == pid and p.get("rev") == rev:
                    selector.setCurrentIndex(i)
                    if (
                        p["kind"] == "PostgreSQL"
                        or not c.count()
                        or c.findText(db) >= 0
                    ):
                        break
            else:
                raise ValueError("连接不可用或配置已更改，请先打开原数据库会话")
        self.ensure_ready(
            lambda: self.restore_preset(preset), [e[2] for e in preset["endpoints"]]
        )

    def restore_preset(self, preset):
        pairs = [(tuple(x), tuple(y)) for x, y in preset["pairs"]]
        if self.sql.enabled():
            if self.mode == 0:
                self.wizard.policy.setCurrentIndex(
                    0 if preset.get("rebuild") is True else 1
                )
            self.sql.restore(pairs)
        else:
            self.pairs = pairs
        self.pattern.setText(preset["pattern"])
        self.exclude.setText(preset["exclude"])
        self.strategy.setCurrentIndex(preset["strategy"])
        self.reset_label()

    def start(self, *, confirmed=False, create=frozenset(), rebuild=frozenset()):
        if self.mode == 0 and self.sql.enabled() and not confirmed:
            return self.wizard.open()
        if not self.ensure_ready(self.start):
            return
        a, b = self.endpoints()
        if not self.redis() and not self.pairs:
            return self.choose()
        route = self.left.currentText() + " → " + self.right.currentText()
        if self.left.currentText() == self.right.currentText():
            route = f'{a.p["name"]}/{self.left.currentText()} → {b.p["name"]}/{self.right.currentText()}'
        objects = (
            self.pattern.text()
            if self.redis()
            else ", ".join(a.d.name(x) + " → " + b.d.name(y) for x, y in self.pairs)
        )
        title = f'{a.p["name"]} → {b.p["name"]}  ·  {route}\n{objects}'
        self.app.execute_transfer(
            a,
            b,
            self.pairs,
            title,
            self.mode,
            route,
            self.pattern.text() or "*",
            self.exclude.text(),
            self.strategy.currentIndex(),
            confirmed=confirmed,
            create=create,
            rebuild=rebuild,
        )

    def turn(self, n):
        self.page = max(0, self.page + n)
        self.refresh()

    def reset_history(self):
        self.page = 0
        self.refresh()

    def refresh(self):
        days = [30, 7, 1, 0][self.period.currentIndex()]
        since = (
            QDate.currentDate().addDays(1 - days).startOfDay().toSecsSinceEpoch()
            if days
            else 0
        )
        count, self.records = self.app.store.tool_history(
            self.mode,
            self.filters.currentData() if self.filters.currentIndex() else "",
            since,
            self.search.text().strip(),
            self.page,
        )
        if not self.records and self.page:
            return self.reset_history()
        self.total_records = count
        self.render_history()

    def render_history(self, keep_selection=False):
        count = getattr(self, "total_records", 0)
        if not hasattr(self, "records"):
            return
        rows = []
        for r in self.records:
            c = r.get("counts", {})
            duration = f'{r["elapsed"]:.1f}' + (" s" if i18n.english() else " 秒")
            values = [
                [c.get("新增", "—"), duration],
                [c.get("新增", "—"), c.get("更新", "—"), duration],
                [r.get("changes", "—")],
            ][self.mode]
            rows.append(
                [
                    time.strftime("%m-%d %H:%M", time.localtime(r["started"])),
                    r["route"],
                    r["object"],
                    *values,
                    "●  " + tr(r["state"]),
                    tr("查看 SQL ↗" if self.mode == 2 else "详情 ↗"),
                ]
            )
        if keep_selection:
            for i, row in enumerate(rows):
                for j, text in enumerate(row):
                    self.history.item(i, j).setText(str(text))
        else:
            fill(self.history, self.headers, rows)
        for i, r in enumerate(self.records):
            ink = {
                "已完成": color("green"),
                "已执行": color("green"),
                "失败": color("red"),
                "待核验": color("red"),
            }.get(r["state"], color("muted"))
            self.history.item(i, len(self.headers) - 2).setForeground(QColor(ink))
            self.history.item(i, len(self.headers) - 1).setForeground(
                QColor(color("accent"))
            )
            self.history.item(i, 1).setToolTip(r["title"])
        self.total.setText(
            tr("共 {n} 条记录", n=count) if count else tr("暂无符合条件的记录")
        )
        self.number.setText(str(self.page + 1))
        self.prev.setEnabled(self.page > 0)
        self.next.setEnabled((self.page + 1) * 10 < count)

    def update_running(self):
        if not self.isVisible() or not self.app.jobs:
            return
        for i, r in enumerate(getattr(self, "records", [])):
            ctl = active_transfer(self.app, r)
            if ctl:
                run = ctl["journal"]
                v = run.progress.snapshot(after=float("inf"))
                current = f'{v["index"]}/{v["total"]}  {v["table"]}'
                self.history.item(i, 2).setText(current)
                self.history.item(i, 2).setToolTip(current + " · " + tr(v["stage"]))
                self.history.item(i, 3).setText(str(v["written"]))
                self.history.item(i, 4).setText(f"{time.monotonic()-run.clock:.1f} s")
                self.history.item(i, 5).setText(
                    "●  " + tr("已暂停" if ctl.get("paused") else "运行中")
                )

    def details(self, i):
        r = self.records[i]
        ctl = active_transfer(self.app, r)
        if ctl or r.get("progress"):
            dialog = self.app.findChild(TransferDetails, "transfer_" + r["id"])
            if dialog is None:
                dialog = TransferDetails(self.app, r, ctl)
            dialog.showNormal()
            dialog.raise_()
            dialog.activateWindow()
            return dialog
        text = [
            r["title"],
            time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["started"])),
            r["state"],
            r["detail"],
            r.get("sql", ""),
        ]
        if r.get("counts"):
            c = r["counts"]
            text.append(f'新增 {c["新增"]} · 更新 {c["更新"]} · 删除 {c["目标独有"]}')
        view = editor("\n\n".join(text))
        view.setReadOnly(True)
        form(self.title + "详情", [("", view)], "关闭", 720)
