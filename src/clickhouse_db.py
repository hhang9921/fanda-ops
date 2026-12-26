"""ClickHouse HTTP adapter. Each request owns its connection and database."""

import base64
import decimal
import http.client
import json
import re
import ssl
import threading
import uuid
from urllib.parse import urlencode

import sqlparse


def quote(value, delimiter="'"):
    if "\0" in value:
        raise ValueError("名称或值不能包含空字符")
    return (
        delimiter
        + value.replace("\\", "\\\\").replace(delimiter, "\\" + delimiter)
        + delimiter
    )


def ident(value):
    if not value.strip():
        raise ValueError("名称不能为空")
    return quote(value, "`")


def qualified(obj):
    return ".".join(map(ident, obj))


class ClickHouse:
    pg = redis = manual = False
    ssh = None
    name = staticmethod(qualified)

    def __init__(self, p, password=""):
        self.p = p
        self.closed = False
        self.lock = threading.Lock()
        self.running = set()
        self.database = p.get("db") or "default"
        self.context = (
            ssl.create_default_context(cafile=p.get("ca") or None)
            if p.get("tls")
            else None
        )
        credentials = (p["user"] + ":" + password).encode()
        self.auth = "Basic " + base64.b64encode(credentials).decode()
        self.server_readonly = None
        self.version, actual, mode = self.request(
            "SELECT version(), currentDatabase(), getSetting('readonly')"
        )[1][0]
        self.server_readonly = int(mode)
        self.readonly = bool(self.server_readonly or p.get("readonly"))
        if actual != self.database:
            raise ValueError("连接数据库不匹配")

    def close(self):
        with self.lock:
            self.closed = True
            self.auth = ""

    def writable(self):
        if self.readonly:
            raise ValueError("只读连接")

    def request(self, sql, database=None, query_id=None, limit=10000):
        args = dict(
            database=database or self.database,
            default_format="JSONCompact",
            wait_end_of_query=1,
        )
        # A strict read-only server profile disallows even tighter client limits.
        # Probe the profile first and respect its settings without retrying SQL.
        if self.server_readonly in (0, 2):
            args.update(max_execution_time=30, max_result_bytes=16 * 1024 * 1024)
            if limit:
                args.update(
                    max_result_rows=limit + 1,
                    result_overflow_mode="break" if query_id else "throw",
                )
            if self.server_readonly == 0 and self.p.get("readonly"):
                args["readonly"] = 1
        if query_id:
            args["query_id"] = query_id
        host, port = self.p["host"], int(self.p["port"])
        conn = (
            http.client.HTTPSConnection(host, port, timeout=35, context=self.context)
            if self.context
            else http.client.HTTPConnection(host, port, timeout=35)
        )
        with self.lock:
            if self.closed:
                raise ValueError("连接已关闭")
            headers = {
                "Authorization": self.auth,
                "Content-Type": "text/plain; charset=utf-8",
            }
            if query_id:
                self.running.add(query_id)
        try:
            conn.request("POST", "/?" + urlencode(args), sql.encode(), headers)
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError(
                    response.read(4096).decode(errors="replace").strip()
                    or response.reason
                )
            cap = 32 * 1024 * 1024
            raw = response.read(cap + 1)
            if len(raw) > cap:
                raise ValueError("结果过大，请缩小查询范围")
            if not raw.strip():
                return [], []
            try:
                result = json.loads(raw, parse_float=decimal.Decimal)
                columns = [x["name"] for x in result["meta"]]
                rows = result["data"]
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(
                    "无法解析结果，请移除自定义 FORMAT 或检查服务端响应"
                ) from exc
            if limit and len(rows) > limit:
                if not query_id:
                    raise ValueError("结果过大，请缩小查询范围")
                rows = rows[:limit]
            return columns, rows
        finally:
            conn.close()
            if query_id:
                with self.lock:
                    self.running.discard(query_id)

    def cancel(self, query_id):
        with self.lock:
            if query_id not in self.running:
                return
        self.request("KILL QUERY WHERE query_id = " + quote(query_id) + " ASYNC")

    def query_in(self, sql, database, query_id=None):
        if len(sqlparse.split(sql)) != 1:
            raise ValueError("请选中一条语句执行")
        statement = sqlparse.format(sql, strip_comments=True).lstrip()
        read = re.match(
            r"^\s*(select|show|desc|describe|explain|with|exists)\b", statement, re.I
        )
        if not read:
            self.writable()
        return self.request(
            sql, database, query_id or uuid.uuid4().hex, 1000 if read else None
        )

    def databases(self):
        return [
            r[0]
            for r in self.request("SELECT name FROM system.databases ORDER BY name")[1]
        ]

    def drop_blocker(self, name):
        if not name.strip() or "\0" in name:
            return "数据库名无效"
        if name.strip().casefold() in {"system", "information_schema", "default"}:
            return "不能删除系统数据库"
        if self.readonly:
            return "只读连接"

    def drop_database(self, name):
        reason = self.drop_blocker(name)
        if reason:
            raise ValueError(reason)
        self.request("DROP DATABASE " + ident(name), limit=None)
        if self.database == name:
            self.database = "default"

    def catalog(self, db, group):
        op = "IN" if group == "视图" else "NOT IN"
        return self.request(f"""SELECT name, engine, total_rows, total_bytes,
            metadata_modification_time, sorting_key, partition_key
            FROM system.tables WHERE database={quote(db)} AND is_temporary=0
            AND engine {op} ('View','MaterializedView','LiveView','WindowView')
            ORDER BY name""")[1]

    def columns(self, obj):
        return self.request(f"""SELECT name, type, default_expression, comment
            FROM system.columns WHERE database={quote(obj[0])} AND table={quote(obj[1])}
            ORDER BY position""")[1]

    def page(self, obj, n=0, size=100, order=None, where=None):
        sql = "SELECT * FROM " + qualified(obj)
        if where:
            field, value, mode = where
            col = ident(field)
            if mode == "为空值":
                sql += f" WHERE isNull({col})"
            elif mode == "包含":
                sql += f" WHERE position(toString({col}), {quote(value)}) > 0"
            else:
                op = {"等于": "=", "不等于": "!=", "大于": ">", "小于": "<"}[mode]
                sql += f" WHERE {col} {op} {quote(value)}"
        if order:
            sql += " ORDER BY " + ", ".join(
                ident(c) + (" DESC" if desc else " ASC") for c, desc in order
            )
        return self.request(sql + f" LIMIT {size + 1:d} OFFSET {n * size:d}")


