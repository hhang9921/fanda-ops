import json, sqlite3, uuid, os, threading, time
from pathlib import Path
import base64
import tempfile
import stat
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

STORAGE_NAME = "极链云枢"
APP = "帆搭运维"
CHOICES = {"theme": ("light", "dark"), "language": ("zh-CN", "en-US")}
PORTS = {
    "SSH": 22,
    "MySQL": 3306,
    "PostgreSQL": 5432,
    "Redis": 6379,
    "ClickHouse": 8123,
}
FIELDS = set(
    "id name kind host port user auth key group db tunnel tls ca readonly monitor".split()
)
PREFS = {
    "theme": "light",
    "language": "zh-CN",
    "font": 14,
    "lines": 10000,
    "interval": 2,
    "recent": True,
    "history": False,
}


def uid():
    return uuid.uuid4().hex


def clean(p):
    p = {k: v for k, v in p.items() if k in FIELDS}
    if (
        not p.get("name", "").strip()
        or not p.get("host", "").strip()
        or p.get("kind") not in PORTS
        or not 0 < int(p.get("port", 0)) < 65536
    ):
        raise ValueError("请填写名称、主机与有效端口")
    if p["kind"] != "Redis" and not p.get("user", "").strip():
        raise ValueError("用户名不能为空")
    return p


