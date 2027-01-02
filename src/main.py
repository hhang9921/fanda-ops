from ui import *
from PySide6.QtCore import QSignalBlocker
from store import *
import datetime
import workbench
from navigation import Workspace
from PySide6.QtWidgets import QHeaderView, QListView


def same_login(old, new):
    fields = ["kind", "host", "port", "user", "tunnel", "tls", "ca"]
    if new["kind"] == "SSH":
        fields.append("auth")
        if new.get("auth") == "SSH 密钥":
            fields.append("key")
    return all((old.get(k) or "") == (new.get(k) or "") for k in fields)


def remember_box(saved=False):
    box = check("记住密码（本机加密保存）", saved)
    mark = ROOT / "icons" / "remember-check.svg"
    style(
        box,
        """
        QCheckBox {spacing:8px}
        QCheckBox::indicator {width:16px;height:16px;border:1px solid @muted;border-radius:4px;background:@surface}
        QCheckBox::indicator:checked {border-color:@accent;background:@primary;image:url("%s")}
    """ % mark.as_posix(),
    )
    return box


class Profile(QDialog):
    def __init__(self, app, ssh, p=None):
        super().__init__(app)
        self.app = app
        self.p = p or {"id": uid()}
        p = self.p
        bind(
            self,
            "编辑连接" if "name" in p else "新建 SSH 连接" if ssh else "新建数据库连接",
            "windowTitle",
        )
        self.setMinimumWidth(550)
        self.kind = combo(
            ["SSH"] if ssh else [kind for kind in PORTS if kind != "SSH"], p.get("kind")
        )
        self.kind.setEnabled("name" not in p)
        self.name = edit(p.get("name", ""))
        self.group = edit(p.get("group", "默认分组"))
        self.host = edit(p.get("host", "127.0.0.1"))
        self.port = edit(p.get("port", PORTS[self.kind.currentText()]))
        self.user = edit(p.get("user", ""))
        self.password = PasswordEdit()
        self.auth = choice(["用户名和密码", "SSH 密钥", "SSH Agent"], p.get("auth"))
        self.key = edit(p.get("key", ""))
        self.db = edit(p.get("db", ""))
        self.ca = edit(p.get("ca", ""), "系统信任库或 CA 文件")
        self.tls = check("验证 TLS 证书", p.get("tls"))
        self.readonly = check("只读模式", p.get("readonly", False))
        self.monitor = check("连接后开启系统监控", p.get("monitor", True))
        self.remember = remember_box(
            bool(app.store.get("secrets", p["id"]) or app.store.get("vault", p["id"]))
        )
        self.tunnel = QComboBox()
        self.load_servers(p.get("tunnel"))
        self.info = label("", "muted")
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(btn("测试连接", lambda: self.go("test")))
        actions.addStretch()
        actions.addWidget(btn("取消", self.reject))
        actions.addWidget(btn("仅保存配置", lambda: self.go("save")))
        actions.addWidget(btn("保存并连接", lambda: self.go("open"), "primary"))
        if ssh:
            self.l = l = QFormLayout(self)
            l.setSpacing(12)
            l.setContentsMargins(24, 22, 24, 22)
            l.addRow(label(self.property("source_windowTitle"), "brand"))
            l.addRow(label("连接名称"), row(self.name, label("分组"), self.group))
            l.addRow(
                label("主机地址"), row((self.host, 3), label("端口"), (self.port, 1))
            )
            l.addRow(label("用户名"), self.user)
            l.addRow(label("认证方式"), self.auth)
            self.keyrow = row(self.key, btn("选择文件", self.pick))
            l.addRow(label("私钥文件"), self.keyrow)
            l.addRow(label("密码 / 口令"), self.password)
            l.addRow(self.remember)
            l.addRow(self.monitor)
            l.addRow(self.info)
            l.addRow(actions)
        else:
            self.database_form(actions)
        self.auth.currentIndexChanged.connect(self.mode)
        self.kind.currentTextChanged.connect(self.engine)
        self.mode()
        if self.remember.isChecked():
            bind(self.password, "已记住，留空沿用原密码或口令", "placeholderText")

    def database_form(self, actions):
        if "name" in self.p:
            bind(
                self,
                "{name} — 编辑连接（{engine}）",
                "windowTitle",
                name=self.p["name"],
                engine=self.kind.currentText(),
            )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 18)
        layout.setSpacing(10)
        self.pages = QTabWidget()
        style(
            self.pages,
            """
            QTabWidget::tab-bar {alignment:center}
            QTabWidget::pane {border:0;border-top:1px solid @line}
            QTabBar::tab {padding:8px 18px;border:0}
            QTabBar::tab:selected {background:@tint;color:@text;border-radius:5px}
            QLineEdit,QComboBox {padding:5px 8px}
        """,
        )
        layout.addWidget(self.pages)
        layout.addWidget(self.info)
        layout.addLayout(actions)

        def page(title):
            pane = QWidget()
            pane.setObjectName("panel")
            i18n.tab(self.pages, self.pages.addTab(pane, ""), title)
            form = QFormLayout(pane)
            form.setContentsMargins(40, 26, 50, 10)
            form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
            form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            form.setHorizontalSpacing(14)
            form.setVerticalSpacing(10)
            form.setFormAlignment(Qt.AlignTop)
            return form

        self.l = general = page("常规")
        advanced = page("高级")
        database = page("数据库")
        ssl = page("SSL")
        ssh = page("SSH")
        bind(self.kind, "数据库类型", "accessibleName")
        self.setup_dropdown(self.kind, 140)
        general.addRow(label("数据库类型"), self.kind)
        general.addRow(label("连接名"), self.name)
        general.addRow(label("主机"), self.host)
        self.protocol = combo(
            ["HTTP", "HTTPS"], "HTTPS" if self.tls.isChecked() else "HTTP"
        )
        self.setup_dropdown(self.protocol, 140)
        general.addRow(label("连接协议"), self.protocol)
        self.port.setFixedWidth(112)
        general.addRow(label("端口"), self.port)
        general.addRow(label("用户名"), self.user)
        general.addRow(label("密码"), self.password)
        self.ch_db = edit(self.p.get("db") or "default")
        self.ch_db.textEdited.connect(self.db.setText)
        self.db.textEdited.connect(self.update_database)
        general.addRow(label("默认数据库"), self.ch_db)
        bind(self.remember, "保存密码")
        bind(self.remember, "仅在本机加密保存，不随配置导出", "toolTip")
        general.addRow("", self.remember)
        advanced.addRow(label("分组"), self.group)
        advanced.addRow("", self.readonly)
        database.addRow(label("数据库"), self.db)
        self.db_hint = label("", "muted")
        database.addRow("", self.db_hint)
        self.db_hint.setWordWrap(True)
        self.database_hint(self.kind.currentText())
        ssl.addRow(self.tls)
        ssl.addRow(label("CA 文件"), self.ca)
        self.ca.setEnabled(self.tls.isChecked())
        self.tls.toggled.connect(self.ca.setEnabled)
        self.tunnel.setMinimumContentsLength(18)
        self.tunnel.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setup_dropdown(self.tunnel, 330)
        ssh.addRow(label("SSH 隧道"), self.tunnel)
        ssh.addRow("", row(btn("新建 SSH 连接", self.new_server, "flat", "plus"), None))
        help_text = label(
            "选择服务器后，测试或连接时会自动建立隧道。\n\n常规页填写数据库账号和密码。主机和端口按 SSH 服务器看到的地址填写。数据库与 SSH 在同一台机器时，主机通常填 127.0.0.1。",
            "muted",
        )
        help_text.setWordWrap(True)
        ssh.addRow(help_text)
        self.route = label("", "ok")
        self.route.setWordWrap(True)
        general.addRow("", self.route)
        self.tunnel.currentIndexChanged.connect(self.route_changed)
        self.route_changed()
        self.protocol.currentTextChanged.connect(self.protocol_changed)
        self.tls.toggled.connect(self.tls_changed)
        self.host.editingFinished.connect(self.choose_protocol)
        self.protocol_auto = "name" not in self.p
        self.show_clickhouse(self.kind.currentText() == "ClickHouse")
        self.name.setFocus()

    def show_clickhouse(self, enabled):
        self.l.setRowVisible(self.protocol, enabled)
        self.l.setRowVisible(self.ch_db, enabled)
        self.pages.setTabVisible(4, not enabled)
        if enabled:
            self.db.setText(self.ch_db.text())

    def update_database(self, value):
        if self.kind.currentText() == "ClickHouse":
            self.ch_db.setText(value)

    def protocol_changed(self, value):
        if self.kind.currentText() != "ClickHouse":
            return
        self.protocol_auto = False
        self.tls.setChecked(value == "HTTPS")
        if self.port.text() in ("8123", "8443"):
            self.port.setText("8443" if value == "HTTPS" else "8123")

    def tls_changed(self, checked):
        if self.kind.currentText() == "ClickHouse":
            self.protocol.setCurrentText("HTTPS" if checked else "HTTP")

    def choose_protocol(self):
        if self.kind.currentText() == "ClickHouse" and self.protocol_auto:
            local = self.host.text().strip().lower() in (
                "127.0.0.1",
                "localhost",
                "::1",
            )
            self.protocol.setCurrentText("HTTP" if local else "HTTPS")
            self.protocol_changed(self.protocol.currentText())
            self.protocol_auto = True

    def load_servers(self, selected):
        self.tunnel.blockSignals(True)
        self.tunnel.clear()
        self.tunnel.addItem(tr("直连"), None)
        for k, x in self.app.store.profiles.items():
            if x["kind"] == "SSH":
                self.tunnel.addItem(f'{x["name"]} / {x["host"]}:{x["port"]}', k)
        index = self.tunnel.findData(selected)
        if selected and index < 0:
            self.tunnel.addItem(tr("SSH 配置不存在，请重新选择"), selected)
            index = self.tunnel.count() - 1
        self.tunnel.setCurrentIndex(max(0, index))
        self.tunnel.blockSignals(False)

    def new_server(self):
        dlg = Profile(self.app, True)
        server_id = dlg.p["id"]
        if dlg.exec() == QDialog.Accepted:
            self.load_servers(server_id)
            self.route_changed()

    @staticmethod
    def setup_dropdown(field, width):
        field.setView(QListView())
        field.setMaxVisibleItems(12)
        style(
            field,
            """
            QComboBox {combobox-popup:0}
            QComboBox QListView {background:@surface;border:1px solid @line;outline:0}
            QComboBox QListView::item {padding:7px 10px;min-height:20px}
            QComboBox QListView::item:selected {background:@tint;color:@accent}
        """,
        )
        field.view().setMinimumWidth(width)

    def route_changed(self):
        key = self.tunnel.currentData()
        self.route.setVisible(bool(key))
        self.route.setText(
            tr("SSH 隧道") + " · " + self.tunnel.currentText() if key else ""
        )
        self.info.clear()
        if key != self.p.get("tunnel"):
            bind(self.password, "请输入目标数据库密码", "placeholderText")
        elif self.app.store.get("secrets", self.p["id"]):
            bind(self.password, "已记住，留空沿用原密码或口令", "placeholderText")
        else:
            bind(self.password, "请输入数据库密码", "placeholderText")

    def database_hint(self, name):
        bind(
            self.db_hint,
            {
                "MySQL": "留空即可浏览有权限的数据库。",
                "PostgreSQL": "填写连接时使用的数据库名，例如 postgres。",
                "ClickHouse": "留空时连接 default 库，与常规页同步。",
                "Redis": "默认打开 db0，连接后列出所有非空逻辑库。",
            }[name],
        )

    def done(self, result):
        if not self.isEnabled():
            return
        self.password.clear()
        super().done(result)
        self.deleteLater()

    def engine(self, name):
        self.password.eye.setChecked(False)
        self.database_hint(name)
        self.port.setText(str(PORTS[name]))
        self.db.setText({"Redis": "0", "PostgreSQL": "postgres"}.get(name, ""))
        self.password.clear()
        ch = name == "ClickHouse"
        if ch:
            self.previous = self.name.text(), self.user.text(), self.tls.isChecked()
            if not self.name.text():
                self.name.setText(tr("本地 ClickHouse"))
            self.user.setText("default")
            self.protocol_auto = True
            self.choose_protocol()
        elif hasattr(self, "previous"):
            title, user, tls = self.previous
            del self.previous
            self.name.setText(title)
            self.user.setText(user)
            self.tls.setChecked(tls)
        self.show_clickhouse(ch)

    def pick(self):
        path = QFileDialog.getOpenFileName(self, "选择私钥")[0]
        if path:
            self.key.setText(path)

    def mode(self):
        self.password.eye.setChecked(False)
        self.password.clear()
        a = self.auth.currentIndex()
        if hasattr(self, "keyrow"):
            self.l.setRowVisible(self.keyrow, a == 1)
        self.l.setRowVisible(self.password, a != 2)
        self.remember.setVisible(a != 2)
        bind(
            self.password,
            "私钥口令（可空）" if a == 1 else "请输入密码",
            "placeholderText",
        )

    def go(self, how):
        self.password.eye.setChecked(False)
        self.choose_protocol()
        ch = self.kind.currentText() == "ClickHouse"
        p = dict(
            self.p,
            name=self.name.text().strip(),
            group=self.group.text(),
            host=self.host.text().strip(),
            port=int(self.port.text()),
            kind=self.kind.currentText(),
            user=self.user.text().strip(),
            key=self.key.text(),
            auth="密码" if self.auth.currentIndex() == 0 else self.auth.currentData(),
            db=(self.ch_db.text().strip() or "default") if ch else self.db.text(),
            tunnel=None if ch else self.tunnel.currentData(),
            readonly=self.readonly.isChecked(),
            monitor=self.monitor.isChecked(),
            tls=self.tls.isChecked(),
            ca=self.ca.text(),
        )
        clean(p)
        password = self.password.text()
        remember = self.remember.isChecked() and p["auth"] != "SSH Agent"
        stored = self.app.store.get("secrets", p["id"])
        reuse = bool(stored and remember and not password and same_login(self.p, p))
        if stored and remember and not password and not reuse:
            raise ValueError("登录信息已更改，请重新输入密码或取消记住密码")
        saved_value = None if reuse else (password if remember else "")
        if how == "save":
            if remember and not password and not reuse:
                raise ValueError("请输入要记住的密码，或取消记住密码")
            self.app.save(p, saved_value)
            self.accept()
            return
        if reuse:
            password = self.app.saved_secret(p)
            if not password:
                raise ValueError("无法读取已保存的凭据，请重新输入密码或口令")
        if p["kind"] == "SSH" and p["auth"] == "密码" and not password:
            raise ValueError("请输入密码")
        bind(self.info, "正在连接…")
        self.setEnabled(False)

        def finish(conn):
            if not self.isVisible():
                conn.close()
                return
            self.setEnabled(True)
            if how == "test":
                conn.close()
                if ch:
                    self.info.setText(
                        tr("连接成功")
                        + "  ·  ClickHouse "
                        + conn.version
                        + "  /  "
                        + conn.database
                    )
                    return
                self.info.setText(
                    "SSH 隧道及数据库连接成功，已断开。"
                    if p["tunnel"]
                    else "连接成功，已断开。"
                )
                return
            try:
                q = self.app.save(p, saved_value)
            except Exception:
                conn.close()
                raise
            self.app.attach(q, conn)
            self.accept()

        def fail(e):
            self.setEnabled(True)
            bind(self.info, "未连接")
            if e:
                warn(e)

        try:
            self.app.dial(p, password, finish, fail)
        except Exception:
            self.setEnabled(True)
            raise


