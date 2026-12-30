"""Create data-transfer destinations from column metadata, never remote SQL scripts."""

import re
from contextlib import nullcontext
from uuid import uuid4
from transfer_comments import copy_database_comment, apply_pg_comments
from dataclasses import dataclass


@dataclass
class NewTable:
    ddl: str
    columns: list
    sequences: list
    table_comment: str | None
    column_comments: dict


def pg_column(db, name, typ, default, identity, namespace):
    if namespace != "pg_catalog" or not re.fullmatch(
        r"[a-zA-Z0-9_ ]+(?:\(-?\d+(?:,-?\d+)?\))?(?: with(?:out)? time zone)?(?:\[\])*",
        typ,
    ):
        raise ValueError(f"不支持自动建表的字段类型：{name} · {typ}")
    seq = bool(identity or (default and default.startswith("nextval(")))
    definition = typ
    if seq:
        definition += (
            " GENERATED "
            + ("ALWAYS" if identity == "a" else "BY DEFAULT")
            + " AS IDENTITY"
        )
    elif default:
        if default.lower() in {
            "true",
            "false",
            "now()",
            "current_timestamp",
            "current_date",
            "gen_random_uuid()",
        } or re.fullmatch(r"-?\d+(?:\.\d+)?", default):
            definition += " DEFAULT " + default
        else:
            literal = re.fullmatch(
                r"'((?:[^']|'')*)'(?:\:\:[a-zA-Z0-9_ .\[\](),]+)?", default
            )
            if literal:
                from psycopg import sql

                definition += " DEFAULT " + sql.Literal(
                    literal[1].replace("''", "'")
                ).as_string(db.raw)
    return definition, seq


def mysql_column(db, name, typ, default, extra, collation):
    if not re.fullmatch(
        r"[a-z0-9]+(?:\(\d+(?:,\d+)?\))?(?: unsigned)?(?: zerofill)?|(?:enum|set)\('[^'\\]*'(?:,'[^'\\]*')*\)",
        typ,
        re.I,
    ):
        raise ValueError(f"不支持自动建表的字段类型：{name} · {typ}")
    definition = typ
    if collation:
        definition += (
            " CHARACTER SET "
            + db.q(collation.split("_")[0])
            + " COLLATE "
            + db.q(collation)
        )
    if "auto_increment" in extra.lower():
        definition += " AUTO_INCREMENT"
    elif default is not None:
        if re.fullmatch(
            r"CURRENT_TIMESTAMP(?:\(\d*\))?", str(default), re.I
        ) and typ.startswith(("datetime", "timestamp")):
            definition += " DEFAULT " + default
        elif "default_generated" not in extra.lower():
            definition += " DEFAULT " + db.raw.escape(default)
    update = re.search(r"on update (CURRENT_TIMESTAMP(?:\(\d*\))?)", extra, re.I)
    if update:
        definition += " ON UPDATE " + update[1]
    return definition


def describe(plan):
    a, b = plan.a, plan.b
    if a.pg:
        query = """SELECT a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,
          pg_get_expr(d.adbin,d.adrelid),a.attidentity,tn.nspname,a.attgenerated,
          obj_description(t.oid,'pg_class'),col_description(t.oid,a.attnum)
          FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
          JOIN pg_attribute a ON a.attrelid=t.oid JOIN pg_type ty ON ty.oid=a.atttypid
          JOIN pg_namespace tn ON tn.oid=ty.typnamespace
          LEFT JOIN pg_attrdef d ON d.adrelid=t.oid AND d.adnum=a.attnum
          WHERE n.nspname=%s AND t.relname=%s AND t.relkind IN ('r','p')
          AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum"""
    else:
        query = """SELECT column_name,column_type,is_nullable='NO',column_default,
          extra,c.collation_name,generation_expression,t.table_comment,c.column_comment FROM information_schema.columns c JOIN information_schema.tables t USING (table_schema,table_name)
          WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position"""
    rows = a.run(query, plan.src, limit=None)[1]
    if not rows:
        raise ValueError("来源表不存在或没有读取字段的权限")
    fields, columns, sequences = [], [], []
    column_comments = {}
    for (
        name,
        typ,
        required,
        default,
        extra,
        attr,
        generated,
        table_comment,
        comment,
    ) in rows:
        if a.pg:
            definition, seq = pg_column(
                b, name, typ, None if generated else default, extra, attr
            )
            if seq:
                sequences.append(name)
        else:
            definition = mysql_column(b, name, typ, default, extra, attr)
        columns.append(name)
        fields.append(b.q(name) + " " + definition + (" NOT NULL" if required else ""))
        if comment:
            if a.pg:
                column_comments[name] = comment
            else:
                fields[-1] += " COMMENT " + b.raw.escape(comment)
    keys = a.pk(plan.src)
    if keys:
        fields.append("PRIMARY KEY (" + ", ".join(map(b.q, keys)) + ")")
    ddl = "CREATE TABLE " + b.name(plan.dst) + " (" + ", ".join(fields) + ")"
    if not a.pg and table_comment:
        ddl += " COMMENT = " + b.raw.escape(table_comment)
    return NewTable(ddl, columns, sequences, table_comment, column_comments)


