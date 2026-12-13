# 河马剧场「看剧任务」v1（watch-drama）

> 实测日期：2026-12-13  
> 设备：`192.168.0.27:5555`，1080×2310，density 480  
> 应用：河马剧场 `com.dz.hmjc`  
> 目标：先做一个**最小、低对抗**的看剧任务，不碰领奖/广告/福利中心。

---

## 1. 范围

`watch-drama` 只做：

- 打开 App，停在默认剧集（实测启动后 `HotSplashActivity` → `NewPlayDetailActivity`）；
- 每集随机看 30~45 秒后上滑下一集；
- 观看窗口内多次采样右上角金币控件的外圈黄色圆弧；
- 金币控件丢失 → 上滑下一集；连续 5 次丢失 → 记录异常并结束；
- 连续 5 个剧集金币环**角度不变** → 记录异常并结束。

明确不做：

- 不点击金币控件、不领取奖励、不点控件关闭 X；
- 不点广告/跳过广告、不点「现金打款」浮层、不点赞/评论/分享；
- 不进入福利中心、商城、H5 活动页；
- 不操作福利中心里的「看剧领金币」领取任务（那是另一个任务）。

---

## 2. 页面与锚点

| 页面 | Activity | 锚点 |
|---|---|---|
| 播放页（默认） | `com.dz.business.detail.ui.page.NewPlayDetailActivity` | `tv_chapter_index`（第N集）、`tv_name`、`tv_welfare_receive` |
| 首页信息流 | `com.dz.business.main.ui.MainActivity` | 底部 `textView_only` 的 首页/剧场/商城/我的、`tv_name_new`、`tvCollapseContent`、`tvFullChapter` |
| 福利中心 | `com.dz.business.web.ui.page.WelfareActivity` | 不是看剧页 |
| 通用 H5 | `com.dz.business.web.ui.page.WebActivity` | 不是看剧页 |

金币控件（实测 1080×2310）：

| 控件 | resource-id | bounds |
|---|---|---|
| 控件容器 | `com.dz.hmjc:id/cl_welfare` | `[847,605][1080,922]` |
| 金币文案 | `com.dz.hmjc:id/tv_welfare_receive` | `[861,850][1044,910]`（如「领1267金币」） |
| 进度环背景/可点区域 | `com.dz.hmjc:id/iv_welfare_progress_bkg` | `[884,738][1022,876]` |
| **自绘环形动画** | `com.dz.hmjc:id/circle_progress` | `[884,738][1022,876]` |
| 控件关闭 X（**绝不点击**） | `com.dz.hmjc:id/iv_welfare_progress_close` | `[1008,695][1051,738]` |

---

## 3. 关键发现：环形是快速填充/重置动画，不是长期进度条

最初按「圆弧从 12 点开始增长」实现首尾角度比较，但真机高频采样（每 0.5 秒一次）发现：

```text
134°, 285°, 40°, 134°, 242°, 350°, 83°, 134°, 285°, 18°, 76°, 134°, ...
```

对截图逐帧对照后确认：黄色圆弧的可见长度在**快速填充→满→重置**之间循环
（视觉上像在转圈），不是长期线性进度；金币数量（3151 → 3163 → 3171 …）
在同步增长。暂停时圆弧完全静止（见下）。

因此任务改为**窗口内多次采样 + 角度跨度**：

- 正常观看：圆弧一直在动，窗口内角度最大-最小通常 >200°；
- 暂停/广告/风控拦截：圆弧停在原地，跨度接近 0；
- 连续 5 个剧集跨度 < `epsilon`（默认 3°）→ 结束。

这比首尾比较更可靠：即使动画恰好回到相近角度，窗口内多次采样仍能看到变化；
随机 3.5~5.0 秒的采样间隔也避免与约 1.5 秒的动画周期形成固定相位。

真机暂停验证（同一集，点击画面暂停/恢复）：

```text
播放中: 83°, 134°, 250°
暂停后: 342°, 342°, 342°, 342°, 342°, 342°
恢复后: 32°, 119°, 134°
```

暂停时圆弧完全静止，说明“角度跨度”可以作为本集是否有产出的判据。

---

## 4. 模块与控件

```text
coinpilot/apps/hema/
  profile.py                 # AppProfile: hema / com.dz.hmjc / home_module=DRAMA
  spec.py                    # Activity、RID、颜色阈值、任务默认参数
  vision.py                  # 黄色圆弧采样与角度合并
  cli.py                     # --hema-* 调试参数
  modules/
    ids.py                   # ModuleId.DRAMA / OTHER
    drama.py                 # DramaModule + DramaView
    other.py                 # 转场等待 / 退出福利中心 / 退广告
  overlays/
    ring.py                  # WelfareRingOverlay
  tasks/
    registry.py              # watch-drama
    watch_drama.py           # WatchDramaTask
```

- `DramaModule`：播放页 + `tv_chapter_index`/`tv_welfare_receive` 得 80 分；
  首页底栏 74 分；信息流锚点 68 分。`MainActivity` 上的福利中心（文案含
  「福利中心 / 日常任务」）不算看剧页。
- `OtherModule`：启动页/播放页转场只等待不按返回；福利中心按一次返回；
  广告/H5 按一次返回；非本应用交给 Navigator 重新拉起。
- `WelfareRingOverlay`：优先 `circle_progress`，缺失时用
  `iv_welfare_progress_bkg` 的 bounds 兜底；`progress()` 返回角度
  `RingProgress(degrees, uncertain)`。
