from db import *
from pathlib import Path
from dataclasses import dataclass
import tempfile, subprocess, shutil, hashlib


@dataclass
class Delta:
    action: str
    key: object
    old: object
    new: object
    fields: tuple | None = None


def lookup(db, obj, keys, values):
    names, data = db.run(
        "SELECT * FROM "
        + db.name(obj)
        + " WHERE "
        + " AND ".join(db.q(k) + "=%s" for k in keys),
        tuple(values),
    )
    return dict(zip(names, data[0])) if data else None


def lookup_many(db, obj, keys, rows):
    col = ",".join(map(db.q, keys))
    group = "(" + ",".join(["%s"] * len(keys)) + ")"
    args = [x[k] for x in rows for k in keys]
    sql = (
        "SELECT * FROM "
        + db.name(obj)
        + " WHERE ("
        + col
        + ") IN ("
        + ",".join([group] * len(rows))
        + ")"
    )
    fields, data = db.run(sql, args, len(rows) + 1)
    result = {}
    for row in data:
        values = dict(zip(fields, row))
        key = tuple(values[k] for k in keys)
        result[key] = values
    if set(result) - {tuple(x[k] for k in keys) for x in rows}:
        raise ValueError("两端主键排序或大小写规则不一致，已停止")
    return result


def batches(db, obj, size=200):
    idx = 0
    last = None
    keys = db.pk(obj)
    while True:
        if keys:
            names = ",".join(map(db.q, keys))
            where = (
                ""
                if last is None
                else " WHERE (" + names + ") > (" + ",".join(["%s"] * len(keys)) + ")"
            )
            cols, rows = db.run(
                "SELECT * FROM "
                + db.name(obj)
                + where
                + " ORDER BY "
                + names
                + " LIMIT "
                + str(size),
                last,
                size,
            )
            if rows:
                last = tuple(rows[-1][cols.index(k)] for k in keys)
        else:
            cols, rows = db.page(obj, idx, size)
        if not rows:
            return
        batch = []
        n = 0
        for row in rows:
            item = dict(zip(cols, row))
            length = sum(len(display(v).encode()) for v in row)
            if length > 4194304:
                raise ValueError("单行超过 4 MiB，请单独处理")
            if n + length > 4194304:
                yield batch
                batch = []
                n = 0
            batch.append(item)
            n += length
        if batch:
            yield batch
        if len(rows) < size:
            return
        idx += 1


