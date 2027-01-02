"""SQL editor scripts share the connection and transaction used by the gear menu."""

import re
import threading
import time
from dataclasses import dataclass, field

import sqlparse


@dataclass(frozen=True)
class Statement:
    sql: str
    code: str

    @property
    def action(self):
        if re.fullmatch(
            r"BEGIN(?: (?:WORK|TRANSACTION))?|START TRANSACTION", self.code
        ):
            return "BEGIN"
        for action in ("COMMIT", "ROLLBACK"):
            if self.code in (action, action + " WORK", action + " TRANSACTION"):
                return action

    @property
    def read(self):
        return bool(re.match(r"(SELECT|SHOW|DESCRIBE|EXPLAIN)\b", self.code))

    def check(self, db, active):
        if db.p.get("readonly") and not re.match(
            r"(SELECT|SHOW|DESCRIBE)\b", self.code
        ):
            raise ValueError("只读模式仅允许查询")
        if self.action:
            if active == (self.action == "BEGIN"):
                raise ValueError("当前事务状态不允许执行此操作")
            return self.action == "BEGIN"
        if re.match(
            r"(BEGIN|START TRANSACTION|COMMIT|END|ABORT|ROLLBACK|PREPARE TRANSACTION|XA)\b",
            self.code,
        ) and not re.match(r"ROLLBACK (WORK )?TO\b", self.code):
            raise ValueError("不支持该事务控制语句")
        if not db.pg:
            if re.match(r"SET\b.*\bAUTOCOMMIT\b", self.code) or "/*!" in self.sql:
                raise ValueError("不支持该事务控制语句")
            if active and re.match(
                r"(ALTER|CREATE|DROP|TRUNCATE|RENAME|GRANT|REVOKE|LOCK|UNLOCK|ANALYZE|OPTIMIZE|REPAIR|FLUSH|RESET|INSTALL|UNINSTALL|SET PASSWORD)\b",
                self.code,
            ):
                raise ValueError("MySQL DDL 可能隐式提交，请先结束事务")
        return active


def statements(text):
    parts = []
    for sql in sqlparse.split(text):
        code = sqlparse.format(sql, strip_comments=True).strip().rstrip(";").strip()
        if code:
            parts.append(Statement(sql, " ".join(code.upper().split())))
    return parts


@dataclass
class Report:
    entries: list = field(default_factory=list)
    result: tuple | None = None
    error: str = ""
    rollback: str = ""


class Script:
    def __init__(self, parts):
        self.parts = parts
        self.stopped = threading.Event()
        self.gate = threading.Lock()
        self.executing = False

    def cancel(self, db):
        self.stopped.set()
        # A delayed cancel must never hit another tab's next request.
        with self.gate:
            if self.executing:
                db.cancel()

    def run(self, db, database):
        report = Report()
        owned = False
        with db.lock:
            active = db.manual
            for part in self.parts:
                active = part.check(db, active)
            if not db.pg and database:
                db.raw.select_db(database)
            for part in self.parts:
                start = time.perf_counter()
                try:
                    with self.gate:
                        if self.stopped.is_set():
                            raise ValueError("已停止")
                        self.executing = True
                    try:
                        heads, rows = db.execute_statement(part)
                    finally:
                        with self.gate:
                            self.executing = False
                    if part.action:
                        owned = part.action == "BEGIN"
                    elif part.read or heads != ["影响行数"]:
                        report.result = heads, rows
                    if self.stopped.is_set() and part.action not in (
                        "COMMIT",
                        "ROLLBACK",
                    ):
                        raise ValueError("已停止")
                    report.entries.append((part.sql, "OK", time.perf_counter() - start))
                except Exception as exc:
                    report.error = str(exc) or type(exc).__name__
                    report.entries.append(
                        (part.sql, report.error, time.perf_counter() - start)
                    )
                    if owned and db.manual:
                        try:
                            db.tx("ROLLBACK")
                            report.rollback = "本次事务已回滚"
                        except Exception as failure:
                            report.rollback = "ROLLBACK: " + str(failure)
                    elif db.manual:
                        report.rollback = "手动事务仍打开，请检查后回滚"
                    break
        return report
