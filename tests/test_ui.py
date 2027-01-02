import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from main import *
import pytest


@pytest.fixture(scope="session")
def app():
    a = QApplication.instance() or QApplication([])
    appearance.apply_theme("light")
    yield a


@pytest.fixture
def win(app, tmp_path, monkeypatch):
    def fail(*args):
        raise AssertionError(str(args[2]))

    monkeypatch.setattr(QMessageBox, "warning", fail)
    monkeypatch.setattr(QMessageBox, "question", fail)
    w = Main(Store(tmp_path))
    w.show()
    app.processEvents()
    yield w
    for v in w.active.values():
        v.shutdown()
    w.active.clear()
    w.hide()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def until(app, fn):
    end = time.monotonic() + 6
    while time.monotonic() < end:
        app.processEvents()
        if fn():
            return
        time.sleep(0.015)
    raise AssertionError("timeout")


def right_close(tabs, index):
    bar = tabs.tabBar()
    assert bar.tabButton(index, QTabBar.LeftSide) is None
    close = bar.tabButton(index, QTabBar.RightSide)
    assert isinstance(close, TabClose) and close.size() == QSize(26, 18)
    return close


def test_windows(win, app):
    assert all(b.y() - a.y() - a.height() == 5 for a, b in zip(win.rail, win.rail[1:]))
    assert all(b.size() == QSize(48, 46) for b in win.rail)
    capture(win.rail[0].parentWidget(), "左侧导航")
    for i in (0, 1, 2, 4):
        win.rail[i].click()
        app.processEvents()
        assert win.stack.currentIndex() == (3 if i == 4 else i)
    win.rail[3].click()
    assert win.tool_menu.isVisible()
    win.tool_menu.hide()
    for mode, action in enumerate(win.tool_menu.actions()):
        assert action.isIconVisibleInMenu() and not action.icon().isNull()
        action.trigger()
        assert win.stack.currentIndex() == 5 + mode
    win.settings_button.click()
    assert win.stack.currentIndex() == 4
    w = Profile(win, True)
    w.show()
    app.processEvents()
    assert w.auth.currentText() == "用户名和密码" and not w.remember.isChecked()
    w.password.setText("test")
    w.auth.setCurrentIndex(1)
    assert not w.password.text() and w.keyrow.isVisible()
    w.auth.setCurrentIndex(2)
    assert not w.password.isVisible()
    w.close()
    win.resize(1100, 720)
    app.processEvents()
    assert win.width() == 1100


def test_task(win, app):
    win.job("test", lambda tick: tick("1"))
    until(app, lambda: not win.jobs)
    assert win.store.jobs()[0][2] == "完成"


from test_db import pair, red


def test_dbui(win, app, pair):
    d, a, b = pair
    d.p.update(name="test", id=uid())
    win.attach(win.store.save(d.p), d)
    w = next(iter(win.active.values()))
    until(app, lambda: w.tree.topLevelItemCount() > 0)
    win.nav(0)
    assert win.recent.item(0, 5).foreground().color().name() == "#00885d"
    win.open_recent(0)
    assert win.tabs[2].currentWidget() == w and len(win.active) == 1
    page = w.open_table(a)
    until(app, lambda: len(page.rows) > 0)
    assert page.t.item(0, 2).text() == "中文"
    w.query("SELECT 1")
    run = w.tabs.currentWidget().tools.buttons["run"]
    run.click()
    until(app, lambda: any("返回 1 行" in x.text() for x in w.findChildren(QLabel)))


def test_redisui(win, app, red):
    red.p.update(name="cache", id=uid())
    red.raw.set("peek", "value")
    win.attach(win.store.save(red.p), red)
    w = next(iter(win.active.values()))
    until(app, lambda: w.tree.topLevelItemCount() > 0)
    buttons = {b.text() for b in w.findChildren(QPushButton)}
    assert "刷新对象" in buttons and "传输 / 同步" not in buttons
    win.nav(0)
    assert win.recent.item(0, 5).foreground().color().name() == "#00885d"
    win.open_recent(0)
    assert win.tabs[2].currentWidget() == w and len(win.active) == 1
    detail = w.open_redis_key(b"peek")
    until(app, lambda: detail.kind == "string")
    assert detail.text.toPlainText() == "value"
    red.raw.rpush("longlist", *range(201))
    listing = w.open_redis_key(b"longlist")
    until(app, lambda: listing.kind == "list")
    assert listing.next.isEnabled()
    listing.next.click()
    until(app, lambda: listing.pages == [0, 200])
    assert listing.grid.rowCount() == 1 and listing.grid.item(0, 0).text() == "200"
    listing.prev.click()
    until(app, lambda: listing.pages == [0])
    assert listing.grid.rowCount() == 200 and not listing.prev.isEnabled()
    right_close(w.tabs, 2).click()
    right_close(w.tabs, 1).click()
    w.query()
    assert all(
        w.tabs.tabBar().tabButton(0, side) is None
        for side in (QTabBar.LeftSide, QTabBar.RightSide)
    )
    right_close(w.tabs, 1).click()
    assert w.tabs.count() == 1


from test_ssh import localhost


def test_terminal_ui(localhost, win, app):
    p, s = localhost
    p.update(id=uid(), kind="SSH", name="SSH", monitor=False)
    win.attach(p, connect_ssh(p, " space ", s))
    w = next(iter(win.active.values()))
    until(app, lambda: w.con.c and w.s)
    w.con.send("ok\r")
    until(app, lambda: "欢迎" in w.con.toPlainText())


from remote import connect_ssh


def test_form(app):
    w = edit("initial")
    QTimer.singleShot(20, lambda: QApplication.activeModalWidget().accept())
    from ui import form

    assert form("test", [("a", w)]) and w.text() == "initial" and w.parent() is None


def test_cancel(win, app, monkeypatch):
    monkeypatch.setattr("main.confirm", lambda _: True)

    def fn(tick):
        for i in range(100):
            time.sleep(0.02)
            tick(str(i))

    win.job("job", fn)
    win.pause()
    until(app, lambda: win.store.jobs()[0][2] == "暂停")
    win.cancel()
    until(app, lambda: not win.jobs)
    assert win.store.jobs()[0][2] == "已取消"


def test_profile(localhost, win, app):
    p, s = localhost
    win.store = s
    w = Profile(win, True)
    w.show()
    w.name.setText("demo")
    w.host.setText(p["host"])
    w.port.setText(str(p["port"]))
    w.user.setText("tester")
    w.password.setText(" space ")
    w.go("test")
    until(app, lambda: w.isEnabled())
    assert not s.profiles
    w.go("open")
    until(app, lambda: bool(win.active))
    assert len(s.profiles) == 1 and not s.all("secrets") and len(s.all("recent")) == 1
    until(app, lambda: next(iter(win.active.values())).con.c)


def test_schedule_skip(win, app):
    import datetime

    win.store.put(
        "plans",
        "x",
        dict(
            title="skip",
            src="s",
            dst="d",
            enabled=True,
            at=datetime.datetime.now().strftime("%H:%M"),
        ),
    )
    win.schedule()
    win.schedule()
    assert len(win.store.jobs()) == 1 and win.store.jobs()[0][2] == "跳过"


def capture(w, file):
    if os.environ.get("JL_CAPTURE"):
        QApplication.processEvents()
        assert w.grab().save("开发日志/运行截图/" + file + ".png")


def test_server_view(localhost, win, app, tmp_path):
    p, s = localhost
    p.update(
        id=uid(),
        user="tester",
        kind="SSH",
        name="本地 SSH 验证",
        monitor=False,
        auth="密码",
        db="",
    )
    (tmp_path / "example.conf").write_text("server_name example.test;")
    win.store = s
    p = s.save(p)
    win.attach(p, connect_ssh(p, " space ", s))
    panel = next(iter(win.active.values()))
    until(app, lambda: panel.s and panel.con.c)
    panel.con.send("ok\r")
    until(app, lambda: panel.files.rowCount() and "欢迎" in panel.con.toPlainText())
    capture(win, "SSH与SFTP")
    win.nav(0)
    capture(win, "工作台")
    win.nav(1)
    win.tabs[1].setCurrentIndex(0)
    w = Profile(win, True)
    w.show()
    app.processEvents()
    capture(w, "认证")
    w.reject()


def test_grid_and_edit(win, app, pair, monkeypatch):
    d, a, b = pair
    d.p.update(name="隔离测试", id=uid())
    win.attach(d.p, d)
    w = next(iter(win.active.values()))
    page = w.open_table(a)
    until(app, lambda: page.rows and w.tree.topLevelItemCount())
    page.pending.append((a, dict(zip(page.cols, page.rows[0])), {"note": "已更新"}))
    monkeypatch.setattr("database_ui.confirm", lambda _: True)
    page.submit()
    until(app, lambda: not page.pending and page.rows and page.rows[0][-1] == "已更新")
    capture(win, d.p["kind"])
    w.query("SELECT id, amount, note FROM " + d.name(a))
    run = w.tabs.currentWidget().tools.buttons["run"]
    run.click()
    until(app, lambda: any("返回 1 行" in x.text() for x in w.findChildren(QLabel)))
    capture(win, d.p["kind"] + "查询")


def test_sftp_transfer(localhost, win, app, monkeypatch, tmp_path):
    p, s = localhost
    p.update(id=uid(), kind="SSH", name="demo", monitor=False)
    win.attach(p, connect_ssh(p, " space ", s))
    w = next(iter(win.active.values()))
    until(app, lambda: w.s and w.entries)
    src = tmp_path / "data" / "sample.bin"
    src.write_bytes(bytes(range(256)) * 300)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(src), ""))
    w.transfer(True)
    until(app, lambda: not win.jobs and any(x.filename == src.name for x in w.entries))
    assert (tmp_path / src.name).read_bytes() == src.read_bytes()
    w.files.selectRow(
        next(i for i, e in enumerate(w.entries) if e.filename == src.name)
    )
    dst = tmp_path / "data" / "out.bin"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(dst), ""))
    w.transfer(False)
    until(app, lambda: not win.jobs)
    assert dst.read_bytes() == src.read_bytes()


def test_current_sql():
    from database_ui import current_sql

    text = "SELECT 'x;y';\n SELECT 2;"
    assert current_sql(text, 6) == "SELECT 'x;y';"
    assert current_sql(text, 18) == "SELECT 2;"


def test_left_tabs_and_header(win, app):
    assert not any("切换模块" in b.text() for b in win.head.findChildren(QPushButton))
    assert not any("本机工作区" in b.text() for b in win.head.findChildren(QLabel))
    for i in (1, 2):
        win.nav(i)
        tabs = win.tabs[i]
        tabs.addTab(QWidget(), "主服务器")
        tabs.setCurrentIndex(1)
        app.processEvents()
        assert tabs.tabBar().x() < 10
        assert tabs.tabBar().tabRect(0).x() < 10


def test_follow_shell(localhost, win, app, tmp_path):
    p, s = localhost
    p.update(id=uid(), kind="SSH", name="主服务器", monitor=False)
    (tmp_path / "home/中文 目录").mkdir(parents=True)
    (tmp_path / "home/demo.txt").write_text("test")
    win.attach(p, connect_ssh(p, " space ", s))
    w = next(iter(win.active.values()))
    until(app, lambda: w.cwd == "/" and w.shell_dir == "/")
    assert w.con.pid == 42 and "JL:42" not in w.con.toPlainText()
    w.con.send("cd /home\r")
    until(app, lambda: w.path.text() == "/home")
    assert {e.filename for e in w.entries} == {"中文 目录", "demo.txt"}
    capture(win, "终端目录同步")
    w.cmd.setText("cd /home/中文 目录")
    w.submit()
    until(app, lambda: w.path.text() == "/home/中文 目录")
    assert w.files.rowCount() == 0
    w.con.send("cd /invalid\r")
    until(app, lambda: w.con.probe_timer.isActive() == False and not w.checking_dir)
    assert w.cwd == "/home/中文 目录"
    w.refresh("/")
    until(app, lambda: w.cwd == "/")
    w.follow_shell()
    until(app, lambda: not w.checking_dir)
    assert w.cwd == "/"


def test_shell_fallback(localhost, win, app, monkeypatch):
    monkeypatch.setattr("terminal.supports_cwd", lambda _: False)
    p, s = localhost
    p.update(id=uid(), kind="SSH", name="无 proc", monitor=False)
    win.attach(p, connect_ssh(p, " space ", s))
    w = next(iter(win.active.values()))
    until(app, lambda: w.cwd == "/" and "欢迎" in w.con.toPlainText())
    assert w.con.pid is None
    w.refresh("/data")
    until(app, lambda: w.path.text() == "/data")


def test_recent_status(localhost, win, app, monkeypatch):
    p, s = localhost
    win.store = s
    p = s.save(
        dict(p, id=uid(), name="主服务器", kind="SSH", auth="密码", monitor=False)
    )
    db = s.save(
        dict(
            id=uid(),
            name="订单中心",
            host="127.0.0.1",
            port=3306,
            user="demo",
            kind="MySQL",
            db="orders",
        )
    )
    s.recent(db["id"])

    def attach():
        win.attach(p, connect_ssh(p, " space ", s))
        w = list(win.active.values())[-1]
        until(app, lambda: w.con.c and w.s)
        win.nav(0)
        app.processEvents()
        return w

    w = attach()

    def color(i):
        return win.recent.item(i, 5).foreground().color().name()

    assert color(0) == "#00885d" and color(1) == "#77748e"
    assert not any(x.text() == "当前会话" for x in win.home.findChildren(QLabel))
    win.resize(1100, 720)
    app.processEvents()
    assert win.recent.horizontalScrollBar().maximum() == 0
    capture(win, "最近连接状态")
    assert [win.filter.tabText(i) for i in range(win.filter.count())] == [
        "全部",
        "服务器",
        "数据库",
    ]
    assert (
        not win.filter.usesScrollButtons()
        or win.filter.width() >= win.filter.sizeHint().width()
    )
    for i, k in [(2, db["id"]), (1, p["id"])]:
        win.filter.setCurrentIndex(i)
        assert win.recent_ids == [k]
    win.open_recent(0)
    assert win.tabs[1].currentWidget() == w and len(win.active) == 1
    w.con.c.close()
    win.nav(0)
    assert color(0) == "#77748e"
    w = attach()
    assert color(0) == "#00885d"
    w.con.c.close()
    until(app, lambda: color(0) == "#77748e")
    s.drop("recent", p["id"])
    monkeypatch.setattr(s, "recent", lambda _: None)
    w = attach()
    assert color(0) == "#00885d" and p["id"] not in s.all("recent")
    monkeypatch.setattr("main.confirm", lambda _: True)
    win.close_tab(1, win.tabs[1].indexOf(w))
    assert win.recent_ids == []


