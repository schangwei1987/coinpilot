# 快手极速版自动化（ksauto）

通过 adb / uiautomator2 控制 Android 手机，自动打开快手极速版，在「去赚钱」页执行任务。
当前实现八个小任务，可用 `--tasks` 选择：

1. **看视频任务**：连续看视频赚金币；
2. **看广告得金币**：任务中心「日常任务」→「领福利」→ 看奖励视频 → 领取金币；
3. **刷广告视频赚金币**（任务键 `watch-ad-video`）：日常任务「刷广告视频赚金币」→
   「领福利」→ 旧版 X/50 广告视频流，看进度环换下一个；
4. **连续刷广告得金币**（任务键 `watch-continuous-ad`）：日常任务
   「连续刷广告得金币」→「领金币」→ 底部倒计时奖励视频，看完一条上滑下一条；
5. **看短剧领金币**（任务键 `watch-short-drama`）：日常任务「看短剧领金币」→
   「去领取」→ 短剧频道；每集看 30~45 秒就上滑下一集，每部看 30~40 分钟后
   刷新到下一部；左上角控件变成「查看收益/查收益」即任务完成；
6. **连续打卡白拿新款手机**（任务键 `checkin-phone`）：任务中心
   「连续打卡白拿新款手机」→「去领取」→ 打卡活动页，完成「今日打卡任务」
   （每日签到 / 观看精彩视频 / 观看广告），子任务全部「已完成」后结束；
7. **看小说领金币**（任务键 `watch-novel`）：任务中心「看小说领金币」→
   「领福利」→ 小说频道，点「最近阅读」或「推荐小说」里的一本开始阅读；
   每 5~10 秒翻一页，并监测金币进度是否变化；
8. **领取宝箱**：任务中心右侧宝箱挂件「点击领 XXX」→ 关闭「开宝箱奖励已到账」弹窗。

> 第 3、4 项是两个**独立任务**，入口文案不同；哪个入口不存在就跳过哪个。

功能要点：

- 自动点底部「首页」直接进入视频流 → 循环刷视频（不再经过任务中心入口）
- 每 5 秒读取红包进度环；进度差 < 1° 或无进度条时按无产出处理，切下一个
- 看广告：每 5 秒读取左上角倒计时，等到「已成功领取 XXX金币」后随机停留 1~5 秒再返回并关闭弹窗
- 直播形式广告（没有倒计时文案）：等待 30 秒后点右上角关闭按钮，按完成处理
- 「惊喜活动 金币不停」页（无倒计时）：点右上角「广告 | ✕」→ 关闭确认弹窗，直接跳过，不重启应用
- 直播广告关不掉 / 返回键退不出去 → 退出应用重新进入兜底
- 广告页进不去 / 抓不到有效倒计时 → 立即退出（有弹窗就关），继续下一轮
- 看广告循环执行，直到「领福利」入口消失或连续 5 次抓不到有效广告
- 刷广告视频：左上角进度环 + `X/Y` 计数，达到总数完成任务
- 连续刷广告：底部倒计时结束、出现「金币已到手」后上滑下一条；
  关闭按钮会弹「别走！」挽留框，点其 X 连广告页一起退出回任务中心
- 看短剧：兼容「看全集」和「观看完整短剧，继续领金币」两种入口；每集看
  30~45 秒就上滑下一集，一部看 30~40 分钟后刷新到下一部；遇到广告等 10 秒
  后上滑跳过；左上角控件变成「查看收益/查收益」才结束（默认不限时）
- 连续打卡白拿新款手机：任务中心入口「去领取」→ 打卡活动页；按行标题
  区分三个子任务（两个都叫「去观看」）：观看精彩视频（弹窗 → 视频流 +
  倒计时，自动上滑保持播放）、每日签到（点一下就完成）、观看广告
  （弹窗 → 奖励视频，行内 n/10 逐个推进）；「今日打卡任务 X/Y」达到 Y
  即全部完成
- 看小说：任务中心「看小说领金币」→「领福利」→ 小说频道；默认点「最近阅读」
  里的一本进入阅读页；每 5~10 秒在正文区域左滑翻一页，读左上角
  `coin_text`（如「260金币」）监测金币变化；连续多页不变就重新选书，
  页面出现「今日已完成 / 明天再来」或达到阅读时长上限时结束；
  阅读中途被广告盖住时自动找「跳过/关闭」或按返回恢复
- 领取宝箱：没有「点击领 XXX」就直接跳过；领取后点 X 关闭奖励弹窗
- 起点页被宝箱奖励弹窗遮挡时自动识别并关闭
- 切换视频前随机延时 1~5 秒
- 每个视频按概率随机点赞 / 收藏 / 评论（可关闭、可调概率）
- 红包挂件不渲染时自动重启应用恢复
- 返回键多次回不到「去赚钱」起点页时，自动重启应用兜底
- 无线 adb 断开时自动重连

> 架构与算法细节见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 快速开始