class SessionTabs(WorkspaceTabs):
    def __init__(self, create, title):
        super().__init__()
        self.setIconSize(QSize(10, 10))
        self.setElideMode(Qt.ElideRight)
        self.refresh_dots()
        self.plus = btn("", create, "flat", "plus")
        self.setup_plus(title)

    def refresh_dots(self):
        self.dots = {}
        for live, ink in [(True, color("green")), (False, color("muted"))]:
            pix = QPixmap(20, 20)
            pix.fill(Qt.transparent)
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(ink))
            painter.drawEllipse(2, 2, 16, 16)
            painter.end()
            self.dots[live] = QIcon(pix)

    def setup_plus(self, title):
        self.plus.setParent(self)
        self.plus.setFixedSize(36, 34)
        self.plus.setIconSize(QSize(18, 18))
        bind(self.plus, title, "toolTip")
        bind(self.plus, title, "accessibleName")
        self.tabBar().installEventFilter(self)

    def resizeEvent(self, event):
        self.tabBar().setMaximumWidth(max(1, self.width() - 38))
        super().resizeEvent(event)

    def eventFilter(self, obj, event):
        if event.type() in (
            QEvent.Resize,
            QEvent.Move,
            QEvent.Show,
            QEvent.LayoutRequest,
        ):
            self.plus.move(
                min(obj.x() + obj.width(), self.width() - 38),
                obj.y() + (obj.height() - 34) // 2,
            )
            self.plus.raise_()
        return super().eventFilter(obj, event)

    def add_session(self, w):
        index = self.add_closable(w, "", description="关闭会话")
        self.update_session(index)
        self.setCurrentWidget(w)

    def update_session(self, index):
        w = self.widget(index)
        live = session_live(w)
        name = w.p["name"]
        if w.p["kind"] == "PostgreSQL":
            name += " / " + (w.p.get("db") or "postgres")
        title = f"{index}  {name.replace('&','&&')}"
        if self.tabText(index) != title:
            self.setTabText(index, title)
        if self.tabIcon(index).cacheKey() != self.dots[live].cacheKey():
            self.setTabIcon(index, self.dots[live])
            self.setTabToolTip(index, name + " · " + tr("会话中" if live else "未连接"))


def session_live(w):
    if w.closed:
        return False
    if w.p["kind"] == "SSH":
        return w.t.is_active() and (w.con.c is None or not w.con.c.closed)
    d = w.d
    if w.p["kind"] == "ClickHouse":
        return not d.closed
    if d.ssh and not d.ssh.is_active():
        return False
    if d.pg:
        return not d.raw.closed
    return d.redis or d.raw.open


