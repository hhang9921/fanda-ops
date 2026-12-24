"""Render the current Qt client with isolated demo data. No live credentials."""

import math
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
out = Path(__file__).resolve().parent
sys.path.insert(0, str(out.parents[1] / "src"))
from main import Main, Profile, Store, PORTS, uid, QApplication, QLabel
from PySide6.QtCore import QSize, QEvent


class Proposal(Main):
    def setup_preview(self, width, height):
        self.resize(width, height)
        self.show()
        app.processEvents()
        side = self.workspace.rail.width()
        assert self.stack.width() == width - side - 8
        assert self.width() == width and self.height() == height, (self.size(), width)
        assert not self.recent.horizontalScrollBar().maximum()
        assert self.filter.width() >= self.filter.sizeHint().width()
        for label in self.home.findChildren(QLabel, "headline"):
            assert label.width() >= label.fontMetrics().horizontalAdvance(
                label.text()
            ), (
                label.text(),
                label.width(),
                label.fontMetrics().horizontalAdvance(label.text()),
            )
        print(
            width,
            height,
            side,
            self.stack.width(),
            [self.recent.columnWidth(j) for j in range(7)],
        )
        return self.grab()


app = QApplication([])
with tempfile.TemporaryDirectory() as tmp:
    store = Store(tmp)
    for j, (n, k, db) in enumerate(
        [
            ("events-stage", "MySQL", "events"),
            ("worker-03", "SSH", ""),
            ("analytics", "PostgreSQL", "metrics"),
            ("inventory", "MySQL", "warehouse"),
            ("build-02", "SSH", ""),
            ("cache-dev", "Redis", "db0"),
            ("orders-main", "PostgreSQL", "orders"),
            ("edge-01", "SSH", ""),
        ]
    ):
        profile = store.save(
            dict(
                id=uid(), name=n, kind=k, db=db, user="demo", host="••••", port=PORTS[k]
            )
        )
        store.put("recent", profile["id"], time.time() - (7 - j) ** 3 * 180)
    for width, height in [(1440, 900), (1100, 720), (1854, 991), (1280, 800)]:
        for mode in ("light", "dark"):
            for language in ("zh-CN", "en-US"):
                store.put("prefs", "theme", mode)
                store.put("prefs", "language", language)
                w = Proposal(store)
                pix = w.setup_preview(width, height)
                if width != 1854 or language == "zh-CN":
                    assert pix.save(str(out / f"{width}-{language}-{mode}.png"))
                if width == 1440:
                    dest = out.parent / "客户端截图"
                    assert pix.save(str(dest / f"工作台-{language}-{mode}.png"))
                    dialog = Profile(w, False)
                    dialog.show()
                    app.processEvents()
                    assert dialog.grab().save(str(dest / f"数据库常规-{language}-{mode}.png"))
                    dialog.close()
                    w.nav(4)
                    app.processEvents()
                    assert w.grab().save(str(dest / f"设置-{language}-{mode}.png"))
                w.close()
                w.deleteLater()

                app.sendPostedEvents(None, QEvent.DeferredDelete)
