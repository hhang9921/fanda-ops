"""Local execution journal. Do not log row payloads or raw driver messages."""

import time
from threading import Lock
from collections import deque
from store import uid


class TransferProgress:
    """Worker publishes counters only. Qt takes consistent snapshots on its timer."""

    def __init__(self, total):
        self.lock = Lock()
        self.log = deque(maxlen=2000)
        self.values = dict(
            total=total,
            index=0,
            table="",
            stage="准备传输",
            done=0,
            processed=0,
            written=0,
            skipped=0,
            errors=0,
        )
        self.base = (0, 0, 0)
        self.sequence = 0
        self.database_checked = False

    def event(self, stage, index=None, table=None):
        with self.lock:
            v = self.values
            if index is not None:
                v.update(index=index, table=table)
            v["stage"] = stage
            if stage == "表传输完成":
                v["done"] += 1
                self.base = (v["processed"], v["written"], v["skipped"])
            if stage == "失败":
                v["errors"] += 1
            self.sequence += 1
            self.log.append(
                (
                    self.sequence,
                    time.strftime("%H:%M:%S"),
                    v["index"],
                    v["table"],
                    stage,
                    v["written"],
                )
            )

    def rows(self, processed, written=0, skipped=0):
        with self.lock:
            a, b, c = self.base
            self.values.update(
                processed=a + processed, written=b + written, skipped=c + skipped
            )

    def snapshot(self, after=0):
        with self.lock:
            return dict(
                self.values,
                log=(
                    [line for line in self.log if line[0] > after]
                    if after < self.sequence
                    else []
                ),
            )


class ToolRun:
    def __init__(self, app, mode, title, route, objects):
        self.app = app
        self.data = dict(
            id=uid(),
            mode=mode,
            title=title,
            route=route,
            object=objects,
            started=time.time(),
            elapsed=0,
        )
        self.progress = None
        self.plans = []
        self.clock = time.monotonic()

    def record(self, state, detail="", **fields):
        self.data.update(
            state=state, detail=detail, elapsed=time.monotonic() - self.clock, **fields
        )
        self.app.store.log_tool(self.data)
        if self.app.stack.currentIndex() == self.data["mode"] + 5:
            self.app.stack.currentWidget().refresh()

    def finish(self, result):
        if self.progress:
            if isinstance(result, Exception):
                self.progress.event(
                    "已取消" if isinstance(result, InterruptedError) else "失败"
                )
            self.data["progress"] = self.progress.snapshot()
        preview = self.data["state"] == "比对中"
        if self.plans and not preview and self.data["mode"] != 2:
            self.data["counts"] = {
                k: sum(p.counts[k] for p in self.plans) for k in self.plans[0].counts
            }
        if isinstance(result, Exception):
            reason = (
                str(result)
                if type(result) in (ValueError, InterruptedError)
                else type(result).__name__
            )
            if result.args and type(result.args[0]) is int:
                reason += " " + str(result.args[0])
            if not preview:
                reason += " · 请核对已提交部分"
            self.record(
                "已取消" if isinstance(result, InterruptedError) else "失败", reason
            )
        elif not preview:
            self.record("已执行" if self.data["mode"] == 2 else "已完成", result)
