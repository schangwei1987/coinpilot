# 真机回归记录（2026-12-11）

> **归档**：本文件为历史记录，内容已冻结，不再随代码更新；现行规则与最新文档见 [docs/README.md](../README.md)。

## 1. 环境

| 项 | 值 |
|---|---|
| 设备 | `192.168.0.46:5555`（无线 adb） |
| 分辨率 | 1080 × 2310 |
| 应用 | 快手极速版 `com.kuaishou.nebula` |
| 配置 | `configs/smoke.toml` / `logs/regression/resume.toml` |
| Python | 3.14（`.venv`） |

## 2. smoke1：升级前 P4 行为

时间：`21:19:33 → 21:25:27`（约 5 分 54 秒），exit code 0。

| # | 任务 | 结果 | 说明 |
|---|---|---|---|
| 1 | 看视频任务 | done | 1 个视频，进度 24°→30° 后停滞 |
| 2 | 看广告得金币 | done | 20s 倒计时，领取 1 金币 |
| 3 | 连续刷广告得金币 | unavailable | 任务中心无入口 |
| 4 | 看短剧领金币 | unavailable | 任务中心无入口 |
| 5 | 看热门短剧得海量金币 | failed | 入口不存在，`start()` 返回 False |
| 6 | 连续打卡白拿新款手机 | done | 今日任务 4/4 |
| 7 | 看小说领金币 | done | 最近阅读，2 页 |
| 8 | 领取宝箱 | done | 领取 211 金币，关闭弹窗 |

问题：

- 热门短剧 `start()` 返回 False 被当成卡死，执行
  `ensure → restart → reenter` 三次恢复，耗时约 4 分钟；
- 事故包生成 4 个；
- 日志显示「恢复次数：4」，实际只有 3 次恢复。

## 3. smoke2：修正后行为

时间：`21:35:54 → 21:39:24`（约 3 分 30 秒），exit code 0。

| # | 任务 | 结果 | 说明 |
|---|---|---|---|
| 1 | 看视频任务 | done | 1 个视频 |
| 2 | 看广告得金币 | done | 普通广告，领取 1 金币 |
| 3 | 连续刷广告得金币 | unavailable | 任务中心无入口 |
| 4 | 看短剧领金币 | unavailable | 任务中心无入口 |
| 5 | 看热门短剧得海量金币 | **unavailable** | 入口不存在，约 28 秒返回 |
| 6 | 连续打卡白拿新款手机 | done | 今日任务 4/4 |
| 7 | 看小说领金币 | done | 2 页 |
| 8 | 领取宝箱 | done | 关闭奖励弹窗 |

结论：

- 没有 `failed` 任务；
- 热门短剧不再触发重启循环，只生成 1 个事故包；
- 总耗时从约 5 分 54 秒降到约 3 分 30 秒。

## 4. 修正内容

### 4.1 `start()` 失败 → `unavailable`

`TaskExecutor` 不再把 `start()` 返回 False 当成卡死：

- 执行一次现场采集；
- 返回 `TaskOutcome.UNAVAILABLE`；
- 不执行恢复阶梯；
- 断点状态写 `unavailable`，下次启动重新检查入口。

适用场景：任务中心入口不存在、当日额度用完、页面未就绪。

### 4.2 恢复次数统计

`max_recoveries` 现在表示**实际恢复尝试次数**：

- 达到上限后再失败，直接标记 `failed`；
- `max_recoveries=3` 时最多恢复 3 次，结果 `recoveries=3`。

## 5. 断点续跑回归

配置：`logs/regression/resume.toml`（state_dir 在 `logs/regression/state`）。

第一次运行：

```text
reg-video  done  26.0s
reg-ad     done  44.0s
第 1 轮: done
```

第二次运行：

```text
第 1 轮已完成，跳过
```

第二次在设备连接后 1 秒内结束，没有重复执行任务。

`--status` 输出：

```text
设备: 192.168.0.46:5555  日期: 2026-12-11  方案: regression-resume
  第 1 轮: done
    reg-ad                       [done] attempts=1 duration=44.0s
    reg-video                    [done] attempts=1 duration=26.0s
```

`--fresh` 在 fleet 运行中成功归档旧状态：

```text
已归档旧断点状态: .../2026-12-11.json.bak-20261211-212810
```

## 6. 多设备 worker 回归

单台真机通过 fleet 执行：

```text
多设备任务开始：1 台设备
同步启动：5.0 秒后开始
192.168.0.46:5555 ok exit=0
多设备任务结束：成功
```

验证：

- 无线设备预连接成功；
- `--start-at` 同步启动生效（worker 先启动应用，再等待 barrier）；
- `--fresh` 传给 worker；
- 每台设备独立 `console.log` / `run.log` / `events.jsonl` / `summary.json`；
- fleet 汇总写出 `summary.json`；
- 日志目录为 `logs/fleet-.../<serial>/<date>/<plan>/<run_id>/`，无重复 serial 层级。

## 7. 计划模式 `unavailable` 与事故包

配置：`logs/regression/hotdish.toml`（`watch-hot-drama`，入口缺失）。

断点状态：

```text
第 1 轮: running
  hot-unavailable  [unavailable] attempts=1 duration=30.0s
  error=start returned False
```

事故包：

```text
debug/incidents/20261211-213500_192.168.0.46_5555_kuaishou_看热门短剧得海量金币_12816/
```

`incident.json` 关键字段：

