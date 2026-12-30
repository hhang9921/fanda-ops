"""Live and historical SQL transfer details. All Qt work runs on the GUI thread."""

import time
from ui import *


def active_transfer(app, record):
    for ctl in app.jobs.values():
        run = ctl.get("journal")
        if run and run.progress and run.data["id"] == record["id"]:
            return ctl
    return None


class TransferDetails(QDialog):
    def __init__(self, app, record, ctl):
        super().__init__(app)
        self.app = app
        self.ctl = ctl
        self.run = ctl["journal"] if ctl else None
        self.record = record
        self.cursor = 0
        self.setObjectName("transfer_" + record["id"])
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(tr("数据传输详情"))
        self.resize(820, 560)
        self.status = label("", "brand")
        self.time = label("", "muted")
        self.current = label("", "title")
        self.current.setTextFormat(Qt.PlainText)
        self.current.setWordWrap(True)
        self.stats = []
        metrics = []
        for title in ("已完成表", "已处理记录", "已提交记录", "跳过记录", "错误"):
            value = label("0", "brand")
            metrics.append((box(label(title, "muted"), value, gap=3), 1))
            self.stats.append(value)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        style(
            self.bar,
            "QProgressBar{background:@line;border:0;border-radius:4px}QProgressBar::chunk{background:@accent;border-radius:4px}",
        )
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2001)
        self.stop = btn("停止", self.cancel)
        self.pause = btn("暂停", self.toggle, "primary")
        route = label("")
        route.setTextFormat(Qt.PlainText)
        route.setWordWrap(True)
        route.setText(record["title"].split("\n", 1)[0])
        layout = QVBoxLayout(self)
        layout.addWidget(
            box(
                row(self.status, None, self.time),
                route,
                row(*metrics),
                self.current,
                self.bar,
                (self.log, 1),
                row(
                    label("关闭窗口不影响后台传输", "muted"),
                    None,
                    self.stop,
                    self.pause,
                    btn("关闭", self.close),
                ),
                pad=14,
                gap=14,
            )
        )
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_view)
        self.timer.start(250)
        self.update_view()

    def live(self):
        return self.ctl is not None and any(
            c is self.ctl for c in self.app.jobs.values()
        )

    def cancel(self):
        if self.live() and confirm("取消当前任务？已提交部分将保留。") and self.live():
            self.ctl["cancel"] = True
            self.update_view()

    def toggle(self):
        if self.live() and not self.ctl["cancel"]:
            self.ctl["pause"] = not self.ctl["pause"]
            self.update_view()

    def update_view(self):
        running = self.live()
        r = self.run.data if self.run else self.record
        v = self.run.progress.snapshot(self.cursor) if self.run else r["progress"]
        state = r["state"]
        elapsed = r["elapsed"]
        if running:
            elapsed = time.monotonic() - self.run.clock
            if self.ctl["cancel"]:
                state = "正在停止"
            elif self.ctl["pause"]:
                state = "已暂停" if self.ctl.get("paused") else "等待暂停"
            bind(self.pause, "继续" if self.ctl["pause"] else "暂停")
            self.pause.setEnabled(not self.ctl["cancel"])
            self.stop.setEnabled(not self.ctl["cancel"])
        else:
            self.timer.stop()
            self.stop.hide()
            self.pause.hide()
        self.status.setText(tr(state))
        h, rem = divmod(int(elapsed), 3600)
        self.time.setText(
            time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["started"]))
            + f"   ·   {h:02d}:{rem//60:02d}:{rem%60:02d}"
        )
        self.current.setText(
            f'{v["index"]} / {v["total"]}    {v["table"]}    ·    {tr(v["stage"])}'
        )
        self.bar.setRange(0, v["total"])
        self.bar.setValue(v["done"])
        for field, key in zip(
            self.stats, ("done", "processed", "written", "skipped", "errors")
        ):
            field.setText(
                f"{v[key]:,}" if key != "done" else f'{v["done"]} / {v["total"]}'
            )
        lines = []
        for seq, stamp, n, table, stage, written in v["log"]:
            if seq <= self.cursor:
                continue
            self.cursor = seq
            line = f'{stamp}   [{n}/{v["total"]}]   {table}   ·   {tr(stage)}'
            if stage == "表传输完成":
                line += "   ·   " + tr("累计写入 {n} 行", n=written)
            lines.append(line)
        if not running and state != "已完成" and r["detail"]:
            lines.append(r["detail"])
        if lines:
            scroll = self.log.verticalScrollBar()
            follow = scroll.value() >= scroll.maximum() - 1
            self.log.appendPlainText("\n".join(lines))
            if follow:
                scroll.setValue(scroll.maximum())
