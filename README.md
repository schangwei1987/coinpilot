# coinpilot — Android 金币任务自动化

通过 adb / uiautomator2 控制 Android 手机，按**应用档案**执行金币任务。
当前接入 **快手极速版**（`kuaishou`）、**河马剧场**（`hema`）和
**抖音极速版**（`douyin`，新人签到领金币 / 预约领金币 / 看广告赚金币 /
看视频赚金币 / 读取金币余额）。

主要能力：多应用档案、任务级断点续跑、多设备 worker、卡死恢复与事故现场、运行日志。

- 架构升级说明：[docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md) §18
- 真机回归记录：[docs/archive/REGRESSION.md](docs/archive/REGRESSION.md)
- 应用与任务开发标准：[docs/standards/TASK_STANDARD.md](docs/standards/TASK_STANDARD.md)
- 全部文档索引：[docs/README.md](docs/README.md)

可用 `--tasks` 选择任务：

1. **看视频任务**：连续看视频赚金币；
2. **看广告得金币**：任务中心「日常任务」→点击「看广告得金币」标题进入→
   看奖励视频→领取金币；右侧按钮文案作为状态信息；
3. **刷广告视频赚金币**（任务键 `watch-ad-video`）：点击任务标题进入旧版 X/50
   广告视频流，看进度环换下一个；
4. **连续刷广告得金币**（任务键 `watch-continuous-ad`）：点击任务标题进入
   底部倒计时奖励视频，看完一条上滑下一条；
5. **看短剧领金币**（任务键 `watch-short-drama`）：点击「看短剧领金币」标题进入
   短剧频道；每集看 30~45 秒就上滑下一集，每部看 30~40 分钟后
   刷新到下一部；左上角控件变成「查看收益/查收益」即任务完成；
6. **看热门短剧得海量金币**（任务键 `watch-hot-drama`）：日常任务
   「看热门短剧得海量金币」→「去观看」→ 短剧信息流；左上角 mm:ss 倒计时
   （金币周期 5/10 分钟不等），按累计观看时长每 20 分钟任务行 `X/5` +1，
   跑满 5/5 结束（约 100 分钟）；播到「已是最后一集」自动上滑换剧；
7. **连续打卡白拿好礼**（任务键 `checkin-phone`）：
   任务中心「连续打卡 白拿好礼」→「去打卡」→ 打卡活动页，完成「今日打卡任务」
   （每日签到 / 观看精彩视频 / 观看广告 / 下载并体验XXX），子任务全部
   「已完成」后结束；下载体验类任务跳应用商店等待 30 秒拉回快手后跳过；
   （旧版客户端仍是「连续打卡白拿新款手机」+「去领取」，两套文案都兼容）
8. **看小说领金币**（任务键 `watch-novel`）：任务中心「看小说领金币」→
   「领福利」→ 小说频道。频道页顶部横向排列三张福利卡片（签到 / 时长 / 阅读），
   顺序不固定、点击后会重排：先只横向滑动不点击地读取服务端已读分钟（来自
   「时长」卡片），未读满 120 分钟就继续阅读 `120 - 已读 + 3` 分钟（超过
   `max_minutes` 时按 `max_minutes` 读），读满后反复横向滑动三张卡片点击
   「立即领取」，直到签到 / 时长 / 阅读都已领取；读不到进度时按兜底 120 分钟
   阅读；
9. **金币大挑战**（编排 `configs/gold_challenge.toml`）：单一任务根据入口和
   活动页识别报名、每日打卡或领奖阶段；任务中心入口**只认精确标题
   「金币大挑战」**（标题是唯一确认点），任务中心里另一个 3 天挑战活动
   「投币瓜分百亿金币」不是同一任务，绝不进入；每台设备均可独立报名（每次投入
   1000 金币），每日打卡不限设备，任意 IP 均可执行；新版本活动页「今日任务」
   拆为「看视频打卡 / 看1个广告 / 打卡任务」三个子任务（进度 `X/3`），任务
   按行标题和按钮文案逐项完成：打卡任务点「去签到」一次；看视频打卡点「去完成」
   进入视频详情页等待观看时长跑完（页面倒计时挂件归零后自动回活动页，中断
   只补剩余分钟；单次进入最多等待约 1 分钟+30s 缓冲，返回后按实际进度重进，
   进度增长会重置连续未推进计数，避免第 3 次已推进仍被判失败）；看1个广告
   点「去观看」进入奖励视频页，走公共 `AdSession`
   看完并领取后返回活动页；旧版只有「打卡任务」`X/1` 的页面保持兼容。
   全部完成后识别「完成今日任务 / 明日记得来瓜分」弹窗并点「我知道了」关闭，
   任务中心完成态入口（「去查看」或「明天再来」）直接跳过不点；
   领奖阶段入口为「去领奖 / 领奖」，进入活动页的「第N期挑战成功」浮层后点击
   「再来一轮」一次（领取本期奖励并投入 1000 金币报名下一期），确认出现
   「报名成功 / 已报名N期瓜分竞赛」浮层并点「记得N日来打卡」关闭；
   已显示「记得来打卡」的续期完成页不再点击；若点入口后落到非金币大挑战
   活动页（如「3步立赚金币」H5），立即报错停止，不在错误页面操作。
10. **搜索赚金币**（任务键 `search-coin`）：任务中心「搜索赚金币」→
    「去搜索」→ 搜索框已预置词，点右上角「搜索」→ 结果页右侧放大镜
    倒计时（约 15 秒），上滑浏览到倒计时结束；返回任务页重复，直到当天
    `2/2`。
11. **领取宝箱**：选择视频高奖励，跟随挂件倒计时看完视频，点「已完成」回任务中心后再次领箱；每分钟检查冷却，直到当天宝箱领完。
12. **到饭点领饭补**（任务键 `meal-subsidy`）：任务中心「到饭点领饭补」→
    「去补签」进入活动页；早饭/午饭/晚饭/夜宵四个时段按时开放，可补签
    已过时段但不能早签；依次点击可点的「待补签/领取」按钮并看完奖励广告，
    直到没有可点时段。
13. **走路赚金币**（任务键 `walk-coin`）：任务中心「走路赚金币」→
    「去走路」进入活动页；按今日步数里程碑一次性点击「领取X金币」（直接到账，
    无广告），按钮变为「再走N步领X金币」即无更多可领奖励。
14. **连续签到X天得X元**（任务键 `continuous-signin`）：任务中心按标题格式
    （如「连续签到14天得0.1元」）与同一行右侧按钮识别任务行，点击标题直接
    完成当日签到；行状态变为「已签到X/Y天」/按钮「查看日历」时跳过。行状态
    无法识别（按钮缺失、过渡快照、弹窗同标题等）时会重抓快照重试，不会误判
    为已完成。
15. **打开喜番看剧1分钟**（任务键 `open-xifan`）：任务中心「打开喜番看剧1分钟」→
    「去看剧」跳转外部应用喜番短剧（`com.kwai.theater`），页面左侧倒计时
    （「再看 00 : 59」）结束后拉回快手；读不到倒计时时兜底等待 90 秒后拉回，
    返回后校验任务行变为「已完成」。
15.1 **打开xx8秒必得金币**（任务键 `open-app-8s`）：任务中心滑动查找标题
    「打开xx8秒必得金币」（xx 可为京东、美团、千问等任意外部应用）→ 点击
    跳转外部应用 → 停留 9~10 秒凑足 8 秒时长 → 拉回快手任务中心 → 重新
    滑动查找下一条待执行行（完成后任务行会刷新成别的 APP、位置也可能变化），
    直到没有待执行行。
15.2 **看直播90秒**（任务键 `watch-live-90s`）：任务中心「看直播90秒」行
    点击「看精彩直播领金币」进入直播间，每 5 秒读取挂件 `pendant_task_status`
    倒计时，剩余 ≤5 秒后再等 3 秒判定本轮完成；退出直播间（关闭「退出直播间」
    确认框）后回到任务中心继续下一轮，默认最多执行 3 轮。
16. **河马剧场看剧**（应用 `hema`，任务键 `watch-drama`）：起点页为福利中心，
    任务从福利中心按一次返回进入看剧页；每集随机看 30~45 秒后上滑下一集；
    窗口内多次采样金币环动画，连续 5 集角度不变或连续 5 次控件丢失时记录
    异常并结束；识别并关闭看剧页「青少年模式」弹窗（只点「我知道了」），
    测不到黄色像素时按遮挡/缺失处理而不计入“角度不变”；不点广告，详见
    [docs/apps/hema/HEMA_WATCH_DRAMA.md](docs/apps/hema/HEMA_WATCH_DRAMA.md)。
17. **河马剧场今日签到**（应用 `hema`，任务键 `daily-signin`）：福利中心（起点页）→
    日常任务「去签到」→「立即签到」；今日已签到则直接跳过，详见
    [docs/apps/hema/HEMA_SIGNIN.md](docs/apps/hema/HEMA_SIGNIN.md)。
18. **河马剧场惊喜签到额外领**（应用 `hema`，任务键 `surprise-signin`）：
    福利中心顶部「惊喜奖励」卡片 →「去领取」；基础奖励立即到账后快速关闭
    「看视频再领」「再看一个视频双倍金币」浮层（均带 3 秒自动进广告倒计时），
    不点追加视频；卡片消失或按钮变化即视为今日已领取，详见
    [docs/apps/hema/HEMA_SURPRISE_SIGNIN.md](docs/apps/hema/HEMA_SURPRISE_SIGNIN.md)。

