# 河马剧场「看剧任务」v1（watch-drama）

> 实测日期：2026-12-13  
> 设备：`192.168.0.27:5555`，1080×2310，density 480  
> 应用：河马剧场 `com.dz.hmjc`  
> 目标：先做一个**最小、低对抗**的看剧任务，不碰领奖/广告/福利中心。

---

## 1. 范围

`watch-drama` 只做：

- 起点页是福利中心（`WelfareActivity`）；`start()` 从福利中心按一次返回进入看剧页（实测启动后 `HotSplashActivity` → `NewPlayDetailActivity`）；
- 在首页信息流（无 `tv_chapter_index`）且找到「点击查看全集」入口（`tvFullChapter`）时，
  先点击它进入播放页（`NewPlayDetailActivity`）再上滑切集；同一页面点击后未进入播放页
  不重复点，继续按信息流流程采样/上滑；
- 每集随机看 30~45 秒后上滑下一集（只有确认在 DRAMA 且金币环存在时才上滑）；
- 观看窗口内多次采样右上角金币控件的外圈黄色圆弧；
- 金币控件短暂消失 → 先等它回来；宽限期后仍缺失 → 计一次丢失，带保护地上滑一次；
- 广告 / 看视频页 → 按返回键关闭（上滑会被广告当成「打开详情」）；
- 看剧页出现「青少年模式」弹窗（遮罩压暗、拦截上滑）→ 只点「我知道了」关闭并
  重新采样，绝不点「开启青少年模式」；弹窗无法关闭时记录异常并结束；
- 整段采样窗口测不到黄色像素（被遮挡/无黄色）→ 按遮挡/缺失恢复，不计为
  “角度不变”；每个采样窗口记录当前剧名/集数；上滑后比较“剧名+集数”
  （不含 `seekBar` 播放秒数），已切集记 INFO、未变化记告警；
- 被广告带到其它应用（如抖音极速版、闲鱼、百度网盘）→ 立刻把河马拉回前台；
- 累计 5 次被切到其它应用 → 记录异常并结束；
- 广告关不掉、页面恢复失败、或连续 5 次恢复失败 → **关闭并重启河马**继续；
  累计重启 5 次仍失败才记录异常并结束；
- 连续 5 个剧集金币环**角度不变** → 记录异常并结束；
- 金币环已满（360° 且整个窗口不动）连续 2 集 → 进福利中心**连续领取**
  「看剧领金币」，每领一次重新进入，直到没有「去领取」/金额不再变化；
  领取后继续看剧，一次也领不到 → 按“今日已完成”正常结束（不记异常）。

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
  profile.py                 # AppProfile: hema / com.dz.hmjc / home_module=WELFARE
  spec.py                    # Activity、RID、颜色阈值、任务默认参数
  vision.py                  # 黄色圆弧采样与角度合并
  cli.py                     # --hema-* 调试参数
  modules/
    ids.py                   # ModuleId.DRAMA / AD / OTHER
    drama.py                 # DramaModule（leave_step 点金币控件进福利中心）+ DramaView
    welfare.py               # WelfareModule（home：按返回离开）+ WelfareView
    ad.py                    # AdModule：广告/看视频页按返回关闭
    other.py                 # 转场等待 / 退出福利中心 / 退广告
  overlays/
    ring.py                  # WelfareRingOverlay
    welfare_popups.py        # WelfarePopupGuard：福利中心入口弹窗守卫（首版空操作）
  tasks/
    registry.py              # watch-drama
    watch_drama.py           # WatchDramaTask
