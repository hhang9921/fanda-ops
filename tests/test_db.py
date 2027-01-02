import os, getpass, pytest
from db import DB


@pytest.fixture(params=["MySQL", "PostgreSQL"])
def pair(request):
    pg = request.param == "PostgreSQL"
    port = os.getenv("JL_PG" if pg else "JL_MY")
    if not port:
        pytest.skip("请通过 tests/services.py 启动临时实例")
    p = dict(
        kind=request.param,
        user=(
            ("postgres" if os.getenv("JL_PGLITE") else getpass.getuser())
            if pg
            else "root"
        ),
        host="127.0.0.1",
        port=int(port),
        db="postgres" if pg else "",
    )
    db = DB(p)
    import uuid

    schema = "test_" + uuid.uuid4().hex[:8]
    db.run("CREATE SCHEMA " + schema)
    src = (schema, "src")
    dst = (schema, "dst")
    for t in (src, dst):
        db.run(
            "CREATE TABLE "
            + db.name(t)
            + " (id INT PRIMARY KEY, amount DECIMAL(20,2), note VARCHAR(64))"
        )
    db.change(src, None, dict(id=1, amount="12345678901234567.89", note="中文"))
    try:
        yield db, src, dst
    finally:
        db.close()


def test_sql(pair):
    d, a, b = pair
    assert d.pk(a) == ["id"] and d.columns(a)[1][0] == "amount"
    assert a in [r[:2] for r in d.objects()]
    cols, rows = d.page(a)
    assert str(rows[0][1]) == "12345678901234567.89"
    before = dict(zip(cols, rows[0]))
    with d.transaction():
        d.change(a, before, {"note": None})
    with pytest.raises(ValueError):
        with d.transaction():
            d.change(a, before, {"note": "conflict"})
    assert d.page(a)[1][0][2] is None


@pytest.fixture
def red():
    if not os.getenv("JL_RD"):
        pytest.skip("需要临时 Redis")
    d = DB(
        dict(
            kind="Redis",
            host="127.0.0.1",
            port=int(os.environ["JL_RD"]),
            user="",
            db="0",
        )
    )
    yield d
    d.close()


def test_redis(red):
    red.command('SET sample "hello world"')
    assert red.redis_value("sample") == ("string", -1, [("值", b"hello world")])
    red.command("HSET hash a b")
    assert red.redis_value("hash")[2] == [(b"a", b"b")]
    red.p["readonly"] = True
    with pytest.raises(ValueError):
        red.command("SET sample y")


from transfer import Plan, dump_rows, load_rows


def test_diff(pair):
    d, a, b = pair
    for i in range(2, 52):
        d.change(a, None, dict(id=i, note="a"))
    for i in range(1, 9):
        d.change(b, None, dict(id=i, note="b"))
    for i in (52, 53):
        d.change(b, None, dict(id=i, note="extra"))
    p = Plan(d, d, a, b)
    from collections import Counter

    assert Counter(x.action for x in p.compare()) == {
        "更新": 8,
        "新增": 43,
        "目标独有": 2,
    }
    assert d.run("SELECT count(*) FROM " + d.name(b))[1][0][0] == 10
    assert p.apply([x for x in p.diff if x.new]) == "写入 51，冲突跳过 0"
    assert len(p.compare()) == 2


def test_transfer(pair, tmp_path):
    d, a, b = pair
    d.change(a, None, dict(id=2, note=""))
    d.change(a, None, dict(id=3, note=None))
    p = Plan(d, d, a, b)
    assert "新增 3" in p.transfer()
    assert "跳过 3" in p.transfer()
    for ext in ("csv", "json"):
        f = tmp_path / ("x." + ext)
        dump_rows(d, a, f)
        d.run("DELETE FROM " + d.name(b))
        load_rows(d, b, f)
        assert d.page(a) == d.page(b)