def check_rebuild(plan):
    a, b = plan.a, plan.b
    if b.pg:
        rows = b.run(
            """SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=%s AND c.relname=%s AND c.relkind='r' AND NOT c.relispartition
            AND NOT EXISTS (SELECT 1 FROM pg_inherits WHERE inhparent=c.oid OR inhrelid=c.oid)
            AND NOT EXISTS (SELECT 1 FROM pg_constraint WHERE confrelid=c.oid AND conrelid<>c.oid)""",
            plan.dst,
        )[1]
    else:
        if (
            tuple(x.casefold() for x in plan.src)
            == tuple(x.casefold() for x in plan.dst)
            and a.run("SELECT @@server_uuid")[1] == b.run("SELECT @@server_uuid")[1]
        ):
            raise ValueError("源和目标指向同一对象")
        rows = b.run(
            """SELECT 1 FROM information_schema.tables t WHERE t.table_schema=%s AND t.table_name=%s
            AND t.table_type='BASE TABLE' AND NOT EXISTS (
            SELECT 1 FROM information_schema.key_column_usage k
            WHERE k.referenced_table_schema=t.table_schema AND k.referenced_table_name=t.table_name)""",
            plan.dst,
        )[1]
    if not rows:
        raise ValueError(
            b.name(plan.dst) + " · " + "目标表已变化或存在依赖，无法安全重建"
        )


def create_and_copy(plan, spec, tick, progress=None, *, rebuild=False):
    a, b = plan.a, plan.b
    dst = b.name(plan.dst)
    cols = " (" + ", ".join(map(b.q, spec.columns)) + ")"
    tick(("重建并写入 " if rebuild else "新建并写入 ") + dst)
    if a.pg:
        copy_database_comment(plan, progress)
        with a.lock, a.raw.transaction() if rebuild else nullcontext(), b.transaction():
            if rebuild:
                # Hold a source read lock so even two aliases of one table cannot drop it.
                a.run("SELECT 1 FROM " + a.name(plan.src) + " LIMIT 0")
                b.run("LOCK TABLE ONLY " + dst + " IN ACCESS EXCLUSIVE MODE NOWAIT")
                check_rebuild(plan)
                b.run("DROP TABLE " + dst + " RESTRICT")
            elif not b.run(
                "SELECT 1 FROM pg_namespace WHERE nspname=%s", (plan.dst[0],)
            )[1]:
                b.run("CREATE SCHEMA " + b.q(plan.dst[0]))
            b.run(spec.ddl)
            apply_pg_comments(b, plan.dst, spec.table_comment, spec.column_comments)
            if progress:
                progress.event("写入数据")
            with a.raw.cursor() as reader, b.raw.cursor() as writer:
                with reader.copy(
                    "COPY (SELECT "
                    + ", ".join(map(a.q, spec.columns))
                    + " FROM "
                    + a.name(plan.src)
                    + ") TO STDOUT"
                ) as source, writer.copy(
                    "COPY " + dst + cols + " FROM STDIN"
                ) as target:
                    count = 0
                    for line in source:
                        target.write(line)
                        count += 1
                        if count % 500 == 0:
                            if progress:
                                progress.rows(count)
                            tick(f"{dst} · {count}")
            for name in spec.sequences:
                col = b.q(name)
                b.run(
                    "SELECT setval(pg_get_serial_sequence(%s,%s),max("
                    + col
                    + "),true) FROM "
                    + dst
                    + " HAVING max("
                    + col
                    + ")>=1",
                    (dst, name),
                )
    else:
        if rebuild:
            count = replace_mysql(plan, spec, tick, progress)
        else:
            b.run(spec.ddl)
            count = write_mysql(plan, spec, dst, tick, progress)
    plan.counts["新增"] = count
    return ("重建表" if rebuild else "新建表") + f"，新增 {count}"


def replace_mysql(plan, spec, tick, progress):
    # MySQL commits DDL implicitly. Publish only a completely populated table.
    b = plan.b
    dst = b.name(plan.dst)
    temp = b.name((plan.dst[0], "fd_stage_" + uuid4().hex))
    old = b.name((plan.dst[0], "fd_old_" + uuid4().hex))
    b.run(spec.ddl.replace("CREATE TABLE " + dst, "CREATE TABLE " + temp, 1))
    try:
        count = write_mysql(plan, spec, temp, tick, progress)
        tick("替换目标表 " + dst)
        check_rebuild(plan)
        b.run(f"RENAME TABLE {dst} TO {old}, {temp} TO {dst}")
    except BaseException:
        b.run("DROP TABLE IF EXISTS " + temp)
        raise
    plan.counts["新增"] = count
    try:
        b.run("DROP TABLE " + old)
    except Exception as error:
        raise ValueError("目标表已替换，旧表未清理 " + old) from error
    return count


def write_mysql(plan, spec, dst, tick, progress):
    a, b = plan.a, plan.b
    cols = " (" + ", ".join(map(b.q, spec.columns)) + ")"
    if progress:
        progress.event("写入数据")
    if a.raw is b.raw:
        with b.transaction():
            count = b.run(
                "INSERT INTO "
                + dst
                + cols
                + " SELECT "
                + ", ".join(map(a.q, spec.columns))
                + " FROM "
                + a.name(plan.src)
            )[1][0][0]
        return count
    import pymysql

    count = 0
    insert = (
        "INSERT INTO "
        + dst
        + cols
        + " VALUES ("
        + ",".join(["%s"] * len(spec.columns))
        + ")"
    )
    with a.lock, b.transaction(), b.raw.cursor() as writer:
        with a.raw.cursor(pymysql.cursors.SSCursor) as reader:
            reader.execute(
                "SELECT "
                + ", ".join(map(a.q, spec.columns))
                + " FROM "
                + a.name(plan.src)
            )
            while batch := reader.fetchmany(200):
                tick(f"{dst} · {count}")
                writer.executemany(insert, batch)
                count += len(batch)
                if progress:
                    progress.rows(count)
    return count