class Store:
    def __init__(self, root):
        root = Path(root)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.key_path = root / "credentials.key"
        self.lock = threading.RLock()
        self.db = sqlite3.connect(root / "config.db", check_same_thread=False)
        if self.db.execute("PRAGMA user_version").fetchone()[0] > 1:
            raise ValueError("配置来自更新版本，请升级应用后打开")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS kv(area TEXT,k TEXT,v TEXT,PRIMARY KEY(area,k));
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,title TEXT,state TEXT,detail TEXT,t INTEGER);
        UPDATE runs SET state='待核验' WHERE state IN ('运行中','暂停','排队');
        CREATE TABLE IF NOT EXISTS tool_runs(
            id TEXT PRIMARY KEY, mode INTEGER, started REAL, state TEXT, summary TEXT, details TEXT);
        CREATE INDEX IF NOT EXISTS tool_time ON tool_runs(mode,started DESC);
        UPDATE tool_runs SET state='待核验' WHERE state IN ('运行中','比对中');
        PRAGMA user_version=1;
        """)

    def all(self, a):
        with self.lock:
            return {
                k: json.loads(v)
                for k, v in self.db.execute(
                    "SELECT k,v FROM kv WHERE area=? ORDER BY rowid DESC", (a,)
                )
            }

    def get(self, a, k, d=None):
        return self.all(a).get(k, d)

    def put(self, a, k, v):
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO kv VALUES(?,?,?)",
                (a, k, json.dumps(v, ensure_ascii=False)),
            )

    def drop(self, a, k):
        with self.lock, self.db:
            self.db.execute("DELETE FROM kv WHERE area=? AND k=?", (a, k))

    @property
    def prefs(self):
        prefs = dict(PREFS, **self.all("prefs"))
        for key, options in CHOICES.items():
            if prefs[key] not in options:
                prefs[key] = PREFS[key]
        return prefs

    @property
    def profiles(self):
        return self.all("connections")

    def save(self, p):
        q = clean(p)
        with self.lock:
            prior = self.profiles.get(q["id"])
            if prior and prior["rev"] != p.get("rev"):
                raise ValueError("配置已更新，请重新打开")
            if (
                q.get("tunnel")
                and self.profiles.get(q["tunnel"], {}).get("kind") != "SSH"
            ):
                raise ValueError("SSH 引用无效")
            q["rev"] = p.get("rev", 0) + 1
            self.put("connections", q["id"], q)
            return q

    def forget(self, k):
        if any(p.get("tunnel") == k for p in self.profiles.values()) or any(
            k in [s["src"], s["dst"]] for s in self.all("plans").values()
        ):
            raise ValueError("仍有隧道或计划引用此连接")
        with self.lock, self.db:
            self.db.execute(
                "DELETE FROM kv WHERE k=? AND area IN ('connections','recent','secrets','vault')",
                (k,),
            )

    def _cipher(self, create=False):
        # Publish only a complete, owner-only key. Never overwrite an existing key.
        if create and not self.key_path.exists():
            with tempfile.NamedTemporaryFile(dir=self.key_path.parent) as tmp:
                tmp.write(AESGCM.generate_key(bit_length=256))
                tmp.flush()
                os.fsync(tmp.fileno())
                try:
                    os.link(tmp.name, self.key_path)
                except FileExistsError:
                    pass
        with os.fdopen(
            os.open(self.key_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)), "rb"
        ) as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size != 32:
                raise ValueError("本机密钥文件无效")
            if os.name == "posix" and (
                info.st_uid != os.getuid() or info.st_mode & 0o077
            ):
                raise PermissionError("本机密钥权限异常")
            return AESGCM(stream.read())

    def _binding(self, p):
        # Allow renaming/regrouping but bind each secret to its destination.
        def identity(q):
            fields = ["id", "kind", "host", "port", "user", "tunnel", "tls", "ca"]
            if q.get("kind") == "SSH":
                fields.append("auth")
                if q.get("auth") == "SSH 密钥":
                    fields.append("key")
            return [q.get(k) or "" for k in fields]

        route = [identity(p)]
        if p.get("tunnel"):
            route.append(identity(self.profiles[p["tunnel"]]))
        return json.dumps(["v1", route]).encode()

    def set_secret(self, p, password):
        k = p["id"]
        with self.lock, self.db:
            if self.profiles.get(k) != p:
                raise ValueError("连接配置已变化")
            if password:
                nonce = os.urandom(12)
                data = self._cipher(create=True).encrypt(
                    nonce, password.encode(), self._binding(p)
                )
                token = base64.b64encode(nonce + data).decode()
                self.db.execute(
                    "INSERT OR REPLACE INTO kv VALUES('secrets',?,?)",
                    (k, json.dumps(token)),
                )
            else:
                self.db.execute("DELETE FROM kv WHERE area='secrets' AND k=?", (k,))
            self.db.execute("DELETE FROM kv WHERE area='vault' AND k=?", (k,))

    def read_secret(self, p):
        token = self.get("secrets", p["id"])
        if not token:
            return None
        raw = base64.b64decode(token, validate=True)
        return self._cipher().decrypt(raw[:12], raw[12:], self._binding(p)).decode()

    def recent(self, k):
        if self.prefs["recent"]:
            self.put("recent", k, time.time())
            for old in list(self.all("recent"))[100:]:
                self.drop("recent", old)

    def job(self, k, title, state, detail=""):
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO runs VALUES(?,?,?,?,?)",
                (k, title, state, detail, int(time.time())),
            )

    def jobs(self):
        with self.lock:
            return self.db.execute(
                "SELECT * FROM runs ORDER BY rowid DESC LIMIT 200"
            ).fetchall()

    def log_tool(self, record):
        summary = " ".join(record[k] for k in ("title", "object", "route", "detail"))
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO tool_runs VALUES(?,?,?,?,?,?)",
                (
                    record["id"],
                    record["mode"],
                    record["started"],
                    record["state"],
                    summary,
                    json.dumps(record, ensure_ascii=False),
                ),
            )

    def tool_history(self, mode, state="", since=0, keyword="", page=0, size=10):
        sql = " FROM tool_runs WHERE mode=? AND started>=? AND instr(lower(summary),lower(?))>0"
        args = [mode, since, keyword]
        if state:
            sql += " AND state=?"
            args.append(state)
        with self.lock:
            count = self.db.execute("SELECT count(*)" + sql, args).fetchone()[0]
            rows = self.db.execute(
                "SELECT state,details"
                + sql
                + " ORDER BY started DESC LIMIT ? OFFSET ?",
                [*args, size, page * size],
            )
            return count, [
                dict(json.loads(data), state=status) for status, data in rows
            ]

    def export(self):
        return {
            "version": 1,
            "profiles": [clean(p) for p in self.profiles.values()],
            "prefs": self.prefs,
            "plans": [{**s, "enabled": False} for s in self.all("plans").values()],
        }

    def restore(self, b):
        if b.get("version") != 1:
            raise ValueError("未知配置版本")
        rows = [clean(p) for p in b["profiles"]]
        ids = {p["id"]: uid() for p in rows}
        if len(ids) != len(rows):
            raise ValueError("连接 ID 重复")
        ssh_ids = {p["id"] for p in rows if p["kind"] == "SSH"}
        for p in rows:
            if p.get("tunnel"):
                if p["kind"] == "SSH" or p["tunnel"] not in ssh_ids:
                    raise ValueError("隧道不存在")
                p["tunnel"] = ids[p["tunnel"]]
            p.update(id=ids[p["id"]], rev=1)
        values = [("connections", p["id"], p) for p in rows]
        for s in b.get("plans", []):
            values.append(
                (
                    "plans",
                    uid(),
                    {**s, "src": ids[s["src"]], "dst": ids[s["dst"]], "enabled": False},
                )
            )
        for k, v in b.get("prefs", {}).items():
            if k in PREFS and type(v) == type(PREFS[k]):
                if k in CHOICES and v not in CHOICES[k]:
                    continue
                if type(v) == int:
                    lo, hi = {
                        "font": (10, 30),
                        "lines": (100, 10000),
                        "interval": (1, 60),
                    }[k]
                    if not lo <= v <= hi:
                        raise ValueError("偏好参数超出范围")
                values.append(("prefs", k, v))
        with self.lock, self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO kv VALUES(?,?,?)",
                [(a, k, json.dumps(v)) for a, k, v in values],
            )


def display(v):
    if v is None:
        return "NULL"
    if isinstance(v, bytes):
        try:
            return v.decode()
        except UnicodeError:
            return "base64:" + base64.b64encode(v).decode()
    if isinstance(v, (dict, list, tuple)):
        return json.dumps(v, default=display, ensure_ascii=False)
    return str(v)