@pytest.mark.parametrize("module", [1, 2])
def test_connection_tabs(win, app, monkeypatch, module):
    from types import SimpleNamespace

    monkeypatch.setattr("main.confirm", lambda _: True)
    calls = []
    monkeypatch.setattr(win, "profile", calls.append)
    win.nav(module)
    tabs = win.tabs[module]
    bar = tabs.tabBar()
    tabs.plus.click()
    assert calls == [module]
    assert bar.tabButton(0, QTabBar.RightSide) is None

    def add(name):
        w = QWidget()
        w.closed = False
        w.p = dict(name=name, id=uid(), kind="SSH" if module == 1 else "MySQL")
        w.t = SimpleNamespace(is_active=lambda: True)
        w.con = SimpleNamespace(c=None)
        w.d = SimpleNamespace(
            ssh=None, pg=False, redis=False, raw=SimpleNamespace(open=True)
        )
        w.shutdown = lambda: None
        win.active[uid()] = w
        tabs.add_session(w)
        app.processEvents()
        return w

    a, b, c = [
        add(n)
        for n in (
            ["主服务器", "测试节点", "开发机"]
            if module == 1
            else ["订单中心", "商品库", "数据仓库"]
        )
    ]
    assert tabs.plus.x() >= bar.tabRect(3).right()
    assert bar.tabButton(1, QTabBar.LeftSide) is None
    assert tabs.tabIcon(1).cacheKey() == tabs.dots[True].cacheKey()
    if os.getenv("JL_CAPTURE"):
        assert tabs.grab(
            tabs.rect().adjusted(0, 0, 660 - tabs.width(), bar.height() - tabs.height())
        ).save("开发日志/运行截图/" + ("服务器标签" if module == 1 else "数据库标签") + ".png")
    right_close(tabs, 2).click()
    assert tabs.widget(2) == c and tabs.tabText(2) == "2  " + c.p["name"]
    c.closed = True
    win.update_recent_status()
    assert tabs.tabIcon(2).cacheKey() == tabs.dots[False].cacheKey()
    for i in range(12):
        add("长名称连接示例" + str(i))
    win.resize(1100, 720)
    app.processEvents()
    assert tabs.plus.isVisible() and tabs.plus.geometry().right() < tabs.width()
    assert tabs.plus.x() >= bar.geometry().right()


def test_remember_reconnect(localhost, win, app, monkeypatch):
    p, s = localhost
    win.store = s
    p = s.save(
        dict(p, id=uid(), name="主服务器", kind="SSH", auth="密码", monitor=False)
    )

    backgrounds = []

    def enter():
        dialog = app.activeModalWidget()
        dialog.findChild(QCheckBox).click()
        capture(dialog, "重连记住密码")
        shot = dialog.grab()
        img = shot.toImage()
        y = dialog.findChild(QPushButton).geometry().center().y()
        scale = shot.devicePixelRatio()
        backgrounds.extend(
            img.pixelColor(int(x * scale), int(y * scale)).name() for x in (10, 100)
        )
        dialog.findChild(QLineEdit).setText(" space ")
        dialog.accept()

    QTimer.singleShot(30, enter)
    win.open_profile(p["id"])
    until(app, lambda: bool(win.active))
    assert backgrounds == ["#ffffff", "#ffffff"]
    assert s.read_secret(p) == " space "
    assert " space " not in str(s.profiles)
    assert s.get("secrets", p["id"]) and not s.get("vault", p["id"])
    monkeypatch.setattr(QDialog, "exec", lambda _: pytest.fail("unexpected prompt"))
    win.open_profile(p["id"])
    until(app, lambda: len(win.active) == 2)
    until(app, lambda: all(w.con.c and w.s for w in win.active.values()))
    tabs = win.tabs[1]
    original = tabs.widget(2)
    monkeypatch.setattr("main.confirm", lambda _: True)
    reconnect, close = session_actions(app, tabs, 2)
    assert reconnect.text() == "重新连接"
    reconnect.trigger()
    until(app, lambda: tabs.widget(2) is not original and tabs.widget(2).con.c)
    assert tabs.currentIndex() == 2 and len(win.active) == 2
    session_actions(app, tabs, 2)[1].trigger()
    assert len(win.active) == 1


def test_save_credentials(win, app):
    w = Profile(win, True)
    w.name.setText("demo")
    w.user.setText("test")
    w.password.setText(" dummy ")
    w.remember.setChecked(True)
    w.go("save")
    k = next(iter(win.store.profiles))
    assert win.store.read_secret(win.store.profiles[k]) == " dummy "
    w = Profile(win, True, win.store.profiles[k])
    w.name.setText("renamed")
    w.go("save")
    assert win.store.read_secret(win.store.profiles[k]) == " dummy "
    w = Profile(win, True, win.store.profiles[k])
    w.host.setText("newhost")
    with pytest.raises(ValueError, match="登录信息已更改"):
        w.go("save")
    w.remember.setChecked(False)
    w.go("save")
    assert not win.store.get("secrets", k)


def test_no_save_on_cancel_or_failure(win, app, monkeypatch):
    p = win.store.save(
        dict(id=uid(), name="db", host="localhost", port=3306, kind="MySQL", user="x")
    )

    def reject():
        app.activeModalWidget().reject()

    QTimer.singleShot(10, reject)
    assert win.secret(p) == (None, False)
    monkeypatch.setattr(win, "secret", lambda p: ("dummy", True))
    monkeypatch.setattr(win, "dial", lambda p, s, done: None)
    win.open_profile(p["id"])
    assert not win.store.all("secrets")


def test_database_form(win, app):
    ssh = win.store.save(
        dict(
            id=uid(),
            name="测试节点",
            kind="SSH",
            user="demo",
            host="localhost",
            port=22,
            auth="密码",
        )
    )
    w = Profile(win, False)
    w.show()
    app.processEvents()
    assert w.pages.count() == 5 and w.name.isVisible() and w.password.isVisible()
    assert not any(x.isVisible() for x in [w.db, w.group, w.tls, w.tunnel])
    assert w.l.getWidgetPosition(w.kind)[0] == 0
    assert w.l.labelForField(w.kind).text() == "数据库类型"
    assert w.kind.width() == w.name.width()
    assert not any(x.property("brandKind") for x in w.pages.findChildren(QLabel))
    assert w.name.width() == w.host.width() == w.user.width() == w.password.width()
    w.name.setText("订单中心")
    w.user.setText("demo")
    capture(w, "数据库常规")
    for current in range(4):
        w.kind.setCurrentIndex(current)
        w.kind.showPopup()
        app.processEvents()
        view = w.kind.view()
        assert [w.kind.itemText(i) for i in range(w.kind.count())] == [
            "MySQL",
            "PostgreSQL",
            "Redis",
            "ClickHouse",
        ]
        for i in range(4):
            assert (
                view.viewport()
                .rect()
                .contains(view.visualRect(w.kind.model().index(i, 0)))
            )
        if current == 1:
            capture(view.window(), "数据库类型下拉")
        w.kind.hidePopup()
    for kind, port in [("Redis", "6379"), ("MySQL", "3306"), ("PostgreSQL", "5432")]:
        w.kind.setCurrentText(kind)
        assert w.port.text() == port
    for i, field in enumerate([w.group, w.db, w.tls, w.tunnel], 1):
        w.pages.setCurrentIndex(i)
        app.processEvents()
        assert field.isVisible()
    w.group.setText("生产")
    w.db.setText("orders")
    w.readonly.setChecked(True)
    w.tls.setChecked(True)
    w.ca.setText("/test/ca.pem")
    w.tunnel.setCurrentIndex(1)
    w.go("save")
    p = win.store.profiles[w.p["id"]]
    assert p["tls"] and p["readonly"] and p["tunnel"] == ssh["id"]
    w = Profile(win, False, p)
    w.show()
    app.processEvents()
    assert not w.kind.isEnabled()
    assert not any(x.property("brandKind") for x in w.pages.findChildren(QLabel))
    assert w.kind.currentText() == "PostgreSQL" and w.db.text() == "orders"
    assert w.group.text() == "生产" and w.ca.text() == "/test/ca.pem"
    assert w.tunnel.currentData() == ssh["id"]
    w.reject()


@pytest.mark.parametrize("engine", ["MySQL", "PostgreSQL", "Redis"])
def test_database_form_connection(win, app, request, engine):
    if engine == "Redis":
        d = request.getfixturevalue("red")
    else:
        import getpass

        port = os.getenv("JL_PG" if engine == "PostgreSQL" else "JL_MY")
        if not port:
            pytest.skip("需要临时数据库")
    w = Profile(win, False)
    w.show()
    w.kind.setCurrentText(engine)
    w.name.setText("本机测试")
    w.port.setText(str(d.p["port"] if engine == "Redis" else port))
    if engine == "MySQL":
        w.user.setText("root")
    elif engine == "PostgreSQL":
        w.user.setText("postgres" if os.getenv("JL_PGLITE") else getpass.getuser())
    w.go("test")
    until(app, lambda: w.isEnabled())
    assert w.info.text() == "连接成功，已断开。"
    assert not win.store.profiles
    w.reject()


def gap_color(dialog, widget, dx=-4):
    pos = widget.mapTo(dialog, widget.rect().center())
    left = widget.mapTo(dialog, widget.rect().topLeft()).x()
    shot = dialog.grab()
    scale = shot.devicePixelRatio()
    return (
        shot.toImage()
        .pixelColor(round((left + dx) * scale), round(pos.y() * scale))
        .name()
    )


@pytest.mark.parametrize("ssh", [True, False])
def test_dialog_action_background(win, app, ssh):
    dlg = Profile(win, ssh)
    dlg.show()
    app.processEvents()
    cancel = next(b for b in dlg.findChildren(QPushButton) if b.text() == "取消")
    assert gap_color(dlg, cancel, -16) == "#ffffff"
    if ssh:
        for field in (dlg.group, dlg.port):
            assert gap_color(dlg, field) == "#ffffff"
        dlg.auth.setCurrentIndex(1)
        app.processEvents()
        pick = next(b for b in dlg.findChildren(QPushButton) if b.text() == "选择文件")
        assert gap_color(dlg, pick) == "#ffffff"
    dlg.reject()


def test_nested_dialog_background(app):
    colors = []
    second = btn("移除", lambda: None)
    group = row(btn("切换启用", lambda: None), second)

    def inspect():
        dlg = app.activeModalWidget()
        cancel = next(b for b in dlg.findChildren(QPushButton) if b.text() == "取消")
        colors.extend([gap_color(dlg, cancel, -20), gap_color(dlg, second)])
        cancel.click()

    QTimer.singleShot(30, inspect)
    assert not form("定时计划", [("", group)])
    assert colors == ["#ffffff"] * 2


@pytest.mark.parametrize("kind", ["SSH", "SSH 密钥", "MySQL", "PostgreSQL", "Redis"])
def test_password_eye(win, app, kind):
    from PySide6.QtTest import QTest

    ssh = kind.startswith("SSH")
    w = Profile(win, ssh)
    if not ssh:
        w.kind.setCurrentText(kind)
    elif kind == "SSH 密钥":
        w.auth.setCurrentIndex(1)
    w.show()
    app.processEvents()
    field = w.password
    sample = " Demo密码！ "
    field.setText(sample)
    assert field.eye.isVisible() and field.rect().contains(field.eye.geometry())
    assert field.echoMode() == QLineEdit.Password and field.displayText() != sample
    if kind == "MySQL":
        capture(w, "数据库密码隐藏")
    QTest.mouseClick(field.eye, Qt.LeftButton)
    assert field.displayText() == sample and not w.remember.isChecked()
    if kind == "MySQL":
        capture(w, "数据库密码显示")
    QTest.mouseClick(field.eye, Qt.LeftButton)
    assert field.echoMode() == QLineEdit.Password and field.text() == sample
    field.eye.click()
    if ssh:
        w.auth.setCurrentIndex(2)
    else:
        w.pages.setCurrentIndex(1)
    assert field.echoMode() == QLineEdit.Password
    w.reject()


@pytest.mark.parametrize("restore", [False, True])
def test_backup_password_prompt(monkeypatch, restore):
    import database_ui as module
    from types import SimpleNamespace

    seen = []

    def form(title, fields, ok):
        fields[1][1].setCurrentIndex(int(restore))
        return True

    monkeypatch.setattr(module, "form", form)
    monkeypatch.setattr(module, "ask", lambda _: "demo")
    monkeypatch.setattr(module.shutil, "which", lambda *a, **k: "test-tool")
    monkeypatch.setattr(
        module.QFileDialog, "getOpenFileName", lambda *a: ("demo.sql", "")
    )
    monkeypatch.setattr(
        module.QFileDialog, "getSaveFileName", lambda *a: ("demo.sql", "")
    )
    monkeypatch.setattr(
        "backup.native_backup", lambda d, f, p, r, t, u, database: seen.append((p, r))
    )

    def job(title, fn, done):
        fn(None)
        done()

    app = SimpleNamespace(
        secret=lambda p: ("demo！", True),
        job=job,
        update_secret=lambda p, s: seen.append(s),
    )
    pane = SimpleNamespace(
        app=app,
        d=SimpleNamespace(pg=False),
        p={"db": "demo", "host": "localhost"},
        reload=lambda: None,
    )
    module.Database.backup(pane)
    assert seen == [("demo！", restore), "demo！"]
    app.secret = lambda p: (None, False)
    module.Database.backup(pane)
    assert len(seen) == 2


def test_mysql_catalog(win, app):
    from db import DB

    port = os.getenv("JL_MY")
    if not port:
        pytest.skip("需要临时 MySQL")
    p = win.store.save(
        dict(
            id=uid(),
            name="本地",
            host="127.0.0.1",
            port=int(port),
            kind="MySQL",
            user="root",
            db="",
        )
    )
    d = DB(p)
    d.run("CREATE DATABASE shop")

    d.run(
        "CREATE TABLE shop.orders (id INT PRIMARY KEY, title VARCHAR(40)) COMMENT='订单明细表'"
    )
    d.run("INSERT INTO shop.orders VALUES(1,'样例订单')")
    d.run("CREATE VIEW shop.order_names AS SELECT title FROM shop.orders")
    win.attach(p, d)
    w = next(iter(win.active.values()))
    b = w.browser
    until(app, lambda: len(b.names) > 0)
    from catalog import CreateDatabaseDialog

    pos = b.tree.visualItemRect(b.root).center()
    b.context_menu(b.tree, pos)
    menu = QApplication.activePopupWidget()
    action = menu.actions()[0]
    assert action.text() == "新建数据库…"
    menu.close()
    action.trigger()
    dialog = w.findChild(CreateDatabaseDialog)
    until(app, lambda: dialog.collation.count() > 0)
    assert not dialog.submit.isEnabled()
    assert dialog.charset.currentText() == "utf8mb4"
    assert dialog.collation.currentText() == "utf8mb4_unicode_ci"
    app.processEvents()
    for field in (dialog.charset, dialog.collation):
        assert field.width() == dialog.name.width()
        for i in range(field.count()):
            assert (
                field.fontMetrics().horizontalAdvance(field.itemText(i)) + 48
                <= field.width()
            )
    dialog.charset.setCurrentText("latin1")
    assert dialog.collation.currentText().startswith("latin1_")
    dialog.charset.setCurrentText("utf8mb4")
    dialog.name.setText("shop")
    dialog.submit.click()
    until(app, lambda: dialog.isEnabled() and dialog.note.isVisible())
    assert "shop" in dialog.note.text()
    dialog.name.setText("empty_store")
    dialog.submit.click()
    until(app, lambda: "empty_store" in b.nodes)
    assert b.current == "empty_store"
    assert (
        d.run(
            "SELECT DEFAULT_COLLATION_NAME FROM information_schema.SCHEMATA "
            "WHERE SCHEMA_NAME='empty_store'"
        )[1][0][0]
        == "utf8mb4_unicode_ci"
    )
    b.select(b.root)
    assert {
        "empty_store",
        "shop",
        "information_schema",
        "performance_schema",
        "mysql",
        "sys",
    } <= set(b.nodes)
    b.open_row(b.targets.index("shop"))
    until(app, lambda: b.targets == [("shop", "orders")])
    assert b.grid.columnCount() == 8
    assert b.grid.item(0, 7).text() == "订单明细表"
    capture(win, "数据库对象浏览")
    b.open_row(0)
    page = w.tables[("shop", "orders")]
    until(app, lambda: page.rows)
    assert page.rows[0][1] == "样例订单"
    b.select(b.nodes["shop"].child(1))
    until(app, lambda: b.targets == [("shop", "order_names")])
    b.browse("empty_store")
    until(app, lambda: b.note.text().startswith("0 项"))
    assert d.query_in("SELECT DATABASE()", "shop")[1][0][0] == "shop"
    assert d.query_in("SELECT DATABASE()", "empty_store")[1][0][0] == "empty_store"
    assert not p["db"]