```

- `DramaModule`：播放页 + `tv_chapter_index`/`tv_welfare_receive` 得 80 分；
  首页底栏 74 分；信息流锚点 68 分。`MainActivity` 上的福利中心（文案含
  「福利中心 / 日常任务」）不算看剧页。
- `OtherModule`：启动页/播放页转场只等待不按返回；福利中心按一次返回；
  广告/H5 按一次返回；非本应用交给 Navigator 重新拉起。
- `AdModule`：穿山甲/BeiZi 等广告 Activity（含 `openadsdk`/`bytedance`/
  `adsdk`/`beizi`），或「金币控件消失 + 跳过/查看详情/立即下载等文案」时
  命中；`leave_step` 按一次返回（落地页 → 插屏广告 → 信息流，一般两次）。
  上滑会被广告当成「打开详情」，实测 75%/60% 起滑都会打开闲鱼/BeiZi 落地页。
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
    当前在 DRAMA 或起点页 WELFARE（福利中心）→ 允许
    （真正进入看剧页放在 start()，避免 runner 停在福利中心时任务被跳过）

start:
    已在 DRAMA → 等待金币控件渲染（最多 8s）
    否则 nav.ensure(DRAMA, timeout=25, restarts=0)
        （从福利中心按一次返回离开起点页进入看剧页）
    仍不在 → 跳过

run:
    dead = missing = episodes = jumps = 0
    while True:
        不在本应用（广告落地页等）:
            jumps+1；超过 max_app_jumps → 记录异常结束
            launch(河马)，把河马拉回前台；成功则 missing=0，页面交给下一轮识别
        识别为广告/看视频页:
            按返回关闭；每次返回后重新识别
            落地页 → 插屏广告 → 信息流，一般两次；仍关不掉 → 重启河马
        在本应用但不在 DRAMA:
            ensure(DRAMA, timeout=outside_wait)；失败 → 重启河马
        在 DRAMA 但金币控件缺失:
            等 missing_grace 秒（每 0.5s 重新看 pkg/模块/控件）
            控件回来 → missing=0 继续
            跳走/广告/离开页面 → 走对应恢复
            宽限期后仍缺 → missing+1，然后带保护地上滑一次
            连续 missing 达到上限 → 重启河马，而不是结束任务
        missing = 0
        信息流（无 tv_chapter_index）且有 tvFullChapter「点击查看全集」:
            点 tvFullChapter，最多等 full_enter_timeout 秒到播放页（有 tv_chapter_index）
            进入 → 记 INFO「已进入看全集播放页：剧名 第N集」，交给下一轮重新识别
            未进入 → 记 WARNING，同一页面签名不再重复点，按信息流流程继续
        等 1.5s 画面稳定，重新确认控件仍在
        窗口 = random(30, 45) 秒
        首采样 + 每 random(3.5, 5.0) 秒采样一次，最多 20 次
        采样期间跳走/进广告/控件丢失 → 按当前状态恢复，不上滑
        跨度 = max(角度) - min(角度)
        跨度 >= 3° → dead = 0，继续
        跨度 < 3° 且 min(角度) >= 355°（满环，待领取）:
            full_ring+1；连续 N 集（默认 2）→ 进福利中心连续领取
            每轮：点金币控件 → 等 WelfareActivity → 上滑 → 点「看剧领金币」
                  行的「去领取」→ 按返回回剧集
            直到找不到「去领取」或金额连续 2 次不变
            → 继续看剧；一次也领不到 → INFO 今日已完成，正常结束
        其它跨度 < 3°:
            dead+1；5 次 → 记录异常并结束
        episodes+1；达到 max_episodes/max_minutes → 结束
        上滑（Navigator.swipe_up_in_app：安全矩形内随机，前后校验前台）
        上滑后跳出应用 → 立即恢复，本次不重复上滑
        等 1.5~3.0s

finish:
    继承 BaseTask.finish：ensure(home_module=WELFARE) 回到起点页（福利中心）
        （从看剧页点击金币控件进入福利中心）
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
| `max_missing_videos` | 5 | 连续 N 次丢失/恢复失败 → 结束 |
| `missing_grace` | 6.0s | 控件消失后先等它回来，超时才计一次丢失并上滑 |
| `ad_wait` | 45.0s | 广告/看视频页最长处理时间（期间可多次按返回） |
| `max_app_jumps` | 5 | 累计被切到其它应用 N 次 → 结束并保存现场 |
| `max_app_restarts` | 5 | 恢复失败时 force-stop + 重启河马；累计 N 次仍失败才结束 |
| `full_ring_episodes` | 2 | 连续 N 集满环（360° 不动）视为奖励可领取 |
| `max_claim_steps` | 30 | 单次满环最多连续领取几步（防止死循环） |
| `epsilon` | 3.0° | 角度跨度小于该值视为“不变” |
| `max_episodes` | 0 | 调试上限，0 = 不限 |
| `max_minutes` | 0 | 调试总时长上限，0 = 不限 |
| `full_enter_timeout` | 8.0s | 信息流点击「点击查看全集」后等待播放页的秒数 |
| `post_swipe_min/max` | 1.5 / 3.0s | 上滑后等新集加载 |
| `outside_wait` | 10.0s | 离开看剧页后的等待恢复时间 |
| `settle_seconds` | 1.5s | 找控件后、首采样前的稳定等待 |

命令行（`--tasks` 模式）：

```bash
python main.py -s 192.168.0.27:5555 --app hema --tasks watch-drama \
  --hema-watch-min 30 --hema-watch-max 45 \
  --hema-sample-min 3.5 --hema-sample-max 5.0 --hema-max-samples 20 \
  --hema-max-dead 5 --hema-max-missing 5 \
  --hema-missing-grace 6 --hema-ad-wait 45 --hema-max-jumps 5 \
  --hema-max-restarts 5 --hema-full-ring-episodes 2 \
  --hema-max-claim-steps 30 \
  --hema-max-episodes 0 --hema-max-minutes 0