19. **河马剧场翻卡领积分**（应用 `hema`，任务键 `flip-card`）：福利中心
    「翻卡领积分」行先滑到屏幕中部（避开右下角宝箱浮窗）→「领金币」→
    浮层「继续看视频翻X位」→ 广告不读进度、固定等待 32 秒后按
    「跳过 → 残忍离开」关闭；「你未完成」继续看视频重试；逐位翻完
    （入口变成「距下次翻卡」冷却卡片）即结束，详见
    [docs/apps/hema/HEMA_FLIP_CARD.md](docs/apps/hema/HEMA_FLIP_CARD.md)。
20. **河马剧场每天打卡白拿现金**（应用 `hema`，任务键 `daily-cash`）：福利中心
    「每天打卡白拿现金」→「去领取」进入 H5 打卡活动页（「今日打卡任务 X/Y」），
    完成今日子任务（当前只有「每日签到」），只点「取消」/右上角 X 关闭
    「今日打卡已完成」浮层；已打卡（行按钮「明日再来」）直接跳过，详见
    [docs/apps/hema/HEMA_DAILY_CASH.md](docs/apps/hema/HEMA_DAILY_CASH.md)。

> 河马剧场起点页重构方案（福利中心作为任务起点，已实施）：
> [docs/archive/HEMA_WELFARE_HOME_PLAN.md](docs/archive/HEMA_WELFARE_HOME_PLAN.md)。

> 第 3、4 项是两个**独立任务**，入口文案不同；哪个入口不存在就跳过哪个。

功能要点：

- 自动点底部「首页」直接进入视频流 → 循环刷视频（不再经过任务中心入口）
- 每 5 秒读取红包进度环；进度差 < 1° 或无进度条时按无产出处理，切下一个
- 看广告：同一广告页连续观看；完成后点「领取奖励/继续看广告」进入下一条，
  奖励低于 50 金币或广告组结束时关闭退出（阈值可用 `--ad-min-reward-coins` 调整）
- 直播形式广告（没有倒计时文案）：等待 30 秒后点右上角关闭按钮，按完成处理
- 「惊喜活动 金币不停」页（无倒计时）：点右上角「广告 | ✕」→ 关闭确认弹窗，直接跳过，不重启应用
- 直播广告关不掉 / 返回键退不出去 → 退出应用重新进入兜底
- 广告页进不去 / 抓不到有效倒计时 → 立即退出（有弹窗就关），继续下一轮
- 看广告在当前广告组内连续执行，不逐条退出重进；没有后续广告或入口消失时结束
- 刷广告视频：左上角进度环 + `X/Y` 计数，达到总数完成任务
- 连续刷广告：底部倒计时结束、出现「金币已到手」后上滑下一条；
  关闭按钮会弹「别走！」挽留框，点其 X 连广告页一起退出回任务中心
- 看短剧：兼容「看全集」和「观看完整短剧，继续领金币」两种入口；每集看
  30~45 秒就上滑下一集，一部看 30~40 分钟后刷新到下一部；遇到广告等 10 秒
  后上滑跳过；左上角控件变成「查看收益/查收益」才结束（默认不限时）
- 看热门短剧：任务中心「去观看」→ 左上角 mm:ss 倒计时；金币奖励周期
  5/10 分钟不等，按**实际观看时长**累计，每 20 分钟任务行 X/5 +1，
  跑满 5/5 结束（约 100 分钟）；20 分钟到时左上角变「已完成」；
  播到「已是最后一集」倒计时暂停，自动上滑换剧；上滑不会重置倒计时
- 连续打卡白拿好礼：任务中心按标题通配「连续打卡…白拿…」匹配入口（兼容
  新版「连续打卡 白拿好礼」和旧版「连续打卡白拿新款手机」）→ 打卡活动页；按行标题
  区分子任务（视频/广告都叫「去观看」）：观看精彩视频（弹窗 → 视频流 +
  倒计时，自动上滑保持播放）、每日签到（点一下就完成）、观看广告
  （弹窗 → 奖励视频，行内 n/10 逐个推进）、下载并体验XXX（弹窗「去下载」
  → 跳到应用商店等待 30 秒 → 拉回快手并跳过，不要求立即完成）；
  「今日打卡任务 X/Y」达到 Y 即全部完成
- 看小说：任务中心「看小说领金币」→「领福利」→ 小说频道；默认点「最近阅读」
  里的一本进入阅读页；每 5~10 秒在正文区域左滑翻一页。进度以频道顶部「时长」
  卡片上的服务端已读分钟为准（只横向滑动读取，不点卡片）：已读达到 120 分钟
  即完成，调用领奖函数横向滑动三张卡片（签到 / 时长 / 阅读）逐个点击「立即领取」
  直到都领完；未完成就继续阅读 `120 - 已读 + 3` 分钟（超过 `max_minutes` 时
  按 `max_minutes` 读），读完回频道重新读取进度，循环直到完成；时长卡片已达
  阶段未领取时服务端只显示阶段分钟数（如「已看60分钟」），会先领奖再重读
  真实进度，避免重复阅读；读不到进度时按 `fallback_minutes`（默认 120 分钟）
  兜底，兜底读完后仍读不到才结束；
  页面出现「今日已完成 / 明天再来」也会回频道核对进度；
  阅读中途被广告盖住时自动找「跳过/关闭」或按返回恢复
- 搜索赚金币：任务中心「去搜索」→ 搜索框已预置词，点右上角「搜索」→
  结果页右侧放大镜挂件「倒计时 mm:ss」（实测约 15 秒），倒计时期间每 3 秒
  上滑浏览结果；挂件消失后返回任务中心核对行进度，未满 `2/2` 就重复。
  结果页一直有动效，`adb shell uiautomator dump` 会报 idle 失败，任务统一
  走 uiautomator2 的 HTTP dump
- 领取宝箱：奖励选择弹窗优先选右侧视频高奖励，跟随视频流挂件倒计时看完；
  倒计时停滞时上滑保持播放（待真机验证），点「已完成」回任务中心后再领箱；
  冷却期间每分钟检查，直到没有可领宝箱和倒计时
- 到饭点领饭补：任务中心「去补签」→ 活动页四时段（早饭/午饭/晚饭/夜宵）；
  已过未领显示「<时段>待补签」，未到时段只显示可点击倒计时
  「mm:ss后领<时段>补贴」（不点，避免早签）；依次点击可点时段并看完奖励
  广告，返回后变为「已补签/已领」，直到没有可点时段
- 走路赚金币：任务中心「去走路」→ 活动页按今日步数里程碑显示「领取X金币」，
  点击直接到账（无广告），按钮变为「再走N步领X金币」即结束；连续打卡天数
  随领取自动 +1
- 连续签到X天得X元：任务中心按前缀「连续签到」匹配任务行，点击标题左侧直接
  完成签到（无活动页/无广告）；行描述变为「已签到X/Y天」或按钮变为
  「查看日历」后不再点击，避免打开日历页
- 起点页被宝箱奖励弹窗遮挡时自动识别并关闭
- 切换视频前随机延时 1~5 秒
- 每个视频按概率随机点赞 / 收藏 / 评论（可关闭、可调概率）
- 红包挂件不渲染时自动重启应用恢复
- 返回键多次回不到「去赚钱」起点页时，自动重启应用兜底
- 无线 adb 断开时自动重连

> 架构与算法细节见 [docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md)。
>
> 快手配置、视觉识别、页面模块、Overlay 和任务实现已隔离在
> `coinpilot/apps/kuaishou/`；新增应用复用公共运行时并提供独立实现。

## Web 控制台（多设备任务调度）

日常开发在本机直接运行，不需要 Docker（Docker 仅用于正式部署）：

```bash
python scripts/dev.py setup   # 初始化本机数据库、登录用户、代理令牌和代理配置
python scripts/dev.py all     # 控制面 + 设备代理，Ctrl+C 依次排空停止
```

浏览器打开 `http://127.0.0.1:8080`，用 `.env` 里的管理员账号登录。代码改完
重启脚本即可；`web/` 静态文件改完刷新浏览器。详见
[docs/web/WEB_CONSOLE_USAGE.md](docs/web/WEB_CONSOLE_USAGE.md)，
模块与功能清单见 [docs/web/WEB_MODULES.md](docs/web/WEB_MODULES.md)，
部署与升级见 [docs/architecture/DEPLOYMENT_UPGRADE.md](docs/architecture/DEPLOYMENT_UPGRADE.md)。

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

# 金币大挑战是一个任务；它按活动入口自行识别阶段
python main.py --config configs/gold_challenge.toml --serial 192.168.43.250:5555
python main.py --config configs/gold_challenge.toml --serial 192.168.43.1:5555

# 只跑「看短剧领金币」（默认看完直到控件变成「查看收益」）
python main.py --tasks watch-short-drama
python main.py --tasks watch-short-drama --max-episodes 2            # 调试：只看 2 集
python main.py --tasks watch-short-drama --short-drama-minutes 30    # 调试：最多 30 分钟
python main.py --tasks watch-short-drama --drama-episode-min 30 --drama-episode-max 45
python main.py --tasks watch-short-drama --drama-rotate-min 30 --drama-rotate-max 40

# 只跑「看热门短剧得海量金币」（默认跑满任务行 5/5，约 100 分钟）
python main.py --tasks watch-hot-drama
python main.py --tasks watch-hot-drama --hot-drama-minutes 6  # 调试：最多看 6 分钟
python main.py --tasks watch-hot-drama --max-hot-points 1     # 调试：只完成 1 次 20 分钟
python main.py --tasks watch-hot-drama --hot-drama-minutes 21 # 调试：最多 21 分钟

# 只跑「连续打卡白拿好礼」（今日打卡子任务全部完成后结束）
python main.py --tasks checkin-phone
python main.py --tasks "连续打卡 白拿好礼"   # 任务行新名字也能用（别名）

