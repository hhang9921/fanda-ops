from functools import lru_cache
from itertools import chain
from PySide6.QtGui import QFont, QSyntaxHighlighter, QTextCharFormat
from pyte.screens import Char
import appearance
from ui import *
from remote import *
from sftp_panel import FilePanel
import stat, codecs, collections, re

# Keep the PID across exec so each tab follows only its own login shell.
SHELL_PROBE = (
    'case "$SHELL" in */bash|*/zsh) test -L /proc/$$/cwd && echo JL_LINUX;; esac'
)
SHELL_START = r"""printf '\036JL:%s\037' "$$"; exec "$SHELL" -l"""


def supports_cwd(conn):
    try:
        with conn.open_session(timeout=4) as probe:
            probe.settimeout(4)
            probe.exec_command(SHELL_PROBE)
            probe.shutdown_write()
            return b"JL_LINUX" in probe.makefile("rb").read(4096).splitlines()
    except Exception:
        return False


class NetPlot(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(76)
        self.data = collections.deque(maxlen=300)

    def paintEvent(self, event):
        p = QPainter(self)
        w = self.width()
        h = self.height()
        p.fillRect(self.rect(), QColor(color("surface")))
        p.setPen(QColor(color("line")))
        for y in (15, 38, 61):
            p.drawLine(0, y, w, y)
        if len(self.data) > 1:
            high = max(1, max(max(pair) for pair in self.data))
            for idx, ink in enumerate((color("accent"), color("green"))):
                p.setPen(QPen(QColor(ink), 1.3))
                pts = QPolygonF(
                    [
                        QPointF(
                            x * (w - 1) / max(30, len(self.data) - 1),
                            h - 4 - (h - 8) * pair[idx] / high,
                        )
                        for x, pair in enumerate(self.data)
                    ]
                )
                p.drawPolyline(pts)
        p.end()


DEFAULT_ATTRS = Char(" ")[1:]

# ANSI 30–37, then 90–97. Keep the normal foreground distinct from the
# explicit black and white used by programs that also set a background.
ANSI = {
    "light": (
        "#252139",
        "#BC304B",
        "#00754F",
        "#905500",
        "#2556BC",
        "#7935C8",
        "#006D81",
        "#E6E4F2",
        "#69647C",
        "#CF2647",
        "#008259",
        "#A05C00",
        "#285FE0",
        "#853AFF",
        "#007A91",
        "#FFFFFF",
    ),
    "dark": (
        "#18151F",
        "#FF8497",
        "#53DBAE",
        "#F2C576",
        "#87B6FF",
        "#C39AFF",
        "#62D9E9",
        "#E6E4F2",
        "#ACA5BC",
        "#FF9AAC",
        "#78E8BD",
        "#FFDC91",
        "#A2CAFF",
        "#D4B4FF",
        "#88EBF8",
        "#FFFFFF",
    ),
}
NAMES = ("black", "red", "green", "brown", "blue", "magenta", "cyan", "white")
INDEX = {name: i for i, name in enumerate(NAMES + tuple("bright" + n for n in NAMES))}
INDEX["bfightmagenta"] = 13  # pyte spelling for SGR 105


def terminal_color(value, theme):
    if value in INDEX:
        return ANSI[theme][INDEX[value]]
    return "#" + value  # pyte resolves 256-color and RGB sequences to RRGGBB


@lru_cache(maxsize=512)
def terminal_format(theme, attrs):
    fg, bg, bold, italic, underline, strike, reverse, _blink = attrs
    palette = appearance.THEMES[theme]
    ink = palette["text"] if fg == "default" else terminal_color(fg, theme)
    paper = palette["surface"] if bg == "default" else terminal_color(bg, theme)
    if bg == "default" and fg in ("black", "white", "brightwhite"):
        # Standalone black on dark or white on light would disappear.
        if (theme == "dark") == (fg == "black"):
            ink = palette["text"]
    if reverse:
        ink, paper = paper, ink
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(ink))
    if reverse or bg != "default":
        fmt.setBackground(QColor(paper))
    if bold:
        fmt.setFontWeight(QFont.Bold)
    fmt.setFontItalic(italic)
    fmt.setFontUnderline(underline)
    fmt.setFontStrikeOut(strike)
    return fmt


