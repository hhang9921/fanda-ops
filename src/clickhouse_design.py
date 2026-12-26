"""Review a single ClickHouse ALTER against the original table definition."""

from dataclasses import dataclass

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QStyledItemDelegate, QTableWidgetItem

from clickhouse_db import TYPES, column_type, default_sql, ident, qualified, quote
from table_design import TableDesign
from ui import bind, combo, fill, label, style, tr

HEADERS = ["字段名", "类型", "默认值", "注释", "键"]
KINDS = TYPES + tuple(
    column_type(t, True) for t in TYPES if not t.startswith(("Array", "Map"))
)


@dataclass(frozen=True)
class Column:
    name: str
    kind: str
    mode: str
    expression: str
    comment: str
    primary: int
    sorting: int
    partition: int
    sampling: int

    @property
    def locked(self):
        return any(
            (self.primary, self.sorting, self.partition, self.sampling)
        ) or self.mode not in ("", "DEFAULT")

    def values(self):
        return (self.name, self.kind, self.expression, self.comment)


@dataclass(frozen=True)
class Structure:
    uuid: str
    engine: str
    comment: str
    sorting: str
    partition: str
    ddl: str
    columns: tuple


def read_structure(db, obj):
    db_name, table_name = map(quote, obj)
    tables = db.request(
        "SELECT uuid, engine, comment, sorting_key, partition_key, create_table_query "
        f"FROM system.tables WHERE database={db_name} AND name={table_name} AND is_temporary=0"
    )[1]
    rows = db.request(
        "SELECT name, type, default_kind, default_expression, comment, "
        "is_in_primary_key, is_in_sorting_key, is_in_partition_key, is_in_sampling_key "
        f"FROM system.columns WHERE database={db_name} AND table={table_name} ORDER BY position"
    )[1]
    if len(tables) != 1 or not rows:
        raise ValueError(tr("表不存在或没有读取字段的权限"))
    return Structure(*tables[0], tuple(Column(*r) for r in rows))


def alter_sql(obj, original, fields, comment):
    if len(fields) < len(original.columns):
        raise ValueError(tr("不能移除已有字段"))
    seen = {c.name for c in original.columns}
    changes = []
    for i, (name, kind, default, note) in enumerate(fields):
        old = original.columns[i] if i < len(original.columns) else None
        if not old or name != old.name:
            if name in seen or not name.strip():
                raise ValueError(tr("字段名不能为空或重复"))
            seen.add(name)
        if (not old or kind != old.kind) and kind not in KINDS:
            raise ValueError(tr("不支持的字段类型"))
        col = ident(name)
        if not old:
            clause = f"ADD COLUMN {col} {kind}"
            if default:
                clause += " DEFAULT " + default_sql(default)
            if note:
                clause += " COMMENT " + quote(note)
            changes.append(clause)
            continue
        if old.locked and (name, kind, default) != old.values()[:3]:
            raise ValueError(tr("键字段和生成列仅可修改注释"))
        if name != old.name:
            if (kind, default, note) != old.values()[1:]:
                raise ValueError(tr("同一字段的重命名和其他修改请分开保存"))
            changes.append(f"RENAME COLUMN {ident(old.name)} TO {col}")
            continue
        if kind != old.kind or default != old.expression:
            clause = f"MODIFY COLUMN {col}"
            if kind != old.kind:
                clause += " " + kind
            if default != old.expression:
                if default:
                    clause += " DEFAULT " + default_sql(default)
                else:
                    if kind != old.kind:
                        changes.append(clause)
                    clause = f"MODIFY COLUMN {col} REMOVE DEFAULT"
            changes.append(clause)
        if note != old.comment:
            changes.append(f"COMMENT COLUMN {col} {quote(note)}")
    if comment != original.comment:
        changes.append("MODIFY COMMENT " + quote(comment))
    if not changes:
        return []
    return ["ALTER TABLE " + qualified(obj) + "\n  " + ",\n  ".join(changes)]


class TypeDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, index):
        current = index.data()
        field = combo(KINDS if current in KINDS else (current, *KINDS))
        field.setParent(parent)
        field.setMaxVisibleItems(12)
        field.view().setMinimumWidth(260)
        style(field, "QComboBox {padding:2px 5px;combobox-popup:0}")
        return field

    def setEditorData(self, editor, index):
        editor.setCurrentText(index.data())

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText())