# 只跑「看小说领金币」（每 5~10 秒翻一页，按频道服务端进度只补剩余分钟）
python main.py --tasks watch-novel
python main.py --tasks watch-novel --max-novel-pages 5        # 调试：只翻 5 页
python main.py --tasks watch-novel --novel-minutes 30         # 总安全上限 30 分钟

# 只跑「领取宝箱」
python main.py --tasks claim-chest

# 注意：--tasks all / 不带 --tasks 会包含看短剧，默认一直看到任务完成
# （控件变成「查看收益」）；调试时用 --short-drama-minutes 或 --max-episodes 限制。

# 只跑「看视频任务」
python main.py --tasks watch-video

# 河马剧场 v1：今日签到 + 默认首页/播放页看剧，监测金币控件环形动画。
# 看剧：每集随机看 30~45 秒后上滑下一集；不点击金币控件、不领奖、不点广告。
python main.py -s 192.168.0.27:5555 --app hema --tasks daily-signin
python main.py -s 192.168.0.27:5555 --app hema --tasks watch-drama
python main.py -s 192.168.0.27:5555 --config configs/daily.toml --only-apps hema
python main.py -s 192.168.0.27:5555 --app hema --inspect   # 识别调试

# 列出可用任务：任务参数对应的命令行选项，以及仅能在配置文件中设置的参数
python main.py --list-tasks

# 列出可用应用 / 指定应用跑临时任务
python main.py --list-apps
python main.py --app kuaishou --tasks watch-ad

# 只打开并停在应用起点页（快手「去赚钱」/ 河马「福利中心」）
python main.py --open-only

# 按编排配置文件执行（逐项执行 + 多轮循环 + 随机数量）
python main.py --config configs/daily.toml

# 只解析配置，打印每轮随机抽样后的任务/参数（不连设备）
python main.py --config configs/daily.toml --dry-run

# 临时只跑 1 轮（覆盖配置里的 rounds）
python main.py --config configs/daily.toml --rounds 1

# 查看当天任务级断点 / 归档断点后重新开始
python main.py --config configs/daily.toml --status
python main.py --config configs/daily.toml --fresh

# 真机冒烟：每类任务最多执行 1 次、1 轮结束
python main.py --config configs/smoke.toml

# 多设备并行：设备清单 / 直接指定 serial / 当前所有 adb 设备
python main.py --config configs/daily.toml --fleet configs/devices.toml
python main.py --config configs/daily.toml --devices 192.168.1.10:5555,192.168.1.11:5555
python main.py --config configs/daily.toml --all-devices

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
循环轮数: 1
轮次间隔: 'random(60, 180)' 秒
任务间隔: 'random(5, 15)' 秒
默认应用: kuaishou

第 1/1 轮:
  1. [kuaishou/watch-video] 看视频任务  max_videos=20, like_prob=0.28
  2. [kuaishou/watch-ad] 看广告得金币
  ...
```

配置结构（完整示例见 [configs/daily.toml](configs/daily.toml)）：

```toml
version = 2
name = "每日日常"
default_app = "kuaishou"                # 未写 app 的任务默认用它
state_key = "daily"                     # 断点状态键；默认取 name/文件名
day_reset_hour = 0                      # 自然日重置小时（0 = 本地 0 点）
app_grouping = "consecutive"            # consecutive / by_app / none
app_switch_interval = "random(10, 30)"  # 切换应用时的随机等待（秒）
rounds = 3                              # 整个列表循环轮数；0 = 无限循环
round_interval = "random(60, 180)"      # 每轮之间等待（秒）
task_interval = "random(5, 15)"         # 同轮相邻任务之间等待（秒）

[resume]
enabled = true
state_dir = "state"
verify_done = true                      # 续跑时复核服务端完成态
max_attempts = 2                        # 同一任务每天最多尝试次数

[logging]
dir = "logs"
level = "INFO"
console = true
file = true
jsonl = true
max_bytes = 10000000
backup_count = 10
keep_days = 14
log_tail_lines = 500

[recovery]
io_timeout = 120                        # 设备操作多久没发生 → 判定卡死
progress_timeout = 600                  # 业务进度多久没推进 → 判定卡死
max_recoveries = 3                      # 回起点 → 重启 → 停用重进
incident_dir = "debug/incidents"
capture_on_start_end = false
screenshot_on_error = true
keep_days = 14

[[tasks]]
id = "ks-video"                         # 断点键；不写则自动生成 app:task:序号
app = "kuaishou"                        # 应用键/别名；version=1 时可省略
task = "watch-video"                    # 任务键，也接受中文名/别名
[tasks.params]                          # 参数名 = 任务构造函数参数
max_videos = "random(10, 20)"
like_prob = "random(0.2, 0.4)"

[[tasks]]
id = "ks-ad"
task = "watch-ad"                       # 继承 default_app
[tasks.params]
max_rounds = "random(20, 30)"

[[tasks]]
id = "ks-ad-video"
task = "watch-ad-video"
enabled = false                         # 临时禁用，无需删除

[[tasks]]
id = "ks-chest"
task = "claim-chest"
```

应用规则：

- `version = 1` 的旧配置仍兼容，等价于 `default_app = "kuaishou"`；
- 任务键只在所属应用内解析，同一个键可以在不同应用里代表不同任务；
- `app` 可写应用键或别名（如 `ks` / `快手`）；
- `consecutive`：相邻同应用任务合并（默认，尊重配置顺序）；
  `by_app`：同一应用聚在一起，减少切换；`none`：每项单独执行（调试）；
- 应用切换前等待 `app_switch_interval`，并 force-stop 旧应用；
- `--app` 只用于 `--tasks` 临时模式；`--config` 里按条目用 `app` / `default_app` 指定。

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

### 断点续跑

同一天内按**任务级别**续跑，状态文件在：

```text
state/<设备>/<state_key>/<YYYY-MM-DD>.json
```

规则：

- `done`：下次启动直接跳过；`verify_done = true` 时，支持 `is_done()` 的任务会再探测一次服务端完成态；
- `running`（进程中途退出）：下次从头重做该任务，不恢复任务内部进度；
- `failed` / `interrupted`：按 `[resume].max_attempts` 重试；
- `unavailable`：不当作完成，下次重新检查 `can_start()`；
- 已开始过的任务复用状态里记录的参数；未开始的任务重新抽样；
- `id` 是稳定断点键；调整任务顺序时请保留原有 `id`；
- 同一台设备用 `.device.lock` 防止两个进程同时操作；
- 次日自动换新状态文件，旧文件保留供排查。

> 断点续跑只用于 `--config`；`--tasks` 是临时模式，不读写状态。

```bash
python main.py --config configs/daily.toml --status   # 查看当天断点
python main.py --config configs/daily.toml --fresh    # 归档旧状态，重新开始
```

新增快手任务时，在 `coinpilot/apps/kuaishou/tasks/` 实现任务类并在
[快手任务注册表](coinpilot/apps/kuaishou/tasks/registry.py) 的 `TASK_SPECS` 注册；
应用专属 CLI 参数及映射位于该应用的 `cli.py`；其他应用应在自己的应用目录注册任务。
公共 `TaskSpec` 和构造校验位于 `coinpilot/tasks/spec.py`。
配置文件无需改代码就能使用新任务及其全部构造参数。任务可实现
`is_done(ctx)` 帮助断点复核；不需要时默认信任状态文件。

## 卡死恢复与事故现场

每个任务执行时都挂一个 Watchdog：

- `io_timeout`：多久没有设备操作（点击/滑动/dump/截图）就判定卡死；
- `progress_timeout`：任务推进点（各任务主循环的 `ctx.progress`）多久没更新；
- 任一超时或任务抛异常 → 采集现场 → 恢复 → **从头重试当前任务**。

恢复阶梯（`[recovery].max_recoveries` 默认 3）：

1. `task.recover(ctx, reason)`（任务可选实现）；
2. 回任务中心 `nav.ensure()`；
3. `session.restart()`：force-stop + 重新启动 + 回起点；
4. `session.deactivate()` + `ensure_home()`：完整退出重进；
5. 仍失败 → 当前任务标记 `failed`，继续后续任务。

事故目录（`incident_dir`，默认 `debug/incidents/`）：

```text
20261211-211530_<设备>_<应用>_<任务>_<pid>/
  incident.json       # 原因、任务、参数、恢复步骤、当前 Activity
  screen_before.png
  ui_before.xml
  screen_after.png    # 恢复成功后
  ui_after.xml
  log_tail.txt
```

- `capture_on_start_end = true` 时，每个任务开始/结束也各存一张；
- `screenshot_on_error = true` 时，卡死/异常必存；
- `keep_days` 控制历史事故目录清理；
- 恢复失败的任务会写入断点状态（`failed`），下次启动按 `max_attempts` 重试。

## 多设备运行

每台设备一个独立 worker 进程：各自连接、执行同一份 `--config`、
写自己的日志/状态/断点。supervisor 负责无线预连接、同步启动和汇总。

设备清单示例见 [configs/devices.toml](configs/devices.toml)：

```toml
version = 1

[[devices]]
serial = "192.168.1.10:5555"
name = "phone-a"
apps = ["kuaishou"]          # 只跑该应用；不写 = 全部应用
start_delay = "random(0, 20)"

[[devices]]
serial = "192.168.1.11:5555"
name = "phone-b"
```

```bash
# 按设备清单并行执行
python main.py --config configs/daily.toml --fleet configs/devices.toml

# 直接指定无线设备
python main.py --config configs/daily.toml \
    --devices 192.168.1.10:5555,192.168.1.11:5555

