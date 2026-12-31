# 代理作业进程、结果和日志续传

第六步让代理真正执行作业文件，并上传日志、事件和结果。数据库派发与租约
状态变化在下一步接入，本步可以由测试控制器直接调用协议启动作业。

## 1. 协议消息

控制面向指定代理发送 `job_start`：

```json
{
  "job_id": "job-1",
  "attempt_id": "attempt-1",
  "lease_token": 12,
  "device": {"id": "serial:ABC123", "address": "192.168.1.10:5555"},
  "resume": "continue",
  "tasks": [{"app": "kuaishou", "task": "search-coin", "params": {}}]
}
```

`tasks` 与 `plan` 二选一，字段规则与作业文件一致。代理核对设备后立即回复
`job_started`，包含 `run_dir` 和进程编号；失败回复 `error`，常见错误码：

| 错误码 | 含义 |
| --- | --- |
| `device_busy` | 该设备已有代理管理工作进程 |
| `device_unavailable` | 地址不在线或 adb 无法查询 |
| `device_identity_mismatch` | 地址上的实际身份与作业目标不一致 |
| `device_locked` | 设备文件锁已被其他进程持有 |
| `attempt_exists` | 该执行尝试目录已经存在，不能重复启动（代理重启后的旧尝试需人工处理） |
| `spawn_failed` | 作业进程启动失败 |

同一 `attempt_id` 正在运行或已在本代理进程中完成时，重复的 `job_start`
返回原启动信息并带 `duplicate: true`，不会启动第二个进程。带
`lease_token` 的作业会按 `lease_renew_interval` 发送 `attempt_renew`；
续租在独立线程中执行，不与日志、步骤进度上传共用等待，避免上传卡顿拖垮租约。
控制面返回租约失效时，代理停止重试并请求进程收尾。续租、去重和人工处理
的完整规则见 [DISPATCH_RECOVERY.md](DISPATCH_RECOVERY.md)。

取消使用 `job_cancel`，负载为 `attempt_id` 和 `reason`；代理记录取消请求、
发送收尾信号后回复 `job_cancel_ack`，不等待进程真正退出。

代理在作业结束后发送 `job_result` 请求并等待 `job_result_ack`。负载包含
`job_id`、`attempt_id`、`device_id`、`outcome`、`exit_code`、`result`、
`result_missing`、`events` 和 `error`。`outcome` 取自结果文件的
`succeeded` / `failed` / `cancelled`；结果文件缺失、损坏或状态无效时为
`unknown`，不能用退出码推断成功。`events` 来自 `run-events.jsonl`。

## 2. 代理执行流程

入口在 `coinpilot/agent/jobs.py` 的 `AgentJobManager`：

1. 在设备槽位表中预占 `device_id`，同设备已有进程或正在启动时返回
   `device_busy`。
2. 查询地址对应的实际稳定身份，必须等于作业目标；否则拒绝。
3. 对设备状态目录尝试非阻塞获取文件锁再释放，确认没有其他进程占用；正常
   启动后由子进程命令行在执行期间持续持有同一设备锁。
4. 在 `run_root/<设备键>/<尝试键>/` 新建目录，写入 `job.json`。设备键和
   尝试键带摘要，避免名称冲突和路径穿越。
5. 以参数数组直接启动固定入口，不经过 shell：

   ```text
   <python> main.py --job-file <run_dir>/job.json
   ```

6. 子进程使用独立工作目录、非交互 stdin、合并的 stdout/stderr、独立进程组，
   环境设置 UTF-8 和无缓冲，并移除代理令牌环境变量。
7. 输出行交给日志暂存；进程结束后读取结果和事件文件，上传完成并收到确认
   后释放设备槽位。

作业文件由代理根据协议字段重新构造，不直接拷贝控制器传来的任意对象。
`runtime.state_dir` 使用持久设备状态目录，使同设备后续尝试继续断点；
`runtime.incident_dir` 使用设备事故目录。

## 2.1 失败附件上传

作业进程退出后，代理比较设备事故目录与启动前快照，收集本次尝试新增或
修改的现场文件（截图、UI dump、日志尾部、`incident.json`），在发送
`job_result` 前通过 `attachment_upload` 请求上传：

```json
{
  "attempt_id": "attempt-1",
  "incident_id": "20261215-000001_phone_app_task_1",
  "relative_path": "screen_before.png",
  "file_name": "screen_before.png",
  "content_type": "image/png",
  "content_base64": "..."
}
```