def test_close_table_click(win, app, pair, monkeypatch):
    from PySide6.QtTest import QTest

    d, a, b = pair
    d.p.update(name="演示连接", id=uid())
    win.attach(d.p, d)
    w = next(iter(win.active.values()))
    until(app, lambda: w.browser.names and "正在读取" not in w.browser.note.text())
    w.query("SELECT 1")
    query = w.tabs.currentWidget()
    page = w.open_table(a)
    until(app, lambda: page.rows)
    bar = w.tabs.tabBar()
    assert all(
        bar.tabButton(0, side) is None for side in (QTabBar.LeftSide, QTabBar.RightSide)
    )
    right_close(w.tabs, 1)
    QTest.mouseClick(right_close(w.tabs, 2), Qt.LeftButton)
    assert w.obj is None and not w.tables and w.tabs.indexOf(query) >= 0
    page = w.open_table(a)
    other = w.open_table(b)
    until(app, lambda: page.rows and other.cols)
    page.pending.append((a, None, {}))
    other.pending.append((b, None, {}))
    close = right_close(w.tabs, w.tabs.indexOf(page))
    monkeypatch.setattr("database_ui.confirm", lambda _: False)
    QTest.mouseClick(close, Qt.LeftButton)
    assert page.pending and other.pending and len(w.tables) == 2
    monkeypatch.setattr("database_ui.confirm", lambda _: True)
    QTest.mouseClick(close, Qt.LeftButton)
    assert other.pending == [(b, None, {})] and list(w.tables) == [b]
    assert w.tabs.currentWidget() == other
    assert d.run("SELECT 1")[1][0][0] == 1


def test_quick_actions(win, app, pair, monkeypatch):
    from PySide6.QtTest import QTest

    d, a, b = pair
    d.p.update(name="本地", id=uid())
    d.change(a, None, dict(id=2, note="演示%_"))
    win.attach(d.p, d)
    w = next(iter(win.active.values()))
    browser = w.browser
    until(app, lambda: browser.names and "正在读取" not in browser.note.text())
    name = browser.current if d.pg else a[0]
    browser.browse(name)
    until(app, lambda: a in browser.targets)
    for strip in [browser.toolbar]:
        assert not {"backup", "arrow-left-right"} & strip.buttons.keys()
    calls = []
    monkeypatch.setattr(w, "backup", lambda database: calls.append(database))
    monkeypatch.setattr(
        win, "database_sync", lambda pane, database: calls.append(database)
    )
    node = browser.nodes[name]
    for i in range(node.childCount()):
        item = node.child(i)
        if item.text(0) in ("备份", "传输 / 同步"):
            browser.select(item, True)
    assert calls == [name, name]
    browser.grid.selectRow(browser.targets.index(a))
    browser.toolbar.buttons["quick-query"].click()
    sheet = w.tabs.currentWidget()
    until(app, lambda: sheet.results.rowCount() == 2)
    assert sheet.database == name
    assert d.name(a) in sheet.script.toPlainText()
    browser.open_row(browser.targets.index(a))
    page = w.tables[a]
    assert not {"backup", "arrow-left-right"} & page.table_bar.buttons.keys()
    until(app, lambda: len(page.rows) == 2)
    page.table_bar.buttons["filter"].click()
    page.find_col.setCurrentText("note")
    page.find_text.setText("%_")
    QTest.keyClick(page.find_text, Qt.Key_Return)
    until(app, lambda: len(page.rows) == 1 and page.rows[0][0] == 2)
    capture(page.table_bar, "数据表工具栏")
    capture(w.tabs.currentWidget(), "快速筛选")
    page.clear_filter()
    until(app, lambda: len(page.rows) == 2)
    page.table_bar.buttons["quick-query"].click()
    sheet = w.tabs.currentWidget()
    until(app, lambda: sheet.results.rowCount() == 2)
    right_close(w.tabs, w.tabs.indexOf(sheet))
    assert "LIMIT 100" in sheet.script.toPlainText()
    capture(sheet, "快速查询")
    sheet.tools.buttons["new-query"].click()
    assert w.tabs.currentWidget().script.toPlainText() == ""


def test_database_transfer_scope(win, app, pair, monkeypatch):
    from db import DB

    d, a, b = pair
    d.p.update(name="来源", id=uid())
    other = DB(dict(d.p, id=uid(), name="目标"))
    d.p.update(win.store.save(d.p))
    other.p.update(win.store.save(other.p))
    win.attach(d.p, d)
    win.attach(other.p, other)
    left, right = list(win.active.values())
    until(app, lambda: all(x.browser.names for x in [left, right]))
    source = left.browser.current if d.pg else a[0]
    left.open_table(b)

    def choose(title, fields, *args):
        assert title == "选择表"
        fields[0][1].setCurrentText(d.name(a))
        fields[1][1].setCurrentText(d.name(b))
        return True

    monkeypatch.setattr("tools_ui.form", choose)
    monkeypatch.setattr("main.confirm", lambda _: True)
    monkeypatch.setattr("tools_ui.ask", lambda _: "测试方案")
    monkeypatch.setattr("main.ask", lambda _: "目标")
    monkeypatch.setattr("main.form", lambda *args: True)
    target = "copy_" + uid()[:8]
    d.run("CREATE DATABASE " + d.q(target))
    monkeypatch.setattr(win, "secret", lambda p: ("", False))
    copy = a if d.pg else (target, a[1])
    for mode in range(3):
        expected = copy if mode == 0 else b
        if mode == 1:
            d.run("INSERT INTO " + d.name(b) + " SELECT * FROM " + d.name(a))
            d.run("UPDATE " + d.name(a) + " SET note='changed'")
        if mode == 2:
            d.run("ALTER TABLE " + d.name(a) + " ADD COLUMN extra INT")
        win.sync(left, mode, source)
        page = win.stack.currentWidget()
        destination = target if mode == 0 else source
        until(app, lambda: page.right.findText(destination) >= 0)
        page.right.setCurrentText(destination)
        if mode == 0:
            until(app, lambda: page.sql.left.session and page.sql.right.session)
            capture(win, d.p["kind"] + "选择数据库")
            page.action.click()
            wizard = page.wizard
            assert wizard.steps.currentIndex() == 1
            wizard.search.setText(a[0])
            wizard.select(True)
            assert set(page.pairs) == {(a, copy), (b, b if d.pg else (target, b[1]))}
            wizard.next.click()
            assert wizard.preview.rowCount() == 2 and not win.jobs
            wizard.steps.setCurrentIndex(1)
            wizard.select(False)
            wizard.search.setText(a[1])
            wizard.select(True)
            assert wizard.items[a].checkState(0) == Qt.Checked
            wizard.select(False)
            wizard.search.clear()
            wizard.tree.setCurrentItem(wizard.items[a])
            wizard.items[a].setCheckState(0, Qt.Checked)
            capture(win, d.p["kind"] + "选择表")
        elif d.pg:
            until(app, lambda: page.sql.left.session and page.sql.right.session)
            page.sql.left.tables.setCurrentText(d.name(a))
            page.sql.right.tables.setCurrentText(d.name(b))
        else:
            page.choose()
        until(app, lambda: page.pairs)
        assert page.pairs == [(a, expected)]
        page.save()
        page.reset_objects()
        page.load(win.store.get(page.area, "测试方案"))
        until(app, lambda: page.pairs)
        assert page.pairs == [(a, expected)]
        if mode == 0:
            wizard.next.click()
            assert wizard.steps.currentIndex() == 2 and wizard.preview.rowCount() == 1
            assert wizard.preview.item(0, 1).text().startswith(d.name(expected))
            assert "新建并写入" in wizard.preview.item(0, 1).text()
            capture(win, d.p["kind"] + "确认传输")
            assert not win.jobs
            wizard.begin.click()
        else:
            page.start()
        until(app, lambda: not win.jobs)
        if mode == 0:
            until(app, lambda: page.sql.right.session)
            assert page.sql.right.session.d.page(copy)[1] == d.page(a)[1]
            page.action.click()
            assert wizard.tree.columnCount() == 1 and wizard.policy.currentIndex() == 0
            wizard.items[a].setCheckState(0, Qt.Checked)
            wizard.policy.setCurrentIndex(1)
            wizard.next.click()
            assert not wizard.replace and "追加数据" in wizard.preview.item(0, 1).text()
            wizard.steps.setCurrentIndex(1)
            wizard.policy.setCurrentIndex(0)
            capture(win, d.p["kind"] + "重建选项")
            wizard.next.click()
            assert wizard.replace == {copy}
            capture(win, d.p["kind"] + "重建确认")
            target_db = page.sql.right.session.d
            target_db.run(
                "ALTER TABLE " + target_db.name(copy) + " ADD COLUMN old_value INT"
            )
            target_db.run("INSERT INTO " + target_db.name(copy) + " (id) VALUES (99)")
            monkeypatch.setattr("transfer_wizard.confirm", lambda _: False)
            wizard.begin.click()
            assert not win.jobs and len(target_db.page(copy)[1]) == 2
            monkeypatch.setattr("transfer_wizard.confirm", lambda _: True)
            wizard.begin.click()
            until(app, lambda: not win.jobs)
            assert target_db.page(copy) == d.page(a)
            until(app, lambda: page.sql.right.session)
        win.nav(5 + mode)
        app.processEvents()
        capture(win, page.title)
        assert len(page.records) == (2 if mode == 0 else 1)
        r = page.records[0]
        assert r["state"] == ("已执行" if mode == 2 else "已完成"), r
        if mode == 2:
            assert "ADD COLUMN" in r["sql"] and d.columns(a) == d.columns(b)
        else:
            assert r["counts"]["新增" if mode == 0 else "更新"] == 1
            if mode == 1:
                assert d.page(b)[1] == d.page(a)[1]


def test_tool_navigation(win, app):
    win.resize(1100, 720)
    for i, title in enumerate(workbench.TOOLS):
        win.nav(0)
        next(
            b for b in win.home.findChildren(QPushButton) if b.text().strip() == title
        ).click()
        app.processEvents()
        page = win.stack.currentWidget()
        assert page.title == title
        assert not page.action.isEnabled()
        assert page.db_link.isVisible()
        assert page.history.horizontalScrollBar().maximum() == 0
        assert win.width() == 1100


def test_redis_tools(win, app, red, monkeypatch):
    from db import DB

    red.p.update(id=uid(), name="源缓存")
    other = DB(dict(red.p, id=uid(), name="目标缓存", db="7"))
    win.attach(red.p, red)
    win.attach(other.p, other)

    def select_change(title, fields, *args):
        assert title == "差异预览"
        item = fields[-1][1].item(0, 0)
        if mode:
            assert item.checkState() == Qt.Unchecked
            item.setCheckState(Qt.Checked)
        return True

    monkeypatch.setattr("main.form", select_change)
    monkeypatch.setattr("main.ask", lambda _: "目标缓存")
    for mode in range(2):
        red.raw.set("jl:preview", str(mode))
        win.sync(mode=mode)
        page = win.stack.currentWidget()
        page.pattern.setText("jl:*")
        page.start()
        until(app, lambda: not win.jobs)
        assert other.raw.get("jl:preview") == str(mode).encode()
        assert page.records[0]["counts"]["更新" if mode else "新增"] == 1
    red.raw.set("jl:preview", "leave")
    monkeypatch.setattr("main.form", lambda *args: False)
    page.start()
    until(app, lambda: not win.jobs)
    assert page.records[0]["state"] == "仅预览"
    assert other.raw.get("jl:preview") == b"1"
    page.filters.setCurrentText("已完成")
    assert len(page.records) == 1
    page.search.setText("not-found")
    assert not page.records
    win.sync(mode=2)
    assert not win.stack.currentWidget().source.count()


def test_tool_batch_and_failure(win, app, pair, monkeypatch):
    from db import DB

    d, a, b = pair
    d.p.update(name="source", id=uid())
    other = DB(dict(d.p, id=uid(), name="target"))
    win.attach(d.p, d)
    win.attach(other.p, other)
    left, right = win.active.values()
    until(app, lambda: all(w.browser.names for w in (left, right)))
    monkeypatch.setattr("main.confirm", lambda _: True)
    errors = []
    monkeypatch.setattr("main.warn", errors.append)
    win.sync(left, 0, left.browser.current if d.pg else a[0])
    page = win.stack.currentWidget()
    until(
        app,
        lambda: page.left.currentText()
        and page.right.findText(page.left.currentText()) >= 0,
    )
    page.right.setCurrentText(page.left.currentText())
    until(app, lambda: page.sql.left.session and page.sql.right.session)
    page.pairs = [(a, a)]
    page.start(confirmed=True)
    until(app, lambda: not win.jobs)
    assert errors and page.records[0]["state"] == "失败"
    assert "同一对象" in page.records[0]["detail"]
    c = (a[0], "more")
    d.run(
        "CREATE TABLE "
        + d.name(c)
        + " (id INT PRIMARY KEY, amount DECIMAL(20,2), note VARCHAR(64))"
    )
    from transfer import Plan
    from transfer_progress import TransferDetails
    import threading

    blocked, release = threading.Event(), threading.Event()
    original = Plan.transfer

    def gated(plan, tick, progress):
        if plan.dst == c:
            blocked.set()
            assert release.wait(8)
        return original(plan, tick, progress)

    monkeypatch.setattr(Plan, "transfer", gated)
    page.pairs = [(a, b), (a, c)]
    page.start(confirmed=True)
    until(app, blocked.is_set)
    try:
        page.history.cellClicked.emit(0, 5)
        dialog = win.findChild(TransferDetails)
        assert dialog.isVisible() and dialog.bar.value() == 1
        assert d.name(a) in dialog.current.text() and "2 / 2" in dialog.current.text()
        assert dialog.stats[2].text() == "1"
        page.update_running()
        assert page.history.item(0, 2).text().startswith("2/2")
        capture(dialog, d.p["kind"] + "实时传输")
        dialog.close()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert win.jobs
        dialog = page.details(0)
        dialog.pause.click()
    finally:
        release.set()
    until(app, lambda: dialog.status.text() == "已暂停")
    dialog.pause.click()
    until(app, lambda: not win.jobs)
    until(app, lambda: dialog.status.text() == "已完成")
    assert dialog.bar.value() == 2 and dialog.stats[2].text() == "2"
    dialog.close()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    history = page.details(0)
    assert (
        history.log.toPlainText().count("表传输完成") == 2
        and not history.pause.isVisible()
    )
    history.close()
    assert page.records[0]["counts"]["新增"] == 2
    assert d.page(b)[1] == d.page(c)[1] == d.page(a)[1]


