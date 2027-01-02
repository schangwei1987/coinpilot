# 模板、设备组和定时调度

第九步补齐计划类功能：可复用模板、设备组批量目标，以及按 IANA 时区和
cron 表达式触发的定时规则。

## 1. 模板

模板定义固定使用计划格式：

```json
{
  "name": "每日计划",
  "rounds": 1,
  "task_interval": 0,
  "tasks": [
    {"app": "kuaishou", "task": "walk-coin",
     "params": {"max_rounds": 5}},
    {"app": "hema", "task": "daily-signin", "params": {}}
  ]
}
```

服务端把它保存为 `{"plan": {...}}` 快照，补充 `version = 2` 和第一个应用
作为 `default_app`。网页通过 `POST /api/templates` 创建、通过
`POST /api/templates/{id}` 更新，更新一次 `revision` 加 1。

参数允许具体值，也允许现有计划支持的随机表达式，例如
`"random(1, 3)"`。具体值按任务声明校验类型和范围；表达式由计划加载器
校验语法，参数仍在作业进程执行时抽样。

提交作业时复制模板当时的内容作为 `plan_snapshot`。之后修改模板只影响
新作业，排队中和已完成的作业继续使用旧快照。

启动时补建普通模板「余额快照」，只包含内部任务 `coin-balance`（`resume.enabled=false`），
和普通模板一样可编辑/复制/删除（新增 APP 时在模板中补充对应 `coin-balance` 步骤即可；
编辑保存会保留表单不管理的 `resume`/`state_key` 等计划字段）。`coin-balance` 也出现在
任务列表和模板步骤选择中。统计页「采集余额」手动触发复用同一份模板计划快照，保证
手动与定时行为一致。启动时同时补建一条内置定时规则「余额快照」（cron `50 * * * *`、
优先级 -1、目标为随机一台现有设备或空），默认**停用**，由用户配置目标和启用；
**只有这条内置定时规则不可删除**（只能编辑/停用），其余模板和规则都是普通对象。
规则目标允许为空但必须是停用状态；启用前必须先选择设备或设备组（目标类型只有
单台设备和设备组，没有“全部设备”）。

`POST /api/jobs` 使用 `template_id` 时支持 `resume = continue / fresh`。
直接在网页提交单个任务时不经过模板，使用 `{"tasks": [...]}` 快照。

## 2. 设备组

- `GET /api/groups`、`POST /api/groups`、`POST /api/groups/{id}`；
- 设备组只保存名称和成员设备编号；
- 提交作业时传 `group_id`，服务端按当前成员为每台设备各生成一个作业，
  每个作业使用独立的幂等键 `原键:设备编号`；
- 定时触发时在触发时刻展开成员，每台设备写独立触发记录和作业；
- 以后修改成员不影响已经生成的作业，只影响后续提交和触发。

## 3. 规则计算

调度器和预览共用 `coinpilot/control/scheduling.py` 中的同一套计算：

- 一条规则可配置多个时间点：`schedules.cron` 存多行文本，每行一个 5 字段
  cron；`#` 开头的行表示该时间点已停用（单行旧数据行为不变，无需迁移）。
  模板、目标、时区和断点/忙时/补跑策略由所有时间点共用，最多 20 个时间点；
- 触发与预览只取启用的时间点合并计算：下一次触发取各表达式最近一次的
  最小值，预览按时间升序去重后取前 N 次（同一时刻只返回一次）；
- 校验逐行解析，多行时报错带行号；全部时间点停用时拒绝保存；
- 5 字段 cron：`分 时 日 月 周`，支持 `*`、列表、范围和步长；
- 周字段 `0` 和 `7` 都表示周日；日和周同时受限时按 cron 习惯取“或”；
- 时间按规则时区解释，例如 `0 8 * * *` + `Asia/Shanghai` 表示每天
  08:00 北京时间；
- 不存在的本地时间（夏令时春季跳过的时段）跳过，不补跑；
- 夏令时秋季重复的本地时间只触发一次，取较早的 UTC 时间。