def test_redis_sync(red):
    other = DB(dict(red.p, db="2"))
    red.raw.set(b"k:1", b"x\0y", ex=15)
    red.raw.set("k:2", "permanent")
    p = Plan(red, other, "", "")
    changes = p.redis_compare("k:*")
    p.redis_apply(changes)
    assert (
        other.raw.get("k:1") == b"x\0y"
        and 0 < other.raw.ttl("k:1") <= 15
        and other.raw.ttl("k:2") == -1
    )
    other.close()


def test_backup(pair, tmp_path):
    from backup import native_backup
    import shutil

    d, a, b = pair
    if d.pg and not (shutil.which("pg_dump") and shutil.which("pg_restore")):
        pytest.skip("未安装 PostgreSQL 客户端工具")
    if d.pg:
        d.run("CREATE DATABASE backup_fixture")
        target = DB(dict(d.p, db="backup_fixture"))
    else:
        d.p["db"] = a[0]
        d.run("CREATE DATABASE backup_fixture")
        target = DB(dict(d.p, db="backup_fixture"))
    try:
        f = tmp_path / "copy"
        native_backup(d, f, "", False, lambda _: None)
        assert f.stat().st_size > 0
        native_backup(target, f, "", True, lambda _: None)
        assert target.page(a if d.pg else ("backup_fixture", "src")) == d.page(a)
    finally:
        target.close()


def test_transaction(pair):
    d, a, b = pair
    d.tx("BEGIN")
    d.query("DELETE FROM " + d.name(a))
    assert d.query("SELECT * FROM " + d.name(a))[1] == []
    d.tx("ROLLBACK")
    assert len(d.query("SELECT * FROM " + d.name(a))[1]) == 1


def test_changed_before_sync(pair):
    d, a, b = pair
    p = Plan(d, d, a, b)
    p.compare()
    d.change(b, None, dict(id=1, note="other"))
    assert "冲突跳过 1" in p.apply(p.diff)
    assert d.page(b)[1][0][-1] == "other"


