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