def test_recent_tunnel(win, app, monkeypatch):
    from types import SimpleNamespace

    store = win.store
    server = store.save(
        dict(
            id=uid(),
            name="主服务器",
            kind="SSH",
            host="192.0.2.101",
            port=22,
            user="demo",
            auth="密码",
        )
    )
    db = dict(
        id=uid(),
        name="本地",
        kind="MySQL",
        host="127.0.0.1",
        port=3306,
        user="demo",
        db="",
    )
    direct = store.save(db)
    remote = store.save(dict(db, id=uid(), name="业务数据库", tunnel=server["id"]))
    for p in (server, direct, remote):
        store.recent(p["id"])
    win.resize(1100, 720)
    win.redraw()
    app.processEvents()
    capture(win, "最近连接隧道")
    assert win.recent.horizontalScrollBar().maximum() == 0
    assert (
        win.recent.item(0, 2).text() == win.recent.item(1, 2).text() == "127.0.0.1:3306"
    )
    assert win.recent.item(0, 3).text() == "SSH 隧道  ·  192.0.2.101"
    assert win.recent.item(1, 3).text() == "直连"
    win.filter.setCurrentIndex(2)
    win.search.setText("192.0.2.101")
    assert win.recent_ids == [remote["id"]]
    opened = []
    monkeypatch.setattr(win, "open_profile", opened.append)
    win.recent.cellClicked.emit(0, 6)
    assert opened == [remote["id"]]
    win.nav(2)
    capture(win, "数据库隧道信息")
    table, search, ids = win.lists[2]
    assert (
        table.item(ids.index(remote["id"]), 4).text()
        == "SSH 隧道 · 主服务器\n192.0.2.101:22"
    )
    assert table.item(ids.index(direct["id"]), 4).text() == "直连"
    for key in ("主服务器", "192.0.2.101"):
        search.setText(key)
        assert win.lists[2][2] == [remote["id"]]
    win.nav(5)
    tool = win.stack.currentWidget()
    tool.source.setCurrentText(remote["name"])
    tool.target.setCurrentText(direct["name"])
    assert "主服务器 · 192.0.2.101:22" in tool.routes[0].text()
    assert tool.routes[1].text() == "MySQL  ·  直连  →  127.0.0.1:3306"
    transport = SimpleNamespace(getpeername=lambda: ("192.0.2.200", 22))
    session = SimpleNamespace(p=remote, d=SimpleNamespace(ssh=transport))
    assert workbench.connection_method(remote, store.profiles, session).endswith(
        "192.0.2.200"
    )


def test_tunnel_picker_create(win, app):
    w = Profile(win, False)
    w.show()
    w.pages.setCurrentIndex(4)

    def enter():
        ssh = app.activeModalWidget()
        ssh.name.setText("主服务器")
        ssh.host.setText("192.0.2.101")
        ssh.user.setText("demo")
        ssh.go("save")

    QTimer.singleShot(30, enter)
    w.new_server()
    assert w.tunnel.currentData() in win.store.profiles
    assert "192.0.2.101" in w.route.text()
    w.tunnel.showPopup()
    app.processEvents()
    view = w.tunnel.view()
    capture(view.window(), "SSH隧道下拉")
    assert view.verticalScrollBar().maximum() == 0
    assert view.visualRect(view.model().index(1, 0)).bottom() < view.viewport().height()
    w.tunnel.hidePopup()
    capture(w, "SSH隧道设置")
    w.reject()


def test_tunnel_mysql_auth(win, localhost, app, monkeypatch):
    if not os.getenv("JL_MY"):
        pytest.skip("需要临时 MySQL")
    p, win.store = localhost
    server = win.store.save(
        dict(p, id=uid(), kind="SSH", name="测试服务器", auth="密码")
    )
    monkeypatch.setattr(win, "secret", lambda ssh: (" space ", False))
    errors = []
    monkeypatch.setattr("main.warn", lambda e: errors.append(str(e)))
    profile = Profile(win, False)
    profile.show()
    profile.name.setText("测试库")
    profile.port.setText(os.environ["JL_MY"])
    profile.user.setText("jl_missing_user")
    profile.password.setText("demo")
    profile.tunnel.setCurrentIndex(profile.tunnel.findData(server["id"]))
    profile.go("test")
    until(app, profile.isEnabled)
    assert (
        len(errors) == 1 and "1045" in errors[0] and "SSH 隧道已建立" in errors[0]
    ), errors
    profile.user.setText("root")
    profile.password.clear()
    profile.go("test")
    until(app, profile.isEnabled)
    assert "SSH 隧道及数据库连接成功" in profile.info.text()
    profile.reject()


@pytest.mark.parametrize("i", [1, 2])
def test_row_buttons(win, app, monkeypatch, i):
    kind = "SSH" if i == 1 else "MySQL"
    for name in ("选中行", "另一行"):
        win.store.save(
            dict(
                id=uid(),
                name=name,
                kind=kind,
                host="127.0.0.1",
                port=PORTS[kind],
                auth="密码",
                user="demo",
                db="",
            )
        )
    win.resize(1100, 720)
    win.nav(i)
    app.processEvents()
    t, search, ids = win.lists[i]
    capture(win, "服务器行操作" if i == 1 else "数据库行操作")
    assert t.horizontalScrollBar().maximum() == 0
    t.selectRow(0)
    calls = []
    for name in ("profile", "copy", "remove", "open_profile"):
        monkeypatch.setattr(win, name, lambda *args: calls.append(args[-1]))
    buttons = {
        b.text(): b
        for b in t.cellWidget(1, t.columnCount() - 1).findChildren(QPushButton)
    }
    assert not buttons["关闭连接"].isEnabled()
    for name in ("编辑", "复制", "打开", "删除"):
        buttons[name].click()
    assert calls == [ids[1]] * 4


def test_row_disconnect(win, app, red, monkeypatch):
    from db import DB

    profile = win.store.save(dict(red.p, id=uid(), name="缓存"))
    for d in (red, DB(profile)):
        win.attach(profile, d)
    win.tabs[2].setCurrentIndex(0)
    t = win.lists[2][0]
    close = next(
        x
        for x in t.cellWidget(0, t.columnCount() - 1).findChildren(QPushButton)
        if x.text() == "关闭连接"
    )
    assert close.isEnabled()
    monkeypatch.setattr("main.confirm", lambda _: False)
    close.click()
    assert len(win.active) == 2
    monkeypatch.setattr("main.confirm", lambda _: True)
    close.click()
    assert (
        not win.active
        and win.tabs[2].count() == 1
        and profile["id"] in win.store.profiles
    )


def test_design_table(win, app, pair, monkeypatch):
    from table_design import TableDesign

    d, src, dst = pair
    d.p.update(id=uid(), name="测试库")
    win.attach(d.p, d)
    pane = next(iter(win.active.values()))
    browser = pane.browser
    until(app, lambda: browser.names)
    db = browser.current if d.pg else src[0]
    browser.browse(db)
    until(app, lambda: src in browser.targets)
    grid = browser.grid
    assert grid.horizontalHeaderItem(grid.columnCount() - 1).text() == "注释"
    calls = []
    with monkeypatch.context() as m:
        m.setattr(pane, "design_table", lambda obj: calls.append(obj))
        tree = pane.tree
        folder = browser.nodes[db].child(0)
        folder.setExpanded(True)
        node = next(
            folder.child(i)
            for i in range(folder.childCount())
            if folder.child(i).data(0, Qt.UserRole) == src
        )
        tree.scrollToItem(node)
        app.processEvents()
        for view, item in [
            (tree, node),
            (grid, grid.item(browser.targets.index(dst), 0)),
        ]:
            view.scrollToItem(item)
            app.processEvents()
            view.customContextMenuRequested.emit(view.visualItemRect(item).center())
            menu = app.activePopupWidget()
            assert isinstance(menu, QMenu)
            action = next(a for a in menu.actions() if a.text() == "设计表")
            action.trigger()
            menu.close()
        assert calls == [src, dst]
    page = pane.design_table(src)
    until(app, lambda: not page.busy)
    assert isinstance(page, TableDesign) and not page.isWindow()
    assert pane.tabs.currentWidget() == page and pane.design_table(src) is page
    assert (
        page.fields.item(1, 2).text() == "20" and page.fields.item(1, 3).text() == "2"
    )
    assert page.fields.item(0, 6).text() == "PK 1"
    for i, t in page.extra.items():
        page.pages.setCurrentIndex(i)
        until(app, lambda: t.columnCount() > 0)
        assert t.horizontalHeaderItem(0).text() != "读取失败"
    page.pages.setCurrentIndex(0)
    page.fields.item(2, 0).setText("remarks")
    page.add_field()
    from PySide6.QtTest import QTest

    field_editor = page.fields.viewport().findChild(QLineEdit)
    assert field_editor is not None
    QTest.keyClicks(field_editor, "extra")
    QTest.keyClick(field_editor, Qt.Key_Return)
    app.processEvents()
    kind = page.fields.cellWidget(3, 1)
    kind.setCurrentText("DECIMAL")
    app.processEvents()
    assert page.fields.item(3, 2).text() == "18"
    assert page.fields.item(3, 3).text() == "2"
    kind.showPopup()
    app.processEvents()
    assert kind.view().viewport().width() >= kind.view().sizeHintForColumn(0)
    capture(kind.view().window(), "设计表类型选择")
    kind.hidePopup()
    assert page.fields.item(3, 0).text() == "extra"
    capture(win, "设计表")
    page.pages.setCurrentIndex(6)
    comment = "订单明细 '100%' 中文"
    page.comment.setPlainText(comment)
    page.preview()
    assert (
        "DECIMAL(18,2)" in page.sql.toPlainText()
        and "RENAME COLUMN" in page.sql.toPlainText()
    )
    assert len(d.columns(src)) == 3
    capture(win, "设计表预览")
    right_close(pane.tabs, pane.tabs.indexOf(page)).click()
    assert page.discard.isVisible()
    page.apply()
    until(app, lambda: not page.busy)
    assert not page.dirty, page.note.text()
    until(app, lambda: src in browser.targets)
    assert pane.tabs.currentWidget() == page
    assert (
        grid.item(browser.targets.index(src), grid.columnCount() - 1).text() == comment
    )
    assert [r[0] for r in d.columns(src)] == ["id", "amount", "remarks", "extra"]
    assert d.page(src)[1][0][2] == "中文"
    right_close(pane.tabs, pane.tabs.indexOf(page)).click()
    assert pane.tabs.indexOf(page) < 0
    other = pane.design_table(dst)
    until(app, lambda: not other.busy)
    other.add_field()
    other.preview()
    assert not other.apply_button.isEnabled()
    other.reset()
    assert other.fields.rowCount() == 3
    other.fields.item(0, 0).setText("discard_me")
    pane.close_tab(pane.tabs.indexOf(other))
    other.discard.click()
    assert pane.tabs.indexOf(other) < 0 and d.columns(dst)[0][0] == "id"
    pane.tabs.setCurrentWidget(browser.page)
    capture(win, "表注释")


def test_tab_close_after_neighbor_removed(win, app, pair, monkeypatch):
    from PySide6.QtTest import QTest

    d, src, _ = pair
    d.p.update(name="测试连接", id=uid())
    win.attach(d.p, d)
    pane = next(iter(win.active.values()))
    until(
        app, lambda: pane.browser.names and "正在读取" not in pane.browser.note.text()
    )
    page = pane.open_table(src)
    until(app, lambda: bool(page.rows))
    pane.query("SELECT 1")
    sheet = pane.tabs.currentWidget()
    sheet.script.document().setModified(True)
    design = pane.design_table(src)
    until(app, lambda: not design.busy)
    app.processEvents()
    tabs = pane.tabs
    capture(tabs.tabBar(), "右侧关闭按钮")
    query_x = right_close(tabs, 2)
    design_x = right_close(tabs, 3)
    monkeypatch.setattr("database_ui.confirm", lambda _: False)
    QTest.mouseClick(query_x, Qt.LeftButton)
    assert tabs.count() == 4 and tabs.currentWidget() == design
    monkeypatch.setattr("database_ui.confirm", lambda _: True)
    QTest.mouseClick(query_x, Qt.LeftButton)
    assert tabs.indexOf(design) == 2 and tabs.currentWidget() == design
    assert right_close(tabs, 2) == design_x
    QTest.mouseClick(design_x, Qt.LeftButton)
    assert tabs.count() == 2 and tabs.isTabVisible(0) and tabs.widget(1) == page


def test_local_secret_restart_and_binding(win):
    s = win.store
    ssh = s.save(
        dict(id=uid(), name="ssh", kind="SSH", host="example", port=22, user="u")
    )
    db = s.save(
        dict(
            id=uid(),
            name="db",
            kind="MySQL",
            host="localhost",
            port=3306,
            user="u",
            tunnel=ssh["id"],
        )
    )
    for p in (ssh, db):
        win.update_secret(p, "private-" + p["name"] + "！ ")
    assert s.key_path.stat().st_mode & 0o077 == 0
    assert b"private-" not in (s.key_path.parent / "config.db").read_bytes()
    assert "private-" not in str(s.export()) and s.get("secrets", db["id"]) not in str(
        s.export()
    )
    win.store = Store(s.key_path.parent)
    assert win.secret(ssh) == ("private-ssh！ ", False)
    assert win.secret(db) == ("private-db！ ", False)
    assert win.saved_secret(dict(db, host="other")) is None
    token = s.get("secrets", db["id"])
    s.put("secrets", db["id"], s.get("secrets", ssh["id"]))
    assert win.saved_secret(db) is None
    s.put("secrets", db["id"], token)
    s.save(dict(ssh, host="changed"))
    assert win.saved_secret(db) is None
    s.forget(db["id"])
    assert not s.get("secrets", db["id"])


def test_legacy_secret(win, app):
    s = win.store
    p = s.save(
        dict(id=uid(), name="demo", kind="SSH", host="example", port=22, user="u")
    )
    s.put("vault", p["id"], True)
    assert win.saved_secret(p) is None and not s.key_path.exists()

    def enter():
        dlg = app.activeModalWidget()
        dlg.findChild(QLineEdit).setText("demo-pass")
        dlg.accept()

    QTimer.singleShot(10, enter)
    assert win.secret(p) == ("demo-pass", True)
    win.update_secret(p, "demo-pass")
    assert not s.get("vault", p["id"])
    assert win.saved_secret(p) == "demo-pass"
    win.update_secret(p, "changed")
    assert win.saved_secret(p) == "changed"
    s.key_path.unlink()
    assert win.saved_secret(p) is None and not s.key_path.exists()


def test_exit_connected_without_prompt(win):
    from unittest.mock import Mock

    pane = Mock(spec=["shutdown"], pending_writes=0, editors={})
    win.active["connected"] = pane
    assert win.close()
    pane.shutdown.assert_called_once()
    win.active.clear()


@pytest.mark.parametrize("mode", [None, 0, 1, 2])
def test_exit_during_job(win, app, monkeypatch, mode):
    from tool_run import ToolRun

    prompts = []

    def answer(message):
        prompts.append(message)
        return len(prompts) > 1

    monkeypatch.setattr("main.confirm", answer)

    def run(tick):
        for i in range(300):
            time.sleep(0.01)
            tick(str(i))

    journal = None if mode is None else ToolRun(win, mode, "demo", "route", "objects")
    win.job("example", run, journal=journal)
    win.pause()
    until(app, lambda: win.store.jobs()[0][2] == "暂停")
    if mode in (1, 2):
        assert not win.close()
        assert win.isVisible() and win.scheduleclock.isActive()
        assert not win.exiting and not next(iter(win.jobs.values()))["cancel"]
    win.close()
    until(app, lambda: not win.isVisible())
    assert len(prompts) == (2 if mode in (1, 2) else 0)
    assert win.store.jobs()[0][2] == "已取消"
    assert not win.jobs and not win.scheduleclock.isActive()