def test_many_and_composite(pair):
    d, a, b = pair
    for x in [a, b]:
        d.run("DROP TABLE " + d.name(x))
        d.run(
            "CREATE TABLE "
            + d.name(x)
            + " (region INT, id INT, v INT, PRIMARY KEY(region,id))"
        )
    with d.raw.cursor() as c:
        c.executemany(
            "INSERT INTO " + d.name(a) + " VALUES (%s,%s,%s)",
            [(i // 33, i % 33, i) for i in range(405)],
        )
    p = Plan(d, d, a, b)
    assert len(p.compare()) == 405
    assert p.transfer() == "新增 405，跳过 0"
    assert p.compare() == []


def test_redis_expiry(red):
    y = DB(dict(red.p, db="4"))
    red.raw.set("ttl", "equal", ex=120)
    y.raw.set("ttl", "equal")
    p = Plan(red, y, "", "")
    changes = p.redis_compare("ttl")
    assert len(changes) == 1
    p.redis_apply(changes)
    assert 0 < y.raw.ttl("ttl") <= 120
    y.close()


def test_schema(pair):
    from schema import changes, apply_schema

    d, a, b = pair
    d.run("ALTER TABLE " + d.name(a) + " ADD COLUMN tag VARCHAR(23)")
    d.run("CREATE INDEX idx_tag ON " + d.name(a) + "(tag)")
    d.run("ALTER TABLE " + d.name(b) + " ADD COLUMN legacy TEXT")
    plan = Plan(d, d, a, b)
    diff = changes(plan)
    assert len([x for x in diff if x.ddl]) == 2
    apply_schema(plan, diff, diff, lambda _: None)
    assert "legacy" in [x[0] for x in d.columns(b)]
    with pytest.raises(ValueError):
        apply_schema(plan, diff, diff, lambda _: None)


def test_field_selection(pair):
    d, a, b = pair
    d.change(b, None, dict(id=1, note="old", amount="1.23"))
    p = Plan(d, d, a, b)
    edits = p.compare()
    edits[0].fields = ("note",)
    p.apply(edits)
    assert str(d.page(b)[1][0][1]) == "1.23"
    assert d.page(b)[1][0][2] == "中文"


def test_mapping(pair, tmp_path):
    d, a, b = pair
    f = tmp_path / "items.csv"
    f.write_text("item,title,omit\n23,hello,42\n")
    load_rows(d, b, f, mapping={"item": "id", "title": "note", "omit": None})
    assert d.page(b)[1][0] == (23, None, "hello")


def test_large_page_and_cancel_transfer(pair):
    d, a, b = pair
    if d.pg:
        d.run("INSERT INTO " + d.name(a) + "(id) SELECT generate_series(2,1000000)")
    else:
        total = 1
        while total < 1000000:
            d.run(
                "INSERT INTO "
                + d.name(a)
                + "(id) SELECT id+"
                + str(total)
                + " FROM "
                + d.name(a)
                + " WHERE id<="
                + str(min(total, 1000000 - total))
            )
            total *= 2
    for n in range(100):
        cols, data = d.page(a, n)
        assert data[0][0] == n * 100 + 1 and len(data) == 100
    assert d.page(a, 9999)[1][-1][0] == 1000000
    p = Plan(d, d, a, b)
    calls = []

    def stop(detail):
        calls.append(detail)
        if len(calls) == 3:
            raise InterruptedError()

    with pytest.raises(InterruptedError):
        p.transfer(stop)
    assert d.run("SELECT COUNT(*) FROM " + d.name(b))[1][0][0] == 400


@pytest.mark.parametrize("kind", ["list", "set", "zset", "hash", "stream"])
def test_member_pages(red, kind):
    key = "pages:" + kind
    pipe = red.raw.pipeline()
    for i in range(1100):
        v = str(i)
        if kind == "list":
            pipe.rpush(key, v)
        elif kind == "set":
            pipe.sadd(key, v)
        elif kind == "zset":
            pipe.zadd(key, {v: i})
        elif kind == "hash":
            pipe.hset(key, v, v)
        else:
            pipe.xadd(key, {"v": v})
    pipe.execute()
    cursor = 0
    seen = set()
    for n in range(20):
        typ, ttl, rows, cursor = red.redis_page(key, cursor)
        assert typ == kind
        for a, b in rows:
            seen.add(int(b["v"] if kind == "stream" else a))
        if cursor is None:
            break
    assert 0 < n < 19 and cursor is None and seen == set(range(1100))


@pytest.mark.parametrize("secret", ["test-only！", " 中文é！ ", "ascii!"])
def test_mysql_password_encoding(secret):
    import pymysql
    import uuid

    port = os.getenv("JL_MY")
    if not port:
        pytest.skip("需要临时 MySQL")
    profile = dict(kind="MySQL", host="127.0.0.1", port=int(port), user="root", db="")
    admin = DB(profile)
    user = "jl_test_" + uuid.uuid4().hex[:12]
    try:
        admin.run("CREATE USER %s@'127.0.0.1' IDENTIFIED BY %s", (user, secret))
        try:
            account = dict(profile, user=user)
            client = DB(account, secret)
            try:
                assert client.run("SELECT 1")[1][0][0] == 1
            finally:
                client.close()
            if "！" in secret:
                with pytest.raises(pymysql.err.OperationalError) as exc:
                    DB(account, secret.replace("！", "!"))
                assert exc.value.args[0] == 1045
        finally:
            admin.run("DROP USER %s@'127.0.0.1'", (user,))
    finally:
        admin.close()


def test_mysql_visible_databases():
    port = os.getenv("JL_MY")
    if not port:
        pytest.skip("需要临时 MySQL")
    p = dict(kind="MySQL", host="127.0.0.1", port=int(port), user="root", db="")
    admin = DB(p)
    try:
        for name in ("visible", "granted_empty", "private_db"):
            admin.run("CREATE DATABASE " + name)
        admin.run("CREATE TABLE visible.items (id INT)")
        admin.run("CREATE USER 'browser'@'127.0.0.1' IDENTIFIED BY 'temporary'")
        for name in ("visible", "granted_empty"):
            admin.run("GRANT SELECT ON " + name + ".* TO 'browser'@'127.0.0.1'")
        for default in ("", "visible"):
            client = DB(dict(p, user="browser", db=default), "temporary")
            try:
                names = client.databases()
                assert (
                    "granted_empty" in names
                    and "visible" in names
                    and "private_db" not in names
                )
                assert client.catalog("visible", "表")[0][0] == "items"
                assert not client.catalog("granted_empty", "表")
            finally:
                client.close()
    finally:
        admin.close()


def test_create_database_guards(monkeypatch):
    import threading

    db = DB.__new__(DB)
    db.pg = db.redis = db.manual = False
    db.lock = threading.RLock()
    db.p = {"readonly": True}
    statements = []
    monkeypatch.setattr(db, "run", statements.append)

    def create(name="demo", charset="utf8mb4", collation="utf8mb4_unicode_ci"):
        db.create_database(name, charset, collation)

    with pytest.raises(ValueError, match="只读"):
        create()
    db.p["readonly"] = False
    db.manual = True
    with pytest.raises(ValueError, match="事务"):
        create()
    db.manual = False
    for name in [" ", "x" * 65, "a/b", "a.b", "a\\b", "a\0b"]:
        with pytest.raises(ValueError):
            create(name)
    with pytest.raises(ValueError):
        create(charset="utf8mb4;")
    with pytest.raises(ValueError):
        create(collation="utf8mb4_bin --")
    assert not statements
    create("a`b")
    assert statements == [
        "CREATE DATABASE `a``b` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
    ]


def test_clickhouse_ddl():
    from clickhouse_db import create_sql

    fields = [("d", "Date", False, "today()", ""), ("id", "UInt64", False, "", "设备")]
    ddl = create_sql("a", "events", fields, ["id"], "d")
    assert "PARTITION BY toYYYYMM(`d`)" in ddl
    assert "ORDER BY (`id`)" in ddl
    assert create_sql("a", "t", fields, [], "", True).endswith("ORDER BY tuple()")
    for columns, order in [
        (fields, []),
        (fields, ["missing"]),
        (fields, ["id", "id"]),
        (fields * 2, ["id"]),
        ([("id", "UInt64", True, "", "")], ["id"]),
        ([("id", "String) ENGINE=Memory --", False, "", "")], ["id"]),
    ]:
        with pytest.raises(ValueError):
            create_sql("default", "t", columns, order, "")


def test_clickhouse_http():
    from clickhouse_db import ClickHouse, create_sql, qualified
    from concurrent.futures import ThreadPoolExecutor
    from decimal import Decimal
    import uuid

    if not os.getenv("JL_CH"):
        pytest.skip("需要临时 ClickHouse")
    p = dict(
        kind="ClickHouse",
        host="127.0.0.1",
        port=int(os.environ["JL_CH"]),
        user="default",
    )
    d = ClickHouse(p)
    other = "test_" + uuid.uuid4().hex[:10]
    d.query_in("CREATE DATABASE " + other, "default")
    obj = (other, "t`name")
    ddl = create_sql(
        *obj,
        [
            ("id", "UInt64", False, "", ""),
            ("text", "String", False, "it's fine", "'中文"),
        ],
        ["id"],
        "",
    )
    d.query_in(ddl, other)
    with pytest.raises(ValueError, match="ALREADY_EXISTS"):
        d.query_in(ddl, other)
    d.query_in(
        "INSERT INTO " + qualified(obj) + " (id) SELECT number FROM numbers(100)", other
    )
    assert d.columns(obj)[1][3] == "'中文"
    assert len(d.page(obj, where=("text", "it's fine", "等于"))[1]) == 100
    assert not d.page(obj, where=("text", "' OR 1=1 --", "等于"))[1]
    assert len(d.query_in("SELECT number FROM numbers(3000)", other)[1]) == 1000
    assert d.query_in("SELECT toDecimal64('1234.560',3), [1,2], NULL", other)[1][0] == [
        Decimal("1234.560"),
        [1, 2],
        None,
    ]
    with ThreadPoolExecutor(2) as pool:
        assert list(
            pool.map(
                lambda db: d.query_in("SELECT currentDatabase()", db)[1][0][0],
                ["default", other],
            )
        ) == ["default", other]
    with pytest.raises(ValueError):
        d.query_in("SELECT 1; SELECT 2", other)
    reader = ClickHouse(dict(p, user="reader"), "demo")
    assert reader.readonly and reader.query_in("SELECT 1", other)[1] == [[1]]
    with pytest.raises(ValueError, match="只读"):
        reader.query_in(ddl, other)
    reader.close()
    ro = ClickHouse(dict(p, readonly=True))
    assert ro.query_in("SELECT 1", other)[1] == [[1]]
    with pytest.raises(ValueError, match="只读"):
        ro.query_in(ddl, other)
    with pytest.raises(ValueError, match="READONLY"):
        ro.request("CREATE TABLE blocked (id UInt64) ENGINE=Memory", other)
    ro.close()
    d.close()
    with pytest.raises(ValueError, match="关闭"):
        d.databases()


def test_clickhouse_tls_cancel():
    import ssl
    import uuid
    import time
    from concurrent.futures import ThreadPoolExecutor
    from clickhouse_db import ClickHouse

    if not os.getenv("JL_CH_TLS"):
        pytest.skip("需要临时 ClickHouse HTTPS")
    profile = dict(
        kind="ClickHouse",
        host="127.0.0.1",
        port=int(os.environ["JL_CH_TLS"]),
        user="default",
        tls=True,
    )
    with pytest.raises(ssl.SSLCertVerificationError):
        ClickHouse(profile)
    d = ClickHouse(dict(profile, ca=os.environ["JL_CH_CA"]))
    query_id = uuid.uuid4().hex
    with ThreadPoolExecutor(1) as pool:
        task = pool.submit(
            d.query_in,
            "SELECT sleepEachRow(0.1) FROM numbers(50) SETTINGS max_block_size=1",
            "default",
            query_id,
        )
        for _ in range(50):
            if d.request(
                "SELECT query_id FROM system.processes WHERE query_id='"
                + query_id
                + "'"
            )[1]:
                break
            time.sleep(0.02)
        else:
            raise AssertionError("Query did not start")
        d.cancel(query_id)
        with pytest.raises(ValueError, match="(?i)cancel"):
            task.result(timeout=4)
    assert d.query_in("SELECT 1", "default")[1] == [[1]]
    d.close()


def test_pg_create_database_guards(monkeypatch):
    import threading

    d = DB.__new__(DB)
    d.pg = True
    d.redis = d.manual = False
    d.p = {"readonly": True}
    d.lock = threading.RLock()
    statements = []

    def execute(sql, args=None):
        if args:
            return [], [(63, len(args[0].encode()))]
        statements.append(sql)

    monkeypatch.setattr(d, "run", execute)
    with pytest.raises(ValueError, match="只读"):
        d.create_database("demo")
    d.p["readonly"] = False
    d.manual = True
    with pytest.raises(ValueError, match="事务"):
        d.create_database("demo")
    d.manual = False
    for invalid in (" ", "a\0b", "库" * 22):
        with pytest.raises(ValueError):
            d.create_database(invalid)
    d.create_database('Demo "数据"')
    assert statements == ['CREATE DATABASE "Demo ""数据"""']


def test_create_and_copy(pair):
    from new_table import describe, create_and_copy

    d, a, _ = pair
    dest = DB(d.p)
    try:
        src = (a[0], "orders")
        dst = (a[0], "orders_copy")
        auto = "bigserial" if d.pg else "bigint auto_increment"
        payload = "jsonb" if d.pg else "json"
        d.run(
            f"CREATE TABLE {d.name(src)} (id {auto} PRIMARY KEY, label varchar(32) NOT NULL DEFAULT 'ok', payload {payload}, amount decimal(10,2))"
        )
        d.run("INSERT INTO " + d.name(src) + " (payload) VALUES ('[1,2]')")
        p = Plan(d, dest, src, dst)
        spec = describe(p)
        assert not dest.columns(dst)
        create_and_copy(p, spec, lambda _: None)
        assert p.counts["新增"] == 1 and dest.page(dst)[1] == d.page(src)[1]
        assert p.transfer() == "新增 0，跳过 1"
        dest.run("INSERT INTO " + dest.name(dst) + " (label) VALUES ('two')")
        assert dest.page(dst)[1][-1][0] == 2
        with pytest.raises(Exception):
            create_and_copy(p, spec, lambda _: None)
        assert len(dest.page(dst)[1]) == 2
        src = (a[0], "events")
        dst = (a[0], "events_copy")
        d.run("CREATE TABLE " + d.name(src) + " (message text)")
        d.run("INSERT INTO " + d.name(src) + " VALUES ('abc'),('abc')")
        p = Plan(d, dest, src, dst)
        create_and_copy(p, describe(p), lambda _: None)
        assert dest.page(dst)[1] == d.page(src)[1]
    finally:
        dest.close()


def test_create_and_copy_comments(pair):
    from new_table import describe, create_and_copy
    from table_metadata import snapshot
    from transfer_comments import pg_comment

    d, a, b = pair
    dest = DB(d.p)
    try:
        text = "订单 '测试' 100% \\路径\n第二行"
        field = "姓名's 中文"

        def set_table(db, obj, value):
            if db.pg:
                pg_comment(db, "TABLE", db.name(obj), value)
            else:
                db.run(
                    "ALTER TABLE " + db.name(obj) + " COMMENT = " + db.raw.escape(value)
                )

        set_table(d, a, text)
        if d.pg:
            pg_comment(d, "COLUMN", d.name(a) + ".note", field)
        else:
            d.run(
                "ALTER TABLE "
                + d.name(a)
                + " MODIFY note varchar(64) COMMENT "
                + d.raw.escape(field)
            )
        new = (a[0], "with_comments")
        p = Plan(d, dest, a, new)
        create_and_copy(p, describe(p), lambda _: None)
        rows, _ = snapshot(dest, new)
        assert rows[0][6] == text and rows[2][4] == field
        existing = Plan(d, dest, a, b)
        existing.transfer()
        rows, _ = snapshot(dest, b)
        assert rows[0][6] == text
        if d.pg:
            assert rows[2][4] == field
        set_table(dest, b, "保留此注释")
        existing.transfer()
        assert snapshot(dest, b)[0][0][6] == "保留此注释"
    finally:
        dest.close()


def test_rebuild_selected_table(pair):
    from new_table import check_rebuild, create_and_copy, describe
    from dataclasses import replace

    d, a, b = pair
    dest = DB(d.p)
    try:
        dest.run("INSERT INTO " + dest.name(b) + " (id,note) VALUES (99,'keep')")
        dest.run("ALTER TABLE " + dest.name(b) + " ADD COLUMN obsolete INT")
        before = dest.page(b)
        p = Plan(d, dest, a, b)
        check_rebuild(p)
        spec = describe(p)
        # Force a read failure after creating the replacement.
        broken = replace(spec, columns=["missing_field"])
        with pytest.raises(Exception):
            create_and_copy(p, broken, lambda _: None, rebuild=True)
        assert dest.page(b) == before
        create_and_copy(p, spec, lambda _: None, rebuild=True)
        assert dest.page(b) == d.page(a)
        assert dest.columns(b) == d.columns(a)
        if not d.pg:
            assert not [
                t
                for t in dest.catalog(b[0], "表")
                if t[0].startswith(("fd_old_", "fd_stage_"))
            ]
        child = (b[0], "child")
        dest.run(
            "CREATE TABLE "
            + dest.name(child)
            + " (parent_id integer, FOREIGN KEY (parent_id) REFERENCES "
            + dest.name(b)
            + "(id))"
        )
        with pytest.raises(ValueError, match="依赖"):
            check_rebuild(p)
        assert dest.page(b) == d.page(a)
    finally:
        dest.close()


def test_sql_script(pair):
    from sql_script import Script, statements

    d, a, b = pair
    table = d.name(b)

    def run(sql):
        return Script(statements(sql)).run(d, d.p["db"] if d.pg else a[0])

    result = run(
        "-- test;\nSTART TRANSACTION; INSERT INTO "
        + table
        + " (id,note) VALUES (2,'a;b'); SELECT note FROM "
        + table
        + "; COMMIT; -- end"
    )
    assert not result.error and len(result.entries) == 4
    assert result.result[1][0][0] == "a;b" and not d.manual
    result = run(f"BEGIN; DELETE FROM {table}; SELECT * FROM missing_table; COMMIT;")
    assert (
        result.error
        and len(result.entries) == 3
        and result.rollback == "本次事务已回滚"
    )
    assert not d.manual and d.query(f"SELECT id FROM {table}")[1][0][0] == 2
    d.tx("BEGIN")
    result = run(f"DELETE FROM {table}; SELECT * FROM missing_table; COMMIT;")
    assert result.error and d.manual
    d.tx("ROLLBACK")
    assert not run(f"BEGIN; DELETE FROM {table}; ROLLBACK;").error
    assert d.query(f"SELECT id FROM {table}")[1][0][0] == 2
    if d.pg:
        d.run(
            f"ALTER TABLE {table} ADD COLUMN created_at timestamp, ADD COLUMN updated_at timestamp"
        )
        result = run(f"""BEGIN;
SET LOCAL lock_timeout = '3s';
ALTER TABLE {table}
    ALTER COLUMN created_at SET DEFAULT statement_timestamp(),
    ALTER COLUMN updated_at SET DEFAULT statement_timestamp();
COMMIT;""")
        assert not result.error and len(result.entries) == 4 and not d.manual
        assert all(
            d.run(
                f"INSERT INTO {table} (id) VALUES (3) RETURNING created_at,updated_at"
            )[1][0]
        )
    else:
        with pytest.raises(ValueError, match="隐式提交"):
            run(
                f"BEGIN; DELETE FROM {table}; /* note */ ALTER TABLE {table} ADD COLUMN c int; COMMIT;"
            )
        assert not d.manual
    d.p["readonly"] = True
    with pytest.raises(ValueError, match="只读"):
        run(f"SELECT 1; DELETE FROM {table}")


def test_sql_script_cancel(pair, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from sql_script import Script, statements
    import threading, time

    d, _, b = pair
    table = d.name(b)
    delay = "pg_sleep" if d.pg else "SLEEP"
    job = Script(
        statements(
            f"BEGIN; INSERT INTO {table} (id) VALUES (9); SELECT {delay}(5); COMMIT;"
        )
    )
    started = threading.Event()
    execute = d.execute_statement

    def observe(part):
        if part.read:
            started.set()
        return execute(part)

    monkeypatch.setattr(d, "execute_statement", observe)
    with ThreadPoolExecutor(1) as pool:
        task = pool.submit(job.run, d, None)
        assert started.wait(3)
        time.sleep(0.2)
        job.cancel(d)
        report = task.result(timeout=3)
    assert report.error and report.rollback == "本次事务已回滚"
    assert not d.manual and d.query(f"SELECT id FROM {table}")[1] == []
