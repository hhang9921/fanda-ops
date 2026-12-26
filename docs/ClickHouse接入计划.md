# 帆搭运维 · ClickHouse 接入计划

已实现连接、创建表、设计表、执行 SQL 和查看数据。先支持单节点及提供 HTTPS 入口的服务，集群 DDL、复制表向导、行编辑、备份和跨库同步留待后续。

## 用户操作与验收

| 阶段 | 操作 | 完成标准 |
| --- | --- | --- |
| 1 连接与对象树 | 新建数据库连接，选择 ClickHouse，填写地址、端口、用户、密码和默认库，测试后保存 | 重启能重连。展开连接可见有权限的库、表和视图。认证失败、证书错误和超时有明确提示 |
| 2 SQL 与数据预览 | 右键库新建查询，执行选区或光标所在的一条 SQL。双击表查看数据 | 查询页显示连接和库名。两页分别查询不同库的同名表，结果互不影响。支持 SELECT、SHOW、DESCRIBE、EXPLAIN 和有权限的 DDL、INSERT |
| 3 可视化建表 | 右键库或“表”分组选择“新建表”，配置字段，预览 SQL，确认创建 | 成功刷新并选中新表。重名、无权限、类型错误时保留输入并展示服务端原因。可在 SQL 页插入样例并在表页看见结果 |
| 4 回归与交付 | 使用临时 ClickHouse 实例与只读、可写两类账号测试 | 现有 MySQL、PostgreSQL、Redis 用例通过。安装包内完成驱动加载、测试连接、建表和预览 |

## 新建连接默认值

首次选择 ClickHouse 时，连接名预填“本地 ClickHouse”，主机为 `127.0.0.1`，协议为 HTTP，端口为 `8123`，用户名和默认数据库均为 `default`。密码留空，默认不勾选“保存密码”。测试前不显示连接结果。编辑已有连接时保留原配置。

## 实现方案

- **驱动和连接**　在 `src/main.py` 的连接表单增加类型，沿用现有凭据存储。采用 Python 标准库 http.client 对接 [ClickHouse HTTP 接口](https://clickhouse.com/docs/interfaces/http)，HTTP 默认 8123，HTTPS 默认 8443，允许自定义端口和 CA。远程连接默认 HTTPS 并校验证书。测试连接查询当前库及版本。首版暂不接入原生 TCP 协议和 SSH 隧道。
- **分离数据库差异**　在连接创建处按类型分派到独立适配器，提供列库、列对象、字段信息、分页、查询和执行命令接口。用能力开关控制工具栏和菜单。检查现有以 `not pg` 判断 MySQL 的分支，避免 ClickHouse 走进 MySQL 字符集、事务和表设计逻辑。
- **对象树与权限**　在 `src/catalog.py` 按需读取 `system.databases`、`system.tables`、`system.columns`。按库刷新，丢弃已关闭页面或旧请求的回调。只读连接禁用建表、写入和事务按钮，执行时使用服务端只读设置并测试拒绝写入，建议配合最小权限账号。[权限设置说明](https://clickhouse.com/docs/operations/settings/permissions-for-queries)
- **SQL 编辑器**　复用 `src/database_ui.py` 的查询页、脚本读写和结果表格。按查询页绑定数据库，避免共享可变的 USE 状态。一次执行一条语句，使用 JSONCompact 格式返回结果，查询最多展示 1000 行。可双击结果单元格查看完整内容。普通账号设置 30 秒执行时限和 16 MiB 结果限制，严格只读账号遵循服务端设置。客户端最多读取 32 MiB 响应，写命令超时后不自动重试。停止查询通过查询编号发送 KILL QUERY，受服务端权限限制。
- **浏览数据**　每页默认 100 行，多取一行判断下一页，按用户选择的列排序、筛选，避免加载整表或自动全表计数。无稳定排序时说明跨页可能重复。保留大整数和 Decimal 精度，区分 NULL 与空字符串，按服务端返回内容展示日期、数组、元组和 Map。可切换 100、200、500 行并导出当前页 CSV。
- **建表向导**　新增 ClickHouse 专用表单。首版使用 [MergeTree](https://clickhouse.com/docs/reference/engines/table-engines/mergetree-family/mergetree)，字段可配置名称、类型、Nullable、默认值和注释。排序键由用户从字段中依次选择，分区可选日期字段按月分区。明确选择无需排序时才生成 `ORDER BY tuple()`。校验重名、类型参数和键引用，统一转义标识符及字面量。默认值支持直接填写文本、数字、now()、today()、generateUUIDv4() 或 NULL。复杂表达式和其他引擎可转到 SQL 页编辑。
- **交付检查**　先验证 Python 3.13、macOS Intel、Apple Silicon 和 Windows x64 的驱动及压缩依赖，纳入打包自检。补齐中英文文案、暗色主题、连接关闭、超时以及大结果集测试。

## 修改已有表

从对象树或表列表右键选择「设计表」，也可在数据页点表结构图标。双击普通字段可改名、切换类型（含 Nullable）、修改默认值和注释。文本默认值直接填写，不加引号。清空已有默认值会生成 REMOVE DEFAULT。表注释在「注释」页修改。新增字段可在提交前移除，已有字段不提供直接删除。键字段与生成列仅开放注释编辑，系统表、视图和只读连接仅供查看。

按保存键检查 SQL，再点「确认执行」。同一字段的重命名与其他改动需要分开保存。执行前会重新核对表定义，检测到外部改动时保留草稿并停止提交。类型变更可能改写数据，执行前请备份。成功后自动刷新表结构和已打开的数据页。

## 端到端验收样例

在隔离测试库中用向导生成下表，按顺序单独执行插入和查询。预期结果为设备 7、两条记录，双击表可查看两行原始数据。再用只读账号验证可查询且无法建表或写入。

```sql
CREATE TABLE ops_events (
    device_id UInt64,
    event_time DateTime,
    message String
) ENGINE = MergeTree
PARTITION BY toYYYYMM(event_time)
ORDER BY (device_id, event_time);

INSERT INTO ops_events VALUES
    (7, '2026-01-01 10:00:00', '上线'),
    (7, '2026-01-01 10:01:00', '心跳');

SELECT device_id, count() AS events FROM ops_events GROUP BY device_id;
```