```

配置文件：`configs/daily.toml`（`--only-apps hema` 可只跑河马剧场任务）。

---

## 7. 真机验证

短窗口冒烟（2026-12-13，10~12 秒/集，2 集）：

```text
第 1 集采样窗口 11.2s（最多 6 次）
第 1 集金币环采样 5 次，角度 18°~249°（跨度 231°）
上滑下一集
第 2 集采样窗口 11.5s（最多 6 次）
第 2 集金币环采样 5 次，角度 54°~292°（跨度 238°）
达到调试上限 max_episodes=2，结束看剧任务
```

跳走恢复冒烟（2026-12-14，`192.168.43.250:5555`，8~10 秒/集，3 集）：
任务进入第 1 集采样窗口后，手动把抖音极速版切到前台，日志如下：

```text
10:20:57 第 1 集采样窗口 8.7s（最多 20 次）
10:21:08 河马剧场不在前台（当前 com.ss.android.ugc.aweme.lite/...SplashActivity），
         第 1/5 次被切走
10:21:08 启动 河马剧场 ...
10:21:09 河马剧场 已进入前台
10:21:12 已拉回河马剧场前台，继续看剧
```

即：上滑/广告把页面带到抖音后，任务不再在抖音里继续滑，而是立刻
`launch(河马)` 把河马拉回前台，再由主循环重新判断页面（广告就按返回关闭）并继续采样。

插屏广告关闭标定（2026-12-14，`192.168.43.250:5555`，满屏广告）：

```text
起点 75%（默认轨迹）→ 广告按点击处理，打开闲鱼 landing（com.taobao.idlefish）
起点 60%，终点 22%   → BeiZi 广告同样打开落地页（BeiZiLandingPageActivity）
按返回一次           → 落地页 → 插屏广告（NewPlayDetailActivity）
再按返回一次         → 回到首页信息流（MainActivity），金币控件恢复
```

结论：整屏广告会把上滑当成「打开详情」，起滑点高低都不可靠；返回键
对多数广告有效，但部分落地页（如 `BeiZiLandingPageActivity`）返回键
无效。因此 AD 处理先按返回关闭；关不掉时 `force-stop + 重启河马`
（`max_app_restarts`），不依赖具体广告的关闭按钮。

普通信息流标定：62% → 20% 的 adb 上滑能正常切集（实测第 15 集 → 下一部
剧第 1 集，控件一直在）。为避免固定手势特征，实际坐标在安全矩形内随机：
横向 35%~65%，纵向起点 56%~68%、终点 12%~24%，时长 0.18~0.45s，并带
±2% 屏宽横向漂移；上下边界都避开了顶部标签栏和底部「全集/选集」+ 横幅广告。

看全集入口与切集行为（2026-12-20，`192.168.0.202:5555`）：

```text
首页信息流 MainActivity：
  神瞳鉴宝定乾坤 第1集（tvFullChapter「点击查看全集·全72集·免费观看」）
  上滑 → 裴先生禁止心动 第1集（换了一部剧，仍是第1集）
  点 tvFullChapter「点击查看全集·全103集·免费观看」
    → NewPlayDetailActivity（裴先生禁止心动 第1集，tv_chapter_index「第1集」，
      tv_video_info「全集 · 选集(1/103) · 免费观看」，金币控件仍在）
  上滑 → 第2集（tv_chapter_index「第2集」，选集 2/103）
  再上滑 → 第3集（tv_chapter_index「第3集」，选集 3/103）
  点 tv_video_info「全集 · 选集(3/103)」→ 打开选集面板（剧集 / 全103集·已完结
    / 1-30、31-60、61-90、91-103 分段）
  选集面板选第103集 → 第103集（103/103）→ 上滑 → 另一部剧《废品站弃子，成了
    新能源集团创始人》第14集（14/72，仍在 NewPlayDetailActivity）