# 对 adb 当前所有设备执行
python main.py --config configs/daily.toml --all-devices
```

要点：

- 多设备默认**同时开始**；`--no-sync-start` 关闭 barrier；
- `--start-lead`（默认 15 秒）是同步启动前的准备时间，worker 会先打开应用并回到起点页；
- 设备清单里的 `start_delay` 在统一启动时间之后再错开等待；
- 无线 serial 带端口；supervisor 会自动 `adb connect` 并重试，USB serial 不带端口；
- 默认跳过预连接失败的设备；`--require-all` 表示任一设备失败就整体退出；
- `--only-apps` 通常由 worker/设备清单传入；多设备请写 `devices.toml` 的 `apps`；
- 日志在 `logs/fleet-<时间>/`：`supervisor.log`、`summary.json`、
  每台设备的 `console.log` 和独立的 `<设备>/<日期>/<方案>/<run_id>/` 目录；
- 每台设备的状态/断点仍按 `state/<设备>/<state_key>/<日期>.json` 分开。

## 真机回归

2026-12-11 在 1080×2310 真机上跑 `configs/smoke.toml`（修正后 smoke2）：

| 结果 | 任务 |
|---|---|
| `done` | 看视频、看广告、连续打卡、看小说、领取宝箱 |
| `unavailable` | 连续刷广告、看短剧、看热门短剧（任务中心无入口） |

- 总耗时约 3 分 30 秒，exit 0；
- 热门短剧入口缺失时约 28 秒返回 `unavailable`，只生成 1 个事故包；
- 断点配置第二次运行直接「第 1 轮已完成，跳过」；
- fleet 单设备 worker 同步启动、日志/状态隔离、汇总正常。

完整记录（含 smoke1 对比、断点、fleet、事故包字段）：
[docs/archive/REGRESSION.md](docs/archive/REGRESSION.md)。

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
| `--status` | 关闭 | 查看当天任务级断点状态后退出（需要 `--config`） |
| `--fresh` | 关闭 | 归档当天断点状态并重新开始（需要 `--config`） |
| `--fleet FILE` | — | 多设备清单（`.toml`），每台设备一个 worker 进程 |
| `--devices LIST` | — | 多设备 serial，逗号分隔；无线地址需带端口 |
| `--all-devices` | 关闭 | 对 adb 当前所有设备并行执行 |
| `--sync-start` / `--no-sync-start` | 多设备默认开启 | 同步启动 barrier |
| `--start-lead SEC` | `15` | 同步启动前的准备时间（秒） |
| `--require-all` | 关闭 | 任一设备预连接失败则整体退出 |
| `--only-apps LIST` | — | 只执行指定应用；多设备请用 `devices.toml` 的 `apps` |
| `--tasks` | `all` | 要执行的任务，逗号分隔：`watch-video` / `watch-ad` / `watch-ad-video` / `watch-continuous-ad` / `watch-short-drama` / `watch-hot-drama` / `checkin-phone` / `gold-challenge` / `watch-live`（观看直播赚海量金币） / `watch-live-90s`（看直播90秒） / `coin-split`（投币瓜分百亿金币） / `watch-novel` / `search-coin` / `claim-chest` / `meal-subsidy` / `walk-coin` / `continuous-signin` / `open-xifan` / `open-app-8s`（打开xx8秒必得金币） / `all`，也接受中文名；与 `--config` 二选一 |
| `--app APP` | `kuaishou` | 应用键或别名（`ks` / `快手`）；只能与 `--tasks` 一起使用 |
| `--list-apps` | 关闭 | 列出可用应用后退出 |
| `--device-apps` | 关闭 | 连接设备并打印已支持应用的安装状态与版本后退出（可配合 `-s`） |
| `--list-tasks` | 关闭 | 列出可用任务、每个参数对应的命令行选项（括号内为配置文件参数名），以及仅能在 `--config` 中设置的参数后退出 |
| `--open-only` | 关闭 | 只打开并停在应用起点页（快手「去赚钱」/ 河马「福利中心」），不执行任务 |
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
| `--drama-max-reentries` | `2` | 连续无入口时回任务入口重新进入短剧频道的次数上限 |
| `--hot-drama-minutes` | `0` | 调试用热门短剧累计观看上限（分钟）；`0` 表示直到任务行 5/5 |
| `--max-hot-points` | `0` | 调试用：最多完成 N 次 20 分钟进度后结束 |
| `--hot-drama-per-point` | `20` | 每累计观看多少分钟计 1 次进度 |
| `--hot-drama-interval` | `5.0` | 热门短剧倒计时采样间隔（秒） |
| `--hot-drama-stall` | `90.0` | 倒计时多少秒不动判定停帧并上滑（10 分钟周期可能一分钟才跳一次） |
| `--hot-drama-max-dead` | `5` | 连续停帧/恢复失败多少次后结束 |
| `--max-checkin` | `20` | 调试用：连续打卡任务最多点击 N 次子任务后结束 |
| `--novel-minutes` | `0` | 看小说总安全上限（分钟）：累计阅读多少分钟后强制结束；`0` 表示不限，默认按服务端进度结束 |
| `--max-novel-pages` | `0` | 调试用：看小说最多翻 N 页后结束；0 表示按结束条件 |
| `--max-novel-books` | `0` | 调试用：最多打开 N 本小说后结束；0 表示按结束条件 |
| `--novel-page-interval-min` | `5` | 两次翻页之间的最短随机间隔（秒） |
| `--novel-page-interval-max` | `10` | 两次翻页之间的最长随机间隔（秒） |
| `--log-dir DIR` | 配置值 / `logs` | 日志根目录；优先命令行，其次 `[logging].dir` |
| `--log-level LEVEL` | 配置值 / `INFO` | 日志级别：`DEBUG` / `INFO` / `WARNING` / `ERROR`；`--verbose` 会覆盖为 DEBUG |
| `--no-log-file` | 关闭 | 只输出到控制台，不写 `run.log` / `events.jsonl` |
| `--inspect` | 关闭 | 打印当前界面的模块识别结果（module / score / signals / overlays）后退出 |
| `--watch` | 关闭 | 配合 `--inspect`：每 2 秒刷新一次识别结果 |
| `--dump-ui DIR` | — | 保存当前界面截图 + 控件树到 DIR 后退出（定位调试） |
| `-v, --verbose` | 关闭 | 调试日志 |

### 运行日志

每次执行默认在 `logs/<设备>/<日期>/<方案>/<run_id>/` 下生成：

- `run.log`：人读日志（UTF-8，按大小轮转）；
- `events.jsonl`：每条日志一行 JSON，便于后续分析/升级程序；
- `summary.json`：运行起止时间与退出码。

`--log-dir` 修改根目录，`--log-level` 调整级别，`--no-log-file` 只输出到控制台。
`--list-tasks` / `--dry-run` 不会创建日志目录。

### 随机互动

每个视频开始观看时，点赞 / 收藏 / 评论各用一次**独立的随机判定**，互不影响：
可能一个都不做，也可能三个都做。点赞和收藏顺序随机，评论固定最后执行：

| 动作 | 定位方式 | 说明 |
|---|---|---|
| 点赞 | `content-desc` 以 `未点赞` 开头 | 已点赞的视频自动跳过 |
| 收藏 | `content-desc` 以 `未收藏` 开头 | 已收藏的视频自动跳过 |
| 评论 | `content-desc` 以 `评论` 开头 | 打开评论区 → 输入随机短评 → 发送 → 关闭 |

评论文案在 [coinpilot/apps/kuaishou/spec.py](coinpilot/apps/kuaishou/spec.py) 的 `COMMENT_TEXTS` 中修改，默认是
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

## 河马剧场今日签到任务（daily-signin）

> 页面标定与实测见 [docs/apps/hema/HEMA_SIGNIN.md](docs/apps/hema/HEMA_SIGNIN.md)。

福利中心「日常任务」第一行的「今日签到」：

- 福利中心是河马剧场的起点页（若当前在看剧页，导航器会点击金币控件进入福利中心）；
- 找到「今日签到」行的「去签到」→ 浮层「立即签到 +N金币」；
- 浮层变成「明日签到可领」即成功，点右上角 X 关闭；
- 今日已签到（按钮已变/扫到底确认行已移除）→ `unavailable`，不重复点击；
- 扫描到底仍无日常任务列表入口 → `unavailable`（「未找到任务入口」）；
- 无法进入/离开福利中心、扫描未到底、存在不可读屏（H5 节点缺失且无 OCR）、
  浮层未出现/确认超时/尝试耗尽 → `blocked` 并采证（`capture_policy=on_blocked`，
  成功/已签到不采证）；
- 不点「看小视频最高再领」，不领其它奖励。

```bash
python main.py -s 192.168.43.250:5555 --app hema --tasks daily-signin
python main.py -s 192.168.43.250:5555 --config configs/daily.toml --only-apps hema
```

## 河马剧场惊喜签到额外领任务（surprise-signin）

> 页面标定、浮层倒计时处理与实测见
> [docs/apps/hema/HEMA_SURPRISE_SIGNIN.md](docs/apps/hema/HEMA_SURPRISE_SIGNIN.md)。

福利中心顶部「惊喜奖励」卡片第一行的「惊喜签到额外领」：

- 找到该行右侧「去领取」并点击，基础奖励立即到账；
- 随后弹出的「恭喜你获得 N金币」浮层（带「看视频最高再领」）只点底部
  「取消」或右上角匿名 X 快速关闭：浮层约 3 秒不处理会自动进激励广告；
- 若再弹「再看一个视频即可获得双倍金币」浮层，同样只点取消/X；
- 关闭后顶部卡片消失（或按钮不再是「去领取」）→ `done`；
- 顶部余额区可见但没有卡片 / 按钮已是其它文案 → `unavailable`（今日已领取）；
- 无法确认顶部、同屏多行、只有标题没有配对按钮、浮层或自动广告无法关闭
  → `blocked` 并采证；不点任何追加视频按钮。

```bash
python main.py -s 192.168.43.250:5555 --app hema --tasks surprise-signin
python main.py -s 192.168.43.250:5555 --config configs/daily.toml --only-apps hema
```

## 河马剧场看剧任务（watch-drama）

> 详细标定、实测与限制见 [docs/apps/hema/HEMA_WATCH_DRAMA.md](docs/apps/hema/HEMA_WATCH_DRAMA.md)。

起点页是福利中心；任务从福利中心按一次返回进入看剧页（信息流或播放页均可）：

- `start()` 显式导航到看剧页（`nav.ensure(DRAMA)`），结束后回到福利中心；
- 在首页信息流且找到「点击查看全集」（`tvFullChapter`）时，先点它进入播放页
  （`NewPlayDetailActivity`，有 `tv_chapter_index`「第N集」）再上滑切集；
  信息流上滑只会换到下一部剧的第 1 集，播放页上滑才会推进同一部剧的集数；
  每个采样窗口日志带当前「剧名 第N集」，上滑后比较剧名+集数（不含 `seekBar`）；
- 右上角金币控件有红色礼包 + 黄色环形动画；**环形是快速填充/重置的动画**，
  不是从 12 点线性增长的进度条；暂停时圆弧会静止；
- 每集随机看 30~45 秒，窗口内每 3.5~5.0 秒采样一次环角度；
- 角度跨度 ≥ 3° → 本集有产出；连续 5 集跨度都接近 0 → 记录异常并结束；
- 金币控件丢失 → 上滑下一集；连续 5 次丢失 → 记录异常并结束；
- 不点广告/跳过广告；满环时按需进入福利中心领取「看剧领金币」；
  没有可领奖励按完成结束（`done`），达到调试上限输出 `limit`；
- 异常现场写入 `debug/incidents/`；任务内恢复预算耗尽后由框架采证一次并
  终态结束（`max_recoveries=0`，不再叠加框架重启）。

```bash
python main.py -s 192.168.0.27:5555 --app hema --inspect
python main.py -s 192.168.0.27:5555 --app hema --tasks watch-drama
python main.py -s 192.168.0.27:5555 --config configs/daily.toml --only-apps hema