class Plan:
    def __init__(self, a, b, src, dst):
        self.a = a
        self.b = b
        self.src = src
        self.dst = dst
        if a.p["kind"] != b.p["kind"]:
            raise ValueError("只支持同类型传输")
        b.writable()
        if self.a.manual or self.b.manual:
            raise ValueError("请先结束手动事务")
        if src == dst:
            if a.redis:
                x = a.raw.info("server")["run_id"]
                y = b.raw.info("server")["run_id"]
                same = x == y and int(a.p["db"] or 0) == int(b.p["db"] or 0)
            else:
                sql = (
                    "SELECT current_database(),inet_server_addr(),inet_server_port()"
                    if a.pg
                    else "SELECT @@server_uuid"
                )
                same = a.run(sql)[1] == b.run(sql)[1]
            if same:
                raise ValueError("源和目标指向同一对象")
        self.diff = []
        self.keys = []
        self.counts = {"新增": 0, "更新": 0, "目标独有": 0}

    def validate(self, *, for_insert=False):
        self.keys = self.a.pk(self.src)
        if not self.keys or self.keys != self.b.pk(self.dst):
            raise ValueError("两表必须具有一致的主键")
        left, right = self.a.columns(self.src), self.b.columns(self.dst)
        if for_insert:
            self.json_fields = {
                name for name, typ, *_ in left if self.b.pg and typ in ("json", "jsonb")
            }
            left, right = ([c[:3] for c in cols] for cols in (left, right))
        if left != right:
            raise ValueError("表结构存在差异，请先核对结构")

    def compare(self, tick=lambda _: None, include_extra=True):
        self.validate()
        self.diff = []
        amount = 0
        seen = 0
        for inverse in range(2 if include_extra else 1):
            a, b, s, t = (
                (self.b, self.a, self.dst, self.src)
                if inverse
                else (self.a, self.b, self.src, self.dst)
            )
            for batch in batches(a, s):
                tick(f"已比对 {seen} 行")
                matches = lookup_many(b, t, self.keys, batch)
                for new in batch:
                    seen += 1
                    key = tuple(new[k] for k in self.keys)
                    old = matches.get(key)
                    if new == old or inverse and old:
                        continue
                    change = (
                        Delta("目标独有", key, new, None)
                        if inverse
                        else Delta("新增" if old is None else "更新", key, old, new)
                    )
                    self.diff.append(change)
                    amount += len(str(change).encode())
                    if amount > 8388608 or len(self.diff) > 10000:
                        raise ValueError("差异超出预览上限，请缩小范围或使用传输")
        return self.diff

    def apply(self, selected, tick=lambda _: None):
        self.validate()
        ok = conflicts = 0
        for i in range(0, len(selected), 100):
            tick(f"已提交 {ok}，冲突 {conflicts}")
            checked = []
            for d in selected[i : i + 100]:
                if (
                    lookup(self.a, self.src, self.keys, d.key) != d.new
                    or lookup(self.b, self.dst, self.keys, d.key) != d.old
                ):
                    conflicts += 1
                else:
                    checked.append(d)
            with self.b.transaction():
                for d in checked:
                    values = d.new
                    if d.old and d.new:
                        values = {
                            k: v
                            for k, v in d.new.items()
                            if d.old[k] != v and (d.fields is None or k in d.fields)
                        }
                        if not values:
                            continue
                    self.b.change(self.dst, d.old, values)
            for x in checked:
                if x.fields != ():
                    self.counts[x.action] += 1
                    ok += 1
        return f"写入 {ok}，冲突跳过 {conflicts}"

    def transfer(self, tick=lambda _: None, progress=None):
        from transfer_comments import copy_database_comment, fill_existing_comments

        self.validate(for_insert=True)
        copy_database_comment(self, progress)
        fill_existing_comments(self, progress)
        ok = skip = 0
        for batch in batches(self.a, self.src):
            tick(f"已提交 {ok}，跳过 {skip}")
            keys = lookup_many(self.b, self.dst, self.keys, batch)
            fresh = [
                item for item in batch if tuple(item[k] for k in self.keys) not in keys
            ]
            if fresh:
                columns = list(fresh[0])
                sql = (
                    "INSERT INTO "
                    + self.b.name(self.dst)
                    + " ("
                    + ",".join(map(self.b.q, columns))
                    + (
                        ") OVERRIDING SYSTEM VALUE VALUES ("
                        if self.b.pg
                        else ") VALUES ("
                    )
                    + ",".join(["%s"] * len(columns))
                    + ")"
                )
                with self.b.transaction(), self.b.raw.cursor() as cur:
                    if self.json_fields:
                        from psycopg.types.json import Jsonb

                        for row in fresh:
                            for name in self.json_fields:
                                if row[name] is not None:
                                    row[name] = Jsonb(row[name])
                    cur.executemany(sql, [tuple(row.values()) for row in fresh])
            self.counts["新增"] += len(fresh)
            ok += len(fresh)
            skip += len(batch) - len(fresh)
            if progress:
                progress.rows(ok + skip, ok, skip)
        return f"新增 {ok}，跳过 {skip}"

    def redis_compare(self, pattern="*", exclude="", tick=lambda _: None):
        import fnmatch

        seen = set()
        self.diff = []
        size = 0
        for k in self.a.raw.scan_iter(match=pattern, count=100):
            if k in seen or any(
                fnmatch.fnmatchcase(k, x.strip().encode())
                for x in exclude.split(",")
                if x.strip()
            ):
                continue
            seen.add(k)
            if len(seen) > 20000:
                raise ValueError("请缩小扫描范围")
            if len(seen) % 100 == 1:
                tick(f"已扫描 {len(seen)}")
            new = self.a.raw.dump(k)
            old = self.b.raw.dump(k)
            if new is None:
                continue
            if new == old:
                left, right = self.a.raw.pttl(k), self.b.raw.pttl(k)
                if left == right or (
                    left >= 0 and right >= 0 and abs(left - right) < 1000
                ):
                    continue
            size += len(new) + len(old or b"")
            if size > 8388608:
                raise ValueError("预览超过上限")
            self.diff.append(Delta("更新" if old else "新增", k, old, new))
        return self.diff

    def redis_apply(self, selected, tick=lambda _: None):
        from redis.exceptions import WatchError

        ok = skip = 0
        for d in selected:
            tick(f"已写入 {ok} 个键")
            start = time.monotonic()
            with self.a.raw.pipeline() as src:
                value, ttl = src.dump(d.key).pttl(d.key).execute()
            if value != d.new or ttl == -2:
                skip += 1
                continue
            with self.b.raw.pipeline() as dst:
                try:
                    dst.watch(d.key)
                    if dst.dump(d.key) != d.old:
                        skip += 1
                        continue
                    ms = ttl - int((time.monotonic() - start) * 1000)
                    if ttl != -1 and ms <= 0:
                        skip += 1
                        continue
                    dst.multi()
                    dst.restore(
                        d.key, 0 if ttl == -1 else ms, value, replace=d.old is not None
                    )
                    dst.execute()
                    self.counts[d.action] += 1
                    ok += 1
                except WatchError:
                    skip += 1
        return f"写入 {ok}，过期或冲突 {skip}"