class TerminalColors(QSyntaxHighlighter):
    """Keep ANSI spans separate from the searchable, copyable plain text."""

    def __init__(self, document):
        super().__init__(document)
        self.rows = []

    def highlightBlock(self, text):
        index = self.currentBlock().blockNumber()
        if index < len(self.rows):
            for start, length, attrs in self.rows[index]:
                self.setFormat(start, length, terminal_format(appearance.theme, attrs))

    def render(self, screen):
        rows, lines = [], []
        history = screen.history.top
        cursor = screen.cursor
        for y, line in enumerate(
            chain(history, (screen.buffer[i] for i in range(screen.lines))),
            start=-len(history),
        ):
            caret = cursor.x if y == cursor.y and not cursor.hidden else -1
            end = max(max(line, default=-1), caret) + 1
            if y >= 0:
                end = min(end, screen.columns + int(caret == screen.columns))
            parts, spans = [], []
            offset = 0
            keep = 0
            for x in range(end):
                cell = line[x]
                data = "▊" if x == caret else cell.data
                if not data:  # continuation of a double-width character
                    continue
                parts.append(data)
                # QTextLayout counts UTF-16 units, while pyte uses terminal columns.
                size = (
                    1
                    if len(data) == 1 and ord(data) <= 0xFFFF
                    else len(data.encode("utf-16-le")) // 2
                )
                attrs = cell[1:]
                if (
                    data != " "
                    or cell.bg != "default"
                    or cell.reverse
                    or cell.underscore
                ):
                    keep = len(parts)
                if attrs != DEFAULT_ATTRS:
                    if spans and spans[-1][2] == attrs and sum(spans[-1][:2]) == offset:
                        spans[-1][1] += size
                    else:
                        spans.append([offset, size, attrs])
                offset += size
            lines.append("".join(parts[:keep]))
            rows.append(spans)
        self.rows = rows
        return "\n".join(lines).rstrip("\n")