# 调试：短窗口 + 只看 2 集
python main.py -s 192.168.0.27:5555 --app hema --tasks watch-drama \
  --hema-watch-min 10 --hema-watch-max 12 --hema-max-episodes 2
```

## 河马剧场翻卡领积分任务（flip-card）

> 页面标定、广告关闭与实测见 [docs/apps/hema/HEMA_FLIP_CARD.md](docs/apps/hema/HEMA_FLIP_CARD.md)。

福利中心「日常任务」的「翻卡领积分 最高9999」行：

- 先把任务行滚到屏幕中部（避开右下角宝箱浮窗热区），点右侧「领金币」；
- 浮层 `dlContinueDialog` 点「继续看视频翻X位」进入广告；不读进度，固定
  等待 32 秒后按「跳过 → 残忍离开」关闭（广告跳出河马时先返回再拉回）；
- 结果浮层（「放弃翻卡」/「运气爆棚…」）→ 本次翻卡成功，继续翻下一位；
  「你未完成」浮层 → 继续看视频重试，直到翻出；
- 4 位全部翻完后入口行变成「距下次翻卡」冷却卡片，奖励到账；任务按
  `done` 结束并返回福利中心继续其他任务；
- 入口已是冷却卡片 / 行按钮完成态 → `done.already_done`；
- 扫描到底无入口且无冷却卡片 → `unavailable`（未找到任务入口）；
- 广告无法关闭、浮层/广告未出现、领取未确认 → `blocked` 并采证。

```bash
python main.py -s 192.168.0.201:5555 --app hema --tasks flip-card
python main.py -s 192.168.0.201:5555 --config configs/daily.toml --only-apps hema
```

## 河马剧场每天打卡白拿现金任务（daily-cash）

> 页面标定与实测见 [docs/apps/hema/HEMA_DAILY_CASH.md](docs/apps/hema/HEMA_DAILY_CASH.md)。

福利中心「日常任务」的「每天打卡白拿现金」行（描述「再打卡N天拿走M元现金」）：

- 点右侧「去领取」进入 H5 打卡活动页（`WebActivity`），页面锚点
  「今日打卡任务 X/Y」；当前子任务只有「每日签到」（「点击按钮签到」+
  「去签到」）；
- 点「去签到」后行变「已完成」、进度变 1/1，同时弹出「今日打卡已完成」
  浮层（「看视频最高再领 N积分」+「5s自动领积分 | 取消」）——只点
  「取消」或右上角 X，5 秒不处理会自动进激励广告（被带进广告时按
  「跳过 → 残忍离开」放弃返回，「双倍金币」浮层同样只点「取消」）；
- 进度 X/Y 满 → `done`（本次完成）；
- 行按钮已是「明日再来」等完成类文案 / 活动页已是 1/1 → `done.already_done`；
- 扫描到底无入口（含账号/版本没有该任务）→ `unavailable`；
- 入口/子任务按钮未定义 → `failed.unsupported`；活动页无法识别 →
  `failed.rule_mismatch`；进不去/子任务多次未完成/浮层关不掉 → `blocked`。

```bash
python main.py -s 192.168.0.202:5555 --app hema --tasks daily-cash
python main.py -s 192.168.0.202:5555 --config configs/daily.toml --only-apps hema
```

## 抖音极速版新人签到领金币任务（signin）

> 43.1 / 201（1080×2340）与 202（Android 10，1080×2310，底部导航无文案）
> 实测见 [docs/apps/douyin/DOUYIN_SIGNIN.md](docs/apps/douyin/DOUYIN_SIGNIN.md)。

首页底部「赚钱」浮标（优先，失败再点右上「红包」控件）→ 全屏「赚钱任务」
面板第一屏「限时任务」首行的「新人签到领金币」（**面板第一屏是所有任务的
起点和终点**：`home_module = EARN`，开始和结束都回到面板并回顶）：

- 面板是自绘界面，标题/按钮/金额都不进无障碍树（`content-desc` 只有任务
  描述），所以行定位走 OCR（标题 + 同行右侧按钮 + 下方描述聚合）；
- 点右侧「去签到」后签到奖励立即到账（浮层「明日签到 +N金币」+
  「+N 签到奖励」），属不可逆动作：只点一次，`max_recoveries=0`，
  未确认到账按 `failed.side_effect_unconfirmed` 结束，绝不重投；
- 签到后同一行的按钮变为「去查看」（标题与描述不变）→ `done.already_done`；
- 扫到底确认没有该行 → `unavailable`（未找到任务入口）；
- 未安装 `rapidocr_onnxruntime` → `failed.env`（读不到不等于没有入口）；
- 读不到按钮或行不完整 → `blocked`；按钮不在白名单 → `failed.unsupported`，不点。

```bash
python main.py -s 192.168.0.201:5555 --app douyin --tasks signin
python main.py -s 192.168.0.201:5555 --app douyin --list-tasks
```

## 抖音极速版预约领金币任务（reserve）

> 2027-01-01 201/202 真机验证记录与实现说明见
> [docs/apps/douyin/DOUYIN_RESERVE.md](docs/apps/douyin/DOUYIN_RESERVE.md)。

赚钱任务面板「限时任务」里的预约行（同一行两天循环，三种状态）：

| 状态 | 标题 | 按钮 | 描述 |
| --- | --- | --- | --- |
| 第一天（未预约） | 预约领金币 | 去预约 | 今日预约，明日领金币 |
| 预约后当天 | 明日0点领金币 | 已预约 | 已预约，HH:MM:SS后可领取 |
| 第二天（可领取） | 领金币 | 去领取 | 已预约，24点前可领取 |

- 点行按钮进入 H5 页「天天预约领金币」（`BulletContainerActivity`，仍在
  抖音包内，模块 `reserve`）；
- **第一天预约**：点「立即预约领取」→ 弹窗「恭喜预约成功」→ 点
  「不用提醒我也能来」（不点「提醒我来领」，避免通知权限）→ 返回面板，
  行变「明日0点领金币 / 已预约」；
- **第二天领金币**：点「去领取」→ 默认点「看视频10秒领」（收益最大；
  `claim_mode = "direct"` 可降级为「直接领」）→ 弹窗「金币领取成功 +N」→
  点「继续预约明日金币」**直接完成明日预约** → 点「不用提醒我也能来」→
  返回面板复核行状态；
- 行已是「已预约」→ `done.already_done`（不重复点击）；预约/领奖未确认 →
  `failed.side_effect_unconfirmed` 绝不重投（`max_recoveries=0`）；
- 领奖成功但未完成明日预约 → `blocked`（下次运行看到「去预约」会补约）；
- 面板行定位走 OCR，行描述在无障碍树里可作佐证（按钮被浮标遮挡时仍能判
  「已预约」）；缺少 `rapidocr_onnxruntime` → `failed.env`。

```bash
python main.py -s 192.168.0.202:5555 --app douyin --tasks reserve
python main.py -s 192.168.0.201:5555 --app douyin --tasks reserve --douyin-reserve-claim-mode direct
```

## 抖音极速版看广告赚金币任务（watch-ad）

> 2027-01-01 201/202 真机验证记录与实现说明见
> [docs/apps/douyin/DOUYIN_WATCH_AD.md](docs/apps/douyin/DOUYIN_WATCH_AD.md)。

赚钱任务面板「限时任务」里的看广告行（20 分钟一次）：

| 状态 | 标题 | 按钮 | 描述 |
| --- | --- | --- | --- |
| 待观看 | 看广告赚金币（最高20000） | 去观看 | 看20秒指定视频任务，单日最高可赚 20000金币 |
| 冷却中 | 看广告赚金币（最高20000） | MM:SS 倒计时 | 20分钟看一次广告，最高20000金币 |

- 点「去观看」进入激励广告页（视频 `ExcitingVideoActivity` 或直播形式
  `LivePlayActivity`，仍在抖音包内，模块 `ad`）：播放中没有「跳过」，
  右上角是「N秒后可领奖励」/「Ns ×」，直播形式倒计时结束后点右上角
  无障碍「关闭」；
- **等广告结束**：右上角出现奖励胶囊「领取成功 ×」/「已领取 ×」→ 点胶囊
  右端的 × → 挽留弹窗「再看一个视频额外获得 +N金币」按**收益最大化**处理：
  金额 N 大于 `retention_threshold`（默认 500 金币）且未达 `max_rounds`
  （默认 4 条）时点「领取奖励」再看一条广告，否则点「坚持退出」；金额
  读不到时按「坚持退出」处理；广告中途弹「继续观看 / 继续互动」会点它
  继续看；
- 回面板可能再弹「恭喜累计获得奖励 +N金币 / 评价并收下金币」（201 实测，
  独立窗口）→ 点弹窗右上角 X 关闭（不点「评价并收下金币」）；
- 回面板复核：行按钮变成 `MM:SS` 倒计时 → `done.completed`；
- 冷却中（按钮是倒计时，或描述是「20分钟看一次广告…」）→
  `done.already_done`，不重复点击；
- 已看完广告但面板行仍是「去观看」或无法确认 → `failed.side_effect_unconfirmed`
  绝不重投（`max_recoveries=0`）；
- 等广告超时 / 点关闭后未弹挽留也未回面板 / 点「坚持退出」后未回面板 /
  回面板失败 → `blocked`；缺 `rapidocr_onnxruntime` → `failed.env`；
  扫到底无此行 → `unavailable`（未找到任务入口）。

```bash
python main.py -s 192.168.0.201:5555 --app douyin --tasks watch-ad
python main.py -s 192.168.0.202:5555 --app douyin --tasks watch-ad
```

## 抖音极速版看视频赚金币任务（watch-video）

> 2027-01-02 202（PCT-AL10，Android 10，1080×2310，41.7.0）真机标定见
> [docs/apps/douyin/DOUYIN_WATCH_VIDEO.md](docs/apps/douyin/DOUYIN_WATCH_VIDEO.md)。

**起点是首页信息流**（`ModuleId.HOME`，不是 `home_module = EARN`）：

- 右上角有圆形控件（外层可点击容器 rid 混淆、内层进度环 rid 真名
  `com.ss.android.ugc.aweme.lite:id/progress`，202 实测 `[876,364][1044,532]`）；
  环内数字是「今日看视频已赚金币」**累计值，不是倒计时**，且不进无障碍树，
  只能在环内中间区域 OCR（视频字幕会叠在环上，只认纯数字行、取面积最大）；
- 每 `sample_interval`（默认 5 秒）读一次：读数差 < `epsilon`（默认 1）连续
  `stall_samples`（默认 2）次 → 该视频无产出，上滑下一个；控件消失
  （广告/直播/详情页）立即上滑；单视频 `max_watch_per_video`（默认 45 秒）
  安全阀；
- 202 实测节奏：同一视频 35 秒读数恒定；换视频后每 5 秒 **+40 金币**，达到
  单视频封顶后不变；个别视频（读到 `1079`、`494`）全程不涨。

**定期领奖**：每 `claim_every_videos`（默认 5）个视频点右上控件打开赚钱任务
面板（失败回退底部「赚钱」浮标），看第一屏卡片「连续看视频30天赚44元」：

| 按钮 | 状态 | 处理 |
| --- | --- | --- |
| 立即领取 | `pending_claim` | 点它 → 弹窗「恭喜获得看视频奖励 / N 金币」→ 点「开心收下」 |
| 去看视频 | `pending_watch` | 今日已领，只记证据，不点击 |
| 已完成类 | `done` | 同上 |
| 读不到 | `unknown` | 只记证据，交下次检查 |
| 其它 | `unsupported` | 只记证据，不点击 |

- 「立即领取」是**打包领取当日 4 档里程碑**（202 实测 `108+128+168+188=592`
  金币，弹窗金额与余额增量一致）；一天一次；
- 实测关弹窗后按钮**不会立刻刷新**（2 秒后仍读到「立即领取」），所以领取后
  一律退回首页**重开面板**复核按钮变「去看视频」；
- 不点弹窗里的「看广告再赚 N」（会再看广告）；
- 连续 `claim_max_empty`（默认 3）次没有可领奖励后，本次不再打断视频流。

**没有完成态**（当日收益 24 点清零，随时可看）：

- `max_videos`（调试上限）/ `max_minutes`（默认 30 分钟）→ `limit.cap`；
- 连续 `max_dead_videos`（默认 8）个视频无产出 → `limit.incomplete`；
- 点了「立即领取」但弹窗和行状态都没确认到账 →
  `failed.side_effect_unconfirmed`（`max_recoveries=1`，绝不重投）；
- 缺 `rapidocr_onnxruntime` → `failed.env`；
- 回不到首页 / 控件持续缺失 / 面板打不开 / 上滑后回不到信息流 → `blocked`；
- `resume_policy="always"`（每次必跑）。

```bash
python main.py -s 192.168.0.202:5555 --app douyin --tasks watch-video
python main.py -s 192.168.0.202:5555 --app douyin --tasks watch-video \
  --douyin-watch-video-max-videos 10 --douyin-watch-video-claim-every 5
