"""Conservative, metadata-only schema diff. Never replay remote expressions."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Change:
    field: str
    source: str
    target: str
    ddl: str = ""


def indexes(db, obj):
    if db.pg:
        sql = """SELECT i.relname,a.attname FROM pg_catalog.pg_index x
        JOIN pg_class i ON i.oid=x.indexrelid JOIN pg_class t ON t.oid=x.indrelid
        JOIN pg_namespace n ON n.oid=t.relnamespace JOIN pg_am am ON am.oid=i.relam
        CROSS JOIN LATERAL unnest(x.indkey) WITH ORDINALITY k(att,seq)
        JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=k.att
        WHERE n.nspname=%s AND t.relname=%s AND NOT x.indisunique AND x.indisvalid
        AND x.indexprs IS NULL AND x.indpred IS NULL AND x.indnkeyatts=x.indnatts
        AND am.amname='btree' AND NOT EXISTS (SELECT 1 FROM unnest(x.indoption) o WHERE o<>0)
        ORDER BY i.relname,k.seq"""
    else:
        sql = """SELECT index_name,column_name FROM information_schema.statistics
        WHERE table_schema=%s AND table_name=%s AND non_unique=1 AND index_type='BTREE'
        AND index_name NOT IN (SELECT index_name FROM information_schema.statistics WHERE
        table_schema=%s AND table_name=%s AND (sub_part IS NOT NULL OR column_name IS NULL OR collation='D'))
        ORDER BY index_name,seq_in_index"""
    result = {}
    for name, col in db.run(sql, tuple(obj) if db.pg else tuple(obj) * 2)[1]:
        result.setdefault(name, []).append(col)
    return result


def changes(plan):
    a, b = plan.a, plan.b
    left, right = a.columns(plan.src), b.columns(plan.dst)
    existing = {x[0]: x for x in right}
    usable = set(existing)
    result = []
    for x in left:
        if existing.get(x[0]) == x:
            continue
        sql = ""
        if (
            x[0] not in existing
            and x[2] == "YES"
            and x[3] is None
            and re.fullmatch(
                r"(smallint|int|integer|bigint|text|date|boolean|varchar\(\d+\)|character varying\(\d+\))",
                x[1],
                re.I,
            )
        ):
            sql = (
                "ALTER TABLE "
                + b.name(plan.dst)
                + " ADD COLUMN "
                + b.q(x[0])
                + " "
                + x[1]
            )
            usable.add(x[0])
        result.append(Change(x[0], str(x[1:]), str(existing.get(x[0], "缺失")), sql))
    for x in right:
        if not any(r[0] == x[0] for r in left):
            result.append(Change(x[0], "目标独有，保留", str(x[1:])))
    ai = indexes(a, plan.src)
    bi = indexes(b, plan.dst)
    for name, cols in ai.items():
        if bi.get(name) == cols:
            continue
        ddl = ""
        if cols in bi.values():
            continue
        if name not in bi and set(cols) <= usable:
            target = name
            if (
                b.pg
                and b.run(
                    "SELECT 1 FROM pg_class t JOIN pg_namespace n ON t.relnamespace=n.oid WHERE n.nspname=%s AND t.relname=%s",
                    (plan.dst[0], name),
                )[1]
            ):
                import hashlib

                target = (
                    "jl_"
                    + hashlib.sha256(repr((plan.dst, name)).encode()).hexdigest()[:16]
                )
            ddl = (
                "CREATE INDEX "
                + b.q(target)
                + " ON "
                + b.name(plan.dst)
                + " ("
                + ", ".join(map(b.q, cols))
                + ")"
            )
        result.append(Change("索引 " + name, str(cols), str(bi.get(name, "缺失")), ddl))
    for name, cols in bi.items():
        if name not in ai and cols not in ai.values():
            result.append(Change("索引 " + name, "目标独有，保留", str(cols)))
    return result


def apply_schema(plan, preview, selected, tick):
    if preview != changes(plan):
        raise ValueError("对象已变化，请重新比对")
    n = 0
    for change in preview:
        if change.ddl and change in selected:
            tick(f"已执行 {n} 项")
            plan.b.run(change.ddl)
            n += 1
    return f"已执行 {n} 项"