环境优先使用 `zoneinfo` 和系统/`tzdata` 时区数据库。缺少数据库时使用内置
规则，支持 UTC、Asia/Shanghai、Asia/Tokyo、Asia/Seoul、Asia/Singapore、
Asia/Hong_Kong、Asia/Kolkata、Asia/Bangkok、Asia/Dubai、
America/New_York、America/Chicago、America/Los_Angeles、
Europe/London、Europe/Berlin、Europe/Paris 等常用时区，其中美国和欧洲
时区包含夏令时规则。生产镜像通过依赖中的 `tzdata` 使用完整 IANA 数据。

`POST /api/schedules/preview`、`GET /api/schedules/preview` 和
`GET /api/schedules/{id}/preview` 返回接下来若干次触发时间，格式带时区
偏移，与调度器计算结果一致。

## 4. 调度器行为

`ScheduleScheduler` 随控制面进程启动。每条规则在 `schedules.next_fire_at`
保存上次计算出的下一次 UTC 触发时间，修改规则或重新启用时按当前时间
重算未来时间，不修改历史触发和已排队作业。

每次检查：

1. 读取到期的 `next_fire_at`，顺序计算所有已到的触发时间；
2. 迟到不超过 2 秒视为正常触发；
3. 更早的触发按“错过”处理，并且只有规则启用了补跑才可能执行最近一次；
4. 每台目标设备在一个事务中写入触发记录并创建作业或记录跳过原因；
5. 用乐观时间戳更新 `next_fire_at`，如果规则已被同时修改则保留新值。

**设备忙时**：设备存在 `queued`、`leased`、`running` 或 `unknown` 作业。
`busy_policy = skip` 记录 `skipped/device_busy`，`queue` 仍创建排队作业。

**错过触发**：`misfire_policy = skip` 对错过的触发只写
`skipped/misfire` 记录，不创建作业；`latest` 只补最近一次，且必须仍在
`grace_seconds` 宽限时间内，其余错过触发同样记录为跳过。宽限时间为 0 时
不补跑。

触发记录唯一约束是 `(schedule_id, scheduled_for, device_id)`。调度器重启、
重复执行或处理同一过去时间都不会创建第二个作业；即使更新 `next_fire_at`
前进程崩溃，下一次重新扫描相同时间也只会命中已有触发记录。

## 5. 接口

| 路径 | 作用 |
| --- | --- |
| `GET/POST /api/templates` | 列出/创建模板 |
| `GET/POST /api/templates/{id}` | 查看/更新模板 |
| `GET/POST /api/groups` | 列出/创建设备组 |
| `GET/POST /api/groups/{id}` | 查看/更新设备组成员 |
| `GET/POST /api/schedules` | 列出/创建定时规则 |
| `GET/POST /api/schedules/{id}` | 查看/更新规则 |
| `GET /api/schedules/preview` | 查询参数预览 cron（支持多行） |
| `POST /api/schedules/preview` | JSON 请求体预览 cron，支持 `crons: [{cron, enabled}]` |
| `GET /api/schedules/{id}/preview` | 预览已保存规则（合并启用的时间点） |
| `GET /api/schedules/{id}/occurrences` | 查看触发记录（含跳过） |

创建/更新规则时 `cron` 传多行文本或 `crons` 传 `[{cron, enabled}]` 数组
都可以；停用时间点在存储里写成 `# 表达式` 行，读回时原样返回 `cron` 字段。

所有写接口沿用登录会话和 CSRF 校验；模板、设备和规则管理都只能通过接口
修改，不能传任意执行路径或命令。

## 6. 当前边界

- 不支持 cron 月份/星期英文缩写和 `L`、`W`、`#` 等扩展语法；
- 网页模板编辑器支持按任务声明生成具体参数，也可保留表达式字符串；更
  复杂的参数表达式编辑仍可编辑模板 JSON 后通过接口导入；
- 定时器只运行在单实例控制面内，不提供跨控制面 HA；
- 定时触发后派发仍需要对应代理在线，离线设备按队列和租约规则处理。