```

## 抖音极速版读取金币余额任务（coin-balance）

内部只读任务，供收益统计的「余额快照」使用（与快手的「我的金币」、河马的
「金币余额」同一套机制：`evidence.coins` + 应用汇率 10000:1）：

- 停在赚钱任务面板第一屏（`home_module = EARN`；面板已打开但被前一个任务
  滚过时先 `scroll_to_top()` 回顶）；
- 读顶部「金币收益 >」下方的大号数字：面板是自绘 View，标题与金额都不进
  无障碍树，只能 OCR —— 取标题下方最近、且与标题同列（横向重叠）的纯数字
  行，并限面板顶部 35% 区域，任务行里的阶段奖励金币（`24480` 等）不会误读；
- **绝不读取「现金收益」**：它在右半屏不同列，且带小数点的现金金额
  （`6.58`）天然过不了「纯数字」校验；
- 连续两次读到同一个数才采信（发奖动画会让数字跳动），读满 3 次仍不一致时
  采纳最后一次；
- 成功 → `done.completed`（证据 `coins`/`source` + title/description/button/state）；
  离开面板 / 回面板失败 / 读不到余额 → `blocked`；缺 `rapidocr_onnxruntime`
  → `failed.env`；`resume_policy="always"`、`max_recoveries=0`。

```bash
python main.py -s 192.168.0.201:5555 --app douyin --tasks coin-balance
```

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
因此不需要视觉识别。任务标题用于匹配并作为点击目标；按钮文案随行解析，
供任务状态判断：

- 行标题 `text="看广告得金币"`；
- 按钮 `text="领福利"`；可点击属性可能在包裹文字的容器上；
- 两者按垂直重叠度配对，避免误点「刷广告视频赚金币」等相邻行的按钮；
- 倒计时文案 `resource-id=com.kuaishou.nebula.commercial_neo:id/video_countdown`；
- 弹窗关闭按钮 `content-desc="close_view"`。

轮间默认随机等待 1~4 秒；`--max-ads N` 可限制调试轮数。

## 刷广告视频赚金币任务

入口是日常任务第二行「刷广告视频赚金币」；点击任务标题后进入
`PhotoDetailActivity` 广告视频流：

```
任务中心「日常任务」
      │
      ├─ 匹配「刷广告视频赚金币」标题并点击标题区域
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
任务中心「日常任务」──点击「看短剧领金币」标题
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

- **任务中心入口自动滚动查找**：入口行在长列表里可能不在当前屏或尚未
  懒加载出来，`can_start` 只确认在任务中心，`start()` 会回顶后逐屏查找
  （最多 `entry_scrolls` 屏，默认 30）；确实找不到才报「未找到任务入口」，
  不会因为当前屏一次没看到就跳过任务；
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
- 底部出现「上滑继续观看短剧」提示（剧集播完/落到推荐视频）：直接上滑
  继续，不计入「无入口」次数；
- 识别不到详情页锚点（详情页内嵌广告、推荐视频、转场等）：先等 10 秒再
  确认，仍没有锚点或「看全集」入口就上滑继续；连续 `--drama-max-dead`
  （默认 5）次仍没有锚点，退出当前短剧换下一部（回任务中心「看短剧领金币」
  入口重进，最多 `--drama-max-reentries` 次，默认 2），重进次数用尽仍无
  锚点才结束；广告不会再被当成「不在短剧频道」立刻回任务中心重进；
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
  2. 连续 `--drama-max-dead`（默认 5）次识别不到详情页锚点，且退出换剧/
     回任务入口重进 `--drama-max-reentries`（默认 2）次后仍无锚点；
  3. `--max-episodes` / `--max-dramas` / `--short-drama-minutes` 只用于调试；
- 短剧频道没有底部「去赚钱」标签，直接用返回键会弹挽留框；模块的
  `leave_step()` 会点弹窗里的离开按钮（兼容「狠心离开」/「直接退出」/
  「坚持离开」），再交给 Navigator 回到任务中心。

## 看热门短剧得海量金币任务（watch-hot-drama）

任务中心「日常任务」→ `看热门短剧得海量金币` 行（先关宝箱弹窗，再点
**行标题**）→ 短剧信息流（`PhotoDetailActivity`）。页面左上角没有
「看短剧」文案，而是 **mm:ss 倒计时** + 黄色进度弧，任务行描述形如
「看20分钟必得600金币 0 /5」。