```json
{
  "item_id": "hot-unavailable",
  "reason": "start returned False",
  "params": {"max_minutes": 0.1},
  "task_key": "watch-hot-drama",
  "module": {"module": "task_center", "score": 60},
  "current": {"package": "com.kuaishou.nebula",
               "activity": "com.yxcorp.gifshow.HomeActivity"},
  "window": [1080, 2310]
}
```

## 8. 自动化测试

```text
Ran 366 tests in 2.565s
OK
```

覆盖：应用边界、plan v2、断点状态机、恢复阶梯、事故包、日志、fleet、
任务入口条件与各任务 `is_done()`。

## 9. 限制

- 只有一台真机，多设备**并行**未实际验证；
- 账号当前没有「连续刷广告」「看短剧」「看热门短剧」入口，
  三个任务的执行逻辑本轮未实际跑；
- Watchdog 的真实超时注入未做；恢复阶梯本身在 smoke1 中真实执行过
  ensure/restart/reenter，并有单元测试；
- `--tasks` 模式事故包没有 params；`--config` 模式包含 item_id 和参数；
- 回归产物在 `logs/regression/` 与 `debug/incidents/`，均在 `.gitignore` 内。

## 10. 复现命令

```bash
# 冒烟
python main.py --config configs/smoke.toml -s 192.168.0.46:5555 \
  --log-dir logs/regression/smoke2

# 断点第一次 / 第二次
python main.py --config logs/regression/resume.toml -s 192.168.0.46:5555 \
  --log-dir logs/regression/resume-run
python main.py --config logs/regression/resume.toml -s 192.168.0.46:5555 \
  --log-dir logs/regression/resume-run2

# 状态
python main.py --config logs/regression/resume.toml --status -s 192.168.0.46:5555

# 单设备 fleet
python main.py --config logs/regression/resume.toml \
  --devices 192.168.0.46:5555 --sync-start --start-lead 5 --fresh \
  --log-dir logs/regression/fleet
```

## 11. 附录：回归用临时配置

这些文件在 `logs/regression/`（已 gitignore），仅用于回归，不随仓库提交。

### `resume.toml`（断点 / fleet）

```toml
version = 2
name = "回归-断点"
state_key = "regression-resume"
default_app = "kuaishou"
rounds = 1
round_interval = 0
task_interval = 2

[resume]
enabled = true
state_dir = "logs/regression/state"
verify_done = true
max_attempts = 1

[logging]
dir = "logs/regression/plan"
level = "INFO"

[recovery]
io_timeout = 120
progress_timeout = 600
max_recoveries = 2
incident_dir = "debug/incidents"

[[tasks]]
id = "reg-video"
task = "watch-video"
[tasks.params]
max_videos = 1
max_watch_per_video = 15
like_prob = 0
comment_prob = 0
favorite_prob = 0

[[tasks]]
id = "reg-ad"
task = "watch-ad"
[tasks.params]
max_rounds = 1
max_wait = 60
```

### `hotdish.toml`（计划模式 unavailable）

```toml
version = 2
name = "回归-热门短剧"
state_key = "regression-hot"
default_app = "kuaishou"
rounds = 1
round_interval = 0
task_interval = 0

[resume]
enabled = true
state_dir = "logs/regression/state"
verify_done = true
max_attempts = 1

[logging]
dir = "logs/regression/hotdish"
level = "INFO"

[recovery]
io_timeout = 120
progress_timeout = 600
max_recoveries = 2
incident_dir = "debug/incidents"

[[tasks]]
id = "hot-unavailable"
task = "watch-hot-drama"
[tasks.params]
max_minutes = 0.1
```


## 搜索赚金币真机实测（2026-12-14）

| 项 | 值 |
|---|---|
| 设备 | `192.168.43.250:5555`（PCT-AL10，1080×2310）、`192.168.43.1:5555`（JER-AN20，1080×2340） |
| 应用 | 快手极速版 `com.kuaishou.nebula` 14.11.20.12170 |
| 入口 | 任务中心「日常任务」→「搜索赚金币」+「去搜索」 |

实测流程（两台设备一致）：

1. 任务中心行描述 `框内搜多得奖励 已完成X/2`，按钮 `去搜索`；
2. 点击后进入 `com.yxcorp.plugin.search.SearchActivity`，搜索框**已预置**
   本次搜索词（实测两台设备预置词不同：`乡野归回贵府第二季` /
   `粮豆风尔专卖店`）；
3. 点右上角 `right_tv`（text=`搜索`）进入结果页（综合信息流或商品列表）；
4. 右侧放大镜挂件 `com.kuaishou.nebula:id/pendant_task_status` 显示
   `倒计时 00:15`；空闲采样实测 15→12→9→7→5→2 秒，约 15 秒后挂件消失；
   期间上滑浏览不重置倒计时；
5. 返回任务中心（结果页返回 → 入口页返回 → 退出；键盘展开时多一步），
   行进度 +1；43.1 实测 0/2 → 1/2 → 2/2，按钮变 `已完成`，金币 +40。

排障要点：

- 结果页持续播放动效，`adb shell uiautomator dump` 返回
  `ERROR: could not get idle state`；`Device.dump()` 走 uiautomator2 HTTP
  dump 正常，采样必须用 `Device.snapshot()`，不要用 `adbutils.dump_hierarchy()`；
- 任务行在任务中心列表中下部（实测 y≈1768），`can_start` / `is_done`
  只读当前屏，屏幕外返回 `None`；`start()` 会回顶后逐屏查找；
- 已完成时入口按钮为 `已完成`，`start()` 识别到后返回 False（跳过），
  不会点击；两台设备当天完成后均验证了跳过路径。
