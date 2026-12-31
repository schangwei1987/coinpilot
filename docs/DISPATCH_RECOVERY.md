# 派发、租约、恢复与人工处理

第七步把 SQLite 队列（第四步）和代理作业进程（第六步）连起来。核心规则：
数据库中的设备占用和租约编号是唯一协调依据；代理槽位和文件锁只能补充
防护，不能替代数据库状态。

## 1. 派发循环

入口在 `coinpilot/control/dispatcher.py` 的 `ControlDispatcher`，它把自身
注册为 `AgentServer` 的结果和续租处理器，并按 `tick_interval` 循环：

1. 处理过期租约；
2. 对已分配但尚未确认的尝试重发同一 `attempt_id` 和租约；
3. 对在线代理派发可执行作业。

派发只考虑 `connection_status = online` 的设备。`ControlStore.dispatch_next`
在一个事务里占用设备、创建 `offered` 尝试和租约编号；派发循环随后写入
`delivered_at`，再通过连接发送 `job_start`。收到代理 `job_started` 后才
调用 `accept_attempt` 和 `start_attempt`，把作业推进到 `running`。

每个作业尝试在工作线程中投递，不阻塞其它设备；一个代理或设备故障不会
拖住其它设备的派发。`ThreadPoolExecutor` 中的同一尝试只允许一个在途投递。

### 投递失败处理

- `device_busy`、`device_locked`：代理明确没有启动该尝试，保留原尝试并
  短暂延迟后重发，避免与刚结束的旧进程抢槽位。
- `device_unavailable`、`device_identity_mismatch`、`invalid_job`、
  `spawn_failed`、`run_dir_error`、`agent_stopping`：代理明确未启动，
  `reject_attempt` 让作业回到 `queued`。
- `attempt_exists` 或未知错误：可能存在已启动进程，按 `unknown` 记录并
  暂停设备，不能自动重新排队。
- 连接超时：保持 `offered`，连接恢复后重发同一尝试；代理按
  `attempt_id` 去重，已有或刚完成的尝试返回原启动信息，不再启动第二个进程。

同一 `attempt_id` 已有活动进程或已在本代理进程内完成时，代理返回
`duplicate: true`；代理重启后若发现运行目录已存在但没有活动记录，返回
`attempt_exists`，控制面转入人工处理而不是重跑。

## 2. 租约与身份校验

代理在活动作业期间按 `lease_renew_interval` 调用 `attempt_renew`：

- 尝试仍是 `offered`：说明之前的 `job_started` 回复丢失，代理正在执行它；
  控制面按当前租约补做接受和开始，再续租；
- `accepted`：补做开始并续租；
- `running`：正常续租；
- 其他状态或租约不符：返回 `invalid_transition` / `lease_mismatch`，
  代理停止重试并请求作业收尾；之后由控制面人工处理。

每次续租延长 `lease_expires_at`。`job_result` 必须带回当前租约编号，且
尝试必须属于报告的代理；旧尝试、错误租约和代理已经进入 `unknown` 后迟到的
结果都不会覆盖新状态。

## 3. 租约过期和恢复

`offered` 尝试有两种情况：

- 未写入 `delivered_at`：作业尚未投递，代理不可能执行，租约到期后安全
  释放并回到 `queued`。
- 已写入 `delivered_at`：请求可能已到达代理但回复丢失，不能当作未开始。
  租约到期后标记尝试和作业 `unknown`，设备写入 `blocked_by_job_id`。

`accepted` 或 `running` 到期同样进入 `unknown` 并暂停设备，不换代理、
不自动重跑。人工必须先用 `resolve_unknown_job` 选择 `complete`、
`requeue` 或 `abandon`；`requeue` 让同一作业产生下一次尝试编号，保留原
`unknown` 尝试和处理记录。

### 控制面启动核对窗口

`ControlDispatcher` 启动后的 `startup_grace` 时间内不处理过期租约，也不
派发新作业。此时已有代理连接和续租仍可到达，正在运行的尝试会通过
`attempt_renew` 被重新确认并延续，不会因为控制面重启就被清理。窗口结束
后才处理仍未续租的超时尝试。

`delivered_at`、租约和尝试状态都在 SQLite 中，控制面重启不依赖内存判断
是否曾投递。代理作业进程的断线续传由第六步的日志/结果重试负责；代理
重启后不恢复旧子进程，残留运行目录按 `attempt_exists` 进入人工处理。

## 4. 取消

`ControlDispatcher.cancel_job(job_id)`：

- 排队作业直接标记 `cancelled`；
- 活动作业写入 `cancel_requested_at`，向所属代理发送 `job_cancel`；
- 代理请求进程正常收尾，结果回报为 `cancelled` 后作业结束；
- 代理离线或收尾失败时，租约到期进入 `unknown`；取消请求不会把结果未知
  的尝试自动重排。

取消只影响目标设备上的作业，其它代理和设备继续使用自己的租约和连接。

## 5. 模板导入

`coinpilot/control/templates.py` 提供：

- `import_plan_template(store, path, ...)`：读取现有 TOML/JSON 编排配置，
  使用 `load_plan` 校验后保存为 `{"plan": 原始配置}` 模板；
- `create_job_from_template(store, device_id, template_id, ...)`：创建作业时
  复制模板定义为计划快照。

模板保留轮数、任务顺序、随机表达式和间隔配置；随机参数仍由作业进程在
执行时抽样，不在导入或提交时固定。控制面只负责把快照放进 `job_start`。

## 6. 当前边界

- 尚未实现 Web 接口、调度器（cron）、模板编辑界面和设备归属迁移；
- 代理重启后恢复旧进程仍需人工处理，不自动接管其运行目录；
- 失败附件上传尚未接入，结果和日志已分别确认并写回状态；
- 自动化测试使用本地回环连接和假作业脚本，尚未做真机完整派发冒烟。
