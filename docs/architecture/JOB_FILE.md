# 作业文件模式

作业文件模式让一次任务执行变成一条固定命令：

```text
python main.py --job-file <运行目录>/job.json
```

它不读取其他命令行选项。作业文件由控制面校验后生成、代理写入独立运行
目录；本地也可以手工用同一文件调试。命令行中的 `--tasks`、`--config`、
`--fresh`、设备地址等选项不能与 `--job-file` 同时使用。

## 1. 作业文件

UTF-8 编码的 JSON，位于本次执行目录中，文件名不固定为 `job.json`，
但结果和事件都写在它所在目录。

```json
{
  "schema": 1,
  "job_id": "job-20261214-001",
  "attempt_id": "attempt-1",
  "device": {
    "address": "192.168.1.10:5555",
    "identity": "phone-stable-id"
  },
  "resume": "continue",
  "runtime": {
    "state_dir": "/var/lib/coinpilot/device-state",
    "incident_dir": "/var/lib/coinpilot/incidents"
  },
  "tasks": [
    {
      "app": "kuaishou",
      "task": "search-coin",
      "params": {"max_rounds": 2}
    }
  ]
}
```

包含编排计划时，用 `plan` 替代 `tasks`，内容与 `--config` 的 JSON 配置
格式一致（版本、轮次、任务、参数、随机表达式等）：

```json
{
  "schema": 1,
  "job_id": "job-daily-001",
  "attempt_id": "attempt-1",
  "device": {
    "address": "192.168.1.10:5555",
    "identity": "phone-stable-id"
  },
  "resume": "continue",
  "plan": {
    "version": 2,
    "name": "日常计划",
    "state_key": "daily",
    "default_app": "kuaishou",
    "rounds": 1,
    "tasks": [
      {"id": "search", "task": "search-coin"}
    ]
  }
}
```

字段说明：

| 字段 | 说明 |
| --- | --- |
| `schema` | 必填，当前为 `1`；其他值直接拒绝 |
| `job_id`、`attempt_id` | 必填的非空字符串，写入事件和结果；`attempt_id` 同时作为日志运行编号 |
| `device.address` | 必填，连接设备使用的地址，可以是无线地址或 USB serial |
| `device.identity` | 必填，设备稳定身份；断点、设备锁和日志按它隔离 |
| `resume` | `continue` 或 `fresh`，默认 `continue`；`tasks` 模式不能用 `fresh` |
| `tasks` | 非空数组，每项包含 `app`、`task`、可选 `params`；只能使用一个应用 |
| `plan` | 编排配置对象，与 `tasks` 二选一 |
| `runtime.state_dir` | 断点根目录；相对路径按运行目录解释，默认运行目录下的 `state` |
| `runtime.incident_dir` | 事故现场根目录；相对路径按运行目录解释，默认运行目录下的 `incidents` |

作业文件中的任务键、参数名和参数值在连接设备前按当前程序校验。计划快照
使用与配置文件相同的校验和随机抽样规则。未知字段、未知任务、未知参数、
版本不符或 `tasks` 与 `plan` 同时出现都会在执行前失败，不连接设备。

`runtime.state_dir` 在代理部署时应指向设备所属代理的持久卷，使不同执行
尝试能够继续当天断点。不提供时断点位于本次运行目录内，只用于一次性执行。

## 2. 运行目录和产物

每次执行必须使用新的目录。目录中已有 `result.json`、`run-events.jsonl`、
`run.log`、`events.jsonl`、`summary.json` 或 `plan.json` 时拒绝执行，避免
混入上一次尝试的结果。

| 文件 | 内容 |
| --- | --- |
| 作业文件 | 调用方提供的输入，程序只读 |
| `plan.json` | 作业包含计划时落盘的不可变计划快照 |
| `run.log` | 人类可读日志 |
| `events.jsonl` | 原有日志记录（每条日志一行 JSON） |
| `run-events.jsonl` | 轮次、任务步骤等结构化执行事件，逐行刷新 |
| `result.json` | 执行结束后原子写入的最终结果 |
| `summary.json` | 原有日志模块的运行摘要 |

`run-events.jsonl` 每行都有 `schema`、`seq`、`ts`、`event`、`job_id`、
`attempt_id`。事件包括 `job_started`、`round_started`、`round_finished`、
`step_started`、`step_finished`、`job_finished`。结构化事件与任务状态不从
人类日志中解析。

## 3. 结果文件

`result.json` 只在执行流程结束时写入；先写临时文件再替换。进程被强杀、
断电或没有走到结束流程时文件不存在或不能解析，调用方必须按**结果未知**
处理，不能当作失败后可以直接重跑，也不能当作成功。