```
任务中心「看热门短剧得海量金币」→ 关弹窗 → 点行标题
      │
      ├─ 先关「请选择宝箱奖励」弹窗（关闭弹窗）
      ├─ 点行标题进入（右侧「去观看」文字不一定能点开）
      │
      ▼
短剧信息流（PhotoDetailActivity，左上角 mm:ss 倒计时）
      │
      ├─ 金币奖励周期不是固定 5 分钟：实测 05:00、05:00、09:56 都出现过
      ├─ 短剧单集 ~1.5 分钟，自动切下一集；倒计时跨集连续
      ├─ 「已是最后一集」停帧 → 倒计时暂停 → 上滑换一条短剧
      └─ 累计观看 20 分钟 → 左上角变成「已完成」→ 任务行 X/5 +1
      │
      ▼
X/5 达到 5/5 → 任务完成（完整约 100 分钟）
```

要点：

- **与「看短剧领金币」是两个任务**：该行按钮文案是「去观看」而不是「去领取」，
  页面上只有 `mm:ss` 倒计时，没有 `text="看短剧"` 控件；
- 任务行 `X/5` 是「累计观看 20 分钟 +1、每日 5 次」的进度；`0/5` 表示
  今天一次都还没完成；
- **不能按重置次数算进度**：实测 5 分钟周期会变成 10 分钟周期（09:56），
  任务按**实际观看时长**累计，跑满 20 分钟就退出到任务中心核对
  X/5；20 分钟累计完成后左上角会变成「已完成」；
- 20 分钟进度是服务端跨会话累计的，中途离开只会重置当前倒计时，不会
  丢已累计的 20 分钟；
- 播到「已是最后一集」倒计时会暂停，脚本识别后上滑换剧；上滑不会重置
  当前倒计时；5 分钟周期逐秒走、10 分钟周期可能一分钟才跳一次，所以
  普通停帧阈值放宽到 90 秒；
- 任务中心可能弹「请选择宝箱奖励」（关闭按钮是「关闭弹窗」）挡住整行；
  脚本先关弹窗，再点**行标题**进入（右侧「去观看」文字点击不一定生效）；
  若仍落到奖励视频页，作为防御性处理会等领取完成再重试入口；
- 倒计时消失时：先关分享浮层；命中广告则等 10 秒后上滑（奖励视频页交给
  广告模块退出）；误入首页/任务中心则重新点入口进入；
- 结束条件：任务行 `X/5` 到 5/5；调试用 `--max-hot-points`（20 分钟次数）、
  `--hot-drama-minutes`；
- 入口在任务中心首屏；列表被滚动后 `find_task_row(scrolls=3)` 会回顶
  后逐屏查找。

## 连续打卡白拿新款手机任务（checkin-phone）

组合任务：匹配任务中心标题「连续打卡 白拿好礼」后点击标题进入 H5 打卡活动页
（`KwaiYodaWebViewActivity`，标题「完成365天打卡任务 白拿好礼」），
完成「今日打卡任务」里的全部子任务后结束。当前实现四个子任务：
**观看精彩视频 / 每日签到 / 观看广告 / 下载并体验XXX**。

> 2026-12 起任务行改名为「连续打卡 白拿好礼」，按钮从「去领取」变成
> 「去打卡」；旧版客户端仍是「连续打卡白拿新款手机」+「去领取」。
> 入口按标题规则识别并点击标题；按钮文案随任务行传递，供任务状态分析，
> 任务键别名新增「连续打卡 白拿好礼」。

```
任务中心「连续打卡 白拿好礼」→「去打卡」（旧版：…「去领取」）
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
      ├─ 观看广告（n/10）─「去观看」→ 弹窗「去看广告」
      │     → AwardVideoPlayActivity 广告页
      │     → 看完按返回回打卡页，n 递增；循环到 10/10
      │
      └─ 下载并体验XXX（如 下载并体验元宝）─「去下载」→ 弹窗「去下载」
            → 跳到外部应用商店，等待 30 秒
            → 拉回快手并关闭弹窗；该行不会立即完成，本次跳过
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
- 下载并体验类子任务标题以「下载并体验」开头，行按钮可能是「去下载」或
  已触发后的「去体验」；点击后弹窗底部按钮是「去下载」。跳到应用商店后
  等待 `download_wait`（默认 30 秒），再用 `Device.launch()` 拉回快手，
  弹窗保持打开需要关闭。该子任务不会立即变成「已完成」，处理一次后本轮
  直接跳过，继续做下一个子任务；
- 结束条件仍是 `X == Y`；普通子任务最多试 `max_attempts` 次，视频/广告/
  下载体验用 `nav_max_attempts`，广告内部还有数量上限、视频内部还有时长上限；
- 新增子任务时：点一下就完成的自动走默认分支；需要跳转的再在
  `CheckinPhoneTask._run_pending()` 里按标题关键字加 handler。
- 相关配置：`CHECKIN_VIDEO_*`（倒计时/上滑/安全上限）、`CHECKIN_AD_*`
  （广告数/失败数/进度等待）、`CHECKIN_DOWNLOAD_*`（下载等待/跳转/拉回超时）、
  `CHECKIN_POPUP_*`（弹窗按钮与关闭点）；任务构造参数 `ad_max_ads` /
  `ad_max_failures` / `video_*` / `download_wait` 可在配置文件里覆盖。

## 打开喜番看剧1分钟任务（open-xifan）

任务中心「打开喜番看剧1分钟」行（描述「看1分钟立领888金币」）→ 右侧
「去看剧」按钮跳转外部应用喜番短剧（`com.kwai.theater`）。外部应用左侧
倒计时控件 `reward_count_info` 显示「再看 00 : 59」，读到倒计时后等待
归零即拉回快手；如果一直读不到倒计时（页面未加载/结构变化），兜底等待
90 秒（`fallback_seconds`）后拉回快手。

拉回统一走 `tasks/base.py` 的 `bring_app_back()`：拉起快手并导航回任务
中心；随后校验任务行变为「已完成」（完成后任务行会改名为「看喜番短剧赚
金币」，描述「继续看短剧赚更多」）。结果证据包含 `countdown`（是否读到
倒计时）、`fallback`（是否走兜底）、`package`（外部应用包名）与
`wait_reason`。

相关配置：`XIFAN_*`（标题规则、倒计时控件与正则、兜底等待、采样间隔、
跳转/校验超时）；任务构造参数 `fallback_seconds` / `sample_interval` /
`entry_scrolls` / `launch_timeout` 可在配置文件里覆盖。

## 看小说领金币任务（watch-novel）

「小说」是一个独立的基础模块（`modules/novel.py`）：模块负责识别频道页/
阅读页、选书、翻页和退出，任务只负责节奏与金币进度判定。

```
任务中心「看小说领金币」标题→点击标题区域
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
- 结束条件优先级：服务端阅读里程碑完成（无待领取/下一阶段）→ 页面完成提示
  → 读不到进度时的兜底时长 → 总安全上限 `--novel-minutes` → 连续多轮进度
  未推进 → 连续换书失败；调试用 `--max-novel-pages` / `--max-novel-books`；
- 服务端阅读进度来自频道页福利卡片：未达阶段 `再看N分钟可领X金币`，已达
  阶段 `已看N分钟可领X金币` + `立即领取`（`task_item_title`）。任务在进入
  频道和每次阅读目标完成后读取：有可领阶段先领；有 `再看N分钟` 就只读
  `N + goal_buffer_minutes`（默认 1）分钟；连续 3 轮进度无变化则结束。
  这样中途中断后重跑只补剩余分钟，不会把 200 分钟重新做一遍；阶段全部
  领完后卡片显示「已看N分钟，明日再来」，按已完成处理、不再尝试领取；
  福利卡片在频道顶部横向轮播里，频道下滑、轮播横滑或从阅读页返回的转场帧
  都会读不到进度：此时先回顶频道/回滚轮播重试（`settle_reading_progress`），
  连续 `NOVEL_PROGRESS_MISS_CYCLES`（默认 3）轮仍读不到才回退
  `fallback_minutes`（默认 60 分钟）兜底，兜底期间读到进度就恢复按服务端
  进度走；兜底时长读完后仍读不到才按兜底结束；
- **「明日再来」不能单独当完成**：频道页签到处也有「明日再来/今日已完成」，
  任务会排除签到卡片 RID（`task_item_title` / `stage_item_text` 等）；
  「明日再来/已领完/已达上限」这类弱提示还必须同时带「小说/阅读/金币/任务」
  上下文，只有「今日已完成/任务已完成/金币已达上限」是强提示；
- 所有锚点集中在 `coinpilot/apps/kuaishou/spec.py` 的 `NOVEL_*`；换版本识别不到时先
  `python main.py --dump-ui debug/novel/` 抓控件树再调锚点。

## 搜索赚金币任务（search-coin）

「搜索」是独立的基础模块（`modules/search.py`）：模块负责识别入口页/
结果页、点「搜索」、跟随放大镜倒计时和退出，任务只负责轮次与进度判定。

```
任务中心「搜索赚金币」→「去搜索」（行描述：框内搜多得奖励 已完成1/2）
      │
      ▼
搜索入口页（SearchActivity）
      ├─ 搜索框已预置本次搜索词（无需输入）
      └─ 点右上角「搜索」
      │
      ▼
搜索结果页
      ├─ 右侧放大镜挂件 pendant_task_status：「倒计时 mm:ss」（约 15 秒）
      ├─ 每 3 秒上滑一次浏览结果/商品
      └─ 倒计时结束挂件消失 →（返回）入口页 →（返回）任务中心
      │
      ▼
任务中心行进度 +1；未满 2/2 就重复，满 2/2 结束
```