```

结论：信息流上滑只换到下一部剧的第 1 集；点「点击查看全集」进入
`NewPlayDetailActivity` 后，上滑才会推进同一部剧的集数（第1集 → 第2集 → 第3集）。
任务现在会在信息流先点 `tvFullChapter` 进入播放页再上滑；播到最后一集后上滑
会落到另一部剧的播放页，任务按新的剧名/集数继续。

重启恢复验证（2026-12-14，`192.168.43.250:5555`）：

```text
前台 com.huawei.fastapp
→ nav.restart(DRAMA, timeout=25) → True
→ 河马 MainActivity，识别 module=DRAMA
→ 识别到 tv_welfare_receive（金币控件）
→ 1 集冒烟正常采样（3 次，角度 10°~109°，跨度 99°）
```

即：广告落地页/异常页面回不去时，`force-stop + launch + 导航到 DRAMA`
可以恢复，不需要依赖具体广告的关闭按钮。

满环领取标定（2026-12-14，`192.168.43.1:5555`）：

```text
环 360°、控件文案「领13700金币」
点金币控件 → WelfareActivity（福利中心）
上滑一屏 → 「看剧领金币 13700」行右侧出现「去领取」[807,1335][1017,1434]
点「去领取」→ 弹窗「恭喜你获得 660金币」
关闭弹窗 → 按返回回到剧集
控件变为「领13040金币」，金币环重新开始走动
```

Android 10 兼容（2026-12-15，`192.168.43.250:5555`）：
Android 10 的 Huawei WebView 默认不把 H5 DOM 暴露给 uiautomator，福利中心
dump 只有 WebView 外壳，找不到「看剧领金币 / 去领取」；会话启动时
``Device.ensure_webview_accessibility()`` 会写
``/data/local/tmp/webview-command-line`` 加入
``--force-renderer-accessibility`` 并重启应用，之后 H5 节点可见。
进入福利中心后还会轮询等待日常任务文本（最多 6s）再滚动查找按钮。

注意：行标题的 13700 是当日上限，每次领取的是当前红包含量（本次 660），
不是一次领完 13700；领取后环恢复，任务继续。满环时任务会**循环领取**
（每领一次重新进入福利中心），直到没有「去领取」或金额连续 2 次不变；
`max_claim_steps=30` 只是防死循环的安全上限。

连续领取实测（2026-12-14，43.1）：从「领11060金币」连续领了 **6 步**，
控件文案变为「继续赚金币」（不再带金额），任务停止领取并回到剧集继续看剧。

识别调试：

```text
$ python main.py -s 192.168.0.27:5555 --app hema --inspect
module=drama score=80 pkg=com.dz.hmjc activity=...NewPlayDetailActivity
signals=['activity:...NewPlayDetailActivity', 'rid:...tv_chapter_index',
         'rid:...tv_welfare_receive']
