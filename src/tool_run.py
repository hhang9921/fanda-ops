"""Local execution journal. Do not log row payloads or raw driver messages."""

import time
from store import uid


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