要点（2026-12 真机实测，1080×2310 / 1080×2340）：

- 入口标题 `搜索赚金币`，按钮 `去搜索`，完成后按钮变 `已完成`、
  行描述变 `框内搜多得奖励 已完成2/2`；
- 点击入口后 `SearchActivity` 的搜索框**已经填好**搜索词，直接点右上角
  `right_tv`（text=`搜索`）即可；不要点输入法自带的「搜索」键；
- 结果页锚点 `search_result_text`（顶部搜索框）；放大镜挂件 rid 是
  `pendant_task_status`，文案实测 `倒计时 00:15`，约 15 秒归零后消失；
- **结果页持续播放动效**（倒计时、右下角「继续提问」），
  `adb shell uiautomator dump` 会返回
  `ERROR: could not get idle state`；必须用本仓库 `Device.dump()`
  （优先 uiautomator2 的 HTTP dump），不要直接用 `adbutils.dump_hierarchy()`；
- 退出路径：结果页 →（返回）入口页 →（返回）任务中心；键盘展开时第一次
  返回只收键盘。`SearchModule.leave_step` 每次只退一步，由 Navigator
  循环到任务中心；
- 每日 2 次；`can_start`/`is_done` 只读当前屏的任务行进度，行在列表下方
  时返回 `None`，由任务启动后回顶/逐屏查找；
- 任务结束前会返回任务中心核对行进度；连续 `max_failures`（默认 3）次
  未确认完成才放弃。

所有锚点集中在 `coinpilot/apps/kuaishou/spec.py` 的 `SEARCH_*`。

## 领取宝箱任务

入口是任务中心右侧的宝箱挂件，文案会变化：

| 状态 | 文案 | 是否可领取 |
|---|---|---|
| 可领取 | `点击领176`，或纯图片「点击领95」 | 是 |
| 倒计时 | `19:55 领58`，或纯图片「09:33领115」 | 否 |

> 新版宝箱是纯图片浮层，文字不进入无障碍树；此时按「右侧、日常任务区块
> 高度范围、带大图 ImageView 的匿名可点击容器」识别，点击后由弹窗区分状态：
> 「开宝箱奖励已到账」= 已领取，「倒计时结束，才能开宝箱哦」= 冷却中。

```
任务中心
      │
      ├─ 找宝箱挂件（文本「点击领XXX」或纯图片浮层）
      │     ├─ 文本倒计时「19:55 领58」→ 每分钟重新检查
      │     └─ 点击后弹「倒计时结束，才能开宝箱哦」→ 关闭后每分钟重试
      │           └─ 无宝箱挂件 → 当天宝箱领完
      │
      ▼
点击宝箱
      │
      ├─ 没有奖励选择 → 直接弹「开宝箱奖励已到账」
      │
      └─ 出现奖励选择弹窗
            └─ 选右侧「看视频领更多」→ HomeActivity 视频流
                  ├─ 右侧挂件显示 mm:ss 倒计时
                  ├─ 倒计时停滞 → 上滑换视频（待真机验证）
                  └─ 变成「已完成」→ 点挂件回到任务中心
                        └─ 再次点击宝箱（奖励选择已消失）
                              └─ 弹「开宝箱奖励已到账」
      │
      ▼
点右上角 X 关闭奖励弹窗
      │
      ▼
继续领取下一箱，直到当天宝箱全部领取
```

要点：

- 宝箱挂件在无障碍树里可能是单个「点击领176」节点，也可能拆成右侧的
  「点击」「领」「176」非可点击节点；新版则完全是图片浮层，按位置/结构识别；
- 图片版无法预读冷却时间：点击后若弹「倒计时结束，才能开宝箱哦」，说明
  仍在冷却，关闭提示后每 60 秒再点一次；冷却时间从弹窗里的 `mm:ss 后开` 读取；
- 文本版倒计时如 `19:55 领58`，每 60 秒重新检查；
- 视频选项优先匹配「看视频领更多」或「再看…视频」并点击该高奖励项；
- 视频奖励不是 `AwardVideoPlayActivity`，而是普通视频流：右侧任务挂件
  `kem_activity_task_pendant` 内的 `pendant_task_status` 显示 `mm:ss`；
- 倒计时连续 3 次采样不变时上滑换视频，保证计时继续走（真机行为待验证）；
- 倒计时结束后挂件变成「已完成」，点挂件回到任务中心；再次点宝箱时
  不再出现奖励选择，直接弹「开宝箱奖励已到账」；
- 奖励/冷却弹窗的 X 有两种：旧版是无 text/desc 的匿名 Image，新版是
  `content-desc="关闭弹窗"` 的 Button；候选链同时启用 `label` 和 `anonymous`；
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
coinpilot/
  apps/kuaishou/spec.py             快手常量与可调参数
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
  overlays/             叠加控件：关闭按钮/倒计时/进度环/奖励弹窗/宝箱/日常任务入口/热门短剧倒计时
  interact.py           随机互动：点赞 / 收藏 / 评论
  tasks/
    base.py             任务契约 BaseTask / TaskContext
    registry.py         任务键/别名/构造/参数校验（CLI 与配置共用）
    watch_video.py      看视频任务
    watch_ad.py         看广告得金币任务
    watch_ad_video.py   刷广告视频赚金币任务（旧 X/50 形态）
    watch_continuous_ad.py  连续刷广告得金币任务（新形态）
    watch_short_drama.py    看短剧领金币任务
    watch_hot_drama.py      看热门短剧得海量金币任务
    checkin_phone.py        连续打卡白拿新款手机（组合任务）
    watch_novel.py      看小说领金币任务
    search_coin.py      搜索赚金币任务
    claim_chest.py      领取宝箱任务
    meal_subsidy.py     到饭点领饭补任务
    walk_coin.py        走路赚金币任务
    open_xifan.py       打开喜番看剧1分钟任务
    open_app_8s.py      打开xx8秒必得金币任务
    watch_live_90s.py   看直播90秒任务
  runner.py             单项任务调度（可插入任务间隔回调）
  runtime/              运行基础设施：日志 / 事件 / 状态 / 卡死检测 / 事故包
    context.py          日志上下文（设备/应用/任务）
    logging.py          run.log + events.jsonl + ring buffer
    state.py            任务级状态与设备锁
    checkpoint.py       断点状态机 + StatefulTaskRunner
    recovery.py         Watchdog + 恢复阶梯 + 事故现场
    watchdog.py         IO/进度超时检测
    incident.py         截图 + UI dump + 日志尾部证据包
  apps/                 应用边界：AppProfile / AppSession / 应用注册表
    base.py
    kuaishou.py
    session.py
  fleet.py              多设备 supervisor（预连接 + 同步启动 + 汇总）
  worker.py             单设备 worker（由 fleet 启动）
  cli.py                命令行解析与装配
configs/
  daily.toml            任务编排示例（快手 + 河马；随机数量 + 多轮循环 + 断点）
  smoke.toml            真机冒烟测试（每类任务最多 1 次）
  devices.toml          多设备清单示例
tests/                  纯函数 / 识别快照 / 入口条件 / 编排配置测试
docs/
  README.md             文档索引（分类与阅读顺序）
  standards/            开发标准（任务/结果/声明）
  architecture/         架构、模块契约、控制面与代理协议
  web/                  Web 控制台使用与模块说明
  apps/hema/            河马剧场任务标定与实测
  apps/kuaishou/        快手极速版任务标定与实测
  apps/douyin/          抖音极速版任务标定与实测
  archive/              已实施的方案、历史报告与原型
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
[coinpilot/apps/kuaishou/vision.py](coinpilot/apps/kuaishou/vision.py) 的截图识别负责。日常排查也可以直接用：

```bash
python main.py --dump-ui debug/
```

## 版本号与更新日志

版本号格式 `YYYYMMDD.NN-<短提交号>`，例如 `20261220.01-7f326cc`：
日期按北京时间、`NN` 为当天第几次提交（从 01 起）、末尾是 7 位 git 提交号；
本地有未提交改动时附加 `-dirty`。

```bash
python main.py --version                  # 命令行查看版本
python -m coinpilot.agent --version       # 代理版本
python scripts/version.py stamp           # 构建镜像/发布包前写入构建信息
python scripts/changelog.py add "新增某某功能"  # 追加更新日志（今天的段落）
python scripts/changelog.py check         # 校验 CHANGELOG.md 格式
```

`CHANGELOG.md` 按天聚合，只记录用户能感知到的能力新增或改进（一条一句话、
面向使用者描述效果，不写内部重构/测试/依赖升级）。有新能力提升时用
`scripts/changelog.py add` 追加即可，不要求每次提交都更新。Web 控制台
「管理 → 关于本站」展示当前版本号和更新日志。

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
| `--status` 没有断点 | 断点名由 `state_key` + 本地日期决定；跨天会换新文件，或用 `--fresh` 归档旧状态 |
| 断点续跑没有跳过任务 | 确认任务 `id` 未变、`[resume].enabled=true`；`--status` 查看状态，必要时 `--fresh` |
| 任务显示 `unavailable` | 任务中心入口不存在/当日额度用完；下次启动会重新检查，不当作已完成 |
| 多设备没有同时开始 | 多设备默认同步；确认未传 `--no-sync-start`，必要时增大 `--start-lead` |
| 卡死/异常后在哪看现场 | `debug/incidents/` 下对应时间/设备/任务目录，见 README「卡死恢复与事故现场」 |
| 事故截图黑屏 | 部分短剧/详情页禁止截屏；`incident.json` 会记录 `screenshot_error`，UI dump 仍保留 |
| 多设备日志在哪里 | `logs/fleet-<时间>/`：`supervisor.log`、`summary.json`、每台设备的 `console.log` 和 run 目录 |