- `vision.measure_coin_ring()`：在 bounds 的 `0.90R~1.02R` 环带采样 360 个角度；
  黄色阈值 `r>=220, 170<=g<=230, b<=130, r-b>=90`；从 0° 开始向后合并，
  允许跨过礼包图标遮挡区（约 130°~230°）；末端落在遮挡区时标 `uncertain`。

---

## 5. 任务流程

```text
can_start:
    nav.identify().module == DRAMA

start:
    已在 DRAMA → 等待金币控件渲染（最多 8s）
    否则 nav.ensure(DRAMA, timeout=25, restarts=0)
    仍不在 → 跳过

run:
    dead = missing = episodes = 0
    while True:
        若不在 DRAMA:
            等 10s 恢复；失败 → missing+1；5 次 → 异常结束；上滑
        金币控件缺失:
            missing+1；5 次 → 异常结束；上滑
        missing = 0
        等 1.5s 画面稳定，重新确认控件仍在
        窗口 = random(30, 45) 秒
        首采样 + 每 random(3.5, 5.0) 秒采样一次，最多 20 次
        采样期间控件丢失/离开看剧页 → 按 missing 处理
        跨度 = max(角度) - min(角度)
        跨度 >= 3° → dead = 0
        否则 dead+1；5 次 → 记录异常并结束
        episodes+1；达到 max_episodes/max_minutes → 结束
        上滑下一集；等 1.5~3.0s

finish:
    已在 DRAMA → 直接结束，不重启
    否则 ensure(DRAMA, timeout=10, restarts=0)，失败只记 warning
```

异常现场复用 `ctx.incident.capture()`，输出到
`debug/incidents/<时间>_<设备>_hema_看剧任务_<pid>/`，包含截图、UI dump、
`incident.json`（采样角度、跨度、计数、参数）和日志尾部。

---

## 6. 参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `min_watch_seconds` | 30.0 | 每集采样窗口最短秒数 |
| `max_watch_seconds` | 45.0 | 每集采样窗口最长秒数 |
| `sample_interval_min` | 3.5 | 窗口内采样间隔下限 |
| `sample_interval_max` | 5.0 | 窗口内采样间隔上限 |
| `min_samples` | 2 | 少于 2 个有效样本无法判断 |
| `max_samples` | 20 | 单集采样安全上限 |
| `max_dead_videos` | 5 | 连续 N 集角度不变 → 结束 |
| `max_missing_videos` | 5 | 连续 N 次控件丢失 → 异常结束 |
| `epsilon` | 3.0° | 角度跨度小于该值视为“不变” |
| `max_episodes` | 0 | 调试上限，0 = 不限 |
| `max_minutes` | 0 | 调试总时长上限，0 = 不限 |
| `post_swipe_min/max` | 1.5 / 3.0s | 上滑后等新集加载 |
| `outside_wait` | 10.0s | 离开看剧页后的等待恢复时间 |
| `settle_seconds` | 1.5s | 找控件后、首采样前的稳定等待 |

命令行（`--tasks` 模式）：

```bash
python main.py -s 192.168.0.27:5555 --app hema --tasks watch-drama \
  --hema-watch-min 30 --hema-watch-max 45 \
  --hema-sample-min 3.5 --hema-sample-max 5.0 --hema-max-samples 20 \
  --hema-max-dead 5 --hema-max-missing 5 \
  --hema-max-episodes 0 --hema-max-minutes 0
```

配置文件：`configs/hema.toml`。

---

## 7. 真机验证（2026-12-13）

短窗口冒烟（10~12 秒/集，2 集）：

```text
第 1 集采样窗口 11.2s（最多 6 次）
第 1 集金币环采样 5 次，角度 18°~249°（跨度 231°）
上滑下一集
第 2 集采样窗口 11.5s（最多 6 次）
第 2 集金币环采样 5 次，角度 54°~292°（跨度 238°）
达到调试上限 max_episodes=2，结束看剧任务
```

识别调试：

```text
$ python main.py -s 192.168.0.27:5555 --app hema --inspect
module=drama score=80 pkg=com.dz.hmjc activity=...NewPlayDetailActivity
signals=['activity:...NewPlayDetailActivity', 'rid:...tv_chapter_index',
         'rid:...tv_welfare_receive']
overlays=['welfare_ring']
```

广告/转场：播放页出现全屏广告时没有金币控件，任务按“丢失”上滑；
广告自带的「上滑继续观看短剧」会把页面带回剧集，下一轮控件出现后 `missing` 清零。

---

## 8. 已知限制 / 风险

| 风险 | 说明 / 对策 |
|---|---|
| 环末端被礼包图标遮挡 | 约 130°~230°；测量返回 `uncertain`，但多采样跨度仍能判断动画是否在动 |
| 动画周期与采样间隔混叠 | 采样间隔 3.5~5.0 秒随机，且窗口内多次采样；跨度通常 >200° |
| 广告页无控件 | 按“丢失”计数并上滑；不点广告、不按返回、不重启 |
| 启动落到福利中心 | `OtherModule` 识别「福利中心 / 日常任务」后按一次返回 |
| 风控 | 不点击任何可点控件；只上滑；随机 30~45 秒；异常即停 |
| 版本变化 | RID/颜色/遮挡角度集中在 `apps/hema/spec.py`；用 `--inspect` / `--dump-ui` 重新标定 |

---

## 9. 后续可扩展（不在 v1）

- 金币控件可领取时点击领取（需处理奖励弹窗、到账确认）；
- 福利中心「看剧领金币」任务行领取；
- 看小视频、宝箱、商城等任务；
- 金币余额到账校验（需要截图读余额，抗动画）。