控制面校验执行尝试归属后写入日志卷并把元数据记入 `attachments` 表，
回复 `attachment_ack`。同一路径重复上传按内容摘要幂等；旧事故目录中的
文件不会被重复上传。单文件上限 2 MiB，每次尝试最多上传 50 个；超限文件
跳过并记录警告。控制面不可用时保留本地文件并重试，收到确认后才清理已
上传的代理侧现场文件。网页作业详情按执行尝试展示这些附件。

## 3. 取消和退出

- 正常取消先向进程组发送 SIGTERM；Windows 发送 `CTRL_BREAK_EVENT`，失败
  时退回 `terminate()`。
- 命令行已有 SIGTERM/Ctrl+C 收尾逻辑，会停止后续任务、尝试写
  `cancelled` 结果。代理等待 `cancel_grace_seconds`；超时后终止整个进程树。
- 被强制终止且没有结果文件的作业上报 `unknown`，而不是 `cancelled`。
- 进程自行异常退出但没有结果文件也上报 `unknown`。
- 代理停止时先请求当前作业收尾，等待超时后杀掉进程树，不留下子进程。
- 设备槽位只在进程退出、日志和结果处理结束后释放；进程活着不代表设备
  锁仍然有效，因此三层检查不能互相替代。

## 4. 日志序号和续传

代理为每次执行尝试分配从 1 开始的日志序号。子进程合并输出按行写入：

- `agent-output.jsonl`：本地暂存及已写入的日志记录，格式为
  `seq`、`ts`、`stream`、`text`；
- 内存中只保留未确认记录；已确认记录不再重发；
- 暂存超过 `log_spool_max_lines` 或 `log_spool_max_bytes` 后，后续行不再
  写入，只递增序号并合并为缺口区间；任务继续执行。

上传块结构：

```json
{
  "attempt_id": "attempt-1",
  "start_seq": 1,
  "end_seq": 100,
  "entries": [{"seq": 1, "ts": "...", "stream": "output", "text": "..."}],
  "gaps": [{"from": 80, "to": 90}]
}
```

`start_seq` 到 `end_seq` 必须由 `entries` 和 `gaps` 连续覆盖。控制面
`LogStore.accept_chunk` 校验连续性、重复序号和范围，只追加尚未确认的行，
返回 `log_ack` 和当前 `acked_seq`。同一块重复发送（确认丢失）不会重复写
日志；序号不连续的错误块会被拒绝。

日志正文按代理和执行尝试写入控制面文件卷：

```text
<log_root>/<agent_key>/<attempt_key>/log.jsonl
<log_root>/<agent_key>/<attempt_key>/meta.json
```

`meta.json` 保存确认位置和已记录缺口。控制面未确认前代理不会删除未确认
记录；连接断开时进程继续运行和写暂存，重连后从确认位置继续上传，完成后
再发送最终结果。控制面未配置日志存储时返回 `log_store_unavailable`。

## 5. 配置和隔离

代理新增配置项（示例见 `deploy/agent/agent.example.toml`）：

- `run_root`、`state_root`、`incident_root`：运行目录、设备断点和事故现场根目录；
- `log_spool_max_lines`、`log_spool_max_bytes`：暂存上限；
- `log_chunk_lines`、`log_flush_interval`：每块行数和刷新间隔；
- `cancel_grace_seconds`：优雅取消等待时间。

代理镜像的依赖已加入 `uiautomator2` 和 `Pillow`，因为子进程会调用真实
命令行入口。测试中通过自定义 `command_builder` 启动无副作用的假作业脚本，
覆盖长任务、正常/失败/缺失结果、取消、强制终止、断线续传和暂存缺口。

## 6. 当前边界

- 数据库派发、租约续期和结果写回由 [DISPATCH_RECOVERY.md](DISPATCH_RECOVERY.md)
  中的 `ControlDispatcher` 接入；单独使用 `AgentServer` 时仍可用结果回调。
- `job_result` 中的结构化事件随结果一并发送，未单独编号续传。
- 附件文件（失败截图等）尚未实现独立上传与确认；当前作业结果没有附件
  清单，后续随失败现场一起接入，日志和结果通道已分别确认。
- 代理进程重启后恢复正在运行的子进程尚未实现；暂存文件保留在运行目录。
