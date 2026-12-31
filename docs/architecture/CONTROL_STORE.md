# 控制面 SQLite 主库

控制面的主库位于 `coinpilot/control/`，只保存代理、设备、作业队列、执行
尝试、定时规则和事件，不保存日志正文与截图。只有控制面打开数据库，代理
通过协议访问，不挂载数据库文件。

## 1. 结构

- `coinpilot/control/db.py`：连接、WAL、结构迁移、在线备份与恢复。
- `coinpilot/control/store.py`：`ControlStore` 领域操作和事务。
- `coinpilot/control/backup.py`：备份/恢复命令入口。

打开数据库时设置：

- `PRAGMA foreign_keys = ON`
- `journal_mode = WAL`
- `synchronous = FULL`
- `busy_timeout = 5000`

每个状态变化在一个 `BEGIN IMMEDIATE` 事务内完成，提交后才由上层通知代理。
同一进程内通过锁串行使用连接；不同连接之间由 SQLite 写锁和
`busy_timeout` 协调。事务内不做网络等待、不启动进程。

结构版本记录在 `schema_migrations`，`apply_migrations()` 只应用尚未执行
的迁移，每个迁移单独提交。新增结构只能追加迁移，不修改已发布迁移。

## 2. 表

| 表 | 作用 |
| --- | --- |
| `agents` | 代理名称、令牌摘要、版本、协议版本和最后联系时间 |
| `devices` | 稳定设备身份、所属代理、连接地址、连接状态、人工暂停和未知结果封锁 |
| `device_groups` / `device_group_members` | 目标设备组，只用于提交和定时展开 |
| `job_templates` | 作业模板内容和修订号；更新一次递增修订号 |
| `jobs` | 队列作业、计划快照、状态、幂等键、来源和结果 |
| `attempts` | 每次执行尝试、租约编号、到期时间、状态和人工处理结果 |
| `schedules` | 定时规则、目标、执行策略和忙/错过策略 |
| `schedule_occurrences` | 每次按设备触发的记录，包括跳过而没有生成作业的触发 |
| `events` | 状态变化和人工操作审计，记录操作者与细节 JSON |

关键约束：

- `idx_jobs_active_device` 是部分唯一索引，同一设备最多有一个处于
  `leased`、`running` 或 `unknown` 的作业；`queued` 可以排队多个。
- `idempotency_key` 唯一；相同键和相同请求返回原作业，请求内容不同则
  给出冲突错误。
- `schedule_occurrences(schedule_id, scheduled_for, device_id)` 唯一；
  重复触发返回原记录，不再生成作业。
- 设备人工暂停 `dispatch_paused` 与结果未知封锁 `blocked_by_job_id`
  分开，处理未知结果不会清除人工暂停。

## 3. 作业和尝试状态

作业状态：

```text
queued ──派发──► leased ──代理开始──► running
                    │                    │
                    │                    ├─► succeeded / failed / cancelled
                    │                    └─► unknown（暂停设备）
                    ├─未接受超时─► queued
                    └─接受后失联─► unknown（暂停设备）
```

执行尝试状态：

```text
offered ──接受──► accepted ──开始──► running
   │                 │                │
   ├─拒绝/未接受超时─► rejected / expired
   └──────────────────────────────────┴─► succeeded / failed / cancelled / unknown
```

`unknown` 是独立状态。`finish_attempt(..., outcome="unknown")`、接受后的
租约到期，都会把设备标记为 `blocked_by_job_id`，此时不再派发该设备的任何
排队作业，直到调用 `resolve_unknown_job`。

人工处理：

- `complete`：核对后标记作业成功，尝试记录 `marked_completed`；
- `requeue`：确认未执行，作业回到 `queued`，下次派发创建新的执行尝试，
  原尝试保留为 `unknown`，记录 `confirmed_not_executed`；
- `abandon`：放弃，作业标记失败，尝试记录 `abandoned`。

`retry_job` 只允许失败或已取消的作业，把同一作业重新放回队列；此前尝试
保留，下次派发使用更大的尝试序号和租约编号。结果未知的作业不能直接重试，
必须先处理未知结果。租约编号用于只接受当前尝试的状态回报，旧尝试不能在
重入队后更新新状态。

`dispatch_next` 根据优先级和创建时间选择设备空闲的排队作业，并在同一事务
中占用设备、创建 `offered` 尝试。并发派发时只有一个事务能占用同一设备。

## 4. 租约和重启

- 派发和每次续租更新 `lease_expires_at`。
- 代理必须使用当前租约编号接受、开始、续租和结束。
- 尝试处于 `offered` 时租约到期：标记 `expired`，作业回到队列，设备安全
  释放，因为尚未被代理接受。
- 尝试处于 `accepted` 或 `running` 时到期：标记 `unknown`，作业进入
  `unknown`，设备暂停派发；不能自动换代理重跑。
- 过期尝试不能接受或开始；已过期但尚未被巡检标记的结束回报仍按当前活动
  尝试处理，一旦被标记为 `unknown` 就只接受人工处理结果。
- 打开数据库和迁移不会清理任何尝试。控制面启动后先用
  `list_active_attempts()` 与代理核对实际进程，再显式调用 `expire_attempt`；
  不要用一个“启动时统一超时”的逻辑代替核对。

## 5. 定时触发去重

`trigger_schedule_occurrence(schedule_id, scheduled_for, device_id)` 在一个
事务中：

1. 校验设备和定时目标（单设备或设备组成员）；
2. 如已有同一规则的同一触发记录，直接返回原记录和原作业；
3. 设备忙且策略为 `skip` 时只写 `skipped` 触发记录，不生成作业；
4. 否则从规则保存的计划快照创建排队作业并写 `queued` 触发记录。

设备忙指该设备存在 `queued`、`leased`、`running` 或 `unknown` 作业。
定时规则、时间计算和错过触发处理在后续调度器步骤实现。

## 6. 备份与恢复

在线备份使用 SQLite 备份接口，包含 WAL 中尚未合并的内容：

```text
python -m coinpilot.control.backup backup <数据库> <备份文件>
python -m coinpilot.control.backup restore <备份文件> <目标数据库>
```

备份先写临时文件再替换目标。恢复会替换目标数据库并删除目标旁的
`-wal`、`-shm`；恢复前必须停止控制面并关闭所有数据库连接。备份文件不能
用普通文件复制运行中的主文件替代。

## 7. 当前边界

本模块只实现控制面内部状态变化，尚未包含 Web 接口、代理连接、定时器
算时、日志接收和派发循环。这些部分后续直接调用 `ControlStore`，不得在
接口层自行拼 SQL 改状态。