def test_sftp_panel(localhost, win, app, tmp_path):
    from PySide6.QtTest import QTest
    from PySide6.QtCore import QPoint

    p, s = localhost
    p.update(id=uid(), kind="SSH", name="测试主机", monitor=False)
    for directory in (
        "etc",
        "home",
        "opt",
        "root/.cache",
        "root/.config",
        "root/.ssh",
        "usr",
        "var",
    ):
        (tmp_path / directory).mkdir(parents=True)
    (tmp_path / "root/.bash_history").write_bytes(b"a" * 14643)
    (tmp_path / "root/.bash_profile").write_text("demo")
    (tmp_path / "root/.bashrc").write_text("test file")
    win.attach(p, connect_ssh(p, " space ", s))
    w = next(iter(win.active.values()))
    panel = w.browser
    until(app, lambda: w.cwd == "/" and "/root" in panel.nodes)
    panel.tree.itemClicked.emit(panel.nodes["/root"], 0)
    until(app, lambda: w.cwd == "/root")
    assert panel.history[:2] == ["/root", "/"]
    assert panel.tree.currentItem() == panel.nodes["/root"]
    assert w.files.item(0, 1).text() == ""
    assert w.files.item(3, 1).text() == "14.3 KB"
    assert "/" in w.files.item(3, 5).text()
    app.processEvents()
    for widget, color in (
        (w.files.viewport(), "#ffffff"),
        (panel.tree.viewport(), "#ffffff"),
        (panel.path, "#ffffff"),
        (w.files.horizontalHeader().viewport(), "#f6f6fc"),
    ):
        shot = widget.grab().toImage()
        y = shot.height() // 2
        if widget is panel.tree.viewport():
            # The selected directory can intersect the midpoint after a resize.
            selected = panel.tree.visualItemRect(panel.tree.currentItem())
            assert (
                shot.pixelColor(shot.width() - 12, selected.center().y()).name()
                == "#f0e8ff"
            )
            if selected.top() <= y <= selected.bottom():
                y = selected.bottom() + 5
        assert shot.pixelColor(shot.width() - 12, y).name() == color, widget
    capture(panel, "SSH文件浏览")
    w.files.selectRow(3)
    header = w.files.horizontalHeader()
    QTest.mouseClick(
        header.viewport(),
        Qt.LeftButton,
        pos=QPoint(header.sectionViewportPosition(1) + 15, 10),
    )
    assert w.files.item(3, 0).text() == ".bash_profile"
    assert w.selected()[0] == "/root/.bash_history"
    w.files.selectRow(0)
    w.fileopen()
    until(app, lambda: w.cwd == "/root/.cache")
    assert panel.tree.currentItem() == panel.nodes["/root/.cache"]
    assert w.files.rowCount() == 0


def test_redis_logical_databases(win, app, red, monkeypatch):
    red.p.update(id=uid(), name="本地 Redis")
    clients = {n: red.redis_at(n).raw for n in (0, 2, 10)}
    key = b"demo:region"
    for n, client in clients.items():
        client.set(key, f"region-{n}")
    try:
        win.attach(red.p, red)
        w = next(iter(win.active.values()))
        until(app, lambda: w.redis_nodes.get(0) and key in w.loaded)
        expected = sorted(int(k[2:]) for k in red.raw.info("keyspace"))
        assert list(w.redis_nodes) == expected
        for n in (10, 2):
            w.tree.itemClicked.emit(w.redis_nodes[n], 0)
            until(app, lambda: key in w.loaded)
            node = w.redis_nodes[n]
            w.open(
                next(
                    node.child(i)
                    for i in range(node.childCount())
                    if node.child(i).data(0, Qt.UserRole) == key
                )
            )
            detail = w.tabs.currentWidget()
            until(app, lambda: detail.kind == "string")
            assert detail.text.toPlainText() == f"region-{n}"
        capture(win, "Redis逻辑库")
        w.query()
        assert w.tabs.currentWidget().database == "db2"
        w.d.command("SET demo:region changed")
        assert clients[2].get(key) == b"changed" and clients[0].get(key) == b"region-0"
        w.search.setText("demo:*")
        w.reload()
        until(app, lambda: w.loaded_node is not None and key in w.loaded)
        assert w.loaded == {key} and w.d.redis_index == 2
        clients[10].delete(key)
        w.reload()
        until(app, lambda: w.loaded_node is not None)
        assert list(w.redis_nodes) == sorted(
            int(k[2:]) for k in red.raw.info("keyspace")
        )
        from redis.exceptions import ResponseError

        def denied(*args):
            raise ResponseError("NOPERM")

        monkeypatch.setattr(w.d.raw, "info", denied)
        w.reload()
        until(app, lambda: w.loaded_node is not None and key in w.loaded)
        assert list(w.redis_nodes) == [2]
    finally:
        for client in clients.values():
            client.delete(key)


def test_redis_empty_default(win, app, red):
    red.p.update(id=uid(), name="Redis")
    # Prefer db0 on a clean server. Other integration tests may already have populated it.
    used = red.redis_databases()
    empty = next(i for i in range(15) if i not in used)
    initial = red.redis_at(empty)
    remote = red.redis_at(15)
    remote.raw.set("only:remote", "sample")
    try:
        win.attach(initial.p, initial)
        w = next(iter(win.active.values()))
        until(app, lambda: 15 in w.redis_nodes)
        assert empty not in w.redis_nodes
        assert list(w.redis_nodes) == sorted([*used, 15])
        w.redis_nodes[15].setExpanded(True)
        until(app, lambda: b"only:remote" in w.loaded)
        assert w.d.redis_index == 15
        remote.raw.delete("only:remote")
        w.reload()
        until(app, lambda: "为空" in w.msg.text() or "暂无非空" in w.msg.text())
        assert 15 not in w.redis_nodes and w.t.rowCount() == 0
    finally:
        remote.raw.delete("only:remote")


def test_redis_details(red, win, app, monkeypatch):
    import json
    from redis_detail import write_member

    monkeypatch.setattr("redis_detail.confirm", lambda message: True)
    red.p.update(id=uid(), name="本地 Redis")
    red = red.redis_at(11)
    r = red.raw
    key = b"orders:pending"
    doc = b"settings:store"
    profile = {
        "name": "北区门店",
        "region": "华北",
        "enabled": True,
        "currency": "CNY",
        "shipping": {"free_above": 199, "delivery_days": [1, 3, 5], "enabled": True},
        "channels": ["web", "mobile", "store"],
        "limits": {"per_user": 5, "per_order": 10},
        "version": 12,
        "note": None,
    }
    raw = json.dumps(profile, ensure_ascii=False)
    r.set(doc, raw, ex=900)
    r.rpush(
        key,
        *(
            json.dumps(
                dict(
                    order_id=88000 + i,
                    channel=["web", "mobile", "store"][i % 3],
                    amount=20 + i * 5,
                    status="pending",
                )
            )
            for i in range(24)
        ),
    )
    r.set("message:welcome", "新用户 · 欢迎加入！")
    r.set("message:long", "abc" * 1200)
    win.attach(red.p, red)
    w = next(iter(win.active.values()))
    until(app, lambda: doc in w.loaded)

    def open_key(k):
        node = w.loaded_node
        item = next(
            node.child(i)
            for i in range(node.childCount())
            if node.child(i).data(0, Qt.UserRole) == k
        )
        w.tree.setCurrentItem(item)
        tab = w.open(item)
        until(app, lambda: tab.kind is not None)
        return tab

    detail = open_key(doc)
    assert detail.format.currentIndex() == 1 and detail.tree.topLevelItemCount() == 1
    capture(win, "字符串详情")
    detail.fold.click()
    assert not detail.tree.topLevelItem(0).isExpanded()
    detail.format.setCurrentIndex(0)
    assert detail.text.toPlainText() == raw
    detail.text.selectAll()
    detail.text.insertPlainText("updated")
    detail.save.click()
    until(app, lambda: detail.stack.isEnabled())
    assert r.get(doc) == b"updated" and 0 < r.ttl(doc) <= 900
    detail.ttl.setText("120")
    detail.change_ttl()
    until(app, lambda: w.isEnabled())
    assert 0 < r.ttl(doc) <= 120
    long = open_key(b"message:long")
    assert (
        len(long.text.toPlainText()) == 3600
        and long.text.lineWrapMode() == QPlainTextEdit.WidgetWidth
    )
    w.close_tab(w.tabs.indexOf(long))
    listing = open_key(key)
    capture(win, "列表详情")
    listing.sort_page(0)
    listing.sort_page(0)
    assert listing.rows[0][0] == 23
    listing.sort_page(0)
    listing.filter.setText("88001")
    assert listing.grid.isRowHidden(0) and not listing.grid.isRowHidden(1)
    listing.open_row(1, True)
    listing.text.selectAll()
    listing.text.insertPlainText("manual")
    listing.save.click()
    until(app, lambda: listing.stack.isEnabled())
    assert r.lindex(key, 1) == b"manual"
    listing.delete_row(1)
    until(app, lambda: listing.stack.isEnabled())
    assert r.llen(key) == 23 and b"88002" in r.lindex(key, 1)
    listing.add.click()
    listing.text.insertPlainText("last")
    listing.save.click()
    until(app, lambda: listing.stack.isEnabled())
    assert r.lindex(key, -1) == b"last"
    r.lset(key, 1, "external")
    with pytest.raises(ValueError, match="数据已变化"):
        write_member(red, key, "list", listing.rows[1], "conflict")
    listing.name.setText("orders:renamed")
    listing.rename.click()
    until(app, lambda: w.isEnabled())
    assert r.exists("orders:renamed") and not r.exists(key)
    listing.remove.click()
    until(app, lambda: w.isEnabled())
    assert not r.exists("orders:renamed")
    until(app, lambda: doc in w.loaded)
    r.delete(doc, "message:long", "message:welcome")


def test_redis_member_types(red):
    from redis_detail import write_member

    for kind in ("hash", "set", "zset", "stream"):
        key = "test:members:" + kind
        r = red.raw
        if kind == "hash":
            r.hset(key, "field", "value")
        elif kind == "set":
            r.sadd(key, "one")
        elif kind == "zset":
            r.zadd(key, {"member": 2})
        else:
            r.xadd(key, {"a": "x"})
        old = red.redis_value(key)[2][0]
        if kind != "stream":
            write_member(red, key, kind, old, "3")
            old = red.redis_value(key)[2][0]
            assert b"3" in old or 3.0 in old
        write_member(red, key, kind, old)
        assert not r.exists(key) or not red.redis_value(key)[2]
        r.delete(key)
    key = "demo:duplicates"
    red.raw.rpush(key, "a", "b", "a")
    write_member(red, key, "list", (2, b"a"))
    assert red.raw.lrange(key, 0, -1) == [b"a", b"b"]
    red.raw.delete(key)
    red.p["readonly"] = True
    with pytest.raises(ValueError, match="只读"):
        write_member(red, "denied", "list", None, "value")


def test_redis_bulk_close(win, app, red, monkeypatch):
    red.p.update(id=uid(), name="本地 Redis")
    keys = [b"test:tab:1", b"test:tab:2", b"test:tab:3"]
    red.raw.mset({key: "example" for key in keys})
    win.attach(red.p, red)
    w = next(iter(win.active.values()))
    tabs = w.tabs
    fixed = tabs.widget(0)
    a, b, c = [w.open_redis_key(k) for k in keys]
    until(app, lambda: all(t.kind for t in (a, b, c)))
    w.query()
    console = tabs.currentWidget()

    def choose(title, anchor=None):
        if anchor is None:
            w.batch_close.click()
        else:
            bar = tabs.tabBar()
            bar.customContextMenuRequested.emit(
                bar.tabRect(tabs.indexOf(anchor)).center()
            )
        menu = app.activePopupWidget()
        action = next(x for x in menu.actions() if x.text().startswith(title))
        assert action.isEnabled()
        action.trigger()
        menu.close()
        app.processEvents()

    choose("关闭左侧标签", b)
    assert tabs.count() == 4 and tabs.widget(1) == b
    choose("关闭右侧标签", c)
    assert tabs.count() == 3 and tabs.widget(2) == c
    w.query()
    console = tabs.currentWidget()
    b.text.insertPlainText("draft")
    console.script.insertPlainText("PING")
    prompts = []
    monkeypatch.setattr(
        "database_ui.confirm", lambda message: prompts.append(message) or False
    )
    choose("关闭全部标签")
    assert tabs.count() == 4 and len(prompts) == 1 and "其中 2 个" in prompts[0]
    monkeypatch.setattr(
        "database_ui.confirm", lambda message: prompts.append(message) or True
    )
    choose("关闭全部键标签")
    assert tabs.count() == 2 and tabs.widget(1) == console and len(prompts) == 2
    w.query()
    choose("关闭其他标签", console)
    assert tabs.count() == 2 and tabs.widget(1) == console and len(prompts) == 2
    choose("关闭全部标签")
    assert tabs.count() == 1 and tabs.currentWidget() == fixed and len(prompts) == 3
    assert red.raw.mget(keys) == [b"example"] * 3
    red.raw.delete(*keys)


def test_multi_table_workspace(win, app, pair, monkeypatch):
    d, a, b = pair
    d.p.update(id=uid(), name="测试数据库")
    win.attach(d.p, d)
    w = next(iter(win.active.values()))
    tabs = w.tabs
    browser = w.browser
    until(app, lambda: browser.names and "正在读取" not in browser.note.text())
    name = browser.current if d.pg else a[0]
    browser.browse(name)
    until(app, lambda: a in browser.targets and b in browser.targets)
    group = browser.nodes[name].child(0)
    group.setExpanded(True)

    def open_node(obj):
        item = next(
            group.child(i)
            for i in range(group.childCount())
            if group.child(i).data(0, Qt.UserRole) == obj
        )
        w.tree.setCurrentItem(item)
        w.tree.itemDoubleClicked.emit(item, 0)
        return tabs.currentWidget()

    first = open_node(a)
    second = open_node(b)
    assert first is not second and tabs.count() == 3
    until(app, lambda: first.rows and second.cols)
    assert open_node(a) == first and tabs.count() == 3
    first.table_bar.buttons["filter"].click()
    first.find_col.setCurrentText("note")
    first.find_text.setText("中文")
    first.apply_filter()
    until(app, lambda: first.rows)
    assert open_node(b) == second and not second.where
    assert open_node(a) == first and first.where and first.find_text.text() == "中文"
    assert right_close(tabs, 1).isVisible() and right_close(tabs, 2).isVisible()
    if not d.pg:
        capture(win, "MySQL多表标签")
    w.new_query.click()
    query = tabs.currentWidget()
    assert query.database == name
    query.script.insertPlainText("SELECT 1")
    first.pending.append((a, None, {}))
    messages = []
    monkeypatch.setattr(
        "database_ui.confirm", lambda message: messages.append(message) or False
    )
    w.batch_close.click()
    menu = app.activePopupWidget()
    next(
        action for action in menu.actions() if action.text().startswith("关闭全部标签")
    ).trigger()
    menu.close()
    assert tabs.count() == 4 and len(messages) == 1 and "其中 2 个" in messages[0]
    monkeypatch.setattr("database_ui.confirm", lambda message: True)
    bar = tabs.tabBar()
    bar.customContextMenuRequested.emit(bar.tabRect(1).center())
    menu = app.activePopupWidget()
    next(
        action
        for action in menu.actions()
        if action.text().startswith("关闭全部表标签")
    ).trigger()
    menu.close()
    assert not w.tables and tabs.count() == 2 and tabs.currentWidget() == query
    right_close(tabs, 1).click()
    assert tabs.currentWidget() == browser.page and tabs.count() == 1