```bash
# 激活虚拟环境（可选，脚本里的依赖已装在 .venv）
source .venv/Scripts/activate

# 打开快手 → 进入「去赚钱」→ 依次执行全部任务
python main.py

# 只跑「看广告得金币」
python main.py --tasks watch-ad

# 只跑「刷广告视频赚金币」
python main.py --tasks watch-ad-video

# 只跑「连续刷广告得金币」
python main.py --tasks watch-continuous-ad

# 只跑「看短剧领金币」（默认看完直到控件变成「查看收益」）
python main.py --tasks watch-short-drama
python main.py --tasks watch-short-drama --max-episodes 2            # 调试：只看 2 集
python main.py --tasks watch-short-drama --short-drama-minutes 30    # 调试：最多 30 分钟
python main.py --tasks watch-short-drama --drama-episode-min 30 --drama-episode-max 45
python main.py --tasks watch-short-drama --drama-rotate-min 30 --drama-rotate-max 40

# 只跑「连续打卡白拿新款手机」（今日打卡子任务全部完成后结束）
python main.py --tasks checkin-phone

# 只跑「看小说领金币」（每 5~10 秒翻一页，默认累计阅读 60 分钟）
python main.py --tasks watch-novel
python main.py --tasks watch-novel --max-novel-pages 5        # 调试：只翻 5 页
python main.py --tasks watch-novel --novel-minutes 30         # 累计阅读 30 分钟

# 只跑「领取宝箱」
python main.py --tasks claim-chest

# 注意：--tasks all / 不带 --tasks 会包含看短剧，默认一直看到任务完成
# （控件变成「查看收益」）；调试时用 --short-drama-minutes 或 --max-episodes 限制。

# 只跑「看视频任务」
python main.py --tasks watch-video

# 列出可用任务
python main.py --list-tasks

# 只打开并停在「去赚钱」页
python main.py --open-only

# 按编排配置文件执行（逐项执行 + 多轮循环 + 随机数量）
python main.py --config configs/daily.toml

# 只解析配置，打印每轮随机抽样后的任务/参数（不连设备）
python main.py --config configs/daily.toml --dry-run

# 临时只跑 1 轮（覆盖配置里的 rounds）
python main.py --config configs/daily.toml --rounds 1

# 真机冒烟：每类任务最多执行 1 次、1 轮结束
python main.py --config configs/smoke.toml

# 调试：限制视频 / 广告 / 广告视频数量
python main.py --max-videos 2
python main.py --tasks watch-ad --max-ads 1
python main.py --tasks watch-ad-video --max-ad-videos 3

# 指定无线设备
python main.py -s 192.168.43.1:5555
```