class Main(appearance.Frame):
    session_live = staticmethod(session_live)

    def __init__(self, store):
        super().__init__()
        self.store = store
        prefs = store.prefs
        appearance.apply_theme(prefs["theme"])
        i18n.set_language(prefs["language"])
        self.theme_choice = None
        self.resize(1440, 900)
        self.setMinimumSize(1100, 720)
        self.setWindowTitle(tr("帆搭 · 运维"))
        self.setWindowIcon(logo_icon())
        self.active = {}
        self.jobs = {}
        self.exiting = False
        self.design_writes = 0
        self.pending = 0
        self.retryable = {}
        names = ["工作台", "服务器管理", "数据库管理", "任务中心", "设置"]
        self.brand = label("")
        self.theme_button = btn("", self.toggle_theme, "flat")
        self.settings_button = btn("", lambda: self.nav(4), "flat")
        set_icon(self.settings_button, "settings", "text")
        self.language = QComboBox()
        self.language.setObjectName("language")
        self.language.setFixedWidth(128)
        self.language.setIconSize(QSize(18, 18))
        for title, code in zip(("简体中文", "English"), CHOICES["language"]):
            self.language.addItem(title, code)
        self.language.currentIndexChanged.connect(
            lambda: guard(self.preference, "language", self.language.currentData())
        )
        self.live_count = label("", "sessionCount")
        for button in (self.theme_button, self.settings_button):
            button.setIconSize(QSize(19, 19))
        self.head = row(
            self.brand,
            None,
            self.live_count,
            self.theme_button,
            self.settings_button,
            self.language,
            gap=10,
            name="head",
        )
        self.head.setFixedHeight(64)
        self.rail = []
        self.rail_pages = (0, 1, 2, 5, 3)
        for i, ic in enumerate(
            ["house", "square-terminal", "database", "arrow-left-right", "tasks"]
        ):
            dest = self.rail_pages[i]
            w = btn("", lambda dest=dest: self.nav(dest), "nav", ic)
            if i == 3:
                w.clicked.disconnect()
                menu = QMenu(w)
                menu.setObjectName("dataTools")
                for mode, title in enumerate(workbench.TOOLS):
                    action = menu.addAction(
                        workbench.icon(workbench.ICONS[mode]),
                        title,
                        lambda checked=False, mode=mode: self.sync(mode=mode),
                    )
                    action.setIconVisibleInMenu(True)
                # A native menu button reserves arrow space even with a hidden indicator.
                self.tool_menu = menu
                w.clicked.connect(self.show_tool_menu)
            w.setToolTip("数据工具" if i == 3 else names[dest])
            w.setCheckable(True)
            w.setAttribute(Qt.WA_LayoutUsesWidgetRect, True)
            self.rail.append(w)
        self.stack = QStackedWidget()
        self.stack.setObjectName("workspace")
        self.names = names + list(workbench.TOOLS)
        self.home = workbench.homepage(self)
        self.stack.addWidget(self.home)
        self.lists = {}
        self.tabs = {}
        for i in range(7):
            self.stack.addWidget(QWidget())
        self.ready_pages = {0}
        self.workspace = Workspace(self)
        self.setCentralWidget(box(self.head, (self.workspace, 1), gap=0))
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        bar.hide()
        bar.messageChanged.connect(lambda message: bar.setVisible(bool(message)))
        self.sync_header()
        self.nav(0)
        self.taskclock = timer(self, 800, self.update_tasks)
        self.scheduleclock = timer(self, 15000, self.schedule)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.search_home)

    def sync_header(self):
        self.live_count.setToolTip(tr("配置保存在本机"))
        self.setWindowTitle(tr("帆搭 · 运维"))
        self.setWindowIcon(logo_icon())
        appearance.brand_label(self.brand, "header", i18n.english(), tr(APP))
        dark = appearance.theme == "dark"
        self.theme_button.setIcon(
            appearance.svg_icon("sun" if dark else "moon", appearance.nav_icon())
        )
        self.settings_button.setIcon(
            appearance.svg_icon("settings", appearance.nav_icon())
        )
        for w, text in [
            (self.theme_button, "切换到白色" if dark else "切换到深色"),
            (self.settings_button, "设置"),
            (self.language, "语言"),
        ]:
            w.setToolTip(tr(text))
            w.setAccessibleName(tr(text))
        with QSignalBlocker(self.language):
            self.language.setCurrentIndex(self.language.findData(i18n.language))
            for i in range(2):
                self.language.setItemIcon(
                    i, appearance.svg_icon("globe", appearance.nav_icon())
                )
        if self.theme_choice is not None:
            with QSignalBlocker(self.theme_choice):
                self.theme_choice.setCurrentIndex(int(dark))
        self.home.layout().setContentsMargins(20, 20, 20, 20)
        self.search_icon.setIcon(appearance.icon("search", "muted"))
        for i, action in enumerate(self.tool_menu.actions()):
            action.setIcon(workbench.icon(workbench.ICONS[i]))
            action.setText(tr(workbench.TOOLS[i]))
        for i, w in enumerate(self.rail):
            title = tr("数据工具" if i == 3 else self.names[self.rail_pages[i]])
            bind(w, title, "toolTip")
            bind(w, title, "accessibleName")
        self.stack.setAccessibleName(tr(self.names[self.stack.currentIndex()]))
        self.workspace.arrange(force=True)

    def resize_cards(self, available):
        compact = available < 1200 and i18n.english()
        if getattr(self, "_compact_cards", None) == compact:
            return
        self._compact_cards = compact
        for card in self.home.findChildren(QPushButton):
            if card.objectName() not in ("card", "hero"):
                continue
            tile = card.findChild(QLabel, "tile")
            tile.setFixedSize(40 if compact else 56, 40 if compact else 56)
            card.findChild(QLabel, "headline").setStyleSheet(
                "font-size:14px" if compact else "font-size:18px"
            )

    def toggle_theme(self):
        self.preference("theme", "light" if appearance.theme == "dark" else "dark")

    def preference(self, key, value):
        try:
            if value not in CHOICES[key]:
                raise ValueError(key)
            self.store.put("prefs", key, value)
        except Exception:
            self.sync_header()
            raise
        self.apply_preferences()

    def apply_preferences(self):
        prefs = self.store.prefs
        changed = prefs["theme"] != appearance.theme
        if changed:
            appearance.apply_theme(prefs["theme"])
            for highlighter in self.findChildren(QSyntaxHighlighter):
                highlighter.rehighlight()
        i18n.set_language(prefs["language"], refresh=changed)
        self.sync_header()
        for tabs in self.tabs.values():
            tabs.refresh_dots()
            for index in range(1, tabs.count()):
                tabs.update_session(index)
        self.update_count()
        if hasattr(self, "tasktable") and getattr(self, "lastjobs", None):
            for index, record in enumerate(self.lastjobs):
                self.tasktable.item(index, 2).setText(tr(record[2]))
        self.paint_recent()
        for page in self.ready_pages:
            if page >= 5:
                tool = self.stack.widget(page)
                tool.update_routes()
                tool.hint()
                tool.reset_label()
                tool.render_history(keep_selection=True)
        for i, (table, _, ids) in self.lists.items():
            if i == 2:
                profiles = self.store.profiles
                for r, key in enumerate(ids):
                    if key in profiles:
                        self.paint_route(table, r, profiles[key], profiles)
            if i == 1:
                profiles = self.store.profiles
                for row, key in enumerate(ids):
                    item = table.item(row, 5)
                    item.setText(tr(profiles.get(key, {}).get("auth", "密码")))
                    item.setToolTip(item.text())

    def show_tool_menu(self):
        button = self.rail[3]
        button.setChecked(self.stack.currentIndex() >= 5)
        self.tool_menu.popup(button.mapToGlobal(button.rect().topRight()))

    def search_home(self):
        self.nav(0)
        self.search.setFocus()
        self.search.selectAll()

    def prepare(self, i):
        if i in self.ready_pages:
            return
        if i in (1, 2):
            tabs = SessionTabs(
                lambda: self.profile(i), "新建 SSH 连接" if i == 1 else "新建数据库连接"
            )
            self.tabs[i] = tabs
            tabs.tabCloseRequested.connect(lambda j, i=i: guard(self.close_tab, i, j))
            bar = tabs.tabBar()
            bar.setContextMenuPolicy(Qt.CustomContextMenu)
            bar.customContextMenuRequested.connect(
                lambda pos: self.session_menu(i, pos)
            )
            tabs.addTab(self.listpage(i), "")
            i18n.tab(tabs, 0, "服务器列表" if i == 1 else "数据库连接")
            page = tabs
        elif i == 3:
            self.tasktable = table()
            page = box(
                row(
                    label("任务中心", "brand"),
                    None,
                    btn("定时计划", self.plans),
                    btn("重新核对", self.retry),
                    btn("暂停 / 恢复", self.pause),
                    btn("取消任务", self.cancel),
                ),
                (self.tasktable, 1),
                pad=20,
            )
        elif i >= 5:
            from tools_ui import ToolPage

            page = ToolPage(self, i - 5)
        else:
            page = self.settings()
        old = self.stack.widget(i)
        self.stack.removeWidget(old)
        old.deleteLater()
        self.stack.insertWidget(i, page)
        self.ready_pages.add(i)

    def nav(self, i):
        self.workspace.dismiss()
        self.prepare(i)
        self.stack.setCurrentIndex(i)
        self.stack.setAccessibleName(tr(self.names[i]))
        for j, b in enumerate(self.rail):
            b.setChecked((i >= 5 if j == 3 else i == self.rail_pages[j]))

        if i >= 5:
            set_icon(self.rail[3], workbench.ICONS[i - 5])
            self.stack.currentWidget().activate()
        else:
            set_icon(self.rail[3], workbench.ICONS[0], "text")
        self.workspace.arrange(force=True)
        self.redraw()

    def open_recent(self, i):
        if 0 <= i < len(self.recent_ids):
            profile = self.recent_ids[i]
            session = self.live_sessions().get(profile)
            if session:
                self.jump(session)
            else:
                self.open_profile(profile)

    def live_sessions(self):
        return {w.p["id"]: key for key, w in self.active.items() if session_live(w)}

    def update_recent_status(self):
        self.update_count()
        for w in self.active.values():
            tabs = self.tabs[1 if w.p["kind"] == "SSH" else 2]
            index = tabs.indexOf(w)
            if index > 0:
                tabs.update_session(index)
        if self.home.isVisible() and (
            self.live_sessions() != self.recent_sessions
            or time.time() - self.recent_updated >= 60
        ):
            self.refresh_recent()

    def update_count(self):
        n = sum(session_live(w) for w in self.active.values())
        self.live_count.setText(
            "    ●   "
            + (
                tr("一个活动会话")
                if n == 1 and i18n.english()
                else tr("{n} 个活动会话", n=n)
            )
        )

    def refresh_recent(self):
        self.update_count()
        f = self.filter.currentIndex()
        s = self.search.text().lower()
        p = self.store.profiles
        self.recent_updated = time.time()
        self.recent_sessions = self.live_sessions()
        history = self.store.all("recent")
        # Keep live connections accessible even when history is disabled.
        rows = {k: None for k in self.recent_sessions if k not in history}
        rows.update(history)
        methods = {
            k: workbench.connection_method(
                p[k], p, self.active.get(self.recent_sessions.get(k))
            )
            for k in rows
            if k in p
        }
        items = [
            (k, v)
            for k, v in rows.items()
            if k in p
            and (not f or (p[k]["kind"] == "SSH") == (f == 1))
            and s in " ".join((p[k]["name"], p[k]["host"], methods[k])).lower()
        ]
        bind(
            self.empty,
            (
                "未找到匹配的连接"
                if s or f
                else "暂无最近连接，可通过上方快捷操作新建连接。"
            ),
        )
        self.recent_ids = [k for k, _ in items]
        self.empty.setVisible(not items)
        self.recent.setVisible(bool(items))
        fill(
            self.recent,
            [
                "连接名称",
                "类型",
                "主机或数据库",
                "连接方式",
                "最近使用",
                "状态",
                "操作",
            ],
            [
                [
                    p[k]["name"],
                    p[k]["kind"],
                    p[k].get("db") or f'{p[k]["host"]}:{p[k]["port"]}',
                    methods[k],
                    workbench.recent_time(v),
                    "●",
                    "切换  ↗" if k in self.recent_sessions else "打开  ↗",
                ]
                for k, v in items
            ],
        )

        self.recent_details = [(methods[k], v) for k, v in items]
        self.paint_recent()

    def paint_recent(self):
        for i, key in enumerate(self.recent_ids):
            live = key in self.recent_sessions
            self.recent.item(i, 0).setIcon(
                workbench.icon(
                    "square-terminal"
                    if self.recent.item(i, 1).text() == "SSH"
                    else "database"
                )
            )
            method = self.recent.item(i, 3)
            route, stamp = self.recent_details[i]
            direct = route == "直连"
            method.setText(
                tr("直连") if direct else tr("SSH 隧道") + route[len("SSH 隧道") :]
            )
            method.setToolTip(method.text())
            self.recent.item(i, 4).setText(workbench.recent_time(stamp))
            self.recent.item(i, 6).setText(tr("切换  ↗" if live else "打开  ↗"))
            self.recent.item(i, 0).setForeground(
                QColor(color("accent" if appearance.theme == "dark" else "text"))
            )
            method.setForeground(
                QColor(color("accent") if not direct else color("muted"))
            )
            self.recent.item(i, 6).setForeground(QColor(color("accent")))
            dot = self.recent.item(i, 5)
            dot.setTextAlignment(Qt.AlignCenter)
            dot.setText("●" if live else "○")
            dot.setForeground(QColor(color("green") if live else color("muted")))
            dot.setToolTip(tr("会话中" if live else "未连接"))
            dot.setData(Qt.AccessibleTextRole, dot.toolTip())

    def listpage(self, i):
        t = table()
        search = edit(
            "", "搜索名称、分组或主机" if i == 1 else "搜索名称、分组、主机或隧道"
        )
        search.setMaximumWidth(280)
        self.lists[i] = [t, search, []]
        search.textChanged.connect(self.redraw)

        widths = (
            [0, 100, 108, 0, 90, 128, 284]
            if i == 1
            else [0, 66, 88, 0, 158, 72, 78, 284]
        )
        t.setColumnCount(len(widths))
        head = t.horizontalHeader()
        head.setStretchLastSection(False)
        for j, width in enumerate(widths):
            if width:
                t.setColumnWidth(j, width)
            else:
                head.setSectionResizeMode(j, QHeaderView.Stretch)
        t.verticalHeader().setDefaultSectionSize(44 if i == 1 else 52)
        t.cellDoubleClicked.connect(
            lambda r, c: (
                guard(self.open_profile, self.lists[i][2][r])
                if c != t.columnCount() - 1
                else None
            )
        )
        return box(
            row(
                label("全部服务器" if i == 1 else "全部数据库", "brand"),
                None,
                search,
                btn("＋ 新建连接", lambda: self.profile(i), "primary"),
            ),
            (t, 1),
            pad=20,
        )

    def paint_route(self, table, r, profile, profiles):
        item = table.item(r, 4)
        item.setText(workbench.database_route(profile, profiles, multiline=True))
        item.setToolTip(item.text())
        item.setForeground(
            QColor(color("accent" if profile.get("tunnel") else "muted"))
        )

    def redraw(self):
        profiles = self.store.profiles
        self.refresh_recent()
        for i, (t, s, _) in self.lists.items():
            rows = sorted(
                [
                    x
                    for x in profiles.values()
                    if (x["kind"] == "SSH") == (i == 1)
                    and s.text().lower()
                    in " ".join(
                        [
                            x["name"],
                            x.get("group", ""),
                            x["host"],
                            workbench.database_route(x, profiles) if i == 2 else "",
                        ]
                    ).lower()
                ],
                key=lambda x: x.get("group", ""),
            )
            self.lists[i][2] = [x["id"] for x in rows]
            fill(
                t,
                [
                    "名称",
                    "分组",
                    "类型",
                    "地址",
                    *(["连接方式"] if i == 2 else []),
                    "用户名",
                    "认证" if i == 1 else "数据库",
                    "操作",
                ],
                [
                    [
                        x["name"],
                        x.get("group", ""),
                        x["kind"],
                        x["host"] + ":" + str(x["port"]),
                        *([""] if i == 2 else []),
                        x["user"],
                        tr(x.get("auth", "密码")) if i == 1 else x.get("db", ""),
                        "",
                    ]
                    for x in rows
                ],
            )

            for r, profile in enumerate(rows):
                if i == 2:
                    self.paint_route(t, r, profile, profiles)
                t.setCellWidget(
                    r, t.columnCount() - 1, self.row_actions(i, profile["id"])
                )
                for col in range(t.columnCount() - 1):
                    item = t.item(r, col)
                    item.setToolTip(item.text())

    def row_actions(self, i, k):
        close = btn("关闭连接", lambda: self.disconnect_profile(i, k), "flat")
        close.setEnabled(any(w.p["id"] == k for w in self.active.values()))
        actions = row(
            btn("打开", lambda: self.open_profile(k), "flat"),
            btn("编辑", lambda: self.profile(i, k), "flat"),
            btn("复制", lambda: self.copy(i, k), "flat"),
            close,
            btn("删除", lambda: self.remove(k), "flat"),
            gap=0,
        )
        style(
            actions,
            """
            QPushButton#flat {padding:5px;color:@accent;text-align:center}
            QPushButton#flat:disabled {color:@muted}
            QPushButton#flat:hover {background:@tint}
        """,
        )
        return actions

    def write_async(self, pane, fn, done, failed=warn):
        """Keep the owning session alive while a short remote write is in flight."""
        pane.pending_writes += 1

        def finish(callback, result):
            pane.pending_writes -= 1
            if not pane.closed:
                callback(result)

        work(fn, lambda value: finish(done, value), lambda error: finish(failed, error))

    def can_leave(self, panes):
        if any(getattr(p, "pending_writes", 0) for p in panes):
            self.statusBar().showMessage(tr("正在写入，请稍后再关闭或重连"), 5000)
            return False
        return not any(
            dialog.text.document().isModified()
            for p in panes
            for dialog in getattr(p, "editors", {}).values()
        ) or confirm("远程文件有未保存的修改，放弃修改？")

    def disconnect_profile(self, i, k):
        panes = [w for w in self.active.values() if w.p["id"] == k]
        if not panes:
            return
        if self.jobs or self.design_writes:
            raise ValueError("有任务正在使用连接，请先完成或取消任务")
        if confirm(
            f'关闭「{panes[0].p["name"]}」的 {len(panes)} 个会话？未保存的输入和事务可能丢失。'
        ):
            if not self.can_leave(panes):
                return
            for w in panes:
                self.detach(i, w)
            self.redraw()

    def profile(self, i, k=None):
        Profile(self, i == 1, self.store.profiles.get(k)).exec()

    def copy(self, i, k):
        p = clean(self.store.profiles[k])
        p.update(id=uid(), name=p["name"] + " 副本")
        Profile(self, i == 1, p).exec()

    def remove(self, k):
        if any(w.p["id"] == k for w in self.active.values()):
            raise ValueError("请先关闭会话")
        if confirm("仅删除本地连接配置？"):
            self.store.forget(k)
            self.redraw()

    def save(self, p, password):
        q = self.store.save(p)
        if password is not None:
            self.update_secret(q, password)
        self.redraw()
        return q

    def update_secret(self, p, password):
        k = p["id"]
        if self.store.profiles.get(k) != p:
            warn("连接配置已变化，未更新凭据")
            return
        try:
            self.store.set_secret(p, password)
        except Exception:
            self.store.drop("secrets", k)
            warn(
                "本机密码保存失败，请检查应用数据目录和密钥文件权限"
                if password
                else "未能删除本机密码"
            )

    def saved_secret(self, p):
        current = self.store.profiles.get(p["id"])
        if current and same_login(current, p):
            try:
                return self.store.read_secret(current)
            except Exception:
                return None

    def secret(self, p):
        if p.get("auth") == "SSH Agent":
            return "", False
        value = self.saved_secret(p)
        if value:
            return value, False
        required = p["kind"] == "SSH" and p.get("auth", "密码") == "密码"
        field = PasswordEdit()
        legacy = self.store.get("vault", p["id"], False)
        remember = remember_box(legacy)
        title = "私钥口令（可留空）" if p.get("auth") == "SSH 密钥" else "密码"
        dlg = QDialog(self)
        bind(dlg, "连接认证", "windowTitle")
        dlg.setMinimumWidth(400)
        layout = QFormLayout(dlg)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)
        layout.addRow(raw_label(p["name"] + " · " + p["kind"], "title"))
        if legacy:
            layout.addRow(
                label("已改为本机加密，请重新输入此连接的密码或口令。", "muted")
            )
        elif self.store.get("secrets", p["id"]):
            layout.addRow(label("未能读取已保存的凭据，请重新输入。", "muted"))
        layout.addRow(title, field)
        layout.addRow(remember)
        ok = btn("连接", dlg.accept, "primary")
        ok.setDefault(True)
        if required:
            ok.setEnabled(False)
            field.textChanged.connect(lambda text: ok.setEnabled(bool(text)))
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch()
        actions.addWidget(btn("取消", dlg.reject))
        actions.addWidget(ok)
        layout.addRow(actions)
        field.setFocus()
        accepted = dlg.exec() == QDialog.Accepted
        value = field.text() if accepted else None
        field.clear()
        dlg.deleteLater()
        return value, accepted and remember.isChecked()

    def dial(self, p, secret, done, fail=warn):
        from remote import HostCheck, connect_ssh
        from db import DB

        ssh = self.store.profiles.get(p.get("tunnel"))
        if p["kind"] == "ClickHouse" and p.get("tunnel"):
            raise ValueError("ClickHouse 暂不支持 SSH 隧道")
        if p.get("tunnel") and not ssh:
            raise ValueError("SSH 配置不存在")
        extra, save_tunnel = self.secret(ssh) if ssh else ("", False)
        if extra is None:
            fail(None)
            return

        def connect():
            if p["kind"] == "SSH":
                return connect_ssh(p, secret, self.store)
            if p["kind"] == "ClickHouse":
                from clickhouse_db import ClickHouse

                return ClickHouse(p, secret)
            transport = connect_ssh(ssh, extra, self.store) if ssh else None
            try:
                return DB(p, secret, transport)
            except Exception as exc:
                if transport:
                    transport.close()
                if p["kind"] == "MySQL" and exc.args and exc.args[0] == 1045:
                    route = (
                        f'SSH 隧道已建立（{ssh["host"]}）。' if ssh else "当前为直连。"
                    )
                    raise ValueError(
                        f'{route}MySQL 拒绝登录（1045）。\n目标 {p["host"]}:{p["port"]}，用户 {p["user"]}。\n'
                        "请核对目标实例、数据库账号和密码，以及该账号允许登录的来源。"
                        + (
                            "\n常规页使用 MySQL 密码，SSH 密码在服务器配置中填写。"
                            if ssh
                            else ""
                        )
                    ) from exc
                raise

        def connected(conn):
            self.statusBar().clearMessage()
            if save_tunnel and extra:
                self.update_secret(ssh, extra)
            done(conn)

        def error(e):
            self.statusBar().clearMessage()
            if isinstance(e, HostCheck):
                if confirm(
                    "首次连接，请通过可信渠道核对主机指纹。\n"
                    + str(e)
                    + "\n信任并继续？"
                ):
                    self.store.put("hosts", e.addr, e.fp)
                    work(connect, connected, error)
                    return
                e = ValueError("已取消信任")
            fail(e)

        self.statusBar().showMessage("正在连接 " + p["name"], 5000)
        work(connect, connected, error)

    def open_profile(self, k, query=False, database=None):
        p = self.store.profiles[k]
        target = dict(p, db=database) if database is not None else p
        self.connect_profile(p, target, lambda conn: self.attach(target, conn, query))

    def connect_profile(self, p, target, done, fail=None):
        secret, remember = self.secret(p)
        if secret is None:
            if fail is not None:
                fail(None)
            return

        def connected(conn):
            if remember and secret:
                self.update_secret(p, secret)
            done(conn)

        if fail is None:
            self.dial(target, secret, connected)
        else:
            try:
                self.dial(target, secret, connected, fail)
            except Exception as exc:
                fail(exc)

    def attach(self, p, conn, query=False, *, background=False):
        if not self.isVisible():
            conn.close()
            return
        i = 1 if p["kind"] == "SSH" else 2
        if i == 1:
            from terminal import Terminal

            w = Terminal(self, p, conn)
        else:
            from database_ui import Database

            w = Database(self, p, conn)
        self.prepare(i)
        key = uid()
        self.active[key] = w
        self.store.recent(p["id"])
        previous = self.tabs[i].currentWidget()
        self.tabs[i].add_session(w)
        if background:
            self.tabs[i].setCurrentWidget(previous)
            self.redraw()
        else:
            self.nav(i)
        if query and i == 2:
            w.query()
        return key

    def jump(self, k):
        w = self.active[k]
        i = 1 if w.p["kind"] == "SSH" else 2
        self.tabs[i].setCurrentWidget(w)
        self.nav(i)

    def session_menu(self, i, pos):
        tabs = self.tabs[i]
        bar = tabs.tabBar()
        j = bar.tabAt(pos)
        if j <= 0:
            return
        w = tabs.widget(j)
        menu = QMenu(bar)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        action = menu.addAction(tr("重新连接" if session_live(w) else "连接"))
        action.setEnabled(not getattr(w, "reconnecting", False))
        action.triggered.connect(lambda: guard(self.reconnect_session, i, w))
        menu.addAction(
            tr("关闭会话"), lambda: guard(self.close_tab, i, tabs.indexOf(w))
        )
        menu.popup(bar.mapToGlobal(pos))

    def reconnect_session(self, i, w):
        if w.closed or getattr(w, "reconnecting", False):
            return
        if self.jobs or self.design_writes:
            raise ValueError("有任务正在使用连接，请先完成或取消任务")
        p = self.store.profiles.get(w.p["id"], w.p)
        if p.get("rev") != w.p.get("rev"):
            raise ValueError("配置已更新，请重新打开")
        if not confirm("重新连接将替换当前会话，未保存的输入和事务可能丢失。继续？"):
            return
        target = w.p
        if p["kind"] == "Redis":
            target = dict(p, db=str(w.d.redis_index))

        def failed(error):
            w.reconnecting = False
            if error:
                warn(error)

        def connected(conn):
            w.reconnecting = False
            if self.exiting or w.closed or not self.isVisible():
                conn.close()
                return
            if self.jobs or self.design_writes:
                conn.close()
                raise ValueError("有任务正在使用连接，请先完成或取消任务")
            if not self.can_leave([w]):
                conn.close()
                return
            tabs = self.tabs[i]
            position = tabs.indexOf(w)
            selected = tabs.currentWidget() is w
            key = self.attach(target, conn, background=True)
            replacement = self.active[key]
            self.detach(i, w)
            tabs.tabBar().moveTab(tabs.indexOf(replacement), position)
            if selected:
                tabs.setCurrentWidget(replacement)
            self.update_recent_status()

        w.reconnecting = True
        self.connect_profile(p, target, connected, failed)

    def close_tab(self, i, j):
        if j <= 0:
            return
        if self.jobs or self.design_writes:
            raise ValueError("有任务正在使用连接，请先完成或取消任务")
        w = self.tabs[i].widget(j)
        if not w or not confirm("断开此会话？未保存的输入和事务可能丢失。"):
            return
        if w.closed or not self.can_leave([w]):
            return
        self.detach(i, w)
        self.redraw()

    def detach(self, i, w):
        j = self.tabs[i].indexOf(w)
        w.shutdown()
        self.tabs[i].removeTab(j)
        for index in range(j, self.tabs[i].count()):
            self.tabs[i].update_session(index)
        self.active = {k: v for k, v in self.active.items() if v != w}
        self.retryable = {
            k: plan
            for k, plan in self.retryable.items()
            if getattr(w, "d", None) not in (plan.a, plan.b)
        }
        w.deleteLater()

    def new_query(self):
        for k, w in self.active.items():
            if w.p["kind"] != "SSH":
                self.jump(k)
                w.query()
                return
        self.nav(2)
        self.tabs[2].setCurrentIndex(0)

    def settings(self):
        p = self.store.prefs
        self.theme_choice = choice(["白色", "深色"])
        self.theme_choice.setCurrentIndex(int(appearance.theme == "dark"))
        self.theme_choice.currentIndexChanged.connect(
            lambda i: guard(self.preference, "theme", CHOICES["theme"][i])
        )
        a, b, c = [QSpinBox() for _ in range(3)]
        for w, key, lo, hi in [
            (a, "font", 10, 30),
            (b, "lines", 100, 10000),
            (c, "interval", 1, 60),
        ]:
            w.setRange(lo, hi)
            w.setValue(p[key])
        rec = check("记录最近连接", p["recent"])
        hist = check("记录终端输入栏历史（可能包含敏感内容）", p["history"])

        def save():
            for k, v in dict(
                font=a.value(),
                lines=b.value(),
                interval=c.value(),
                recent=rec.isChecked(),
                history=hist.isChecked(),
            ).items():
                self.store.put("prefs", k, v)
            self.statusBar().showMessage(tr("已保存，新建会话生效"), 4000)

        def clear():
            if confirm("清空最近连接及命令历史？"):
                for area in ("history", "recent"):
                    for k in self.store.all(area):
                        self.store.drop(area, k)
                self.redraw()

        def hosts():
            h = self.store.all("hosts")
            if not h:
                return warn("暂无已信任主机")
            x = combo(h)
            if form("主机指纹", [("主机", x)], "查看") and confirm(
                h[x.currentText()] + "\n确认移除该主机的信任？"
            ):
                self.store.drop("hosts", x.currentText())

        def backup():
            f = QFileDialog.getSaveFileName(
                self,
                tr("不含密码，包含连接地址"),
                "Fanda Ops.json" if i18n.english() else "帆搭运维配置.json",
            )[0]
            if f:
                Path(f).write_text(
                    json.dumps(self.store.export(), ensure_ascii=False, indent=2)
                )

        def restore():
            f = QFileDialog.getOpenFileName(
                self, tr("载入可信配置"), "", "JSON (*.json)"
            )[0]
            if not f:
                return
            data = json.loads(Path(f).read_text())
            if confirm(
                f"另存 {len(data['profiles'])} 个连接并更新偏好？计划默认停用。"
            ):
                self.store.restore(data)
                self.apply_preferences()
                self.redraw()

        return box(
            label("偏好设置", "brand"),
            row(label("主题"), self.theme_choice, None),
            row(
                label("终端字号"),
                a,
                label("回滚行数上限"),
                b,
                label("监控间隔（秒）"),
                c,
                None,
            ),
            rec,
            hist,
            row(btn("保存偏好", save, "primary"), btn("清空历史", clear), None),
            label("安全与备份", "title"),
            label("已记住的密码仅在本机加密保存，不随配置导出。", "muted"),
            row(
                btn("受信任的主机", hosts),
                btn("导出配置", backup),
                btn("导入配置", restore),
                None,
            ),
            label("快捷键", "title"),
            label(
                "搜索连接　Ctrl / ⌘ + K　　 执行 SQL　Ctrl / ⌘ + Enter　　 终端中断　Ctrl + C",
                "muted",
            ),
            None,
            pad=30,
            gap=22,
        )

    def retry(self):
        i = self.tasktable.currentRow()
        if i < 0:
            return
        k, title, state, detail, _ = self.lastjobs[i]
        if k not in self.retryable:
            return QMessageBox.information(
                self, tr(APP), "没有可安全重放的计划。请核验目标后重新发起。"
            )
        plan = self.retryable[k]
        if not all(
            any(getattr(w, "d", None) is db for w in self.active.values())
            for db in (plan.a, plan.b)
        ):
            return warn("原始会话已关闭，请重新选择并比对")
        if confirm("核对主键并只补充缺失数据？已存在的数据不会被覆盖。\n" + title):
            from tool_run import ToolRun

            run = ToolRun(
                self, 0, title, plan.src[0] + " → " + plan.dst[0], plan.src[1]
            )
            plan.counts = dict.fromkeys(plan.counts, 0)
            run.plans.append(plan)
            from tool_run import TransferProgress

            run.progress = TransferProgress(1)

            def retry(tick):
                run.progress.event("追加数据", 1, plan.a.name(plan.src))
                result = plan.transfer(tick, run.progress)
                run.progress.event("表传输完成")
                return result

            self.job(title, retry, replay=run, journal=run)
            self.retryable.pop(k, None)

    def job(
        self,
        title,
        fn,
        done=lambda: None,
        background=False,
        replay=None,
        journal=None,
        comparing=False,
        file_transfer=False,
    ):
        if (
            self.jobs
            or self.design_writes
            or (
                not file_transfer
                and any(
                    getattr(w, "pending_writes", 0)
                    for w in self.active.values()
                    if hasattr(w, "d")
                )
            )
        ):
            raise ValueError("已有任务运行中，请稍后再试")
        k = uid()
        ctl = {
            "pause": False,
            "cancel": False,
            "last": 0,
            "sync": journal is not None and journal.data["mode"] in (1, 2),
        }
        if not file_transfer:
            for pane in self.active.values():
                if hasattr(pane, "d"):
                    pane.setEnabled(False)
        if journal:
            ctl["journal"] = journal
            journal.clock = time.monotonic()
            journal.record("比对中" if comparing else "运行中")
        self.jobs[k] = ctl
        self.store.job(k, title, "运行中")

        def tick(detail):
            if ctl["pause"]:
                ctl["paused"] = True
                self.store.job(k, title, "暂停", detail)
            while ctl["pause"] and not ctl["cancel"]:
                time.sleep(0.1)
            ctl["paused"] = False
            if ctl["cancel"]:
                raise InterruptedError("已取消，已提交的部分保留")
            if time.monotonic() - ctl["last"] > 0.25:
                self.store.job(k, title, "运行中", detail)
                ctl["last"] = time.monotonic()

        def finish(result):
            self.jobs.pop(k, None)
            if not file_transfer:
                for pane in self.active.values():
                    if hasattr(pane, "d"):
                        pane.setEnabled(True)
            if comparing:
                self.statusBar().clearMessage()
            if journal:
                journal.finish(result)
            if isinstance(result, Exception):
                state = (
                    "已取消"
                    if isinstance(result, InterruptedError)
                    else ("失败" if comparing else "待核验")
                )
                self.store.job(
                    k,
                    title,
                    state,
                    type(result).__name__
                    + (" · 比对未写入" if comparing else " · 请核对已写入部分"),
                )
                if replay is not None and replay.plans:
                    self.retryable[k] = replay.plans[0]
                if not self.exiting and (not background or journal and comparing):
                    warn(result)
            else:
                self.store.job(k, title, "完成", result or "")
                if not self.exiting:
                    done()
            if self.exiting:
                self.close()
                return
            self.update_tasks()

        work(lambda: fn(tick), finish, finish)
        if file_transfer:
            self.statusBar().showMessage(
                title + " · " + tr("后台传输中，可在任务中心查看进度"), 5000
            )
        elif not background and not journal:
            self.nav(3)

    def update_tasks(self):
        if self.stack.currentIndex() != 3:
            return
        data = self.store.jobs()
        if getattr(self, "lastjobs", None) == data:
            return
        self.lastjobs = data
        fill(
            self.tasktable,
            ["本地时间", "任务", "状态", "详情"],
            [
                [time.strftime("%m-%d %H:%M:%S", time.localtime(t)), title, tr(s), m]
                for k, title, s, m, t in data
            ],
        )

    def pause(self):
        for x in self.jobs.values():
            x["pause"] = not x["pause"]

    def cancel(self):
        if self.jobs and confirm("取消当前任务？已提交部分将保留。"):
            for x in self.jobs.values():
                x["cancel"] = True

    def database_sync(self, source, database):
        menu = QMenu(self)
        menu.setObjectName("dataTools")
        for i, title in enumerate(workbench.TOOLS):
            if i == 2 and source.d.redis:
                continue
            action = menu.addAction(
                workbench.icon(workbench.ICONS[i]),
                tr(title),
                lambda checked=False, i=i: self.sync(source, i, database),
            )
            action.setIconVisibleInMenu(True)
        menu.exec(QCursor.pos())
        menu.deleteLater()

    def sync(self, current=None, mode=0, database=None):
        self.nav(5 + mode)
        if current:
            self.stack.currentWidget().activate(current, database)

    def execute_transfer(
        self,
        a,
        b,
        pairs,
        title,
        op,
        route,
        pat="",
        exc="",
        strategy=0,
        *,
        confirmed=False,
        create=frozenset(),
        rebuild=frozenset(),
    ):
        from transfer import Plan
        from tool_run import ToolRun
        from schema import changes

        redis = a.d.redis
        if redis and op == 2:
            raise ValueError("Redis 不支持结构同步")
        objects = pat if redis else ", ".join(x[1] for x, y in pairs)
        run = ToolRun(self, op, title, route, objects)
        plans = run.plans
        if op == 0 and not redis:
            if not confirmed and not confirm(
                "仅向现有同结构表追加，主键重复时跳过。\n" + title
            ):
                return

            from tool_run import TransferProgress

            progress = run.progress = TransferProgress(len(pairs))

            def transfer(tick):
                from new_table import describe, create_and_copy, check_rebuild

                specs = {}
                for index, (x, y) in enumerate(pairs, 1):
                    progress.event("检查表结构", index, a.d.name(x))
                    tick("检查 " + a.d.name(x))
                    p = Plan(a.d, b.d, x, y)
                    plans.append(p)
                    if y in rebuild:
                        check_rebuild(p)
                        specs[y] = describe(p)
                    elif y in create:
                        if b.d.columns(y):
                            raise ValueError("目标表已变化，请刷新后重新确认")
                        specs[y] = describe(p)
                    else:
                        p.validate(for_insert=True)
                results = []
                for index, p in enumerate(plans, 1):
                    new = p.dst in specs
                    name = p.a.name(p.src)
                    progress.event(
                        (
                            "重建目标表"
                            if p.dst in rebuild
                            else "创建目标表" if new else "追加数据"
                        ),
                        index,
                        name,
                    )
                    tick(name)
                    if new:
                        result = create_and_copy(
                            p, specs[p.dst], tick, progress, rebuild=p.dst in rebuild
                        )
                        count = p.counts["新增"]
                        progress.rows(count, count)
                    else:
                        result = p.transfer(tick, progress)
                    progress.event("表传输完成")
                    results.append(p.src[1] + " · " + result)
                return "\n".join(results)

            def refreshed():
                b.refresh()
                if (create or rebuild) and self.stack.currentIndex() == 5:
                    page = self.stack.currentWidget()
                    if page.sql.right.session is b:
                        page.sql.right.load(page.right.currentText())

            self.job(
                "传输 · " + title,
                transfer,
                refreshed,
                journal=run,
                replay=run if len(pairs) == 1 and not rebuild else None,
            )
            return

        def preview():
            plan = plans[0]
            if op == 2:
                return self.schema(plan, b, run, compared, strategy)
            changes = compared
            run.record("仅预览" if changes else "无差异", f"可选差异 {len(changes)} 项")
            if not changes:
                return QMessageBox.information(self, tr(APP), "所选范围无差异")
            tableview = table()
            tableview.setMinimumSize(860, 360)

            def val(x):
                return (
                    ("二进制 · " + str(len(x)) + " B")
                    if isinstance(x, bytes)
                    else display(x)
                )

            fill(
                tableview,
                ["应用", "变更", "键", "源值", "目标值"],
                [
                    ["", x.action, display(x.key), val(x.new), val(x.old)]
                    for x in changes
                ],
            )
            for i, x in enumerate(changes):
                item = tableview.item(i, 0)
                item.setCheckState(
                    Qt.Checked
                    if x.old is None or (not redis and x.new is not None)
                    else Qt.Unchecked
                )
                if op == 0 and redis and x.old is not None:
                    item.setFlags(Qt.NoItemFlags)

            def inspect(i, j):
                x = changes[i]
                if not redis and x.action == "更新":
                    fields = [k for k in x.new if x.new[k] != x.old[k]]
                    t = table()
                    t.setMinimumSize(720, 320)
                    fill(
                        t,
                        ["写入", "字段", "源值", "目标值"],
                        [["", k, x.new[k], x.old[k]] for k in fields],
                    )
                    for n, k in enumerate(fields):
                        t.item(n, 0).setCheckState(
                            Qt.Checked
                            if x.fields is None or k in x.fields
                            else Qt.Unchecked
                        )
                    if form(
                        "逐字段比对 · " + display(x.key), [("", t)], "选择字段", 800
                    ):
                        x.fields = tuple(
                            k
                            for n, k in enumerate(fields)
                            if t.item(n, 0).checkState() == Qt.Checked
                        )
                        tableview.item(i, 0).setCheckState(
                            Qt.Checked if x.fields else Qt.Unchecked
                        )
                        tableview.item(i, 1).setText(f"更新 {len(x.fields)} 字段")
                    return
                detail = editor("源值\n" + val(x.new) + "\n\n目标值\n" + val(x.old))
                detail.setReadOnly(True)
                form("比较 · " + display(x.key), [("", detail)], "返回", 720)

            tableview.cellDoubleClicked.connect(inspect)
            if not form(
                "差异预览",
                [
                    ("", label(title)),
                    ("", label("目标独有默认保留。双击查看详情，勾选要写入的项。")),
                    ("", tableview),
                ],
                "检查写入",
                960,
            ):
                return
            selected = [
                x
                for i, x in enumerate(changes)
                if tableview.item(i, 0).checkState() == Qt.Checked and x.fields != ()
            ]
            if not selected:
                return
            counts = [
                sum(x.action == k for x in selected)
                for k in ["新增", "更新", "目标独有"]
            ]
            if (
                ask(
                    f'{title}\n新增 {counts[0]}，更新 {counts[1]}，删除 {counts[2]}。请输入目标连接名称 {b.p["name"]} 确认'
                )
                != b.p["name"]
            ):
                return
            self.job(
                workbench.TOOLS[op] + " · " + title,
                lambda tick: (plan.redis_apply if redis else plan.apply)(
                    selected, tick
                ),
                b.reload if redis else b.refresh,
                journal=run,
            )

        self.statusBar().showMessage("比对中，尚未写入…", 7000)
        compared = []

        def compare(tick):
            plan = Plan(a.d, b.d, None, None) if redis else Plan(a.d, b.d, *pairs[0])
            plans.append(plan)
            if op == 2:
                compared.extend(changes(plan))
            else:
                delta = (
                    plan.redis_compare(pat, exc, tick)
                    if redis
                    else plan.compare(tick, include_extra=strategy == 2)
                )
                compared.extend(
                    x for x in delta if x.old is None or (op == 1 and strategy != 1)
                )
            return f"差异 {len(compared)} 项"

        self.job(
            "比对 · " + title,
            compare,
            preview,
            background=True,
            journal=run,
            comparing=True,
        )

    def schema(self, plan, b, run, all_changes, strategy):
        from schema import apply_schema

        preview = [
            x
            for x in all_changes
            if not strategy or (x.field.startswith("索引 ") == (strategy == 2))
        ]

        def summary(items):
            return (
                "、".join(
                    (
                        ("新增 " if x.ddl.startswith("CREATE INDEX") else "新增字段 ")
                        if x.ddl
                        else "差异 "
                    )
                    + x.field
                    for x in items
                )
                or "无差异"
            )

        run.record(
            "仅预览" if preview else "无差异",
            summary(preview),
            changes=summary(preview),
            sql=";\n".join(x.ddl for x in preview if x.ddl),
        )
        if not preview:
            return QMessageBox.information(self, tr(APP), "所选范围无结构差异")
        t = table()
        t.setMinimumSize(720, 245)
        fill(
            t,
            ["应用", "对象", "来源", "目标"],
            [["", x.field, x.source, x.target] for x in preview],
        )
        for i, x in enumerate(preview):
            if x.ddl:
                t.item(i, 0).setCheckState(Qt.Checked)
            else:
                t.item(i, 0).setFlags(Qt.NoItemFlags)
        script = editor()
        script.setReadOnly(True)

        def selected():
            return [
                x
                for i, x in enumerate(preview)
                if x.ddl and t.item(i, 0).checkState() == Qt.Checked
            ]

        def refresh():
            script.setPlainText(";\n".join(x.ddl for x in selected()))

        def export():
            f = QFileDialog.getSaveFileName(self, "导出 SQL", "schema.sql")[0]
            if f:
                Path(f).write_text(script.toPlainText())

        refresh()
        t.itemChanged.connect(refresh)
        if form(
            "结构比较 · " + b.p["name"],
            [
                ("", t),
                (
                    "",
                    label("仅生成支持的可空新增列与普通索引。可能锁表，执行前请备份。"),
                ),
                ("", script),
                ("", btn("导出 SQL", export)),
            ],
            "检查执行",
            820,
        ):
            chosen = selected()
            if chosen and confirm(
                "在 "
                + b.p["name"]
                + " 执行 "
                + str(len(chosen))
                + " 条 DDL？可能部分提交。"
            ):
                run.data.update(sql=script.toPlainText(), changes=summary(chosen))
                self.job(
                    "结构同步 · " + b.p["name"],
                    lambda tick: apply_schema(plan, all_changes, chosen, tick),
                    b.refresh,
                    journal=run,
                )

    def plans(self):
        from transfer import Plan

        items = self.store.all("plans")
        c = combo(
            [
                v["title"] + " · " + v["at"] + (" 启用" if v["enabled"] else " 停用")
                for v in items.values()
            ]
        )

        def change(remove):
            if c.currentIndex() < 0:
                return
            k = list(items)[c.currentIndex()]
            s = items[k]
            if remove:
                self.store.drop("plans", k)
            else:
                self.store.put("plans", k, dict(s, enabled=not s["enabled"]))
            c.setEnabled(False)

        if not form(
            "定时计划",
            [
                ("", c),
                (
                    "",
                    row(
                        btn("切换启用", lambda: change(False)),
                        btn("移除", lambda: change(True)),
                    ),
                ),
                ("", label("仅在应用运行、源与目标连接均已打开时执行。")),
            ],
            "新建计划",
        ):
            return
        ds = [
            x
            for x in self.active.values()
            if x.p["kind"] not in ("SSH", "ClickHouse") and (x.obj or x.d.redis)
        ]
        if len(ds) < 2:
            raise ValueError("请先打开两个数据库会话并选表")
        names = [
            w.p["name"] + " / " + (f"db{w.d.redis_index}" if w.d.redis else str(w.obj))
            for w in ds
        ]
        a = combo(names)
        b = combo(names)
        b.setCurrentIndex(1)
        at = QTimeEdit(QTime(2, 0))
        at.setDisplayFormat("HH:mm")
        if form(
            "每日同步",
            [
                ("来源", a),
                ("目标", b),
                ("本地时间", at),
                ("", label("只新增缺失记录，不更新和删除。")),
            ],
            "启用",
        ):
            x, y = ds[a.currentIndex()], ds[b.currentIndex()]
            if x.p["id"] == y.p["id"] or x.p["kind"] != y.p["kind"]:
                raise ValueError("请选择不同的同类连接")
            Plan(x.d, y.d, x.obj, y.obj)
            self.store.put(
                "plans",
                uid(),
                dict(
                    src=x.p["id"],
                    dst=y.p["id"],
                    left=x.obj,
                    right=y.obj,
                    title=a.currentText() + " → " + b.currentText(),
                    at=at.time().toString("HH:mm"),
                    enabled=True,
                    revs=[x.p["rev"], y.p["rev"]],
                    redis_dbs=[x.d.redis_index, y.d.redis_index] if x.d.redis else None,
                ),
            )

    def schedule(self):
        now = datetime.datetime.now()
        for k, s in self.store.all("plans").items():
            if (
                not s["enabled"]
                or s["at"] != now.strftime("%H:%M")
                or s.get("last") == str(now.date())
            ):
                continue
            s["last"] = str(now.date())
            self.store.put("plans", k, s)
            active = {
                w.p["id"]: w
                for w in self.active.values()
                if w.p["kind"] not in ("SSH", "ClickHouse")
            }
            a, b = active.get(s["src"]), active.get(s["dst"])
            if (
                self.jobs
                or self.design_writes
                or not a
                or not b
                or a.d.manual
                or b.d.manual
                or s["revs"] != [a.p["rev"], b.p["rev"]]
                or any(
                    self.store.profiles.get(w.p["id"], {}).get("rev") != w.p["rev"]
                    for w in (a, b)
                )
            ):
                self.store.job(
                    uid(), s["title"], "跳过", "任务重叠、连接不可用或配置变化"
                )
                continue

            from tool_run import ToolRun

            journal = ToolRun(
                self,
                0,
                s["title"],
                a.p["name"] + " → " + b.p["name"],
                "*" if a.d.redis else s["left"][1],
            )

            source, target = a.d, b.d
            if not source.redis:
                from tool_run import TransferProgress

                journal.progress = TransferProgress(1)
            if source.redis:
                indexes = s.get("redis_dbs") or [
                    int(w.p.get("db") or 0) for w in (a, b)
                ]
                source, target = source.redis_at(indexes[0]), target.redis_at(
                    indexes[1]
                )

            def run(tick, source=source, target=target, s=s, journal=journal):
                from transfer import Plan

                p = Plan(source, target, s["left"], s["right"])
                journal.plans.append(p)
                if source.redis:
                    return p.redis_apply(
                        [x for x in p.redis_compare(tick=tick) if x.old is None], tick
                    )
                journal.progress.event("追加数据", 1, source.name(s["left"]))
                result = p.transfer(tick, journal.progress)
                journal.progress.event("表传输完成")
                return result

            self.job(s["title"], run, background=True, journal=journal)

    def closeEvent(self, e):
        if not self.exiting:
            if not self.can_leave(self.active.values()):
                e.ignore()
                return
            self.scheduleclock.stop()
            if any(job["sync"] for job in self.jobs.values()) and not confirm(
                "同步尚未结束，停止同步并退出？已提交的更改会保留。"
            ):
                self.scheduleclock.start()
                e.ignore()
                return
            self.exiting = True
            for job in self.jobs.values():
                job["cancel"] = True
        # Let workers release their connections and record the final state first.
        if self.jobs or self.design_writes:
            self.setEnabled(False)
            self.statusBar().showMessage("正在结束任务，完成后自动退出…")
            e.ignore()
            return
        for w in self.active.values():
            w.shutdown()
        e.accept()