def test_brand_and_existing_data(win, tmp_path, monkeypatch):
    assert APP == "帆搭运维" and win.windowTitle() == "帆搭 · 运维"
    monkeypatch.delenv("JL_HOME", raising=False)
    current = tmp_path / STORAGE_NAME
    assert data_root(current) == current
    legacy = tmp_path / "极链服务管理"
    old = Store(legacy)
    profile = old.save(
        dict(id=uid(), name="demo", kind="SSH", host="example", port=22, user="u")
    )
    old.set_secret(profile, "demo-secret")
    old.db.close()
    existing = Store(data_root(current))
    assert existing.read_secret(existing.profiles[profile["id"]]) == "demo-secret"
    existing.db.close()
    assert not current.exists()
    Store(current).db.close()
    assert data_root(current) == current
    monkeypatch.setenv("JL_HOME", str(tmp_path / "custom"))
    assert data_root(current) == tmp_path / "custom"


def test_fanda_controls(win, app):
    assert appearance.theme == "light" and win.language.currentData() == "zh-CN"
    assert win.theme_button.x() < win.settings_button.x() < win.language.x()
    assert [win.language.itemText(i) for i in range(2)] == ["简体中文", "English"]
    assert [w for w in win.head.findChildren(QLabel) if w.text().strip()] == [
        win.live_count
    ]
    win.search.setText("编辑")
    win.search.setCursorPosition(1)
    win.filter.setCurrentIndex(2)
    win.theme_button.click()
    win.language.setCurrentIndex(1)
    app.processEvents()
    assert win.brand.accessibleName() == "Fanda Ops" and not win.brand.pixmap().isNull()
    assert win.windowTitle() == "Fanda Ops"
    assert win.theme_button.toolTip() == "Switch to Light"
    assert win.filter.tabText(2) == "Databases"
    assert win.search.text() == "编辑" and win.search.cursorPosition() == 1
    assert win.filter.currentIndex() == 2
    assert win.store.prefs["theme"] == "dark" and win.store.prefs["language"] == "en-US"
    win.settings_button.click()
    assert win.theme_choice.currentText() == "Dark"
    win.theme_choice.setCurrentIndex(0)
    assert appearance.theme == "light" and win.language.currentIndex() == 1
    win.resize(1100, 720)
    win.nav(0)
    app.processEvents()
    assert win.width() == 1100
    win.language.setCurrentIndex(0)
    assert win.windowTitle() == "帆搭 · 运维"


def test_fanda_restart_and_restore(win, app):
    store = win.store
    store.put("prefs", "theme", "dark")
    store.put("prefs", "language", "en-US")
    other = Main(Store(store.key_path.parent))
    try:
        assert other.language.currentData() == "en-US"
        assert other.theme_button.toolTip() == "Switch to Light"
        other.store.restore(
            {
                "version": 1,
                "profiles": [],
                "prefs": {"theme": "system", "language": "invalid"},
            }
        )
        assert other.store.prefs["theme"] == "dark"
        assert other.store.prefs["language"] == "en-US"
        other.store.put("prefs", "theme", "auto")
        other.store.put("prefs", "language", None)
        other.apply_preferences()
        assert appearance.theme == "light" and other.language.currentIndex() == 0
    finally:
        other.close()
        other.deleteLater()


def test_fanda_query_switch(win, app, pair, monkeypatch):
    d, a, _ = pair
    d.p.update(name="编辑", id=uid())
    win.attach(win.store.save(d.p), d)
    pane = next(iter(win.active.values()))
    until(app, lambda: bool(pane.browser.names))
    page = pane.open_table(a)
    until(app, lambda: bool(page.rows))
    pane.query("SELECT 1")
    query = pane.tabs.currentWidget()
    query.tools.buttons["run"].click()
    until(app, lambda: query.results.rowCount() == 1)
    query.script.insertPlainText("-- 草稿\n")
    before = (
        query.script.toPlainText(),
        query.script.textCursor().position(),
        query.results.values,
    )
    for k in ("dial", "sync", "attach"):
        monkeypatch.setattr(win, k, lambda *args: pytest.fail("unexpected operation"))
    win.workspace.fold.click()
    win.resize(1100, 720)
    app.processEvents()
    win.workspace.fold.click()
    win.workspace.dismiss()
    win.theme_button.click()
    win.language.setCurrentIndex(1)
    app.processEvents()
    assert pane.tabs.currentWidget() is query
    assert (
        page.find_mode.currentData() == "包含"
        and page.find_mode.currentText() == "Contains"
    )
    assert pane.p["name"] == "编辑"
    assert pane.tabs.tabText(0) == "Objects"
    pane.browser.last = None
    pane.browser.browse(pane.browser.current if d.pg else a[0], focus=False)
    until(app, lambda: a in pane.browser.targets)
    assert pane.tabs.currentWidget() is query
    assert pane.tabs.tabText(pane.tabs.currentIndex()).startswith("SQL query")
    assert win.recent.item(0, 0).text() == "编辑"
    assert query.script.document().isUndoAvailable()
    assert before == (
        query.script.toPlainText(),
        query.script.textCursor().position(),
        query.results.values,
    )
    win.language.setCurrentIndex(0)
    win.theme_button.click()
    assert before == (
        query.script.toPlainText(),
        query.script.textCursor().position(),
        query.results.values,
    )


def test_translation_resources():
    import string

    assert i18n.zh.keys() == i18n.en.keys()

    def fields(s):
        return sorted(name for _, name, _, _ in string.Formatter().parse(s) if name)

    for key, text in i18n.zh.items():
        assert fields(text) == fields(i18n.en[key]), key
    for theme in ("light", "dark"):
        assert len(appearance.THEMES[theme]) == 14
        assert appearance.THEMES[theme]["primary"] == "#853AFF"


def test_sidebar_and_header(win, app):
    from PySide6.QtTest import QTest

    ws = win.workspace
    assert ws.rail.width() == 68 and ws.fold.toolTip() == "展开侧栏"
    assert all(not b.text() and b.toolTip() for b in win.rail)
    ws.fold.click()
    app.processEvents()
    assert ws.rail.width() == 216
    assert [b.text().strip() for b in win.rail] == [
        "工作台",
        "服务器管理",
        "数据库管理",
        "数据工具",
        "任务中心",
    ]
    assert win.live_count.x() < win.theme_button.x()
    win.search.setText("未保存")
    ws.fold.click()
    app.processEvents()
    assert ws.rail.width() == 68 and all(not b.text() and b.toolTip() for b in win.rail)
    assert win.stack.width() == 1364
    win.language.setCurrentIndex(1)
    win.theme_button.click()
    ws.fold.click()
    app.processEvents()
    assert win.rail[0].text().strip() == "Workspace" and win.rail[0].isChecked()
    assert win.search.text() == "未保存"
    profile = win.store.save(
        dict(
            id=uid(),
            name="example",
            kind="SSH",
            port=22,
            host="example.invalid",
            user="demo",
        )
    )
    win.store.recent(profile["id"])
    win.search.clear()
    app.processEvents()
    assert win.recent.isVisible()
    for width, height, side in [
        (1854, 991, 222),
        (1440, 900, 216),
        (1280, 800, 192),
        (1100, 720, 68),
    ]:
        win.resize(width, height)
        app.processEvents()
        assert ws.rail.width() == side
        assert win.stack.width() == width - side - 8
        assert win.head.height() == (58 if width < 1280 else 64)
        assert win.recent.horizontalScrollBar().maximum() == 0
        for title in win.home.findChildren(QLabel, "headline"):
            assert title.width() >= title.fontMetrics().horizontalAdvance(title.text())
    ws.fold.click()
    app.processEvents()
    assert ws.shade.isVisible() and ws.rail.width() == 178 and win.stack.width() == 1024
    QTest.keyClick(ws.fold, Qt.Key_Escape)
    app.processEvents()
    assert not ws.overlay
    ws.fold.click()
    ws.shade.click()
    assert not ws.overlay
    ws.fold.click()
    win.rail[1].click()
    app.processEvents()
    assert not ws.overlay and win.stack.currentIndex() == 1
    win.statusBar().showMessage("test")
    assert win.statusBar().isVisible()
    win.statusBar().clearMessage()
    assert win.statusBar().isHidden()
    win.resize(1440, 900)
    app.processEvents()
    assert ws.rail.width() == 216


def test_ssh_ansi_colors(app, monkeypatch):
    import terminal
    from types import SimpleNamespace

    monkeypatch.setattr(terminal, "work", lambda *_: None)
    appearance.apply_theme("light")
    con = terminal.Console(None, dict(font=14, lines=100))
    con.poll.stop()
    con.show()
    app.processEvents()
    con.c = SimpleNamespace(
        closed=False, recv_ready=lambda: False, resize_pty=lambda *_: None
    )
    con.screen.resize(2, 60)
    con.stream.feed(
        (
            "中文 😀 \033[1;34mdir\033[0m \033[32mrun\033[0m \033[36mlink\033[0m plain\r\n"
            "\033[38;5;196mred\033[0m \033[38;2;18;52;86;4mrgb\033[0m\r\n"
        ).encode()
    )
    con.read()
    try:
        assert con.screen.history.top
        text = con.toPlainText()
        assert text.startswith("中文 😀 dir run link plain\nred rgb\n")
        for theme, colors in [
            ("light", ["#2556bc", "#00754f", "#006d81"]),
            ("dark", ["#87b6ff", "#53dbae", "#62d9e9"]),
        ]:
            appearance.apply_theme(theme)
            app.processEvents()
            assert con.toPlainText() == text
            first = con.document().firstBlock()
            spans = first.layout().formats()
            assert [s.start for s in spans] == [6, 10, 14]
            assert [s.format.foreground().color().name() for s in spans] == colors
            extra = first.next().layout().formats()
            assert [s.format.foreground().color().name() for s in extra] == [
                "#ff0000",
                "#123456",
            ]
            assert extra[1].format.fontUnderline()
    finally:
        con.close()
        con.deleteLater()
        appearance.apply_theme("light")


def test_clickhouse_form(win, app):
    w = Profile(win, False)
    w.show()
    w.kind.setCurrentText("ClickHouse")
    app.processEvents()
    assert w.host.text() == "127.0.0.1" and w.port.text() == "8123"
    assert w.name.text() == "本地 ClickHouse"
    assert w.protocol.currentText() == "HTTP"
    assert w.user.text() == w.ch_db.text() == "default"
    assert w.ch_db.isVisible() and not w.pages.isTabVisible(4)
    assert not w.password.text() and not w.remember.isChecked()
    w.host.setText("ch.example.com")
    w.host.editingFinished.emit()
    assert w.tls.isChecked() and w.port.text() == "8443"
    w.port.setText("18443")
    w.ch_db.setText("analytics")
    w.user.setText("reader")
    w.go("save")
    saved = win.store.profiles[w.p["id"]]
    assert saved["tls"] and saved["db"] == "analytics"
    edit_profile = Profile(win, False, saved)
    assert edit_profile.protocol.currentText() == "HTTPS"
    assert edit_profile.port.text() == "18443"
    assert edit_profile.user.text() == "reader"
    assert edit_profile.ch_db.text() == "analytics"
    edit_profile.reject()


def test_clickhouse_workspace(win, app, monkeypatch):
    from clickhouse_ui import CreateTable

    if not os.getenv("JL_CH"):
        pytest.skip("需要临时 ClickHouse")
    win.resize(1360, 900)
    profile = Profile(win, False)
    profile.show()
    profile.kind.setCurrentText("ClickHouse")
    profile.port.setText(os.environ["JL_CH"])
    profile.go("test")
    until(app, lambda: "连接成功" in profile.info.text())
    capture(profile, "ClickHouse连接")
    profile.go("open")
    until(app, lambda: bool(win.active))
    w = next(iter(win.active.values()))
    b = w.browser
    until(
        app, lambda: "default" in b.nodes and b.last and "正在读取" not in b.note.text()
    )
    assert b.nodes["default"].childCount() == 3
    b.new_table.click()
    create = w.tabs.currentWidget()
    assert isinstance(create, CreateTable)
    create.name.setText("ops_events")
    for i, (name, kind) in enumerate(
        [("event_time", "DateTime"), ("device_id", "UInt64"), ("message", "String")]
    ):
        if i:
            create.add_field()
        create.fields.cellWidget(i, 0).setText(name)
        create.fields.cellWidget(i, 1).setCurrentText(kind)
    create.fields.cellWidget(0, 3).setText("now()")
    create.fields.cellWidget(2, 4).setText("事件内容")
    create.order_names = ["device_id", "event_time"]
    create.partition.setCurrentIndex(1)
    assert "PARTITION BY" in create.preview.toPlainText()
    capture(win, "ClickHouse新建表")
    create.submit.click()
    obj = ("default", "ops_events")
    until(app, lambda: b.details.obj == obj and b.details.fields.rowCount() == 3)
    assert b.details.fields.item(2, 3).text() == "事件内容"
    capture(win, "ClickHouse对象")
    monkeypatch.setattr("database_ui.confirm", lambda *_: True)
    w.query(
        "INSERT INTO ops_events (device_id,message) SELECT number, concat('事件', toString(number)) FROM numbers(101)"
    )
    insert = w.tabs.currentWidget()
    insert.tools.buttons["run"].click()
    until(app, lambda: hasattr(insert.results, "values"))
    w.query("SELECT count() AS total FROM ops_events", quick="test")
    query = w.tabs.currentWidget()
    until(app, lambda: query.results.rowCount() == 1)
    assert query.results.item(0, 0).text() == "101"
    capture(win, "ClickHouse查询")
    query.selector.showPopup()
    query.selector.hidePopup()
    query.selector.setCurrentText("system")
    assert query.database == "system" and insert.database == "default"
    query.script.setPlainText("SELECT currentDatabase()")
    query.tools.buttons["run"].click()
    until(app, lambda: query.results.rowCount() == 1)
    assert query.results.item(0, 0).text() == "system"
    page = w.open_table(obj)
    until(app, lambda: len(page.rows) == 100)
    assert "commit" not in page.table_bar.buttons
    page.apply_sort([("device_id", True)])
    until(app, lambda: page.rows and int(page.rows[0][1]) == 100)
    capture(win, "ClickHouse数据")
    page.turn(1)
    until(app, lambda: len(page.rows) == 1)
    assert not page.table_bar.buttons["next"].isEnabled()
    page.find_col.setCurrentText("message")
    page.find_text.setText("事件99")
    page.apply_filter()
    until(app, lambda: len(page.rows) == 1)
    assert int(page.rows[0][1]) == 99
    w.close_pages([page, query, insert])
    assert not w.tables
    profile = Profile(win, False)
    profile.show()
    profile.kind.setCurrentText("ClickHouse")
    profile.user.setText("reader")
    profile.password.setText("demo")
    profile.name.setText("只读测试")
    profile.port.setText(os.environ["JL_CH"])
    profile.go("open")
    until(app, lambda: len(win.active) == 2)
    readonly = list(win.active.values())[-1]
    until(app, lambda: obj in readonly.browser.targets)
    assert not readonly.browser.new_table.isEnabled()
    assert readonly.d.readonly
    until(app, lambda: readonly.browser.details.fields.rowCount() == 3)