无参数时会自动选择 adb 设备列表里唯一的设备；无线设备必须先 `adb connect <ip>:5555`，完整步骤见[无线调试](#无线调试每次使用前需要重新激活)。

## 任务编排配置（--config）

适合「每天按固定顺序跑一遍，但数量随机」的场景。配置文件支持 `.toml`（推荐，可写注释）
和 `.json`；`--tasks` 与 `--config` 二选一。

```bash
# 示例：3 轮，看视频随机 10~20 个、看广告随机 20~30 轮、间隔也随机
python main.py --config configs/daily.toml

# 先看抽样结果，不连接设备
$ python main.py --config configs/daily.toml --dry-run
配置文件: configs\daily.toml
方案名称: 每日日常
循环轮数: 3
轮次间隔: 'random(60, 180)' 秒
任务间隔: 'random(5, 15)' 秒

第 1/3 轮:
  1. [watch-video] 看视频任务  max_videos=10, like_prob=0.22
  2. [watch-ad] 看广告得金币  max_rounds=30
  ...
```

配置结构（完整示例见 [configs/daily.toml](configs/daily.toml)）：

```toml
version = 1
name = "每日日常"
rounds = 3                              # 整个列表循环轮数；0 = 无限循环
round_interval = "random(60, 180)"      # 每轮之间等待（秒）
task_interval = "random(5, 15)"         # 同轮相邻任务之间等待（秒）

[[tasks]]
task = "watch-video"                    # 任务键，也接受中文名/别名
[tasks.params]                          # 参数名 = 任务构造函数参数
max_videos = "random(10, 20)"
like_prob = "random(0.2, 0.4)"

[[tasks]]
task = "watch-ad"
[tasks.params]
max_rounds = "random(20, 30)"

[[tasks]]
task = "watch-ad-video"
enabled = false                         # 临时禁用，无需删除

[[tasks]]
task = "claim-chest"
```

参数值支持以下随机表达式，**每轮执行时重新抽样**（所以每轮数量不同）：

| 写法 | 含义 |
|---|---|
| `"random(10, 20)"` | 10~20 的随机整数（含端点）；含小数时按浮点均匀分布 |
| `"random(10-20)"` | 同上，连字符写法 |
| `"randint(10, 20)"` | 强制随机整数 |
| `"uniform(1.5, 2.5)"` | 随机浮点数 |
| `"choice(1, 2, 3)"` | 候选值随机选一个；也支持 `choice(不错, 拍得真好)` |
| `{random = [10, 20]}` | 表达式对象写法，JSON/TOML 通用 |

其它规则：

- 未写的参数使用任务默认值；参数名由构造函数签名自动推导，写错会在**连接设备前**报错；
- 加载时会校验任务键、参数名、表达式语法与区间；
- 每轮都会重新构造任务实例并重新抽样参数；
- 某一轮未能回到起点页时停止后续轮次（避免设备异常时空转）；
- `enabled = false` 可临时跳过某一行；
- 同一个任务可以配置多次（例如不同参数的两段看视频）。

新增任务时，在 `ksauto/tasks/` 实现任务类并在
[ksauto/tasks/registry.py](ksauto/tasks/registry.py) 的 `TASK_SPECS` 注册一行即可，
配置文件无需改代码就能使用新任务及其全部构造参数。

## 无线调试（每次使用前需要重新激活）

无线 adb **不是一次性配置**：手机重启、拔掉 USB，或华为/荣耀在断开 USB 后关闭 adbd，
都会让无线连接失效（典型报错 `Connection refused`）。每次开始前按以下步骤重新激活。

前置条件：

- 手机和电脑在同一局域网（手机 IP 在「设置 → WLAN → 当前网络」查看，
  或插着 USB 时执行 `adb shell ip -f inet addr show wlan0`，取 `inet` 后的地址）
- 开发者选项已开启「USB 调试」；华为/荣耀还需打开「仅充电模式下允许 ADB 调试」
- 准备数据线：`tcpip` 这一步必须连着 USB 执行

```bash
# 0) adb 不在 PATH 时，使用 venv 中 adbutils 自带的 adb（Git Bash）
export PATH="$PWD/.venv/Lib/site-packages/adbutils/binaries:$PATH"

# 1) 插上 USB，确认手机在线（状态必须是 device）
adb devices

# 2) 让手机 adbd 监听 TCP 5555（必须插着 USB）
adb tcpip 5555                  # 输出: restarting in TCP mode port: 5555

# 3) 查询手机 wlan0 的 IP（当前设备为 192.168.43.1/24）
adb shell ip -f inet addr show wlan0
#    40: wlan0: <...> mtu 1500 ...
#        inet 192.168.43.1/24 brd 192.168.43.255 scope global wlan0

# 4) 连接无线地址（serial 必须带端口，不能只写 IP）
adb connect 192.168.43.1:5555   # 输出: connected to 192.168.43.1:5555

# 5) 验证，之后可以拔线
adb devices                     # 应看到 192.168.43.1:5555   device

# 6) 用带端口的 serial 运行脚本
python main.py -s 192.168.43.1:5555
```

要点：

- `adb tcpip 5555` 不持久。手机每次重启、或 adbd 被系统关闭后，都要重新执行第 1-5 步。
- 偶尔掉线先重试 `adb connect <ip>:5555`；若报 `Connection refused`，说明 adbd 没监听，必须重新插 USB 执行 `adb tcpip 5555`。
- `192.168.43.1` 是手机开热点时的默认网关地址；换 Wi-Fi / 换手机后 IP 会变，按第 3 步重新查询。
- 报 `device '192.168.43.1' not found`：多半是 serial 少了端口，或 `adb connect` 没成功。
- 切回 USB 模式：`adb usb`。
- 脚本 `-s/--serial` 的取值必须和 `adb devices` 第一列完全一致。

## 参数

| 参数 | 默认值 | 说明 |
|---|---|---|
| `-s, --serial` | 自动 | 设备 serial，如 `192.168.43.1:5555` |
| `-c, --config FILE` | — | 任务编排配置文件（`.toml` / `.json`），按配置逐项执行并循环 |
| `--rounds N` | 配置文件值 | 覆盖配置的循环轮数；`0` = 无限循环 |
| `--dry-run` | 关闭 | 只解析 `--config` 并打印随机抽样后的任务/参数，不连接设备 |
| `--tasks` | `all` | 要执行的任务，逗号分隔：`watch-video` / `watch-ad` / `watch-ad-video` / `watch-continuous-ad` / `watch-short-drama` / `checkin-phone` / `watch-novel` / `claim-chest` / `all`，也接受中文名；与 `--config` 二选一 |
| `--list-tasks` | 关闭 | 列出可用任务及其可配置参数后退出 |
| `--open-only` | 关闭 | 只打开并进入「去赚钱」，不执行任务 |
| `--max-videos` | `0` | 调试用：最多看 N 个视频后结束；0 表示按结束条件 |
| `--sample-interval` | `5.0` | 红包进度采样间隔（秒） |
| `--epsilon` | `1.0` | 两次进度差小于该角度 → 判定视频无产出；越小看得越久 |
| `--max-dead` | `5` | 连续 N 个视频无产出 → 结束任务 |
| `--max-watch` | `120` | 单个视频最长观看时间（安全阀，秒） |
| `--like-prob` | `0.30` | 每个视频点赞的概率 |
| `--favorite-prob` | `0.15` | 每个视频收藏的概率 |
| `--comment-prob` | `0.05` | 每个视频评论的概率 |
| `--no-interact` | 关闭 | 关闭点赞/评论/收藏 |
| `--swipe-delay-min` | `1.0` | 切换视频前最短随机延时（秒） |
| `--swipe-delay-max` | `5.0` | 切换视频前最长随机延时（秒） |
| `--ad-interval` | `5.0` | 广告倒计时文案读取间隔（秒） |
| `--ad-max-wait` | `180` | 单次广告最长等待时间（安全阀，秒） |
| `--ad-probe-timeout` | `10` | 进入广告页后抓取有效倒计时的等待时间（秒） |
| `--ad-probe-interval` | `1.0` | 抓取有效倒计时的轮询间隔（秒） |
| `--max-ads` | `0` | 调试用：最多执行 N 轮广告尝试（含无效广告）；0 表示直到入口消失 |
| `--ad-max-failures` | `5` | 连续 N 次没抓到有效广告 → 结束看广告任务 |
| `--ad-back-delay-min` | `1.0` | 领取完成后到按返回键的最短随机延时（秒） |
| `--ad-back-delay-max` | `5.0` | 领取完成后到按返回键的最长随机延时（秒） |
| `--ad-live-wait` | `30.0` | 直播形式广告等待右上角关闭按钮出现的秒数 |
| `--max-ad-videos` | `0` | 调试用：最多看 N 个广告视频后结束（`watch-ad-video` / `watch-continuous-ad` 共用）；0 表示按结束条件 |
| `--short-drama-minutes` | `0` | 调试用累计观看上限（分钟）；`0` 表示不限，只按「查看收益」结束 |
| `--max-episodes` | `0` | 调试用：看短剧最多看 N 集后结束；0 表示按结束条件 |
| `--max-dramas` | `0` | 调试用：最多看 N 部短剧后结束；0 表示按结束条件 |
| `--drama-interval` | `5.0` | 短剧集数/完成状态轮询间隔（秒） |
| `--drama-episode-min` | `30` | 每集最少看多少秒后上滑下一集 |
| `--drama-episode-max` | `45` | 每集最多看多少秒后上滑下一集 |
| `--drama-rotate-min` | `30` | 一部短剧最少看多少分钟后换下一部 |
| `--drama-rotate-max` | `40` | 一部短剧最多看多少分钟后换下一部 |
| `--drama-max-dead` | `5` | 连续 N 条信息流没有短剧入口 → 结束 |
| `--max-checkin` | `20` | 调试用：连续打卡任务最多点击 N 次子任务后结束 |
| `--novel-minutes` | `60` | 看小说累计阅读多少分钟后结束；`0` 表示不限 |
| `--max-novel-pages` | `0` | 调试用：看小说最多翻 N 页后结束；0 表示按结束条件 |
| `--max-novel-books` | `0` | 调试用：最多打开 N 本小说后结束；0 表示按结束条件 |
| `--novel-page-interval-min` | `5` | 两次翻页之间的最短随机间隔（秒） |
| `--novel-page-interval-max` | `10` | 两次翻页之间的最长随机间隔（秒） |
| `--inspect` | 关闭 | 打印当前界面的模块识别结果（module / score / signals / overlays）后退出 |
| `--watch` | 关闭 | 配合 `--inspect`：每 2 秒刷新一次识别结果 |
| `--dump-ui DIR` | — | 保存当前界面截图 + 控件树到 DIR 后退出（定位调试） |
| `-v, --verbose` | 关闭 | 调试日志 |

### 随机互动

每个视频开始观看时，点赞 / 收藏 / 评论各用一次**独立的随机判定**，互不影响：
可能一个都不做，也可能三个都做。点赞和收藏顺序随机，评论固定最后执行：

| 动作 | 定位方式 | 说明 |
|---|---|---|
| 点赞 | `content-desc` 以 `未点赞` 开头 | 已点赞的视频自动跳过 |
| 收藏 | `content-desc` 以 `未收藏` 开头 | 已收藏的视频自动跳过 |
| 评论 | `content-desc` 以 `评论` 开头 | 打开评论区 → 输入随机短评 → 发送 → 关闭 |

评论文案在 [ksauto/config.py](ksauto/config.py) 的 `COMMENT_TEXTS` 中修改，默认是
“不错不错 / 拍得真好 / 支持一下 / 学习了 / 666”。不想发评论就加 `--comment-prob 0` 或 `--no-interact`。

### 点击 / 滑动轨迹随机化

避免每次都点击完全相同的像素：

- **无障碍按钮**（点赞/评论/收藏/评论框/发送/底部标签）：先取控件 bounds，
  再在**控件内部**随机取点 —— 中心 ±`TAP_JITTER_MAX_PX`（默认 24px），
  并保留 20% 边缘安全区，不会点到按钮外；
- **点击控件**（底部「首页」「去赚钱」等）：在控件包围盒中央区域随机取点；
- **上滑**：横坐标、起止高度、滑动时长都加随机量；
- 点赞/收藏的先后顺序也随机。

注意：坐标抖动只能避免“每次命中同一像素/固定轨迹”这类明显特征，
**不能保证绕过平台风控**。使用频率、节奏和账号行为同样重要。

## 运行流程

```
启动/切换设备
      │
      ▼
底部「首页」标签
      │
      └─ 直接点击进入
      │
      ▼
看视频页（推荐流 + 左上角红包进度环）
      │
      ├─ 点赞 / 收藏 / 评论各自独立随机（评论后关闭评论区）
      ├─ 每 5s 读取进度环角度
      ├─ 进度差 < 阈值（默认 1°）→ 当前视频无产出
      ├─ 当前页面没有进度条 → 直接记无产出
      ├─ 随机延时 1~5s → 上滑下一个
      ├─ 刚进入视频页就没有挂件 → 重启应用重新进入（任务中途不再重启）
      └─ 连续 5 个视频无产出 → 结束任务
      │
      ▼
回到起点页「去赚钱」
```

> 页面识别不只看红包挂件：挂件偶尔不渲染，此时用视频流特征控件
>（点赞/评论/分享/暂停等）判断是否已进入看视频页，再触发重启恢复。

## 看广告得金币任务

入口在任务中心「日常任务」列表第一行：

```
任务中心（日常任务）
      │
      ├─ 找到「看广告得金币」行的「领福利」按钮 → 点击
      │
      ▼
奖励视频页（AwardVideoPlayActivity）
      │
      ├─ 是「惊喜活动 金币不停」页（无倒计时）？
      │     └─ 是 → 点右上角「广告 | ✕」→ 点确认弹窗的 close_view
      │            → 回任务中心，跳过本轮（不重启应用）
      │
      ├─ 10s 内抓不到有效倒计时（如「24s后可领取327金币」）？
      │     ├─ 已离开任务中心 → 直播形式广告
      │     │     ├─ 等 30s（关闭按钮此时才出现）→ 点右上角 X → 按完成处理
      │     │     └─ 找不到 X / 关不掉 → 退出应用重新进入兜底
      │     └─ 仍在任务中心 → 立即退出（有弹窗就点 X）→ 继续领福利
      │
      ├─ 每 5s 读取左上角 video_countdown 文案
      │     「24s后可领取327金币」→ … → 「已成功领取327金币」
      ├─ 随机停留 1~5s 后再按返回键
      ├─ 「再看1个」弹窗 → 点右上角 X（content-desc=close_view）
      │
      ▼
回到任务中心 → 入口仍在？→ 下一轮
      │
      └─ 入口消失（当日上限）或连续 5 次抓不到有效广告 → 结束
```

直播形式广告没有 `video_countdown` 控件，实测落在 `PhotoDetailActivity`
（`live_audience_plugin`），并不在 `AwardVideoPlayActivity`，所以用
「快手在前台 + 不在任务中心 + 读不到倒计时」来识别。关闭按钮实测为
`com.kuaishou.nebula.live_audience_plugin:id/live_close`（1080×2310 下
`[978,141][1050,213]`）；点击后会弹出「再看1个」，脚本会顺带点掉
`close_view` 再回到任务中心。定位顺序：resource-id → `content-desc`/`text`
含 `close`、`关闭` → 右上角匿名图标（30~150px）兜底。

「惊喜活动 金币不停」页实测仍是 `AwardVideoPlayActivity`，同样没有倒计时；
大标题是图片，但无障碍树里能读到「完成全部任务可得」「到底啦！」。关闭方式
是右上角的「广告 | ✕」胶囊（可点击 ViewGroup，无 text/desc，实测
`[861,153][1038,225]`）；点击后弹出「完成全部任务 可领…」确认框，点它的
`close_view` 会连同活动页一起退出，直接回到任务中心，**不需要重启应用**。
该页按「无有效广告」计数，连续 `--ad-max-failures` 次（默认 5）仍会结束任务。

与看视频任务不同，任务行标题和「领福利」按钮**都在无障碍树里**，
因此不需要视觉识别：

- 行标题 `text="看广告得金币"`；
- 按钮 `text="领福利"` 且 `clickable=true`；
- 两者按垂直重叠度配对，避免误点「刷广告视频赚金币」等相邻行的按钮；
- 倒计时文案 `resource-id=com.kuaishou.nebula.commercial_neo:id/video_countdown`；
- 弹窗关闭按钮 `content-desc="close_view"`。

轮间默认随机等待 1~4 秒；`--max-ads N` 可限制调试轮数。

## 刷广告视频赚金币任务

入口是日常任务第二行「刷广告视频赚金币」→「领福利」。点击后进入
`PhotoDetailActivity` 广告视频流：

```
任务中心「日常任务」
      │
      ├─ 点击「刷广告视频赚金币」行的「领福利」
      │
      ▼
广告视频页（PhotoDetailActivity）
      │
      ├─ 左上角 icon_container：进度环（黄色圆弧）
      ├─ 左上角 X/50：已完成数 / 当日总数
      ├─ 每 5s 测量一次圆弧角度
      │     ├─ Δ ≥ 阈值（默认 1°）→ 继续看
      │     └─ Δ < 阈值 或页面无进度条 → 记无进度 → 上滑下一个
      ├─ 点赞 / 收藏 / 评论各自独立随机
      │
      ▼
X/Y 达到总数（如 50/50）→ 完成任务
```

要点：

- 页面识别：`PhotoDetailActivity` + `icon_container` 存在；
- 进度环直接复用 `vision.measure_arc()`，实测 1080×2310 下 bounds 为
  `[33,585][183,735]`，每 5 秒弧度增长约 34°；
- 计数控件 `commercial_neo:id/award_shopping_count_text_view`，文本 `3/50`；
  `已完成 ≥ 总数` 即结束任务；
- 广告视频页会自动切换下一个，进度环重置时按「负 Δ」重新计时，不会误判；
  只有连续两次采样差值小于 `AD_VIDEO_PROGRESS_EPSILON` 才主动上滑；
- 右侧点赞/评论/收藏控件与看视频页一致，直接复用 `VideoInteractor`
  （评论面板、发送、关闭流程均已在真机验证）；
- 连续 5 个视频无进度作为安全阀结束；`--max-ad-videos N` 可用于调试。

## 连续刷广告得金币任务（watch-continuous-ad）

入口是日常任务「连续刷广告得金币」→「领金币」。它与上一节是**两个独立任务**，
入口标题和按钮都不同。点击后进入 `PhotoDetailActivity` 的奖励视频页：

```
任务中心「日常任务」
      │
      ├─ 点击「连续刷广告得金币」行的「领金币」
      │
      ▼
奖励视频页（PhotoDetailActivity）
      │
      ├─ 底部倒计时：「观看 23 秒后 可得 19 金币」（文案拆成多个 TextView）
      ├─ 每 2s 读取倒计时；结束出现「恭喜～金币已到手」
      ├─ 提示「继续上滑得更多金币」→ 上滑进入下一条
      │
      ▼
关闭：左上角 video_close_icon → 「别走！上滑1个」挽留框 → close_view
      → 连广告页一起退出回任务中心
```

要点：

- 页面识别：`PhotoDetailActivity` + `commercial_neo:id/award_video_root_view`
  或 `award_video_player_container`；
- 倒计时解析：拼接所有 TextView 后用
  `观看\s*(\d+)\s*秒后\s*可得\s*(\d+)\s*金币`；
- 领取 toast 期间顶栏（含关闭按钮）会消失约 2 秒，脚本最多等 5 秒再判定；
- 找不到关闭按钮时按返回键唤起挽留框，再点 `close_view`；
- 单次运行硬上限 50 条，连续 3 条未完成结束；`--max-ad-videos N` 调试。

## 看短剧领金币任务（watch-short-drama）

以**观看片段**为单位：进入短剧详情页后每集看 30~45 秒就上滑下一集；
同一部短剧累计看 30~40 分钟后退出详情页、上滑刷新到下一部继续看，
避免奖励计时衰减后的无效观看。左上角控件变成「查看收益/查收益」时
任务完成。

```
任务中心「日常任务」──「看短剧领金币」→「去领取」
      │
      ▼
短剧频道（HomeActivity，左上角「看短剧」领金币控件）
      │
      ├─「看全集」/「观看完整短剧，继续领金币」
      │     → 短剧详情页（PhotoDetailActivity）
      │     ├─ 每集看 30~45s → 上滑下一集
      │     ├─ 遇到广告 → 等 10s 后上滑跳过
      │     └─ 本剧累计 30~40 分钟 → 退出并刷新到下一部
      └─ 上滑下一部短剧 → 再点入口 → 循环
      │
      ▼
结束：左上角控件变成「查看收益/查收益」（任务完成）；
      或连续 N 条信息流没有短剧入口
```

要点：

- **两种入口统一兼容**：信息流左下角可能是「看全集」，任务进行中会变成
  「观看完整短剧，继续领金币」（旧版「查看完整短剧继续计时」），点击后
  都进入剧集；日志按实际文案记录，不再误报「计时已达上限」；
- **只有任务入口**（去领取进入的短剧频道）才有左上角「看短剧」领金币
  控件；任意信息流入口进入的详情页没有这个控件，任务同样兼容；
- 每集只看到 30~45 秒（`--drama-episode-min/max`）就上滑下一集，不等待
  整集自然播完；上滑后确认「第N集」变化才算切集成功；
- 同一部短剧累计 30~40 分钟（`--drama-rotate-min/max`）后退出详情页、
  上滑刷新到下一部，避免在奖励不再增长的内容上耗时间；
- **详情页之外**遇到广告（`commercial_neo` 广告播放器/顶部「广告」标识/
  `AwardVideoPlayActivity`）：等待 10 秒后尝试上滑跳过，仍不行再按返回/
  走广告模块退出；详情页常驻的广告容器不会被误判成广告；
- 播放页上的点击/上滑必须走 adb（`input tap` / `input swipe`）：
  uiautomator2 的注入式手势会被快手识别成长按，弹出「分享给朋友」浮层，
  「看全集」也会点不进详情页（见 `Device.tap` / `Device.swipe`）；
- 分享浮层会盖住标题和集数锚点，识别后按返回关闭，不当成离开详情页；
  连续 3 次读不到详情页锚点才认定页面已切换；
- 页面识别不看 Activity：有「看短剧」控件（70）、详情页标题
  `nasa_detail_title_serial_info`（68）、「第N集」+「全M集」（66）、
  「…完整短剧…」浮层（62）都能识别；信息流底部同样有「第N集」，用
  `tube_panel_episode_name` 排除，避免误判成详情页；
- 结束条件（按优先级）：
  1. **左上角红包控件从「看短剧」变成「查看收益/查收益」**——这是任务
     完成状态，立即结束；累计时长默认不限（`--short-drama-minutes 0`），
     不会因为「时间到了」提前退出；
  2. 连续 `--drama-max-dead`（默认 5）条信息流没有短剧入口；
  3. `--max-episodes` / `--max-dramas` / `--short-drama-minutes` 只用于调试；
- 短剧频道没有底部「去赚钱」标签，直接用返回键会弹挽留框；模块的
  `leave_step()` 会点「狠心离开」，再交给 Navigator 回到任务中心。

## 连续打卡白拿新款手机任务（checkin-phone）

组合任务：任务中心「连续打卡白拿新款手机」→「去领取」进入 H5 打卡活动页
（`KwaiYodaWebViewActivity`，标题「完成365天打卡任务 白拿好礼」），
完成「今日打卡任务」里的全部子任务后结束。当前实现三个子任务：
**观看精彩视频 / 每日签到 / 观看广告**。

```
任务中心「连续打卡白拿新款手机」→「去领取」
      │
      ▼
打卡活动页「完成365天打卡任务 白拿好礼」，读「今日打卡任务 X/Y」
      │
      ├─ 观看精彩视频 ─「去观看」→ 弹窗「去看视频」
      │     → 原生视频流（左上角「倒计时 mm:ss」）
      │     → 倒计时停滞就上滑换视频；归零/消失后回打卡页校验
      │
      ├─ 每日签到 ─「去签到」→ 等这一行按钮变「已完成」
      │
      └─ 观看广告（n/10）─「去观看」→ 弹窗「去看广告」
            → AwardVideoPlayActivity 广告页
            → 看完按返回回打卡页，n 递增；循环到 10/10
      │
      ▼
X == Y（所有今日任务已完成）→ 返回任务中心，结束
```

要点：

- 两个跳转子任务的按钮文案**都是「去观看」**，必须按**同一行标题**区分：
  `观看精彩视频` / `观看广告（n/m）`；`CheckinView` 负责配对标题与按钮；
- 弹窗底部只点默认选中的「去看视频 / 去看广告」；**不要点
  「跳过今日任务 / 快速通」**（实测会消耗 800 或 9000 金币）；
- 视频 5 分钟是**跨会话累计**的：再次进入弹窗会显示剩余分钟，倒计时从
  剩余时间开始；倒计时只在视频真正播放时走，视频播完停在「点击重播」
  就自动上滑；
- 广告进度写在行标题里（如 `观看广告（2/10）`）；每看完一个按返回回到
  打卡页，弹窗可能保持或需要重新点行按钮打开，两种都兼容；
- 每行右上角「快速通」图标与按钮顶部重叠，点击统一取按钮**下部中心**，
  避免误触；
- 结束条件仍是 `X == Y`；普通子任务最多试 `max_attempts` 次，视频/广告
  用 `nav_max_attempts`，广告内部还有数量上限、视频内部还有时长上限；
- 新增子任务时：点一下就完成的自动走默认分支；需要跳转的再在
  `CheckinPhoneTask._run_pending()` 里按标题关键字加 handler。
- 相关配置：`CHECKIN_VIDEO_*`（倒计时/上滑/安全上限）、`CHECKIN_AD_*`
  （广告数/失败数/进度等待）、`CHECKIN_POPUP_*`（弹窗按钮与关闭点）；
  任务构造参数 `ad_max_ads` / `ad_max_failures` / `video_*` 可在配置文件里覆盖。

## 看小说领金币任务（watch-novel）

「小说」是一个独立的基础模块（`modules/novel.py`）：模块负责识别频道页/
阅读页、选书、翻页和退出，任务只负责节奏与金币进度判定。

```
任务中心「看小说领金币」→「领福利」
      │
      ▼
小说频道（NovelHomeActivity）
      ├─「最近阅读」→ 点第一本（默认只走这条；实测「夏洛可公寓」等）
      └─ 只有没有最近阅读时 →「推荐小说 / 猜你喜欢」→ 点第一本
      │
      ▼
阅读页（ReaderActivityV2）
      ├─ 每 5~10 秒随机等待 → 在正文区域左滑翻一页
      ├─ 读左上角 coin_text（如「260金币」）与上次比较
      │     +10 左右增长 → 记录日志，清零「无变化」计数
      ├─ 中间被广告覆盖 → 点「跳过/关闭」→ 关闭候选链 → 返回/右上角兜底
      ├─ 连续 N 次左滑正文都没变化 → 判定被覆盖层拦截，同样尝试恢复
      └─ 连续 N 页金币不变 → 退出当前书，回频道重新选一本
      │
      ▼
结束：页面出现「今日已完成 / 明天再来」；或累计阅读达到
      --novel-minutes；或连续多次换书失败
```

要点（2026-12 真机实测，1080×2340）：

- 任务中心入口标题 `看小说领金币`，右侧按钮实测是 **`领福利`**
  （旧版本可能是「去领取」，任务两种都会尝试）；
- 频道页 Activity `com.kuaishou.novel.home.NovelHomeActivity`，
  锚点是 `最近阅读`（`com.kuaishou.nebula:id/title`）和
  `推荐小说`（`growth_novel_plugin:id/book_module_title`）；
  书名在 `growth_novel_plugin:id/book_name`，附近有可点击的
  `book_group` / `ViewGroup`，点书名或卡片都能进入阅读页；
  **默认只选最近阅读**；部分版本的频道页还有「排行榜/热门榜」等可点击
  标签，选书时优先 `book_name` 并跳过这些标签；
- 阅读页 Activity `com.kuaishou.novel.home.read.ReaderActivityV2`，
  锚点是 `pageTitleTv`（如「第二章 K哥之死」）和
  `pageContentTextView`；底部工具栏会自动隐藏，所以不能只靠
  「上一章/目录」识别；
- **翻页用左滑**：正文区域从屏宽 85% 滑到 15%、屏高 55%，实测每滑一次
  正文变化；点右侧在部分页面会打开书籍介绍，因此不作为翻页动作。
  阅读页的「下一章」按钮一直在，点它会直接跳章，同样不作为翻页动作；
- 推荐小说点进去可能先落在**书籍介绍页**（有工具栏/金币控件，但没有
  `pageTitleTv`/`pageContentTextView`）；`NovelView` 会识别介绍页并左滑
  进入正文，最多尝试 2 次；
- 金币进度在左上角 `growth_novel_plugin:id/coin_text`，实测形如
  「260金币」，约每 17 秒 +10；任务每翻一页前读一次并比较；
- 阅读中途可能插入**覆盖正文中间区域的大面积广告**，它会吞掉左滑手势。
  实测（2026-12）广告是 `pageAdPageView` / `fl_ad_container` 卡片，
  整张卡片可点击，真正的关闭 X 是卡片右上角 **30×30 匿名 ImageView**
  （实测 `[873,454][903,484]`）；任务会识别这些广告容器 RID、
  「跳过广告 / 关闭广告 / 广告 / 了解详情」等短文案；
  关闭顺序：「跳过/关闭」文字 → 右上角匿名 X → 点广告卡片正下方空白区域
  （翻页跳过）→ 返回 → 右上角固定坐标，**不会点整张广告卡片**
  （那会打开广告）；注意不能点屏幕最下方的进度条：实测 y≈90% 会把
  阅读进度直接跳到 51.87%，不是普通翻页；
  即使广告层没有可读文字，也会通过「连续 3 次左滑正文指纹不变」判定
  被拦截，并尝试关闭/按返回恢复；
- 频道页顶部还有「今日已赚 / 可领7795金币 / 立即领取」，本任务只读
  金币文案、不自动点领取，避免抢走阅读奖励；
- 结束条件优先级：页面完成提示 → 累计阅读时长 → 连续换书失败；
  调试用 `--max-novel-pages` / `--max-novel-books`；
- **「明日再来」不能单独当完成**：频道页签到处也有「明日再来/今日已完成」，
  任务会排除签到卡片 RID（`task_item_title` / `stage_item_text` 等）；
  「明日再来/已领完/已达上限」这类弱提示还必须同时带「小说/阅读/金币/任务」
  上下文，只有「今日已完成/任务已完成/金币已达上限」是强提示；
- 所有锚点集中在 `config.py` 的 `NOVEL_*`；换版本识别不到时先
  `python main.py --dump-ui debug/novel/` 抓控件树再调锚点。

## 领取宝箱任务

入口是任务中心右侧的宝箱挂件，文案会变化：

| 状态 | 文案 | 是否可领取 |
|---|---|---|
| 可领取 | `点击领176` | 是 |
| 倒计时 | `19:55 领58` | 否 |

```
任务中心
      │
      ├─ 找「点击领XXX」的宝箱挂件
      │     └─ 没有（倒计时中/已领完）→ 开始条件不满足，跳过
      │
      ▼
点击宝箱 → 出现「开宝箱奖励已到账」弹窗（奖励此时已到账）
      │
      ├─ 点弹窗右上角 X（匿名 android.widget.Image）关闭
      │
      ▼
领取完成，任务结束
```

要点：

- 宝箱挂件在无障碍树里：`text="点击领176"` + `clickable=true`；
- 倒计时状态文案是 `19:55 领58`，不满足 `点击领` 前缀，任务直接跳过；
- 奖励弹窗的 X 没有 text/desc，按「右上角、可点击、匿名 Image、约 75×75px」识别；
- **不要用返回键关弹窗**：实测会连带退出任务中心直接回到首页，必须点 X；
- 若起点页被残留的宝箱弹窗遮挡，`ensure()` 会先识别并点 X 关闭再继续。

## 运行示例

```
11:58:49 [INFO] 已在起点页（去赚钱）
11:58:51 [INFO] 开始条件满足，执行：看视频任务
11:58:53 [INFO] 点击起点页按钮（领金币或去看视频）@ (903, 1038)
11:58:55 [INFO] 检测到「任务完成奖励」弹窗，点击「继续赚钱」@ (540, 1396)
11:58:56 [INFO] 已进入看视频页
11:58:56 [INFO] ▶ 第 1 个视频（连续无产出 0/5）
11:58:59 [INFO]   初始进度: 191°
11:59:05 [INFO]   进度: 233° (Δ+42°)
11:59:10 [INFO]   进度: 282° (Δ+49°)
...
11:59:27 [INFO]   两次采样进度差小于 1°，判定当前视频无产出
11:59:30 [INFO] ▶ 第 2 个视频（连续无产出 0/5）
...
12:00:35 [INFO] 达到调试上限 2 个视频，结束
12:00:37 [INFO] 当前在看视频页，切换到「去赚钱」
12:00:40 [INFO] 全部任务执行完毕
```

## 目录结构

```
main.py                 CLI 入口（薄壳）
requirements.txt        Python 依赖清单
ksauto/
  config.py             常量与可调参数
  device.py             uiautomator2 / adb 双后端设备层
  vision.py             截图视觉识别（无 OCR）
  screen.py             统一界面快照 / 控件树解析
  timing.py             统一轮询与随机停顿
  sampler.py            进度环采样判定（两个视频任务共用）
  plan.py               任务编排配置加载 + 随机参数表达式
  orchestrator.py       按编排配置循环执行任务列表
  recognizer.py         模块识别 + 叠加控件探测
  navigator.py          识别 → 按模块分发退出策略 → 重启兜底
  modules/              基础模块 + 页面门面：任务中心/视频流/广告/广告视频流…
  overlays/             叠加控件：关闭按钮/倒计时/进度环/奖励弹窗/宝箱/日常任务入口
  interact.py           随机互动：点赞 / 收藏 / 评论
  tasks/
    base.py             任务契约 BaseTask / TaskContext
    registry.py         任务键/别名/构造/参数校验（CLI 与配置共用）
    watch_video.py      看视频任务
    watch_ad.py         看广告得金币任务
    watch_ad_video.py   刷广告视频赚金币任务（旧 X/50 形态）
    watch_continuous_ad.py  连续刷广告得金币任务（新形态）
    watch_short_drama.py    看短剧领金币任务
    checkin_phone.py        连续打卡白拿新款手机（组合任务）
    watch_novel.py      看小说领金币任务
    claim_chest.py      领取宝箱任务
  runner.py             单项任务调度（可插入任务间隔回调）
  cli.py                命令行解析与装配
configs/
  daily.toml            任务编排示例（随机数量 + 多轮循环）
  smoke.toml            真机冒烟测试（每类任务最多 1 次）
tests/                  纯函数 / 识别快照 / 入口条件 / 编排配置测试
docs/
  ARCHITECTURE.md       架构、算法、标定与扩展指南
  MODULE_ARCHITECTURE.md  模块化重构方案与真机实测记录
```

## 环境依赖

- Python 3.13+（当前 `.venv` 为 3.14，已实测可用）
- 依赖清单见 [requirements.txt](requirements.txt)
- 手机开启 USB 调试 / 无线调试并授权
- 首次使用 uiautomator2 会自动安装 ATX 服务

```bash
# 创建虚拟环境
python -m venv .venv

# Git Bash：开启 UTF-8 后安装（否则 weditor 构建时 pbr 用 GBK 读 setup.cfg 会解码失败）
PYTHONUTF8=1 .venv/Scripts/python.exe -m pip install -r requirements.txt

# cmd：
# set PYTHONUTF8=1
# .venv\Scripts\python.exe -m pip install -r requirements.txt
```

注意用 `.venv` 里的 pip，不要用全局 `pip`，否则依赖会装到系统 Python 上。

版本约束说明（勿随意升级）：

- `setuptools<81`：weditor 0.7.3 仍在使用已被移除的 `pkg_resources`
- `tornado<6.6`：tornado 6.6 提前做静态路径校验，会导致 weditor 的 CDN 资源全部 403

## 可选：用 Weditor 检查按钮

Weditor 只用于**人工调试**（查看控件树、bounds、生成选择器），运行时脚本不依赖它。

```bash
python -m weditor            # 启动后浏览器打开 http://localhost:17310
python -m weditor --quit     # 停止
```

| 能看到 | 看不到 |
|---|---|
| 视频流右侧的点赞 / 评论 / 收藏 / 分享 | 任务中心「领金币」「去看视频」 |
| 底部导航「首页」「去赚钱」 | 「连续看视频…」区块与进度条 |
| 评论输入框 / 发送按钮 | 红包进度环的圆弧 |

看不到的部分是自绘 WebView，Weditor 的层级同样是空的；这部分由
[ksauto/vision.py](ksauto/vision.py) 的截图识别负责。日常排查也可以直接用：

```bash
python main.py --dump-ui debug/
```

## 常见问题

| 现象 | 排查 |
|---|---|
| 找不到设备 | `adb devices` 确认状态是 `device`；无线设备确认带端口 |
| 无线报 `Connection refused` | 手机 adbd 没监听：插回 USB 执行 `adb tcpip 5555`，再 `adb connect <ip>:5555` |
| 无线报 `device 'x.x.x.x' not found` | serial 必须带端口，且 `adb connect` 要先成功 |
| 看广告时进入直播页面、抓不到倒计时 | 正常：脚本等 30s 后点右上角 X；关不掉会自动退出应用重进 |
| 广告页显示「惊喜活动 金币不停」 | 正常：脚本点右上角「广告 \| ✕」→ 关确认弹窗，直接跳过，不重启应用 |
| 看视频任务没有开始 | 确认当前页面底部有可点击的「首页」标签（不在广告/详情等无底栏页面） |
| 看不到红包挂件 | 刚进入视频页时会自动重启应用重进；运行中则按无进度切下一个，连续多个无进度后结束 |
| 进度一直是 0 | 确认左上角红包挂件可见；换机型后颜色阈值可能需要标定 |
| 觉得切换太早/太晚 | 调低 `--epsilon` 会看得更久，调高会更早切换；也可看日志里的 Δ 值调参 |