class Console(QPlainTextEdit):
    check_directory = Signal()

    def __init__(self, conn, prefs):
        import pyte

        super().__init__()
        self.setReadOnly(True)
        self.setAttribute(Qt.WA_InputMethodEnabled, True)
        self.setFocusPolicy(Qt.StrongFocus)
        style(
            self,
            "background:@surface;border:0;color:@text;font-family:Menlo,Consolas,monospace;font-size:%dpx"
            % prefs["font"],
        )
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.c = None
        self.pid = None
        self.watch_until = 0
        self.probe_timer = QTimer(self)
        self.probe_timer.setSingleShot(True)
        self.probe_timer.timeout.connect(self.check_directory.emit)
        self.conn = conn
        self.closed = False
        self.limit = min(prefs["lines"], 10000)
        self.screen = pyte.HistoryScreen(100, 28, history=self.limit)
        self.stream = pyte.ByteStream(self.screen)
        self.ansi = TerminalColors(self.document())
        self.poll = timer(self, 35, self.read)
        self.setPlainText("正在打开终端…")
        work(self.open, self.ready)

    def open(self):
        follow = supports_cwd(self.conn)
        for tracked in ([True, False] if follow else [False]):
            c = self.conn.open_session(timeout=10)
            try:
                c.get_pty(term="xterm-256color", width=100, height=28)
                if not tracked:
                    c.invoke_shell()
                    return c, None, b""
                c.settimeout(5)
                c.exec_command(SHELL_START)
                buf = b""
                while len(buf) < 16384:
                    part = c.recv(4096)
                    if not part:
                        break
                    buf += part
                    match = re.search(rb"\x1eJL:([0-9]{1,10})\x1f", buf)
                    if match:
                        c.settimeout(None)
                        return (
                            c,
                            int(match[1]),
                            buf[: match.start()] + buf[match.end() :],
                        )
            except Exception:
                c.close()
                if not tracked:
                    raise
            c.close()

    def ready(self, result):
        c, self.pid, initial = result
        if self.closed:
            c.close()
            return
        self.c = c
        if initial:
            self.stream.feed(initial)
        if self.pid:
            self.watch_until = time.monotonic() + 5
            self.probe_timer.start(150)
        self.fit()
        self.setFocus()

    def fit(self):
        if self.c and not self.c.closed:
            cols = max(
                20,
                int(
                    (self.viewport().width() - 18)
                    / self.fontMetrics().horizontalAdvance("M")
                ),
            )
            lines = max(
                4, (self.viewport().height() - 14) // self.fontMetrics().lineSpacing()
            )
            self.screen.resize(lines, cols)
            self.c.resize_pty(cols, lines)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "c"):
            guard(self.fit)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.StyleChange and hasattr(self, "ansi"):
            self.ansi.rehighlight()

    def read(self):
        c = self.c
        if not c:
            return
        if c.recv_ready():
            self.stream.feed(c.recv(16384))
            if self.pid and time.monotonic() < self.watch_until:
                self.probe_timer.start(100)
        if (
            self.screen.dirty
            and self.isVisible()
            and not self.textCursor().hasSelection()
        ):
            self.screen.dirty.clear()
            history = self.screen.history.top
            while (
                len(history) > 1 and len(history) * self.screen.columns * 64 > 4194304
            ):
                history.popleft()
            self.setPlainText(self.ansi.render(self.screen))
            self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())
            self.horizontalScrollBar().setValue(0)
        if c.closed and not c.recv_ready():
            self.poll.stop()
            self.appendPlainText("连接已断开。可右键单击顶部会话标签，选择“连接”。")

    def send(self, s):
        if self.c and not self.c.closed:
            self.c.sendall(s.encode())
            if self.pid and ("\r" in s or "\n" in s):
                self.watch_until = time.monotonic() + 10
                self.probe_timer.start(180)

    def paste_text(self, s):
        if not any(x in s for x in "\r\n\x1b") or confirm(
            "确认粘贴到当前终端？\n" + s[:1000]
        ):
            self.send(s)

    def event(self, e):
        if e.type() == QEvent.KeyPress and e.key() == Qt.Key_Tab:
            self.send("\t")
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if (
            e.modifiers()
            & (Qt.MetaModifier if sys.platform == "darwin" else Qt.ControlModifier)
        ) and Qt.Key_A <= e.key() <= Qt.Key_Z:
            self.send(chr(e.key() - Qt.Key_A + 1))
            return
        if e.matches(QKeySequence.Copy) and self.textCursor().hasSelection():
            self.copy()
            return
        if e.matches(QKeySequence.Paste):
            self.paste_text(QApplication.clipboard().text())
            return
        mapping = {
            Qt.Key_Up: "\033[A",
            Qt.Key_Down: "\033[B",
            Qt.Key_Left: "\033[D",
            Qt.Key_Right: "\033[C",
            Qt.Key_Home: "\033[H",
            Qt.Key_End: "\033[F",
            Qt.Key_Delete: "\033[3~",
            Qt.Key_Backspace: "\x7f",
            Qt.Key_Return: "\r",
            Qt.Key_Enter: "\r",
            Qt.Key_Escape: "\033",
            Qt.Key_Tab: "\t",
        }
        self.send(mapping.get(e.key(), e.text()))

    def inputMethodEvent(self, e):
        if e.commitString():
            self.send(e.commitString())
        e.accept()