def test_clickhouse_design(win, app):
    from clickhouse_db import ClickHouse
    from clickhouse_design import ClickHouseDesign
    from PySide6.QtTest import QTest

    if not os.getenv("JL_CH"):
        pytest.skip("需要临时 ClickHouse")
    win.resize(1400, 900)
    p = win.store.save(
        dict(
            id=uid(),
            name="本地 ClickHouse",
            kind="ClickHouse",
            host="127.0.0.1",
            port=int(os.environ["JL_CH"]),
            user="default",
            db="default",
        )
    )
    db = ClickHouse(p)
    obj = ("default", "visit_logs")
    db.request(
        """CREATE TABLE visit_logs (
        event_time DateTime DEFAULT now(), app_id UInt64, user_ip String,
        event_type LowCardinality(String) DEFAULT 'open', visits UInt32,
        day Date MATERIALIZED toDate(event_time))
        ENGINE=MergeTree PARTITION BY toYYYYMM(event_time) ORDER BY (app_id,event_time)"""
    )
    db.request(
        "INSERT INTO visit_logs (app_id,user_ip,visits) VALUES (1,'192.0.2.1',5)"
    )
    win.attach(p, db)
    pane = next(iter(win.active.values()))
    b = pane.browser
    until(app, lambda: obj in b.targets)
    folder = b.nodes["default"].child(0)
    folder.setExpanded(True)
    node = next(
        folder.child(i)
        for i in range(folder.childCount())
        if folder.child(i).data(0, Qt.UserRole) == obj
    )
    for view, item in [
        (pane.tree, node),
        (b.grid, b.grid.item(b.targets.index(obj), 0)),
    ]:
        pane.tabs.setCurrentWidget(b.page)
        view.scrollToItem(item)
        app.processEvents()
        view.customContextMenuRequested.emit(view.visualItemRect(item).center())
        menu = app.activePopupWidget()
        assert [a.text() for a in menu.actions()][:3] == [
            "打开表",
            "设计表",
            "查看建表 SQL",
        ]
        menu.actions()[1].trigger()
        menu.close()
        design = pane.tabs.currentWidget()
        assert isinstance(design, ClickHouseDesign)
        until(app, lambda: not design.busy)
        assert design.snapshot, design.note.text()
    assert pane.tabs.count() == 2
    data = pane.open_table(obj)
    until(app, lambda: data.rows)
    data.structure()
    assert pane.tabs.currentWidget() is design
    fields = design.fields
    assert fields.rowCount() == 6
    for i in (0, 1, 5):
        assert not fields.item(i, 0).flags() & Qt.ItemIsEditable
    assert fields.item(3, 2).text() == "'open'"
    fields.item(2, 0).setText("client_ip")
    fields.item(2, 3).setText("地址")
    design.preview()
    assert not design.apply_button.isEnabled()
    design.reset()
    fields.item(2, 0).setText("client_ip")
    design.add_field()
    entry = fields.viewport().findChild(QLineEdit)
    QTest.keyClicks(entry, "trace_id")
    QTest.keyClick(entry, Qt.Key_Return)
    app.processEvents()
    fields.item(6, 3).setText("追踪编号")
    fields.item(6, 2).setText("unknown")
    fields.editItem(fields.item(4, 1))
    select = next(x for x in fields.viewport().findChildren(QComboBox) if x.isVisible())
    select.setCurrentText("UInt64")
    QTest.keyClick(select, Qt.Key_Return)
    app.processEvents()
    assert fields.item(4, 1).text() == "UInt64"
    design.comment.setPlainText("访问日志")
    capture(win, "ClickHouse设计表")
    design.preview()
    assert design.apply_button.isEnabled(), design.sql.toPlainText()
    assert len(db.columns(obj)) == 6
    capture(win, "ClickHouse设计表预览")
    design.apply_button.click()
    until(app, lambda: not design.busy)
    assert not design.dirty, design.note.text()
    until(app, lambda: "trace_id" in data.cols and data.rows)
    assert "client_ip" in data.cols and data.rows[0][-1] == "unknown"
    assert fields.item(4, 1).text() == "UInt64"
    assert design.comment.toPlainText() == "访问日志"
    fields.item(3, 2).setText("网页")
    fields.item(2, 3).setText("客户端 IP")
    design.preview()
    design.apply()
    until(app, lambda: not design.busy)
    assert not design.dirty, design.note.text()
    assert fields.item(2, 3).text() == "客户端 IP"
    assert fields.item(3, 2).text() == "'网页'"
    fields.item(3, 2).setText("")
    design.preview()
    assert "REMOVE DEFAULT" in design.sql.toPlainText()
    design.apply()
    until(app, lambda: not design.busy)
    assert not design.dirty and db.columns(obj)[3][2] == ""
    fields.item(3, 2).setText("点击")
    design.preview()
    db.request("ALTER TABLE visit_logs ADD COLUMN outside UInt8")
    design.apply()
    until(app, lambda: not design.busy)
    assert design.dirty and "结构已变化" in design.note.text()
    assert db.columns(obj)[3][2] == ""
    design.reset()
    design.load()
    until(app, lambda: not design.busy)
    assert fields.rowCount() == 8
    profile = win.store.save(dict(p, id=uid(), name="只读", readonly=True))
    win.attach(profile, ClickHouse(profile))
    reader = list(win.active.values())[-1].design_table(obj)
    until(app, lambda: not reader.busy)
    assert reader.snapshot and not reader.add_action.isEnabled()
    assert not reader.fields.item(2, 0).flags() & Qt.ItemIsEditable
    assert reader.comment.isReadOnly() and not reader.save_action.isEnabled()


@pytest.mark.parametrize("kind", ["MySQL", "ClickHouse"])
def test_drop_database(win, app, kind, monkeypatch):
    from catalog import DropDatabaseDialog
    from clickhouse_db import ClickHouse, ident
    from db import DB

    ch = kind == "ClickHouse"
    port = os.getenv("JL_CH" if ch else "JL_MY")
    if not port:
        pytest.skip("需要临时数据库")
    p = win.store.save(
        dict(
            id=uid(),
            kind=kind,
            name="本地 " + kind,
            host="127.0.0.1",
            port=int(port),
            user="default" if ch else "root",
            db="",
        )
    )
    d = ClickHouse(p) if ch else DB(p)
    name = "demo_test_" + uid()[:12]
    if ch:
        d.request("CREATE DATABASE " + ident(name))
        d.request("CREATE TABLE " + ident(name) + ".events (id UInt64) ENGINE=Memory")
    else:
        d.create_database(name, "utf8mb4", "utf8mb4_unicode_ci")
        d.run("CREATE TABLE " + d.q(name) + ".events (id INT)")
    win.attach(p, d)
    w = next(iter(win.active.values()))
    b = w.browser
    until(app, lambda: name in b.nodes)

    def menu_for(view, item):
        view.scrollToItem(item)
        app.processEvents()
        view.customContextMenuRequested.emit(view.visualItemRect(item).center())
        menu = app.activePopupWidget()
        assert isinstance(menu, QMenu)
        return menu

    def drop_action(menu):
        return next(a for a in menu.actions() if a.text() == "删除数据库…")

    for protected in (
        ["default", "system", "INFORMATION_SCHEMA"]
        if ch
        else ["mysql", "information_schema", "sys", "performance_schema"]
    ):
        menu = menu_for(w.tree, b.nodes[protected])
        assert not drop_action(menu).isEnabled()
        menu.close()
        with pytest.raises(ValueError, match="系统数据库"):
            d.drop_database(protected)
    with monkeypatch.context() as patch:
        if ch:
            patch.setattr(d, "readonly", True)
        else:
            patch.setitem(d.p, "readonly", True)
        menu = menu_for(w.tree, b.nodes[name])
        assert not drop_action(menu).isEnabled()
        menu.close()
        with pytest.raises(ValueError, match="只读"):
            d.drop_database(name)
    for node in [b.root, b.nodes[name].child(0)]:
        b.nodes[name].setExpanded(True)
        w.tree.scrollToItem(node)
        app.processEvents()
        w.tree.customContextMenuRequested.emit(w.tree.visualItemRect(node).center())
        menu = app.activePopupWidget()
        if menu:
            assert all("删除数据库" not in a.text() for a in menu.actions())
            menu.close()
    if not ch:
        d.tx("BEGIN")
        menu = menu_for(w.tree, b.nodes[name])
        assert not drop_action(menu).isEnabled()
        menu.close()
        with pytest.raises(ValueError, match="事务"):
            d.drop_database(name)
        d.tx("ROLLBACK")
    b.browse(name)
    until(app, lambda: (name, "events") in b.targets)
    menu = menu_for(w.tree, b.nodes[name])
    drop_action(menu).trigger()
    menu.close()
    app.processEvents()
    dialog = app.activeModalWidget()
    assert isinstance(dialog, DropDatabaseDialog)
    assert not dialog.submit.isEnabled()
    for wrong in [name.upper(), name + " ", name[:-1]]:
        dialog.entry.setText(wrong)
        assert not dialog.submit.isEnabled()
        dialog.drop()
    dialog.entry.setText(name)
    assert dialog.submit.isEnabled()
    capture(dialog, kind + "删除数据库确认")
    dialog.reject()
    assert name in d.databases()
    w.query("SELECT 1", database=name)
    with pytest.raises(ValueError, match="标签页"):
        b.check_drop(name)
    w.close_tab(w.tabs.currentIndex())
    b.listing()
    menu = menu_for(b.grid, b.grid.item(b.targets.index(name), 0))
    drop_action(menu).trigger()
    menu.close()
    app.processEvents()
    dialog = app.activeModalWidget()
    assert isinstance(dialog, DropDatabaseDialog)
    with monkeypatch.context() as patch:

        def deny(target):
            raise ValueError("DROP denied")

        patch.setattr(d, "drop_database", deny)
        dialog.entry.setText(name)
        dialog.submit.click()
        until(app, lambda: not dialog.busy)
        assert "DROP denied" in dialog.note.text()
        assert not dialog.submit.isEnabled() and not win.design_writes
        assert name in d.databases() and name in b.nodes
    dialog.entry.setText(name)
    dialog.submit.click()
    until(app, lambda: not win.design_writes and bool(b.nodes) and name not in b.nodes)
    assert name not in d.databases() and b.current != name
    assert ("default" if ch else "mysql") in b.nodes


def test_background_tool_connections(win, app, pair, monkeypatch):
    d, a, b = pair
    db = d.p["db"] if d.pg else a[0]
    src, dst = [
        win.store.save(dict(d.p, id=uid(), name=name)) for name in ("来源", "目标")
    ]
    win.store.save(dict(d.p, id=uid(), name="只读", readonly=True))
    win.nav(6)
    page = win.stack.currentWidget()
    assert not win.active
    monkeypatch.setattr(win, "secret", lambda p: (None, False))
    page.source.setCurrentText("来源")
    page.source.activated.emit(page.source.currentIndex())
    assert page.pending is None and not win.active
    assert page.target.findText("只读") == -1
    monkeypatch.setattr(win, "secret", lambda p: ("", False))
    page.source.activated.emit(page.source.currentIndex())
    until(app, lambda: page.left.findText(db) >= 0)
    page.left.setCurrentText(db)
    page.target.setCurrentText("目标")
    page.target.activated.emit(page.target.currentIndex())
    until(app, lambda: page.right.findText(db) >= 0)
    page.right.setCurrentText(db)
    expected = 0 if d.pg else 2
    assert len(win.active) == expected and win.stack.currentWidget() is page
    if not d.pg:
        win.detach(2, page.pane(page.source))

    def choose(title, fields, *args):
        fields[0][1].setCurrentText(d.name(a))
        fields[1][1].setCurrentText(d.name(b))
        return True

    monkeypatch.setattr("tools_ui.form", choose)
    if d.pg:
        until(app, lambda: page.sql.left.session and page.sql.right.session)
        page.sql.left.tables.setCurrentText(d.name(a))
        page.sql.right.tables.setCurrentText(d.name(b))
    else:
        page.choose()
    until(app, lambda: page.pairs)
    assert page.pairs == [(a, b)] and len(win.active) == expected
    for w in list(win.active.values()):
        win.detach(2, w)
    win.nav(6)
    page.load(
        dict(
            endpoints=[[p["id"], p["rev"], db] for p in (src, dst)],
            pairs=[(a, b)],
            pattern="*",
            exclude="",
            strategy=0,
        )
    )
    until(app, lambda: page.pairs)
    assert (
        page.pairs == [(a, b)]
        and len(win.active) == expected
        and win.stack.currentWidget() is page
    )


def session_actions(app, tabs, index):
    bar = tabs.tabBar()
    bar.customContextMenuRequested.emit(bar.tabRect(index).center())
    menu = app.activePopupWidget()
    actions = menu.actions()
    menu.close()
    return actions


def test_database_session_menu(win, app, pair, monkeypatch):
    from db import DB

    d, _, _ = pair
    p = win.store.save(dict(d.p, name="本地", id=uid()))
    win.attach(p, DB(p))
    win.attach(p, DB(p))
    tabs = win.tabs[2]
    first, second = tabs.widget(1), tabs.widget(2)
    until(app, lambda: first.browser.names and second.browser.names)
    monkeypatch.setattr("main.confirm", lambda _: True)
    monkeypatch.setattr(win, "secret", lambda p: (None, False))
    session_actions(app, tabs, 1)[0].trigger()
    assert tabs.widget(1) is first and not first.reconnecting
    first.d.close()
    monkeypatch.setattr(win, "secret", lambda p: ("", False))
    connect, close = session_actions(app, tabs, 1)
    assert connect.text() == "连接" and close.text() == "关闭会话"
    connect.trigger()
    until(app, lambda: tabs.widget(1) is not first)
    assert tabs.currentWidget() is second and len(win.active) == 2
    assert win.session_live(tabs.widget(1))
    session_actions(app, tabs, 1)[1].trigger()
    assert tabs.widget(1) is second and len(win.active) == 1


def test_redis_session_menu(win, app, red, monkeypatch):
    p = win.store.save(dict(red.p, id=uid(), name="本地 Redis"))
    win.attach(p, red.redis_at(7))
    tabs = win.tabs[2]
    old = tabs.widget(1)
    monkeypatch.setattr("main.confirm", lambda _: True)
    monkeypatch.setattr(win, "secret", lambda _: ("", False))
    session_actions(app, tabs, 1)[0].trigger()
    until(app, lambda: tabs.widget(1) is not old)
    assert tabs.currentWidget().d.redis_index == 7 and len(win.active) == 1