class ClickHouseDesign(TableDesign):
    sections = ()

    def __init__(self, pane, obj):
        super().__init__(pane, obj)
        from database_ui import Highlight

        self.sql.highlight = Highlight(self.sql.document())
        self.fields.setItemDelegateForColumn(1, TypeDelegate(self.fields))
        self.fields.verticalHeader().setDefaultSectionSize(38)
        self.fields.horizontalHeader().setStretchLastSection(True)
        self.summary = label("", "muted")
        self.summary.setWordWrap(True)
        self.layout().insertWidget(1, self.summary)
        for icon in ("commit", "insert", "undo"):
            self.bar.buttons[icon].setToolButtonStyle(Qt.ToolButtonTextBesideIcon)

    def read_structure(self):
        return read_structure(self.db, self.obj)

    def can_edit(self, result):
        return (
            not self.db.readonly
            and not result.engine.endswith("View")
            and self.database
            not in ("system", "INFORMATION_SCHEMA", "information_schema")
        )

    def reset(self):
        data = self.snapshot
        self.n = len(data.columns)
        self.pages.setCurrentIndex(0)
        self.summary.setText(
            f"  {data.engine}      "
            + tr("排序键")
            + "  "
            + (data.sorting or "—")
            + "      "
            + tr("分区键")
            + "  "
            + (data.partition or "—")
        )
        with QSignalBlocker(self.fields), QSignalBlocker(self.comment):
            self.fields.setRowCount(0)
            rows = []
            for c in data.columns:
                roles = [
                    tr(k)
                    for k, v in (
                        ("主键", c.primary),
                        ("排序键", c.sorting),
                        ("分区键", c.partition),
                        ("采样键", c.sampling),
                    )
                    if v
                ]
                if c.mode not in ("", "DEFAULT"):
                    roles.append(c.mode)
                rows.append([*c.values(), " · ".join(roles)])
            fill(self.fields, HEADERS, rows)
            for j, width in enumerate([166, 203, 166, 182, 164]):
                self.fields.setColumnWidth(j, width)
            for i, c in enumerate(data.columns):
                for j, value in enumerate(rows[i]):
                    item = self.fields.item(i, j)
                    item.setText(value)
                    item.setToolTip(value)
                    if not self.writable or j == 4 or (c.locked and j != 3):
                        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            self.comment.setPlainText(data.comment)
        self.mark(False)
        self.update_remove()
        bind(
            self.note,
            (
                "双击编辑字段。键字段和生成列仅可修改注释。文本默认值无需加引号。"
                if self.writable
                else "只读结构"
            ),
        )

    def values(self):
        return [
            tuple(self.fields.item(i, j).text() for j in range(4))
            for i in range(self.fields.rowCount())
        ]

    def changed(self):
        if self.busy or not self.snapshot:
            return
        item = self.fields.currentItem()
        if item is not None and item.toolTip() != item.text():
            with QSignalBlocker(self.fields):
                item.setToolTip(item.text())
        self.mark(
            self.values() != [c.values() for c in self.snapshot.columns]
            or self.comment.toPlainText() != self.snapshot.comment
        )
        bind(
            self.note,
            "有未保存的修改，点保存预览 SQL。" if self.dirty else "无待保存修改",
        )

    def add_field(self):
        if not self.writable or self.busy:
            return
        self.pages.setCurrentIndex(0)
        t = self.fields
        t.setFocus()
        i = t.rowCount()
        with QSignalBlocker(t):
            t.insertRow(i)
            for j, value in enumerate(["", "String", "", "", ""]):
                item = QTableWidgetItem(value)
                if j == 4:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                t.setItem(i, j, item)
        t.setCurrentCell(i, 0)
        t.scrollToItem(t.item(i, 0))
        self.changed()
        t.editItem(t.item(i, 0))

    def show_section(self, index):
        super().show_section(index)
        if not self.snapshot or self.busy or not self.dirty:
            return
        if index != self.preview_index:
            bind(self.note, "有未保存的修改，点保存预览 SQL。")
        elif self.review:
            bind(self.note, "请核对 SQL。修改类型可能导致数据转换。")
        else:
            bind(self.note, "请返回字段页修正后再预览。")

    def statements(self):
        if not self.writable:
            return []
        return alter_sql(
            self.obj, self.snapshot, self.values(), self.comment.toPlainText()
        )

    def execute_changes(self, sql):
        self.db.writable()
        if self.read_structure() != self.snapshot:
            raise ValueError(tr("表结构已变化，请撤销草稿并刷新后重新核对"))
        self.db.query_in(sql[0], self.database)

    def refresh_data(self, page):
        page.sort = None
        page.clear_filter()