class RemoteEditor(QDialog):
    def __init__(self, session, path, text, version):
        super().__init__(session)
        self.session, self.path, self.version = session, path, version
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(session.p["name"] + " · " + path)
        self.resize(840, 560)
        self.text = editor(text)
        self.save_button = btn("保存", self.save, "primary")
        self.cancel_button = btn("取消", self.reject)
        self.message = raw_label("", "muted")
        self.message.setWordWrap(True)
        self.saving = False
        layout = QVBoxLayout(self)
        layout.addWidget(self.text, 1)
        layout.addWidget(self.message)
        layout.addWidget(
            row(
                btn("另存草稿", self.local),
                None,
                self.cancel_button,
                self.save_button,
            )
        )
        QShortcut(QKeySequence.Save, self, activated=self.save)
        self.finished.connect(lambda _: session.editors.pop(path, None))

    def local(self):
        out = QFileDialog.getSaveFileName(
            self, tr("另存草稿"), posixpath.basename(self.path)
        )[0]
        if out:
            text = self.text.toPlainText()
            self.session.app.write_async(
                self.session,
                lambda: Path(out).write_text(text, encoding="utf-8"),
                lambda _: self.session.app.statusBar().showMessage(
                    tr("草稿已另存") + " · " + out, 4000
                ),
            )

    def reject(self):
        if self.saving:
            return
        if self.text.document().isModified() and not confirm(
            "远程文件有未保存的修改，放弃修改？"
        ):
            return
        super().reject()

    def save(self):
        session = self.session
        if self.saving or session.closed or session.app.exiting:
            return
        text, path, version = self.text.toPlainText(), self.path, self.version
        self.saving = True
        self.save_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.text.setReadOnly(True)
        self.message.setText(tr("正在保存到服务器…"))

        def saved(_):
            self.saving = False
            self.text.document().setModified(False)
            self.accept()
            session.app.statusBar().showMessage(
                tr("远程文件已保存") + " · " + path, 4000
            )
            if session.cwd == posixpath.dirname(path):
                session.refresh(session.cwd)

        def failed(error):
            self.saving = False
            self.text.setReadOnly(False)
            self.save_button.setEnabled(True)
            self.cancel_button.setEnabled(True)
            self.message.setText(tr("保存失败，草稿已保留") + " · " + str(error))

        session.app.write_async(
            session,
            lambda: session.fs(lambda s: savefile(s, path, text, version)),
            saved,
            failed,
        )