overlays=['welfare_ring']
```

广告/转场：广告页没有金币控件，任务按 AD 处理，按返回关闭；
若广告自身（摇一摇/倒计时）或误触把页面带到抖音极速版/闲鱼/百度网盘，
任务会检测到非本应用前台并立即拉回。不再出现“连续 5 次在其它应用里上滑”的失败。

---

## 8. 已知限制 / 风险

| 风险 | 说明 / 对策 |
|---|---|
| 青少年模式弹窗 | 2026-12-20 201 实测会遮罩看剧页并拦截上滑；任务识别 `青少年模式` + `我知道了` 后只点「我知道了」，确认消失后继续 |
| 环末端被礼包图标遮挡 | 约 130°~230°；测量返回 `uncertain`，但多采样跨度仍能判断动画是否在动 |
| 测不到黄色像素 | `RingProgress.visible=False`，任务按遮挡/缺失恢复，不累计 `dead` 误报“角度不变” |
| 动画周期与采样间隔混叠 | 采样间隔 3.5~5.0 秒随机，且窗口内多次采样；跨度通常 >200° |
| 广告页无控件 | 识别为 AD 后按返回关闭；关不掉 → force-stop + 重启河马 |
| 广告拦截上滑 | 整屏广告会把上滑当「打开详情」；因此广告页只用返回键，不用上滑 |
| BeiZi 落地页返回无效 | `BeiZiLandingPageActivity` 返回键可能无效（2026-12-14 实测），由重启兜底 |
| 广告自动跳转（摇一摇/倒计时） | 无法在广告层阻止；跳走后由 `swipe_up_in_app` / 主循环恢复，累计 `max_app_jumps` 次才结束 |
| 广告落地页返回键无效 | 返回/关闭都可能失效；关不掉时 `force-stop` + 重启河马，从启动页重新进入 |
| 重启的代价 | 每次约 5~15 秒，当前集中断；金币在服务端不受影响；累计 `max_app_restarts` 次仍失败才结束 |
| 满环自动领取 | 点金币控件 → 福利中心上滑 → 点「看剧领金币」行的「去领取」；每次领取后重新进入，直到没有按钮或金额连续 2 次不变；`max_claim_steps` 防死循环 |
| 领取弹窗 | 领取成功弹窗不点「看视频再领」，按返回退出福利中心；领取后重新测环，恢复动画即继续 |
| 控件被手动关闭 | 宽限期后按丢失计数，并带保护地上滑一次；仍无产出则连续丢失结束 |
| 播放页底部横幅广告 | 上滑起点 ≤68%、终点 ≥12%，避开底部「全集/选集」和横幅广告 |
| 启动落到福利中心 | `OtherModule` 识别「福利中心 / 日常任务」后按一次返回 |
| 风控 | 不点击广告；切集只上滑，且起终点/时长/横坐标随机；广告只按返回关闭；异常即停 |
| 固定手势特征 | 上滑在安全矩形内均匀随机（横向 35%~65%、起点 56%~68%、终点 12%~24%、时长 0.18~0.45s、±2% 横向漂移），避免每次同一坐标 |
| 版本变化 | RID/颜色/遮挡角度集中在 `apps/hema/spec.py`；用 `--inspect` / `--dump-ui` 重新标定 |

---

## 9. 后续可扩展（不在 v1）

- 金币控件可领取时点击领取（需处理奖励弹窗、到账确认）；
- 福利中心「看剧领金币」任务行领取；
- 看小视频、宝箱、商城等任务；
- 金币余额到账校验（需要截图读余额，抗动画）。
