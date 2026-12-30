"""Copy descriptive metadata without replacing target-side documentation."""


def database_comment(db):
    return db.run("""SELECT datname, pg_catalog.shobj_description(oid, 'pg_database')
           FROM pg_catalog.pg_database WHERE datname=current_database()""")[1][0]


def pg_comment(db, kind, target, text):
    from psycopg import sql

    db.run(
        "COMMENT ON "
        + kind
        + " "
        + target
        + " IS "
        + sql.Literal(text).as_string(db.raw)
    )


def copy_database_comment(plan, progress=None):
    if not plan.a.pg or (progress and progress.database_checked):
        return
    if progress:
        progress.database_checked = True
    _, text = database_comment(plan.a)
    if not text:
        return
    name, existing = database_comment(plan.b)
    if existing:
        return
    from psycopg.errors import InsufficientPrivilege

    try:
        pg_comment(plan.b, "DATABASE", plan.b.q(name), text)
    except InsufficientPrivilege:
        if not progress:
            raise
        progress.event("权限不足，已跳过数据库注释")


def table_comments(db, obj):
    if db.pg:
        rows = db.run(
            """SELECT obj_description(t.oid,'pg_class'), a.attname,
                   col_description(t.oid,a.attnum)
                FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
                JOIN pg_attribute a ON a.attrelid=t.oid
                WHERE n.nspname=%s AND t.relname=%s
                AND a.attnum>0 AND NOT a.attisdropped""",
            obj,
            limit=None,
        )[1]
        return (
            (rows[0][0], {name: comment for _, name, comment in rows if comment})
            if rows
            else (None, {})
        )
    rows = db.run(
        "SELECT table_comment FROM information_schema.tables WHERE table_schema=%s AND table_name=%s",
        obj,
    )[1]
    return (rows[0][0] if rows else None), {}


def apply_pg_comments(db, obj, table, columns):
    target = db.name(obj)
    if table:
        pg_comment(db, "TABLE", target, table)
    for name, text in columns.items():
        pg_comment(db, "COLUMN", target + "." + db.q(name), text)


def fill_existing_comments(plan, progress):
    a, b = plan.a, plan.b
    table, columns = table_comments(a, plan.src)
    if not table and not columns:
        return
    existing, fields = table_comments(b, plan.dst)
    if b.pg:
        from psycopg.errors import InsufficientPrivilege

        try:
            apply_pg_comments(
                b,
                plan.dst,
                None if existing else table,
                {k: v for k, v in columns.items() if k not in fields},
            )
        except InsufficientPrivilege:
            if not progress:
                raise
            progress.event("权限不足，已跳过表注释")
    elif table and not existing:
        from pymysql.err import OperationalError

        try:
            b.run(
                "ALTER TABLE " + b.name(plan.dst) + " COMMENT = " + b.raw.escape(table)
            )
        except OperationalError as exc:
            if not progress or exc.args[0] not in (1142, 1143):
                raise
            progress.event("权限不足，已跳过表注释")