def test_pg_create_database(win, app, monkeypatch):
    import getpass
    from catalog import CreateDatabaseDialog
    from db import DB

    if not os.getenv("JL_PG") or os.getenv("JL_PGLITE"):
        pytest.skip("需要临时 PostgreSQL 实例")
    p = win.store.save(
        dict(
            id=uid(),
            name="测试连接",
            host="127.0.0.1",
            port=int(os.environ["JL_PG"]),
            kind="PostgreSQL",
            user=getpass.getuser(),
            db="postgres",
        )
    )
    d = DB(p)
    win.attach(p, d)
    w = next(iter(win.active.values()))
    b = w.browser
    until(app, lambda: "postgres" in b.nodes and b.last is not None)
    b.select(b.root)
    assert b.new_database.isVisible()
    pos = b.tree.visualItemRect(b.root).center()
    b.context_menu(b.tree, pos)
    menu = QApplication.activePopupWidget()
    assert menu.actions()[0].text() == "新建数据库…"
    menu.close()
    b.new_database.click()
    dialog = w.findChild(CreateDatabaseDialog)
    assert not dialog.submit.isEnabled()
    assert not dialog.charset.isVisible() and not dialog.collation.isVisible()
    dialog.name.setText("postgres")
    dialog.submit.click()
    until(app, lambda: dialog.isEnabled() and "postgres" in dialog.note.text())
    name = '测试 "Demo" ' + uid()[:6]
    dialog.name.setText(name)
    dialog.submit.click()
    until(app, lambda: name in b.nodes)
    assert b.tree.currentItem() is b.nodes[name]
    assert b.targets[b.grid.currentRow()] == name
    assert b.current == d.run("SELECT current_database()")[1][0][0] == "postgres"
    opened = []
    monkeypatch.setattr(
        win, "open_profile", lambda key, database: opened.append((key, database))
    )
    b.open_row(b.targets.index(name))
    assert opened == [(p["id"], name)]


def test_pg_tool_database_lists_and_routing(win, app, monkeypatch):
    import getpass
    from db import DB

    if not os.getenv("JL_PG") or os.getenv("JL_PGLITE"):
        pytest.skip("需要临时 PostgreSQL 实例")
    base = dict(
        host="127.0.0.1",
        port=int(os.environ["JL_PG"]),
        kind="PostgreSQL",
        user=getpass.getuser(),
        db="postgres",
    )
    src, dst = [
        win.store.save(dict(base, id=uid(), name=label)) for label in ("来源", "目标")
    ]
    monkeypatch.setattr(win, "secret", lambda p: ("", False))
    d = DB(src)
    win.attach(src, d)
    win.attach(dst, DB(dst))
    until(app, lambda: all(w.browser.names for w in win.active.values()))
    # Create both after the connection trees have loaded to catch stale list reuse.
    names = ["From_" + uid()[:8], "To_" + uid()[:8]]
    for name in names:
        d.create_database(name)
        other = DB(dict(base, db=name))
        try:
            if name == names[0]:
                other.run("COMMENT ON DATABASE " + other.q(name) + " IS '来源库说明'")
                other.run("CREATE TABLE public.pg_tool_test(id int PRIMARY KEY)")
                other.run("COMMENT ON TABLE public.pg_tool_test IS '业务表说明'")
                other.run("INSERT INTO public.pg_tool_test VALUES (7)")
                for i in range(77):
                    other.run(
                        f"CREATE TABLE public.orders_{i:02d}(id bigint PRIMARY KEY, note text)"
                    )
                    other.run(f"INSERT INTO public.orders_{i:02d} VALUES ({i},'测试')")

        finally:
            other.close()
    win.nav(5)
    page = win.stack.currentWidget()
    until(
        app,
        lambda: all(c.findText(n) >= 0 for n in names for c in (page.left, page.right)),
    )
    for c, n in zip((page.left, page.right), names):
        c.setCurrentText(n)
    with pytest.raises(ValueError):
        page.endpoints()
    monkeypatch.setattr("main.confirm", lambda _: True)
    until(app, lambda: page.sql.left.session and page.sql.right.session)
    assert page.sql.left.tables.count() == 78 and page.sql.right.tables.count() == 0
    assert "自动建表" in page.sql.right.status.text()
    assert page.action.isEnabled() and len(win.active) == 2
    assert win.stack.currentWidget() is page
    capture(win, "PostgreSQL空目标库")
    page.action.click()
    wizard = page.wizard
    wizard.select(True)
    assert wizard.next.isEnabled() and "将新建 78" in wizard.count.text()
    capture(win, "PostgreSQL库表选择")
    assert len(page.pairs) == 78 and all(x == y for x, y in page.pairs)
    a, b = page.endpoints()
    assert [w.d.run("SELECT current_database()")[1][0][0] for w in (a, b)] == names
    wizard.next.click()
    assert wizard.preview.rowCount() == 78
    capture(win, "PostgreSQL批量确认")
    from transfer_comments import (
        database_comment,
        copy_database_comment,
        table_comments,
    )

    assert not database_comment(b.d)[1]
    assert not b.d.catalog(names[1], "表")
    wizard.begin.click()
    until(app, lambda: not win.jobs)
    assert b.d.run("SELECT id FROM public.pg_tool_test")[1] == [(7,)]
    assert database_comment(b.d)[1] == "来源库说明"
    assert table_comments(b.d, ("public", "pg_tool_test"))[0] == "业务表说明"
    b.d.run("COMMENT ON DATABASE " + b.d.q(names[1]) + " IS '目标库说明'")
    from transfer import Plan

    obj = ("public", "pg_tool_test")
    copy_database_comment(Plan(a.d, b.d, obj, obj))
    assert database_comment(b.d)[1] == "目标库说明"
    assert len(b.d.catalog(names[1], "表")) == 78
    for i in range(77):
        assert b.d.run(f"SELECT * FROM public.orders_{i:02d}")[1] == [(i, "测试")]
    assert page.records[0]["counts"]["新增"] == 78
    progress = page.records[0]["progress"]
    assert progress["done"] == progress["processed"] == progress["written"] == 78
    assert progress["errors"] == progress["skipped"] == 0
    details = page.details(0)
    capture(details, "批量传输完成")
    details.close()
    assert d.run("SELECT current_database()")[1] == [("postgres",)]
    for mode in (1, 2):
        win.nav(5 + mode)
        tool = win.stack.currentWidget()
        assert tool.source.count() == 2
        until(app, lambda: tool.right.findText(names[1]) >= 0)
        until(app, lambda: tool.left.findText(names[0]) >= 0)
        tool.left.setCurrentText(names[0])
        tool.right.setCurrentText(names[1])
        until(app, lambda: tool.sql.left.session and tool.sql.right.session)
        assert [w.d.raw.info.dbname for w in tool.endpoints()] == names
    assert len(win.active) == 2


def test_sftp_create_entries(localhost, win, app, tmp_path, monkeypatch):
    p, store = localhost
    p.update(id=uid(), kind="SSH", name="本地测试", monitor=False)
    parent = tmp_path / "workspace"
    parent.mkdir()
    win.attach(p, connect_ssh(p, " space ", store))
    w = next(iter(win.active.values()))
    until(app, lambda: w.cwd == "/")
    w.refresh("/workspace")
    until(app, lambda: w.cwd == "/workspace")
    assert w.files.rowCount() == 0
    file, folder, separator, copy = w.files.actions()
    assert [file.text(), folder.text(), copy.text()] == [
        "新建文件",
        "新建文件夹",
        "复制所选行",
    ]
    assert separator.isSeparator()
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(args[2]))
    names = iter(
        [None, "../outside", "项目 目录", ".env.example", ".env.example", "项目 目录"]
    )
    monkeypatch.setattr("terminal.ask", lambda _: next(names))
    file.trigger()
    assert not errors
    folder.trigger()
    assert len(errors) == 1 and not (tmp_path / "outside").exists()
    folder.trigger()
    until(app, lambda: "/workspace/项目 目录" in w.browser.nodes)
    assert w.selected()[0] == "/workspace/项目 目录"
    file.trigger()
    until(app, lambda: w.files.rowCount() == 2)
    assert w.selected()[0] == "/workspace/.env.example"
    target = parent / ".env.example"
    assert target.read_bytes() == b""
    target.write_text("keep")
    file.trigger()
    until(app, lambda: len(errors) == 2)
    folder.trigger()
    until(app, lambda: len(errors) == 3)
    assert errors[1:] == ["同名文件或文件夹已存在"] * 2
    assert target.read_text() == "keep"


def test_nonblocking_remote_editor(localhost, win, app, tmp_path, monkeypatch):
    import terminal
    from threading import Event, get_ident

    p, store = localhost
    p.update(id=uid(), kind="SSH", name="demo", monitor=False)
    path = tmp_path / "sample.txt"
    path.write_text("before")
    win.attach(p, connect_ssh(p, " space ", store))
    w = next(iter(win.active.values()))
    until(app, lambda: any(e.filename == path.name for e in w.entries))

    def edit_file():
        w.files.selectRow(
            next(i for i, e in enumerate(w.entries) if e.filename == path.name)
        )
        w.fileopen()
        until(app, lambda: bool(w.editors))
        return w.editors["/sample.txt"]

    dlg = edit_file()
    assert not dlg.isModal()
    dlg.text.selectAll()
    dlg.text.insertPlainText("after")
    release = Event()
    save = terminal.savefile
    threads = []

    def slow(*args):
        threads.append(get_ident())
        assert release.wait(5)
        return save(*args)

    monkeypatch.setattr(terminal, "savefile", slow)
    try:
        dlg.save_button.click()
        dlg.save()
        until(app, lambda: bool(threads))
        assert len(threads) == 1 and threads[0] != get_ident()
        assert w.pending_writes == 1 and dlg.text.isReadOnly()
        assert not win.close() and not win.exiting
        assert not dlg.close()
        win.nav(0)
        app.processEvents()
        assert win.stack.currentIndex() == 0
    finally:
        release.set()
    until(app, lambda: not w.editors)
    assert path.read_text() == "after" and win.stack.currentIndex() == 0
    win.nav(1)
    dlg = edit_file()
    dlg.text.selectAll()
    dlg.text.insertPlainText("unsaved draft")
    path.write_text("external")
    dlg.save_button.click()
    until(app, lambda: not dlg.saving)
    assert dlg.text.toPlainText() == "unsaved draft" and not dlg.text.isReadOnly()
    assert dlg.save_button.isEnabled() and "草稿已保留" in dlg.message.text()
    assert path.read_text() == "external"
    monkeypatch.setattr("terminal.confirm", lambda _: True)
    dlg.reject()


def test_async_upload_destination(localhost, win, app, monkeypatch, tmp_path):
    from threading import get_ident, Event

    p, store = localhost
    p.update(id=uid(), kind="SSH", name="demo", monitor=False)
    src = tmp_path / "data" / "input.txt"
    src.write_text("new")
    (tmp_path / "input.txt").write_text("original")
    win.attach(p, connect_ssh(p, " space ", store))
    w = next(iter(win.active.values()))
    until(app, lambda: w.cwd == "/")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(src), ""))
    threads = []
    release = Event()
    stat = w.s.lstat

    def slow(path):
        threads.append(get_ident())
        assert release.wait(5)
        return stat(path)

    monkeypatch.setattr(w.s, "lstat", slow)

    def choose(title, fields, *args):
        fields[-1][1].setCurrentIndex(1)
        return True

    monkeypatch.setattr("terminal.form", choose)
    monkeypatch.setattr("terminal.ask", lambda _: "copy.txt")
    try:
        w.transfer(True)
        until(app, lambda: bool(threads))
        assert threads[0] != get_ident()
        win.nav(0)
        w.refresh("/data")
    finally:
        release.set()
    until(app, lambda: not w.checking_upload and not win.jobs and w.cwd == "/data")
    assert win.stack.currentIndex() == 0
    assert (tmp_path / "copy.txt").read_text() == "new"
    assert (tmp_path / "input.txt").read_text() == "original"


def test_import_mapping_background(win, app, pair, tmp_path, monkeypatch):
    from threading import get_ident

    db, obj, _ = pair
    db.p.update(name="导入", id=uid())
    win.attach(db.p, db)
    pane = next(iter(win.active.values()))
    page = pane.open_table(obj)
    until(app, lambda: page.rows)
    source = tmp_path / "example.csv"
    source.write_text("id,note\n5,test\n")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(source), ""))
    threads = []
    columns = db.columns

    def read(table):
        threads.append(get_ident())
        return columns(table)

    monkeypatch.setattr(db, "columns", read)
    dialogs = []

    def mapping(title, fields, *args):
        dialogs.append((get_ident(), fields[0][1].rowCount()))
        return False

    monkeypatch.setattr("database_ui.form", mapping)
    page.exchange(True)
    until(app, lambda: dialogs)
    assert threads and all(t != get_ident() for t in threads)
    assert dialogs == [(get_ident(), 2)] and page.isEnabled() and not win.jobs


def test_sql_script_ui(win, app, pair, monkeypatch):
    d, a, b = pair
    d.p.update(name="test", id=uid())
    win.attach(win.store.save(d.p), d)
    pane = next(iter(win.active.values()))
    until(app, lambda: pane.tree.topLevelItemCount() > 0)
    prompts = []
    monkeypatch.setattr("database_ui.confirm", lambda msg: prompts.append(msg) or True)
    pane.query(
        f"BEGIN;\nINSERT INTO {d.name(b)} (id) VALUES (10);\nCOMMIT;",
        database=d.p["db"] if d.pg else a[0],
    )
    w = pane.tabs.currentWidget()
    w.script.moveCursor(QTextCursor.End)
    run = w.tools.buttons["run"]
    run.click()
    until(app, lambda: w.summary.rowCount() == 3)
    assert len(prompts) == 1 and w.output.currentWidget() is w.summary
    assert w.summary.item(2, 1).text() == "OK" and not d.manual
    assert d.run("SELECT id FROM " + d.name(b))[1][0][0] == 10
    if d.pg:
        d.run(
            "CREATE TEMP TABLE base_rate_limits (created_at timestamp, updated_at timestamp)"
        )
        w.script.setPlainText("""BEGIN;

SET LOCAL lock_timeout = '3s';

ALTER TABLE base_rate_limits
    ALTER COLUMN created_at SET DEFAULT statement_timestamp(),
    ALTER COLUMN updated_at SET DEFAULT statement_timestamp();

COMMIT;""")
        w.script.moveCursor(QTextCursor.End)
        run.click()
        until(app, lambda: w.summary.rowCount() == 4)
        assert w.summary.item(3, 1).text() == "OK" and len(prompts) == 2
        capture(win, "SQL脚本摘要")
    w.script.setPlainText("BEGIN; SELECT * FROM missing_table; COMMIT;")
    run.click()
    until(app, lambda: w.output.currentWidget() is w.messages)
    assert "本次事务已回滚" in w.messages.toPlainText() and not d.manual
    assert w.summary.rowCount() == 2
    w.script.setPlainText("SELECT 1; SELECT 2;")
    cursor = w.script.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(9, QTextCursor.KeepAnchor)
    w.script.setTextCursor(cursor)
    run.click()
    until(app, lambda: w.summary.rowCount() == 1)
    assert w.results.values[1][0][0] == 1
    w.script.moveCursor(QTextCursor.End)
    run.menu().actions()[2].trigger()
    until(app, lambda: w.summary.rowCount() == 1)
    assert w.results.values[1][0][0] == 2

    # Transactions opened by the menu and by SQL share the same connection.
    action_name = "开始事务"

    def choose():
        menu = QApplication.activePopupWidget()
        menu.close()
        next(
            action for action in menu.actions() if action.text() == action_name
        ).trigger()

    QTimer.singleShot(0, choose)
    w.tools.buttons["settings"].click()
    until(app, lambda: pane.script_page is None)
    assert d.manual and "手动事务" in w.transaction_label.text()
    w.script.setPlainText("ROLLBACK;")
    run.click()
    until(app, lambda: pane.script_page is None)
    assert not d.manual
    w.script.setPlainText("BEGIN;")
    run.click()
    until(app, lambda: pane.script_page is None)
    assert d.manual
    action_name = "回滚"
    QTimer.singleShot(0, choose)
    w.tools.buttons["settings"].click()
    until(app, lambda: pane.script_page is None)
    assert not d.manual and w.transaction_label.text() == "自动提交"