```json
{
  "schema": 1,
  "job_id": "job-20261214-001",
  "attempt_id": "attempt-1",
  "status": "succeeded",
  "resume": "continue",
  "started_at": "2026-12-14T10:00:00.000+08:00",
  "finished_at": "2026-12-14T10:12:30.000+08:00",
  "error": "",
  "steps": [
    {
      "app": "kuaishou",
      "task": "search-coin",
      "name": "搜索赚金币",
      "item_id": "",
      "round_no": null,
      "outcome": "done",
      "attempted": true,
      "entered": true,
      "may_have_side_effects": true,
      "resumable": false,
      "reason": "没有可操作的饭补时段",
      "error": "",
      "evidence": {"rounds": 3},
      "recoveries": 0,
      "incidents": []
    }
  ]
}
```

整体状态：

| `status` | 含义 |
| --- | --- |
| `succeeded` | 执行流程完成，所有步骤为 `done` / `limit` / `unavailable` |
| `failed` | 设备/流程失败，或任一步骤为 `failed`（含恢复耗尽、用户中断） |
| `cancelled` | 收到 Ctrl+C 或 SIGTERM，在结束当前步骤后停止 |

`error` 给出整体失败原因；仅因部分步骤未完成而失败时为“部分步骤未完成”，
具体原因看对应步骤。

步骤字段：

- `outcome`：最终只有 `done`、`limit`、`unavailable`、`failed` 四个值。
  `done` = 完成条件已达成（含 `is_done=True` / 断点已完成，`reason_code`
  为 `done.already_done`）；`limit` = 正常结束但未达完成条件（含配置上限）；
  `unavailable` = 无入口/无法进入/不具备资格；`failed` = 确定性失败或瞬态
  `blocked` 恢复耗尽（`reason_code=failed.recovery_exhausted`）、用户中断
  （`failed.interrupted`）。历史结果中的 `blocked` / `skipped` /
  `interrupted` 仅为兼容旧数据。
- `attempted`：兼容字段，等于 `entered`。
- `entered`：`start()` 成功并真正进入 `run()` 为 `true`；`start` 失败、
  入口缺失、断点跳过为 `false`。
- `may_have_side_effects`：由 `entered` 与 `outcome` 推导：进入过 `run()`
  且结果为 `done`/`limit`/`failed`（历史 `blocked`/`interrupted`）时为
  `true`；`unavailable`、未进入执行（含 `done.already_done`）时为 `false`。
- `reason`：业务/状态原因（人读文案）。
- `reason_code`：稳定原因码（如 `done.completed`、`done.already_done`、
  `limit.incomplete`、`limit.cap`、`unavailable.entry_missing`、
  `failed.side_effect_unconfirmed`、`failed.recovery_exhausted`）；
  `reason_code.split(".")[0]` 与 `outcome` 一致。
- `error`：异常/框架错误文本；结构化业务原因只放 `reason`，不再与它重复。
- `evidence`：任务声明的结构化证据（如 `rounds`），超过 4 KB 会截断为
  `{"truncated": true, ...}`。
- `recoveries`：框架为完成任务所做的恢复次数。
- `incidents`：本次步骤产生的事故现场路径列表。
- `resumable`：本次步骤是否处于任务级断点管理下；计划启用断点续跑时为
  `true`，单任务模式为 `false`。
- `item_id`、`round_no`：计划中的稳定任务编号和轮次；单任务模式分别为
  空字符串和 `null`。

## 4. 取消和退出码

收到 Ctrl+C 或 SIGTERM 时，停止启动后续任务，当前步骤按现有逻辑收尾，
状态记为中断，然后写出 `cancelled` 结果。第二个信号或进程被强杀不保证
留下结果，应按结果缺失处理。

进程退出码只说明进程本身是否正常完成，任务结果以 `result.json` 为准：

| 退出码 | 含义 |
| --- | --- |
| `0` | 执行流程正常结束且结果文件已写出；任务失败也在结果文件中 |
| `1` | 内部异常或结果文件无法写出 |
| `2` | 作业文件、计划或运行目录无效，未开始执行，没有结果文件 |
| `130` | 被 Ctrl+C 或 SIGTERM 取消，已尽量写出 `cancelled` 结果 |

因此设备连接失败时通常退出码为 `0`、结果状态为 `failed`；作业文件参数
错误时退出码为 `2`、不创建运行产物。代理必须结合退出码和结果文件判断：
退出码非 `0`/`130`、结果文件缺失或无法解析都不能推断任务没有执行过。

## 5. 当前边界

本阶段校验的是作业文件版本和当前程序中的任务、参数。任务声明版本、
任务目录摘要和代理程序版本匹配在任务声明与代理协议步骤加入；届时作业
文件会增加对应版本字段，不兼容时仍在连接设备前拒绝。