def dump_rows(db, obj, path, tick=lambda _: None):
    f = Path(path)
    temp = f.with_name(f.name + "." + uuid.uuid4().hex + ".tmp")
    total = 0
    try:
        with temp.open("x", encoding="utf-8", newline="") as out:
            js = f.suffix.lower() in (".json", ".jsonl")
            if js:
                out.write("[")
            else:
                w = csv.writer(out, quoting=csv.QUOTE_NOTNULL)
                w.writerow([x[0] for x in db.columns(obj)])
            for batch in batches(db, obj):
                tick(f"已导出 {total} 行")
                for item in batch:
                    if js:
                        if total:
                            out.write(",\n")
                        json.dump(item, out, ensure_ascii=False, default=display)
                    else:
                        w.writerow(
                            [
                                display(x) if x is not None else None
                                for x in item.values()
                            ]
                        )
                    total += 1
            if js:
                out.write("]")
        os.replace(temp, f)
        return f"已导出 {total} 行"
    finally:
        temp.unlink(missing_ok=True)


def input_rows(path):
    f = Path(path)
    with f.open(encoding="utf-8-sig", newline="") as inp:
        if f.suffix.lower() == ".json":
            if f.stat().st_size > 8388608:
                raise ValueError("JSON 超过 8 MiB，请使用 CSV")
            yield from json.load(inp)
        else:
            yield from csv.DictReader(inp, quoting=csv.QUOTE_NOTNULL, strict=True)


def load_rows(db, obj, path, tick=lambda _: None, mapping=None):
    cols = {r[0] for r in db.columns(obj)}
    i = 0
    with db.transaction():
        for i, r in enumerate(input_rows(path), 1):
            if i % 100 == 1:
                tick(f"校验并导入 {i}")
            if mapping is not None:
                if not isinstance(r, dict) or set(r) != set(mapping):
                    raise ValueError(f"第 {i} 行字段不同")
                r = {mapping[k]: v for k, v in r.items() if mapping[k]}
            if not isinstance(r, dict) or not r or set(r) - cols:
                raise ValueError(f"第 {i} 行字段不匹配")
            try:
                db.change(obj, None, r)
            except Exception as e:
                raise ValueError(f"第 {i} 行失败，事务已请求回滚") from e
    return f"导入 {i} 行"
