from i18n import bind, tr
from appearance import style, color, set_icon
import posixpath
import stat
import time

from PySide6.QtGui import QAction
from PySide6.QtSvg import QSvgRenderer
from ui import (
    ROOT,
    Qt,
    QSize,
    QWidget,
    QVBoxLayout,
    QTreeWidget,
    QTreeWidgetItem,
    QMenu,
    btn,
    QIcon,
    QPixmap,
    QPainter,
    edit,
    fill,
    guard,
    row,
    split,
    table,
    work,
)


def folder(entry):
    return stat.S_ISDIR(entry.st_mode or 0)


def owner(entry):
    # SFTP v3 only guarantees numeric IDs. Some servers include names in longname.
    fields = (entry.longname or "").split()
    if (
        len(fields) >= 6
        and len(fields[0]) >= 10
        and fields[1].isdigit()
        and fields[4].isdigit()
    ):
        return fields[2] + "/" + fields[3]
    return "/".join(
        str(v) if v is not None else "—" for v in (entry.st_uid, entry.st_gid)
    )


def size_text(size):
    if size is None:
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if size < 1024 or unit == "PB":
            return f"{size:g} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


def kind(e):
    if folder(e):
        return "文件夹"
    if stat.S_ISLNK(e.st_mode or 0):
        return "符号链接"
    return "文件" if stat.S_ISREG(e.st_mode or 0) else "其他"


