import os, re, json, ssl, time, decimal, datetime, csv, base64, uuid, threading, shlex
from contextlib import contextmanager
from copy import copy
from remote import Tunnel, connect_ssh

from store import display
from sql_script import statements


class DB:
    def __init__(self, p, password="", ssh=None):
        self.p = p
        self.pg = p["kind"] == "PostgreSQL"
        self.redis = p["kind"] == "Redis"
        self.tunnel = None
        self.raw = None
        self.ssh = ssh
        self.lock = threading.RLock()
        self.manual = False
        host = p["host"]
        port = p["port"]
        tls = p.get("tls")
        ca = p.get("ca") or None
        if ssh:
            if tls and not self.pg:
                raise ValueError(
                    "此驱动暂不支持通过隧道校验 TLS 主机名，请使用 TLS 直连"
                )
            self.tunnel = Tunnel(ssh, p)
            host = "127.0.0.1"
            port = self.tunnel.port
        kw = dict(host=host, port=port, password=password or None)
        try:
            if self.redis:
                import redis

                self._redis_options = dict(
                    **kw,
                    username=p["user"] or None,
                    ssl=bool(tls),
                    ssl_ca_certs=ca,
                    socket_timeout=12,
                    socket_connect_timeout=8,
                )
                self.redis_index = int(p.get("db") or 0)
                self.raw = redis.Redis(**self._redis_options, db=self.redis_index)
                self._redis_clients = {self.redis_index: self.raw}
                self.raw.ping()
            elif self.pg:
                import psycopg

                if ssh:
                    kw.update(host=p["host"], hostaddr=host)
                self.raw = psycopg.connect(
                    **kw,
                    user=p["user"],
                    dbname=p["db"] or "postgres",
                    sslmode="verify-full" if tls else "disable",
                    sslrootcert=ca,
                    connect_timeout=10,
                    prepare_threshold=None,
                    autocommit=True,
                )
                if p.get("readonly"):
                    self.run("SET default_transaction_read_only=on")
            else:
                import pymysql

                # PyMySQL converts str passwords to Latin-1 before the handshake.
                # Pass the original UTF-8 bytes without stripping or normalizing.
                if isinstance(password, str):
                    kw["password"] = password.encode("utf-8")
                self._mysql_options = dict(
                    **kw,
                    user=p["user"],
                    database=p["db"] or None,
                    connect_timeout=10,
                    read_timeout=60,
                    autocommit=True,
                    charset="utf8mb4",
                    ssl=ssl.create_default_context(cafile=ca) if tls else None,
                )
                self.raw = pymysql.connect(**self._mysql_options)
                if tls and not self.raw._secure:
                    raise ValueError("TLS 未启用")
                if p.get("readonly"):
                    self.run("SET SESSION TRANSACTION READ ONLY")
        except Exception:
            self.close()
            raise

    def close(self):
        if self.redis:
            for client in getattr(self, "_redis_clients", {}).values():
                client.close()
        elif self.raw:
            self.raw.close()
        if self.tunnel:
            self.tunnel.close()
        if self.ssh:
            self.ssh.close()

    def writable(self):
        if self.p.get("readonly"):
            raise ValueError("只读连接")

    def q(self, name):
        a = '"' if self.pg else chr(96)
        return a + name.replace(a, a * 2) + a

    def name(self, obj):
        return ".".join(map(self.q, obj))

    def run(self, sql, args=None, limit=1000):
        with self.lock, self.raw.cursor() as c:
            c.execute(sql, args)
            if not c.description:
                return ["影响行数"], [(c.rowcount,)]
            return [d[0] for d in c.description], (
                c.fetchall() if limit is None else c.fetchmany(limit)
            )

    def query_in(self, sql, database):
        if self.pg or not database:
            return self.query(sql)
        with self.lock:
            self.raw.select_db(database)
            return self.query(sql)

    def databases(self):
        if self.pg:
            sql = """SELECT datname FROM pg_database WHERE datallowconn AND NOT datistemplate
                   AND has_database_privilege(datname,'CONNECT') ORDER BY datname"""
        else:
            sql = "SHOW DATABASES"
        return [r[0] for r in self.run(sql, limit=None)[1]]

    def drop_blocker(self, name):
        if self.pg or self.redis:
            return "仅支持 MySQL"
        if not name.strip() or len(name) > 64 or any(c in name for c in "./\\\0"):
            return "数据库名无效"
        if name.strip().casefold() in {
            "mysql",
            "sys",
            "information_schema",
            "performance_schema",
        }:
            return "不能删除系统数据库"
        if self.p.get("readonly"):
            return "只读连接"
        if self.manual:
            return "请先结束手动事务"

    def drop_database(self, name):
        with self.lock:
            reason = self.drop_blocker(name)
            if reason:
                raise ValueError(reason)
            self.run("DROP DATABASE " + self.q(name))

    def mysql_collations(self):
        rows = self.run(
            """SELECT CHARACTER_SET_NAME, COLLATION_NAME
               FROM information_schema.COLLATIONS
               WHERE CHARACTER_SET_NAME IS NOT NULL
               ORDER BY CHARACTER_SET_NAME, IS_DEFAULT DESC, COLLATION_NAME""",
            limit=None,
        )[1]
        choices = {}
        for charset, collation in rows:
            choices.setdefault(charset, []).append(collation)
        return choices

    def create_database(self, name, charset="", collation=""):
        self.writable()
        if self.pg:
            if not name.strip() or "\0" in name:
                raise ValueError("数据库名无效")
            with self.lock:
                if self.manual:
                    raise ValueError("请先结束手动事务")
                # PostgreSQL 会截短过长的标识符，按服务端编码和实际限制检查。
                limit, length = self.run(
                    "SELECT current_setting('max_identifier_length')::int, octet_length(%s::text)",
                    (name,),
                )[1][0]
                if length > limit:
                    raise ValueError("数据库名超过服务器允许的字节长度")
                self.run("CREATE DATABASE " + self.q(name))
            return
        if self.redis:
            raise ValueError("仅支持 MySQL 和 PostgreSQL")
        if not name.strip() or len(name) > 64 or any(c in name for c in "./\\\0"):
            raise ValueError("数据库名无效")
        if not all(re.fullmatch(r"[a-zA-Z0-9_]+", v) for v in (charset, collation)):
            raise ValueError("字符集或排序规则无效")
        with self.lock:
            if self.manual:
                raise ValueError("请先结束手动事务")
            self.run(
                f"CREATE DATABASE {self.q(name)} CHARACTER SET {charset} COLLATE {collation}"
            )

    def catalog(self, db, group):
        if self.pg:
            return self.run(
                """SELECT table_schema,table_name,table_type,
                   pg_catalog.obj_description(c.oid,'pg_class') FROM information_schema.tables
                   JOIN pg_catalog.pg_namespace n ON n.nspname=table_schema
                   JOIN pg_catalog.pg_class c ON c.relnamespace=n.oid AND c.relname=table_name
                   WHERE table_schema NOT IN ('information_schema','pg_catalog') AND table_schema NOT LIKE 'pg_toast%%'
                   AND table_type=%s ORDER BY 1,2""",
                ("VIEW" if group == "视图" else "BASE TABLE",),
                limit=None,
            )[1]
        if group == "函数":
            return self.run(
                """SELECT routine_name,routine_type,data_type,created,last_altered
                FROM information_schema.routines WHERE routine_schema=%s ORDER BY 1""",
                (db,),
                limit=None,
            )[1]
        if group == "事件":
            return self.run(
                """SELECT event_name,status,event_type,created,last_altered
                FROM information_schema.events WHERE event_schema=%s ORDER BY 1""",
                (db,),
                limit=None,
            )[1]
        operator = "=" if group == "视图" else "<>"
        return self.run(
            """SELECT table_name,table_rows,data_length,engine,create_time,update_time,table_collation,table_comment
            FROM information_schema.tables WHERE table_schema=%s AND table_type """
            + operator
            + " 'VIEW' ORDER BY table_name",
            (db,),
            limit=None,
        )[1]

    def query(self, sql):
        parts = statements(sql)
        if not parts:
            raise ValueError("缺少查询语句")
        if len(parts) != 1:
            raise ValueError("请选中一条语句执行")
        return self.execute_statement(parts[0])

    def execute_statement(self, part):
        with self.lock:
            part.check(self, self.manual)
            if part.action:
                self.tx(part.action)
                return ["影响行数"], [(0,)]
            return self._query(part)

    def _query(self, part):
        sql = part.sql
        if self.pg and re.match(r"^SELECT\b", part.code):
            with self.lock, self.raw.transaction(), self.raw.cursor(
                "jl_" + uuid.uuid4().hex
            ) as c:
                c.execute(sql)
                return [d[0] for d in c.description], list(c.fetchmany(1000))
        if not self.pg:
            import pymysql

            with self.lock, self.raw.cursor(pymysql.cursors.SSCursor) as c:
                c.execute(sql)
                if c.description:
                    return [d[0] for d in c.description], list(c.fetchmany(1000))
                return ["影响行数"], [(c.rowcount,)]
        return self.run(sql)

    def tx(self, action):
        self.writable()
        if action not in ("BEGIN", "COMMIT", "ROLLBACK"):
            raise ValueError(action)
        with self.lock:
            if self.manual == (action == "BEGIN"):
                raise ValueError("当前事务状态不允许执行此操作")
            if (
                self.pg
                and action == "COMMIT"
                and self.raw.info.transaction_status.name == "INERROR"
            ):
                raise ValueError("事务已失败，请先回滚")
            self.run(action)
            self.manual = action == "BEGIN"

    def cancel(self):
        if self.pg:
            self.raw.cancel()
        else:
            import pymysql

            # Keep the data connection alive so the script can still roll back.
            with pymysql.connect(**self._mysql_options) as control:
                if self.p.get("tls") and not control._secure:
                    raise ValueError("TLS 未启用")
                with control.cursor() as cursor:
                    cursor.execute("KILL QUERY %s", (self.raw.thread_id(),))

    @contextmanager
    def transaction(self):
        self.writable()
        with self.lock:
            if self.manual:
                raise ValueError("请先结束手动事务")
            self.run("BEGIN")
            try:
                yield
            except BaseException:
                self.raw.rollback()
                raise
            else:
                self.raw.commit()

    def objects(self):
        cond = (
            "table_schema NOT IN ('pg_catalog','information_schema') AND table_schema NOT LIKE 'pg_%'"
            if self.pg
            else "table_schema NOT IN ('sys','information_schema','performance_schema','mysql')"
        )
        if not self.pg and self.p["db"]:
            cond = "table_schema=database()"
        return self.run(
            "SELECT table_schema,table_name,table_type FROM information_schema.tables WHERE "
            + cond
            + " ORDER BY 1,2",
            limit=10000,
        )[1]

    def columns(self, obj):
        if self.pg:
            return self.run(
                """SELECT a.attname,pg_catalog.format_type(a.atttypid,a.atttypmod),
            CASE WHEN a.attnotnull THEN 'NO' ELSE 'YES' END, pg_get_expr(d.adbin,d.adrelid)
            FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace JOIN pg_attribute a ON a.attrelid=t.oid
            LEFT JOIN pg_attrdef d ON d.adrelid=t.oid AND d.adnum=a.attnum
            WHERE n.nspname=%s AND t.relname=%s AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum""",
                obj,
            )[1]
        return self.run(
            "SELECT column_name,column_type,is_nullable,column_default FROM information_schema.columns WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position",
            obj,
        )[1]

    def pk(self, obj):
        return [
            r[0]
            for r in self.run(
                """SELECT k.column_name FROM information_schema.key_column_usage k JOIN information_schema.table_constraints t
        ON k.table_schema=t.table_schema AND k.table_name=t.table_name AND k.constraint_name=t.constraint_name
        WHERE k.table_schema=%s AND k.table_name=%s AND t.constraint_type='PRIMARY KEY' ORDER BY k.ordinal_position""",
                obj,
            )[1]
        ]

    def page(self, obj, n=0, size=100, order=None, where=None):
        keys = order or [(k, False) for k in self.pk(obj)]
        filt, args = "", None
        if where:
            field = self.q(where[0])
            op = where[2] if len(where) > 2 else "等于"
            if op == "为空值":
                filt = f" WHERE {field} IS NULL"
            else:
                args = (where[1],)
                if op == "包含":
                    filt = (
                        f" WHERE strpos(CAST({field} AS text),%s)>0"
                        if self.pg
                        else f" WHERE LOCATE(%s,CAST({field} AS CHAR))>0"
                    )
                else:
                    comparison = {
                        "等于": "=",
                        "不等于": "<>",
                        "大于": ">",
                        "小于": "<",
                    }[op]
                    filt = f" WHERE {field}{comparison}%s"
        sort = (
            " ORDER BY " + ",".join(self.q(k) + (" DESC" if d else "") for k, d in keys)
            if keys
            else ""
        )
        return self.run(
            "SELECT * FROM "
            + self.name(obj)
            + filt
            + sort
            + f" LIMIT {int(size)} OFFSET {int(n)*int(size)}",
            args,
            size,
        )

    def change(self, obj, before, values):
        self.writable()
        if self.pg:
            from psycopg.types.json import Jsonb

            arg = lambda v: Jsonb(v) if isinstance(v, dict) else v
        else:
            arg = lambda v: v
        name = self.name(obj)
        with self.raw.cursor() as c:
            if before is None:
                if not values:
                    raise ValueError("未选择字段")
                cols = ",".join(map(self.q, values))
                c.execute(
                    f"INSERT INTO {name} ({cols}) VALUES ("
                    + ",".join(["%s"] * len(values))
                    + ")",
                    [arg(v) for v in values.values()],
                )
            else:
                cmp = " IS NOT DISTINCT FROM %s" if self.pg else " <=> %s"
                if not before:
                    raise ValueError("缺少旧值")
                sql = (
                    "DELETE FROM " + name
                    if values is None
                    else "UPDATE "
                    + name
                    + " SET "
                    + ",".join(self.q(k) + "=%s" for k in values)
                )
                sql += " WHERE " + " AND ".join(self.q(k) + cmp for k in before)
                c.execute(
                    sql, [arg(v) for v in [*(values or {}).values(), *before.values()]]
                )
                if c.rowcount != 1:
                    raise ValueError("原值已改变或更新无效，请重新加载")

    def redis_at(self, index):
        # SELECT on a pooled connection would leak the selection across requests.
        import redis

        if self.redis_index == index:
            return self
        if index not in self._redis_clients:
            self._redis_clients[index] = redis.Redis(**self._redis_options, db=index)
        other = copy(self)
        other.redis_index = index
        other.p = dict(self.p, db=str(index))
        other.raw = self._redis_clients[index]
        return other

    def redis_databases(self):
        from redis.exceptions import ResponseError

        try:
            info = self.raw.info("keyspace")
        except ResponseError:
            # Restricted accounts may still be permitted to SCAN the connected DB.
            return None
        return dict(
            sorted(
                (int(name[2:]), int(stats["keys"]))
                for name, stats in info.items()
                if re.fullmatch(r"db[0-9]+", name) and int(stats["keys"]) > 0
            )
        )

    def redis_keys(self, pattern="*", cursor=0):
        return self.raw.scan(cursor, match=pattern, count=150)

    def redis_value(self, k):
        return self.redis_page(k)[:3]

    def redis_page(self, k, cursor=0):
        r = self.raw
        more = None
        kind = r.type(k).decode()
        if kind == "none":
            raise ValueError("键已过期")
        if kind == "string":
            if r.strlen(k) > 4194304:
                raise ValueError("值超过 4 MiB")
            rows = [("值", r.get(k))]
        elif kind in ("hash", "set"):
            scan = r.hscan if kind == "hash" else r.sscan
            position, data = scan(k, cursor=cursor, count=200)
            more = position or None
            rows = list(data.items()) if kind == "hash" else [(x, "") for x in data]
        elif kind in ("list", "zset"):
            if kind == "list":
                rows = list(enumerate(r.lrange(k, cursor, cursor + 200), cursor))
            else:
                rows = r.zrange(k, cursor, cursor + 200, withscores=True)
            if len(rows) > 200:
                more = cursor + 200
                rows.pop()
        elif kind == "stream":
            data = r.xrange(k, min=cursor or "-", count=201)
            if len(data) > 200:
                more = data.pop()[0]
            rows = [
                (i, {display(a): display(b) for a, b in v.items()}) for i, v in data
            ]
        else:
            raise ValueError(kind)
        return kind, r.ttl(k), rows, more

    def command(self, line):
        args = shlex.split(line)
        if not args:
            raise ValueError("请输入命令")
        read = "PING GET MGET EXISTS TTL PTTL TYPE SCAN HGET HLEN HSCAN LRANGE LLEN SCARD SSCAN ZRANGE ZCARD XLEN INFO DBSIZE STRLEN".split()
        write = "SET HSET HDEL LPUSH RPUSH LSET SADD SREM ZADD ZREM EXPIRE PERSIST INCR DECR XADD".split()
        cmd = args[0].upper()
        if cmd not in read:
            self.writable()
            if cmd not in write:
                raise ValueError("请使用受支持的单键命令")
        return self.raw.execute_command(*args)
