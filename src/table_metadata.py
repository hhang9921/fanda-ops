"""Read table design metadata for one schema-qualified object."""


def snapshot(db, obj):
    if db.pg:
        sql = """SELECT a.attname, pg_catalog.format_type(a.atttypid,a.atttypmod),
               a.attnotnull, a.attgenerated <> '', col_description(t.oid,a.attnum),
               pg_get_expr(d.adbin,d.adrelid), obj_description(t.oid,'pg_class'), t.relkind
               FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
               JOIN pg_attribute a ON a.attrelid=t.oid
               LEFT JOIN pg_attrdef d ON d.adrelid=t.oid AND d.adnum=a.attnum
               WHERE n.nspname=%s AND t.relname=%s AND a.attnum>0 AND NOT a.attisdropped
               ORDER BY a.attnum"""
    else:
        sql = """SELECT c.column_name,c.column_type,c.is_nullable='NO',
               c.generation_expression<>'',c.column_comment,c.column_default,t.table_comment,t.table_type
               FROM information_schema.columns c JOIN information_schema.tables t
               USING(table_schema,table_name) WHERE c.table_schema=%s AND c.table_name=%s
               ORDER BY c.ordinal_position"""
    rows = db.run(sql, obj, limit=None)[1]
    if not rows:
        raise ValueError("表不存在或没有读取字段的权限")
    return rows, db.pk(obj)


def section(db, obj, tab):
    if db.pg:
        base = """ JOIN pg_class t ON t.oid=x.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace
                 WHERE n.nspname=%s AND t.relname=%s """
        sql = [
            "SELECT indexname,indexdef FROM pg_indexes WHERE schemaname=%s AND tablename=%s ORDER BY 1",
            "SELECT x.conname,pg_get_constraintdef(x.oid) FROM pg_constraint x"
            + base
            + "AND x.contype='f'",
            """SELECT x.tgname,pg_get_triggerdef(x.oid) FROM pg_trigger x JOIN pg_class t ON t.oid=x.tgrelid
               JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname=%s AND t.relname=%s AND NOT x.tgisinternal""",
            "SELECT x.conname,pg_get_constraintdef(x.oid) FROM pg_constraint x"
            + base
            + "AND x.contype='c'",
            """SELECT pg_get_userbyid(t.relowner),t.relpersistence,t.reloptions FROM pg_class t
               JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname=%s AND t.relname=%s""",
        ][tab - 1]
        headers = ["所有者", "持久性", "存储参数"] if tab == 5 else ["名称", "定义"]
    else:
        headers, sql = [
            (
                ["索引名", "序号", "字段", "唯一", "类型"],
                """SELECT index_name,seq_in_index,column_name,
             IF(non_unique=0,'是','否'),index_type FROM information_schema.statistics
             WHERE table_schema=%s AND table_name=%s ORDER BY 1,2""",
            ),
            (
                ["外键名", "字段", "引用库", "引用表", "引用字段"],
                """SELECT constraint_name,column_name,
             referenced_table_schema,referenced_table_name,referenced_column_name FROM information_schema.key_column_usage
             WHERE table_schema=%s AND table_name=%s AND referenced_table_name IS NOT NULL ORDER BY constraint_name,ordinal_position""",
            ),
            (
                ["触发器", "时机", "事件", "定义"],
                """SELECT trigger_name,action_timing,event_manipulation,action_statement
             FROM information_schema.triggers WHERE event_object_schema=%s AND event_object_table=%s""",
            ),
            (
                ["约束名", "检查表达式"],
                """SELECT t.constraint_name,c.check_clause FROM information_schema.table_constraints t
             JOIN information_schema.check_constraints c USING(constraint_schema,constraint_name)
             WHERE t.table_schema=%s AND t.table_name=%s AND t.constraint_type='CHECK'""",
            ),
            (
                ["引擎", "行格式", "排序规则", "自增值", "创建选项"],
                """SELECT engine,row_format,table_collation,auto_increment,create_options
             FROM information_schema.tables WHERE table_schema=%s AND table_name=%s""",
            ),
        ][tab - 1]
    return headers, db.run(sql, obj, limit=None)[1]