class FilePanel(QWidget):
    def __init__(self, terminal):
        super().__init__()
        self.session = terminal
        self.history = []
        self.path = edit(".")
        self.path.returnPressed.connect(lambda: terminal.refresh(self.path.text()))
        self.path.setMaximumWidth(550)
        icons = (ROOT / "icons").as_posix()
        self.folder_icon = QIcon(icons + "/folder-open.svg")
        self.file_icon = QIcon(icons + "/file.svg")
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(15)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setUniformRowHeights(True)
        self.tree.setExpandsOnDoubleClick(False)
        self.nodes = {}
        self.loaded = set()
        self.pending = {}
        self.add_node(self.tree.invisibleRootItem(), "/")
        self.tree.itemExpanded.connect(self.expand)
        self.tree.itemClicked.connect(
            lambda item, _: terminal.refresh(item.data(0, Qt.UserRole))
        )
        self.files = table()
        copy = self.files.actions()[0]
        self.create_actions = []
        for title, directory in (("新建文件", False), ("新建文件夹", True)):
            action = bind(QAction(self.files), title)
            action.setEnabled(False)
            action.triggered.connect(
                lambda checked=False, folder=directory: guard(
                    terminal.create_entry, folder
                )
            )
            self.files.insertAction(copy, action)
            self.create_actions.append(action)
        separator = QAction(self.files)
        separator.setSeparator(True)
        self.files.insertAction(copy, separator)
        self.files.setProperty("fileTypes", True)
        self.files.setShowGrid(False)
        self.files.setWordWrap(False)
        self.files.setIconSize(QSize(16, 16))
        self.files.verticalHeader().setMinimumSectionSize(20)
        self.files.verticalHeader().setDefaultSectionSize(21)
        self.files.cellDoubleClicked.connect(lambda *_: guard(terminal.fileopen))
        self.heads = ["文件名", "大小", "类型", "修改时间", "权限", "用户/用户组"]
        fill(self.files, self.heads, [])
        h = self.files.horizontalHeader()
        h.setStretchLastSection(False)
        h.setSectionsClickable(True)
        h.setSortIndicator(0, Qt.AscendingOrder)
        h.setSortIndicatorShown(True)
        h.sortIndicatorChanged.connect(self.sort_by)
        for i, width in enumerate((179, 79, 74, 144, 102, 115)):
            self.files.setColumnWidth(i, width)
        self.history_btn = btn("历史", self.show_history)
        self.history_btn.setEnabled(False)

        def tool(name, path, fn):
            b = btn("", fn, "fileTool")
            pixels = QPixmap(32, 32)
            pixels.fill(Qt.transparent)
            svg = f'<svg viewBox="0 0 20 20" xmlns="http://www.w3.org/2000/svg"><path d="{path}" stroke="{color('accent')}" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>'
            with QPainter(pixels) as painter:
                QSvgRenderer(svg.encode()).render(painter)
            b.setIcon(QIcon(pixels))
            b.setToolTip(name)
            b.setAccessibleName(name)
            b.setFixedSize(25, 24)
            return b

        bar = row(
            (self.path, 1),
            self.history_btn,
            tool(
                "刷新",
                "M17 3v5h-5 M17 8a7 7 0 1 0 0 5",
                lambda: terminal.refresh(terminal.cwd),
            ),
            tool(
                "上一级",
                "M10 17V3 M4 9l6-6 6 6",
                lambda: terminal.refresh(posixpath.dirname(terminal.cwd)),
            ),
            tool(
                "下载",
                "M10 2v11 M5 8l5 5 5-5 M3 14v3h14v-3",
                lambda: terminal.transfer(False),
            ),
            tool(
                "上传",
                "M10 13V2 M5 7l5-5 5 5 M3 14v3h14v-3",
                lambda: terminal.transfer(True),
            ),
            btn("更多", terminal.actions),
            None,
            gap=2,
            pad=2,
        )
        panes = split(self.tree, self.files, sizes=[185, 720])
        panes.setStretchFactor(0, 0)
        panes.setStretchFactor(1, 1)
        panes.setHandleWidth(4)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(bar)
        layout.addWidget(panes, 1)
        style(
            self,
            """
        QWidget {font-size:13px;selection-color:@accent}
        QTreeWidget,QTableWidget {border:none;border-top:1px solid @line}
        QTreeWidget::item {padding:0;height:21px}
        QTreeView::branch:has-children:closed {image:url("%s/tree-closed.svg")}
        QTreeView::branch:has-children:open {image:url("%s/tree-open.svg")}
        QTreeWidget::item:selected,QTableWidget::item:selected {background:@tint;color:@accent}
        QHeaderView {background:@base}
        QHeaderView::section {padding:3px}
        QLineEdit,QPushButton {border-radius:3px;padding:2px 6px;min-height:18px}
        QPushButton#fileTool {padding:0;border:none;background:transparent}
        QPushButton#fileTool:hover {background:@tint}
        """ % (icons, icons),
        )

    def show_history(self):
        menu = QMenu(self)
        for path in self.history:
            action = menu.addAction(path.replace("&", "&&"))
            action.setData(path)
        choice = menu.exec(
            self.history_btn.mapToGlobal(self.history_btn.rect().bottomLeft())
        )
        if choice:
            self.session.refresh(choice.data())
        menu.deleteLater()

    def add_node(self, parent, path):
        node = QTreeWidgetItem(parent, [posixpath.basename(path) or "/"])
        node.setData(0, Qt.UserRole, path)
        node.setToolTip(0, path)
        node.setIcon(0, self.folder_icon)
        node.setChildIndicatorPolicy(QTreeWidgetItem.ShowIndicator)
        self.nodes[path] = node
        return node

    def expand(self, node):
        path = node.data(0, Qt.UserRole)
        t = self.session
        if path in self.loaded or path in self.pending or not t.s or t.closed:
            return
        self.pending[path] = node

        def done(result):
            if t.closed or self.pending.get(path) is not node:
                return
            if isinstance(result, Exception):
                self.pending.pop(path)
                node.setToolTip(0, str(result))
                return
            self.children(path, result)

        work(lambda: t.fs(lambda s: s.listdir_attr(path)), done, done)

    def children(self, path, entries):
        self.pending.pop(path, None)
        self.loaded.add(path)
        node = self.nodes[path]
        node.setToolTip(0, path)
        paths = sorted(posixpath.join(path, e.filename) for e in entries if folder(e))
        keep = set(paths)
        for i in reversed(range(node.childCount())):
            child = node.child(i).data(0, Qt.UserRole)
            if (
                child not in keep
                and not self.session.cwd.startswith(child + "/")
                and child != self.session.cwd
            ):
                for key in list(self.nodes):
                    if key == child or key.startswith(child + "/"):
                        self.nodes.pop(key)
                        self.pending.pop(key, None)
                        self.loaded.discard(key)
                node.takeChild(i)
        for child in paths:
            if child not in self.nodes:
                self.add_node(node, child)
        node.sortChildren(0, Qt.AscendingOrder)
        node.setChildIndicatorPolicy(QTreeWidgetItem.DontShowIndicatorWhenChildless)

    def display_directory(self):
        for action in self.create_actions:
            action.setEnabled(True)
        t = self.session
        self.path.setText(t.cwd)
        self.history = [t.cwd] + [p for p in self.history if p != t.cwd][:29]
        self.history_btn.setEnabled(True)
        node = self.nodes["/"]
        path = "/"
        for part in t.cwd.strip("/").split("/"):
            if part:
                node.setExpanded(True)
                path = posixpath.join(path, part)
                node = self.nodes.get(path) or self.add_node(node, path)
        self.files.setCurrentCell(-1, -1)
        self.children(t.cwd, t.entries)
        node.setExpanded(True)
        self.tree.setCurrentItem(node)
        self.tree.scrollToItem(node)
        self.render()

    def sort_by(self):
        i = self.files.currentRow()
        selected = self.session.entries[i] if i >= 0 else None
        self.render()
        if selected is not None:
            self.files.selectRow(self.session.entries.index(selected))

    def render(self):
        entries = self.session.entries
        h = self.files.horizontalHeader()
        keys = (
            lambda e: e.filename,
            lambda e: e.st_size or 0,
            kind,
            lambda e: e.st_mtime or 0,
            lambda e: e.st_mode or 0,
            owner,
        )
        entries.sort(
            key=keys[h.sortIndicatorSection()],
            reverse=h.sortIndicatorOrder() == Qt.DescendingOrder,
        )
        entries.sort(key=lambda e: not folder(e))
        fill(
            self.files,
            self.heads,
            [
                [
                    e.filename,
                    "" if folder(e) else size_text(e.st_size),
                    kind(e),
                    (
                        time.strftime("%Y/%m/%d %H:%M", time.localtime(e.st_mtime))
                        if e.st_mtime is not None
                        else ""
                    ),
                    stat.filemode(e.st_mode) if e.st_mode is not None else "",
                    owner(e),
                ]
                for e in entries
            ],
        )
        for i, e in enumerate(entries):
            type_cell = self.files.item(i, 2)
            type_cell.setData(Qt.UserRole + 20, kind(e))
            type_cell.setText(tr(kind(e)))
            item = self.files.item(i, 0)
            item.setIcon(self.folder_icon if folder(e) else self.file_icon)
            item.setToolTip(e.filename)
            self.files.item(i, 1).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