class Terminal(QWidget):
    def __init__(self, app, p, t):
        super().__init__()
        self.app = app
        self.p = p
        self.t = t
        self.s = None
        self.pending_writes = 0
        self.editors = {}
        self.opening = set()
        self.checking_upload = False
        self.closed = False
        self.busy = False
        self.prev = None
        self.nextdisk = self.nextps = 0
        self.shell_dir = None
        self.checking_dir = False
        self.con = Console(t, app.store.prefs)
        self.con.check_directory.connect(self.follow_shell)
        self.status = label(
            "等待采样" if p.get("monitor", True) else "监控已关闭", "muted"
        )
        self.net = label("—", "ok")
        self.plot = NetPlot()
        self.process = label("", "muted")
        self.disk = label("", "muted")
        widgets = [
            raw_label(p["name"], "title"),
            raw_label(p["host"], "ok"),
            self.status,
        ]
        self.ind = {}
        for k in ("CPU", "内存", "交换"):
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setFixedHeight(7)
            val = label("—", "muted")
            self.ind[k] = (bar, val)
            widgets.extend([row(label(k), None, val, name="panel"), bar])
        widgets += [
            label("网络流量", "title"),
            self.plot,
            self.net,
            label("活跃进程", "title"),
            self.process,
            label("磁盘使用", "title"),
            self.disk,
            None,
        ]
        side = box(*widgets, pad=14, gap=14, name="panel")
        side.setMaximumWidth(320)
        self.cmd = edit("", "输入命令，按 Enter 发送")
        self.cmd.returnPressed.connect(self.submit)
        controls = row(
            self.cmd,
            btn("历史", lambda: self.commands("history")),
            btn("快捷命令", lambda: self.commands("shortcuts")),
            btn("查找", self.search),
        )
        bottom = self.browser = FilePanel(self)
        self.path = bottom.path
        self.files = bottom.files
        l = QHBoxLayout(self)
        l.setContentsMargins(0, 0, 0, 0)
        l.addWidget(
            split(
                side,
                split(
                    box((self.con, 1), controls),
                    bottom,
                    vertical=True,
                    sizes=[500, 300],
                ),
                sizes=[245, 960],
            )
        )
        self.cwd = "."
        self.entries = []
        self.generation = 0
        self.fslock = threading.RLock()
        work(
            lambda: t.open_sftp_client(),
            self.ready,
            lambda e: self.path.setText("SFTP 不可用：" + str(e)),
        )
        self.clock = timer(
            self, 1000 * max(1, app.store.prefs["interval"]), self.monitor
        )
        self.monitor()

    def submit(self):
        s = self.cmd.text()
        if s:
            self.con.send(s + "\r")
            self.cmd.clear()
            self.con.setFocus()
            if self.app.store.prefs["history"]:
                self.app.store.put("history", uid(), s)

    def commands(self, a):
        w = QListWidget()

        def load():
            w.clear()
            w.addItems(list(self.app.store.all(a).values())[:200])

        def add():
            s = ask("快捷命令", self.cmd.text())
            if s:
                self.app.store.put(a, uid(), s)
                load()

        def delete():
            for k, v in self.app.store.all(a).items():
                if w.currentItem() and v == w.currentItem().text():
                    self.app.store.drop(a, k)
                    break
            load()

        load()
        if (
            form(
                "选择命令",
                [
                    ("", w),
                    (
                        "",
                        row(
                            btn("添加", add) if a == "shortcuts" else None,
                            btn("删除", delete),
                        ),
                    ),
                ],
                "插入",
            )
            and w.currentItem()
        ):
            self.cmd.setText(w.currentItem().text())

    def search(self):
        txt = ask("搜索终端内容")
        if txt:
            self.con.moveCursor(QTextCursor.Start)
            self.con.find(txt)

    def monitor(self):
        if (
            self.busy
            or self.closed
            or not self.p.get("monitor", True)
            or not self.isVisible()
        ):
            return
        self.busy = True

        def collect():
            prev, data = sample(self.t, self.prev)
            now = time.monotonic()
            if now >= self.nextps:
                data["process"] = command(
                    self.t, "ps -eo comm:12,pcpu,pmem --sort=-pcpu | head -6"
                )[:210]
                self.nextps = now + 5
            if now >= self.nextdisk:
                data["disk"] = command(
                    self.t, "df -hP | awk 'NR>1 {print $6, $5}' | head -5"
                )[:130]
                self.nextdisk = now + 30
            return prev, data

        def done(r):
            self.busy = False
            if self.closed:
                return
            if isinstance(r, Exception):
                bind(self.status, "监控不可用")
                return
            before = self.prev
            self.prev, data = r
            if before:
                elapsed = max(0.01, self.prev[0] - before[0])
                self.plot.data.append(
                    tuple(max(0, (self.prev[i] - before[i]) / elapsed) for i in (3, 2))
                )
                self.plot.update()
            bind(
                self.status,
                "运行 {uptime}\n负载 {load}",
                uptime=data["uptime"],
                load=data["load"],
            )
            for k, (bar, l) in self.ind.items():
                val = data[k]
                bar.setValue(val or 0)
                l.setText("—" if val is None else str(val) + "%")
            self.net.setText(data["net"])
            for k in ["process", "disk"]:
                if k in data:
                    getattr(self, k).setText(data[k])

        work(collect, done, done)

    def ready(self, s):
        if self.closed:
            s.close()
            return
        self.s = s
        s.get_channel().settimeout(20)
        self.refresh(".")
        self.follow_shell()

    def follow_shell(self):
        if self.closed or not self.s or not self.con.pid or self.con.c.closed:
            return
        if self.checking_dir:
            self.con.probe_timer.start(150)
            return
        self.checking_dir = True
        generation = self.generation
        link = f"/proc/{self.con.pid}/cwd"

        def got(path):
            self.checking_dir = False
            if self.closed or self.con.c.closed:
                return
            if isinstance(path, Exception) or not path.startswith("/"):
                bind(self.path, "无法读取终端目录，可手动浏览 SFTP", "toolTip")
                return
            self.path.setToolTip("")
            if generation != self.generation or path == self.shell_dir:
                return
            self.shell_dir = path
            if path != self.cwd:
                self.refresh(path, automatic=True)

        work(lambda: self.fs(lambda s: s.readlink(link)), got, got)

    def fs(self, fn):
        with self.fslock:
            if not self.s:
                raise ValueError("SFTP 未就绪")
            return fn(self.s)

    def refresh(self, path, automatic=False, *, select=None):
        if self.closed:
            return
        self.generation += 1
        gen = self.generation

        def show(r):
            if self.closed or gen != self.generation:
                return
            self.cwd, self.entries = r
            self.browser.display_directory()
            if select is not None:
                for i, entry in enumerate(self.entries):
                    if entry.filename == select:
                        self.files.setCurrentCell(i, 0)
                        self.files.scrollToItem(self.files.item(i, 0))
                        break

        def failed(error):
            if self.closed or gen != self.generation:
                return
            if automatic:
                self.shell_dir = None
                self.path.setToolTip("无法打开终端目录 " + path + "，保留原目录")
            else:
                warn(error)

        work(
            lambda: self.fs(
                lambda s: (
                    s.normalize(path),
                    s.listdir_attr(path),
                )
            ),
            show,
            failed,
        )

    def selected(self):
        i = self.files.currentRow()
        if i < 0:
            raise ValueError("请选择文件")
        return posixpath.join(self.cwd, self.entries[i].filename), self.entries[i]

    def create_entry(self, directory):
        parent = self.cwd
        if self.closed or not self.s or parent == ".":
            raise ValueError("SFTP 未就绪")
        title = tr("新建文件夹" if directory else "新建文件")
        name = ask(f"{title} · {parent}")
        if name is None or self.closed:
            return
        if not name.strip() or name in (".", "..") or "/" in name or "\x00" in name:
            raise ValueError(tr("请输入有效名称，不要包含路径"))

        path = posixpath.join(parent, name)

        def create(s):
            try:
                if directory:
                    s.mkdir(path)
                else:
                    s.open(path, "wx").close()
            except OSError as error:
                # SFTP v3 may report a generic failure for an existing path.
                try:
                    s.lstat(path)
                except OSError:
                    raise error
                raise ValueError(tr("同名文件或文件夹已存在")) from error

        def created(_):
            if not self.closed and self.cwd == parent:
                self.refresh(parent, select=name)

        self.app.write_async(self, lambda: self.fs(create), created)

    def actions(self):
        options = ["新建文件夹", "新建文件", "重命名", "权限", "删除"]
        x = choice(options)
        if not form("远程操作", [("操作", x)]):
            return
        cmd = x.currentData()
        if cmd in ("新建文件夹", "新建文件"):
            return self.create_entry(cmd == "新建文件夹")
        path = self.selected()[0]
        if cmd == "删除":
            if not confirm("确认删除远端对象？\n" + path):
                return
            isdir = stat.S_ISDIR(self.selected()[1].st_mode)
            fn = lambda s: s.rmdir(path) if isdir else s.remove(path)
        else:
            v = ask("权限（八进制）" if cmd == "权限" else "名称")
            if not v or "/" in v or v in (".", ".."):
                return
            new = posixpath.join(self.cwd, v)
            fn = {
                "重命名": lambda s: s.rename(path, new),
                "权限": lambda s: s.chmod(path, int(v, 8)),
            }[cmd]
        self.app.write_async(
            self, lambda: self.fs(fn), lambda _: self.refresh(self.cwd)
        )

    def fileopen(self):
        path, e = self.selected()
        if stat.S_ISDIR(e.st_mode):
            self.refresh(path)
            return
        if not stat.S_ISREG(e.st_mode):
            raise ValueError("仅支持编辑普通文件，请先定位链接目标")

        if path in self.editors:
            dialog = self.editors[path]
            dialog.showNormal()
            dialog.raise_()
            dialog.activateWindow()
            return
        if path in self.opening:
            return
        self.opening.add(path)

        def show(result):
            self.opening.discard(path)
            if self.closed or self.app.exiting:
                return
            if isinstance(result, Exception):
                return warn(result)
            dialog = RemoteEditor(self, path, *result)
            self.editors[path] = dialog
            dialog.show()

        work(lambda: self.fs(lambda s: readfile(s, path)), show, show)

    def transfer(self, upload):
        if not upload:
            path, entry = self.selected()
            local = QFileDialog.getSaveFileName(self, "下载", entry.filename)[0]
            if local:
                self.start_transfer(False, local, path, download_size=entry.st_size)
            return
        if self.checking_upload:
            return
        parent = self.cwd
        local = QFileDialog.getOpenFileName(self, "上传文件")[0]
        if not local:
            return
        path = posixpath.join(parent, Path(local).name)
        self.checking_upload = True
        self.app.statusBar().showMessage(tr("正在检查远程文件…"), 4000)

        def checked(existing):
            self.checking_upload = False
            if self.closed or self.app.exiting:
                return
            destination = path
            expected = None
            if isinstance(existing, FileNotFoundError):
                pass
            elif isinstance(existing, Exception):
                return warn(existing)
            else:
                if not stat.S_ISREG(existing.st_mode):
                    raise ValueError("目标不是普通文件")
                choice = combo(["跳过", "另存为", "覆盖"])
                if (
                    not form("同名文件", [("", raw_label(path)), ("操作", choice)])
                    or not choice.currentIndex()
                ):
                    return
                if choice.currentIndex() == 1:
                    name = ask("新文件名")
                    if not name or "/" in name or name in (".", ".."):
                        return
                    destination = posixpath.join(parent, name)
                elif confirm("覆盖远端文件 " + path + "？"):
                    expected = (existing.st_size, existing.st_mtime, existing.st_mode)
                else:
                    return
            self.start_transfer(True, local, destination, expected)

        work(lambda: self.fs(lambda s: s.lstat(path)), checked, checked)

    def start_transfer(self, upload, local, path, expected=None, download_size=None):
        if self.closed or self.app.exiting:
            return

        def task(tick):
            with self.t.open_sftp_client() as s:
                s.get_channel().settimeout(30)
                cb = lambda n, m: tick(f"{n:,} / {m:,} 字节")
                if upload:
                    tmp = path + ".jl-" + uid()
                    try:
                        with s.open(tmp, "wx") as out, open(local, "rb") as inp:
                            s.chmod(tmp, 0o600)
                            size = os.fstat(inp.fileno()).st_size
                            while data := inp.read(65536):
                                out.write(data)
                                cb(inp.tell(), size)
                        if s.stat(tmp).st_size != size:
                            raise ValueError("上传大小不一致")
                        if expected:
                            current = s.lstat(path)
                            if expected != (
                                current.st_size,
                                current.st_mtime,
                                current.st_mode,
                            ):
                                raise ValueError("目标已变化")
                            s.chmod(tmp, expected[2] & 0o777)
                            s.posix_rename(tmp, path)
                        else:
                            s.rename(tmp, path)
                    finally:
                        try:
                            s.remove(tmp)
                        except OSError:
                            pass
                else:
                    tmp = Path(local + ".jl-" + uid())
                    try:
                        with open(tmp, "xb") as f:
                            s.getfo(path, f, callback=cb, prefetch=False)
                        if tmp.stat().st_size != download_size:
                            raise ValueError("文件大小变化，请重试")
                        os.replace(tmp, local)
                    finally:
                        tmp.unlink(missing_ok=True)
            return "完成"

        title = ("上传 " if upload else "下载 ") + posixpath.basename(path)

        def completed():
            self.app.statusBar().showMessage(title + " · " + tr("完成"), 4000)
            if upload and self.cwd == posixpath.dirname(path):
                self.refresh(self.cwd)

        self.app.job(title, task, completed, file_transfer=True)

    def shutdown(self):
        self.closed = True
        self.clock.stop()
        self.con.closed = True
        self.con.poll.stop()
        if self.s:
            self.s.close()
        self.t.close()
