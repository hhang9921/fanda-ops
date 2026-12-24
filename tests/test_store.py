from store import *


def test_store(tmp_path):
    s = Store(tmp_path)
    p = dict(
        id="one",
        name="x",
        user="a",
        host="localhost",
        port=22,
        kind="SSH",
        password="NeverStore",
    )
    s.save(p)
    s.save(dict(p, id="two", kind="Redis", tunnel="one"))
    s.recent("one")
    s.recent("one")
    assert len(s.all("recent")) == 1
    assert "NeverStore" not in json.dumps(s.export())
    s.restore(s.export())
    assert len(s.profiles) == 4
    import pytest

    with pytest.raises(ValueError):
        s.forget("one")
    with pytest.raises(ValueError):
        s.save(p)
    s.job("r", "test", "运行中")
    s.db.close()
    assert Store(tmp_path).jobs()[0][2] == "待核验"


def test_import_tunnel_and_secret_exclusion(tmp_path):
    s = Store(tmp_path)
    ssh = dict(id="s", name="x", user="a", host="localhost", port=22, kind="SSH")
    sql = dict(ssh, id="d", kind="MySQL", tunnel="s")
    s.restore(dict(version=1, profiles=[ssh, sql]))
    assert (
        len(s.profiles) == 2
        and next(x for x in s.profiles.values() if x["kind"] == "MySQL")["tunnel"]
        in s.profiles
    )
    import pytest

    with pytest.raises(ValueError):
        s.restore(dict(version=1, profiles=[ssh], prefs={"lines": 999999}))
    assert len(s.profiles) == 2


def test_tool_history(tmp_path):
    s = Store(tmp_path)
    for n in range(14):
        s.log_tool(
            dict(
                id=str(n),
                mode=n % 2,
                started=n,
                state="运行中" if n == 13 else "已完成",
                title="Orders",
                route="a → b",
                object="orders",
                detail="完成",
            )
        )
    s.db.close()
    s = Store(tmp_path)
    assert s.tool_history(1, "待核验")[0] == 1
    assert s.tool_history(1, "已完成", since=10)[0] == 1
    assert s.tool_history(2)[0] == 0
    assert s.tool_history(0, keyword="unknown")[0] == 0
    n, rows = s.tool_history(0, keyword="orders", page=1, size=3)
    assert n == 7 and [r["started"] for r in rows] == [6, 4, 2]