def data_root(default):
    override = os.getenv("JL_HOME")
    if override:
        return Path(override)
    # Reuse the existing store, encryption key and instance lock together.
    current = Path(default)
    legacy = current.with_name("极链服务管理")
    if not (current / "config.db").is_file() and (legacy / "config.db").is_file():
        return legacy
    return current


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(STORAGE_NAME)
    app.setApplicationDisplayName(APP)
    root = data_root(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
    Path(root).mkdir(parents=True, exist_ok=True)
    from PySide6.QtCore import QLockFile

    lock = QLockFile(str(Path(root) / "desktop.lock"))
    if not lock.tryLock(20):
        warn("另一个实例正在使用本机配置。")
        return 1
    # Resolve the database workspace before any sessions start.
    from database_ui import Database

    window = Main(Store(root))
    window.show()
    if "--smoke-test" in sys.argv:
        import paramiko, pyte, redis, pymysql, psycopg, sqlparse, clickhouse_db
        from remote import lib
        from database_ui import Database
        from terminal import Terminal

        lib()
        assert psycopg.pq.version() > 0
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            sample = Store(folder)
            profile = sample.save(
                dict(
                    id=uid(),
                    name="test",
                    kind="SSH",
                    host="localhost",
                    port=22,
                    user="test",
                )
            )
            sample.set_secret(profile, "self-test")
            assert sample.read_secret(profile) == "self-test"
            sample.db.close()
        (Path(root) / "drivers.txt").write_text(str(psycopg.pq.version()))

        def smoke():
            for i in range(len(window.names)):
                window.nav(i)
            window.nav(0)
            window.grab().save(str(Path(root) / "smoke.png"))
            window.close()

        if "--catalog-test" in sys.argv and os.getenv("JL_HOME") and os.getenv("JL_MY"):
            # Read-only browse of a system view on the disposable loopback fixture.
            from db import DB

            profile = dict(
                id=uid(),
                kind="MySQL",
                name="本地",
                user="root",
                host="127.0.0.1",
                port=int(os.environ["JL_MY"]),
                db="",
                readonly=True,
            )
            window.attach(profile, DB(profile))
            pane = next(iter(window.active.values()))
            browser = pane.browser
            deadline = time.monotonic() + 15

            def check_catalog():
                if time.monotonic() > deadline:
                    app.exit(2)
                    return
                if pane.obj and pane.tables[pane.obj].rows:
                    bar = pane.tabs.tabBar()
                    close = bar.tabButton(1, QTabBar.RightSide)
                    if (
                        bar.tabButton(1, QTabBar.LeftSide)
                        or not isinstance(close, TabClose)
                        or not close.isVisible()
                    ):
                        app.exit(3)
                        return
                    close.click()
                    if (
                        pane.tabs.count() != 1
                        or pane.tabs.currentWidget() != browser.page
                    ):
                        app.exit(4)
                        return
                    (Path(root) / "catalog-ok.txt").write_text(
                        "SELECT information_schema.COLLATIONS OK"
                    )
                    pane.shutdown()
                    window.active.clear()
                    window.close()
                    return
                if not browser.current and "information_schema" in browser.nodes:
                    browser.browse("information_schema")
                elif (
                    not pane.obj
                    and ("information_schema", "COLLATIONS") in browser.targets
                ):
                    window.grab().save(str(Path(root) / "catalog.png"))
                    browser.open_row(
                        browser.targets.index(("information_schema", "COLLATIONS"))
                    )
                QTimer.singleShot(80, check_catalog)

            QTimer.singleShot(150, check_catalog)
        else:
            QTimer.singleShot(450, smoke)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