TYPES = (
    "String",
    "LowCardinality(String)",
    "UInt8",
    "UInt16",
    "UInt32",
    "UInt64",
    "Int8",
    "Int16",
    "Int32",
    "Int64",
    "Float32",
    "Float64",
    "Decimal(18, 2)",
    "Bool",
    "Date",
    "Date32",
    "DateTime",
    "DateTime64(3)",
    "UUID",
    "IPv4",
    "IPv6",
    "Array(String)",
    "Array(UInt64)",
    "Map(String, String)",
)
DATES = ("Date", "Date32", "DateTime", "DateTime64(3)")


def column_type(kind, nullable):
    if kind not in TYPES:
        raise ValueError("不支持的字段类型")
    if not nullable:
        return kind
    if kind.startswith(("Array", "Map")):
        raise ValueError("数组和映射不能设为可空")
    if kind == "LowCardinality(String)":
        return "LowCardinality(Nullable(String))"
    return f"Nullable({kind})"


def default_sql(value):
    if value in ("now()", "today()", "generateUUIDv4()", "NULL"):
        return value
    return quote(value)


def create_sql(database, table, fields, order, partition, unordered=False):
    """Only build DDL from names, constrained types and literal defaults."""
    target = qualified((database, table))
    names = {}
    definitions = []
    for name, kind, nullable, default, comment in fields:
        if not name or name in names:
            raise ValueError("字段名不能为空或重复")
        names[name] = (kind, nullable)
        definition = ident(name) + " " + column_type(kind, nullable)
        if default:
            definition += " DEFAULT " + default_sql(default)
        if comment:
            definition += " COMMENT " + quote(comment)
        definitions.append(definition)
    if not definitions:
        raise ValueError("请至少添加一个字段")
    if not order and not unordered:
        raise ValueError("请选择排序键或勾选无排序键")
    if len(set(order)) != len(order) or any(
        k not in names or names[k][1] for k in order
    ):
        raise ValueError("排序键必须为不重复的非空字段")
    sql = (
        f"CREATE TABLE {target} (\n    "
        + ",\n    ".join(definitions)
        + "\n) ENGINE = MergeTree"
    )
    if partition:
        if partition not in names or names[partition][0] not in DATES:
            raise ValueError("请选择日期字段")
        sql += f"\nPARTITION BY toYYYYMM({ident(partition)})"
    return (
        sql
        + "\nORDER BY "
        + ("tuple()" if unordered else "(" + ", ".join(map(ident, order)) + ")")
    )
