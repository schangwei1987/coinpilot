# 模块化重构方案：基础模块 + 叠加控件 + 模块识别

> **2026-12 运行时层**：在模块/控件/任务之上新增 `coinpilot/apps/`
> （AppProfile / AppSession）与 `coinpilot/runtime/`
> （日志 / 断点 / 恢复 / 事故包），以及 `fleet.py` / `worker.py` 多设备层。
> 本文的模块契约保持不变；完整分层见
> [ARCHITECTURE.md §18](ARCHITECTURE.md) 与 [README](../../README.md)。

> **应用实现边界**：模块、Overlay、视觉规则和任务实现属于具体应用，
> 快手版本位于 `coinpilot/apps/kuaishou/`。根目录的 `coinpilot/modules/`、
> `coinpilot/overlays/` 和 `coinpilot/tasks/` 仅保留公共契约与通用工具，不再转发
> 快手实现；新增应用应在自己的目录提供模块 ID、起始模块、Overlay/任务注册，
> 并通过 `AppProfile` 接入公共调度层。

> 目标：把「页面识别」「页面交互（尤其是退出）」「任务业务逻辑」三层拆开，
> 让「视频 / 广告 / 直播 / 短剧 / 其他页面」成为可复用的**基础模块**，
> 让「倒计时 / 进度环 / 关闭按钮 / 奖励弹窗 / 宝箱」成为可叠加的**控件**，
> 任务只负责声明「从哪进、识别到什么模块、驱动哪些控件、什么时候结束」。

---

## 0. 结论先行

- 新增三层：
  1. **Screen 快照**：一次采集 `pkg/activity/控件树/截图`，同一次决策内只读一份，
     解决现在「每次判断都重新 dump、判断之间状态会漂移」的问题。
  2. **Module（基础模块）**：视频流、奖励视频、广告视频流、直播、任务中心、H5 活动页、短剧、小说。
     每个模块自带 `detect / leave / swipe_next / interact` 等**统一交互**。
  3. **Overlay（叠加控件）**：倒计时、进度环、右上角关闭、奖励弹窗、宝箱、日常任务入口。
     控件可以叠在任意兼容模块上，任务按需驱动。
- 新增 **Recognizer + ModuleRouter**：
  `identify()` 返回 `ModuleMatch(module, overlays, signals, score)`；
  `leave()` 直接按识别到的模块调用它自己的退出策略。
  这就是「识别到什么模块，就调用对应模块策略」的落点。
- 任务改写成**组合式**：`入口 + 可接受模块 + 驱动控件 + 结束条件`，
  `watch_ad.py` 里目前混杂的「惊喜活动 / 直播 / 普通广告」分支全部下沉。
- 补齐 4 个公共基础件：`Screen`（统一解析）、`wait_until` / `poll`（统一轮询）、
  `pause`（统一随机等待）、`FeedSampler`（统一进度采样判定），
  把现在 17 处手写轮询、7 处 `random.uniform + sleep`、两份进度采样、两套节点解析收敛掉。
- 行为参数、视觉阈值、命令行参数**全部保持不变**，分阶段迁移，可随时回退。

不改的东西：`device.py` 的 uiautomator2/adb 双后端、`vision.py` 的颜色阈值算法、
现有的采样节奏与判定阈值。重构只改「谁来判断页面、谁来退出页面」。

---

## 1. 现状诊断

| # | 问题 | 证据 |
|---|---|---|
| 1 | 页面识别分散在多个类、每个方法各 dump 一次 | `pages.py` 里 `is_task_center` / `WatchFeed.is_visible` / `AdPage.is_visible` / `is_live_form` / `is_surprise_form` / `AdVideoPage.in_activity` / `is_visible` 各自读界面 |
| 2 | 同一个「关闭页面」有 5 套实现 | `StartPage.ensure/restart`、`WatchAdTask._leave_ad/_back_on_task_center/_restart_recover`、`AdPage.close_popup/close_surprise_ad`、`ChestPage.close_reward` |
| 3 | 任务里混入平台识别与退出策略 | `watch_ad.py` 332 行：轮次控制 + 惊喜页识别 + 直播识别 + 退出兜底 + 倒计时业务 |
| 4 | 只看 Activity 会误判 | `PhotoDetailActivity` 同时承载「直播广告」和「广告视频流」；`AwardVideoPlayActivity` 同时承载「普通广告」和「惊喜活动」 |
| 5 | 新增页面类型要改多处 | 短剧 / H5 活动页目前没有独立识别，只能落进 `OTHER` 或被 `ensure()` 用返回键硬退 |
| 6 | 一次决策多次 dump，状态可能不一致 | 例如 `is_live_form()` 内部先 `app_current()` 再 `dump()`；`ensure()` 循环里反复 `action_point()` + `dump()` |
| 7 | `pages.py` 已是 767 行「上帝文件」 | 起点页、视频流、广告页、直播、惊喜活动、宝箱、广告视频流全在一个文件 |

结论：不是某个阈值的问题，是**缺少「页面类型」这一层抽象**。
当前是按「任务」切代码，正确做法是按「模块」切，任务做组合。

基础能力的逐项盘点（哪些已封装、哪些半封装、哪些缺失）见 [§13](#13-基础能力封装盘点补齐清单)，
它直接决定了 Phase 0 要先补哪些公共基础件。

---

## 2. 目标模型

```
┌─────────────────────────────────────────────────────────┐
│ tasks/  组合任务（只讲业务：进入 → 识别 → 驱动控件 → 结束） │
└───────────────────────────┬─────────────────────────────┘
                            │ 依赖
┌───────────────────────────▼─────────────────────────────┐
│ Navigator / Session                                      │
│   ensure_task_center()  wait_module(*ids)  leave()       │
│   open_daily_task(title)  restart()                      │
└───────────────┬───────────────────────────┬─────────────┘
                │                           │
┌───────────────▼──────────────┐  ┌─────────▼─────────────┐
│ Recognizer + ModuleRegistry  │  │ OverlayRegistry        │
│  一次 Screen 快照 → ModuleMatch│  │  倒计时/进度环/关闭/弹窗/宝箱│
└───────────────┬──────────────┘  └─────────┬─────────────┘
                │                           │
┌───────────────▼───────────────────────────▼─────────────┐
│ modules/  基础模块（页面骨架 + 统一交互）                  │
│  TaskCenter  VideoFeed  AdVideo  Live  AdVideoFeed       │
│  SurpriseActivity  ActivityPage(H5)  ShortDrama          │
│  Novel  Other                                            │
└───────────────────────────┬─────────────────────────────┘
                            │
┌───────────────────────────▼─────────────────────────────┐
│ Screen 快照（pkg/activity/xml/tree/image，可选按需截图）   │
└───────────────────────────┬─────────────────────────────┘
                            │
┌───────────────────────────▼─────────────────────────────┐
│ device.py（u2 / adb 双后端，不变）  vision.py（视觉原语，不变）│
└─────────────────────────────────────────────────────────┘
```

三个原则：

1. **模块描述「页面是什么、怎么进、怎么退、能做什么」**，不描述「这一轮赚多少金币」。
2. **控件描述「叠在页面上的任务元素」**，例如倒计时、进度环、右上角 X、奖励弹窗、宝箱。
3. **任务只做组合**：入口 + 期望模块 + 控件驱动 + 结束条件。

---

## 3. Screen 快照（先落地，成本最低收益最大）

```python
# coinpilot/screen.py
@dataclass(frozen=True)
class Node:
    text: str; desc: str; rid: str; cls: str
    clickable: bool; bounds: tuple[int, int, int, int] | None

@dataclass
class Screen:
    pkg: str
    activity: str
    xml: str
    nodes: tuple[Node, ...]
    image: Image.Image | None          # 懒加载：需要视觉时才截图
    captured_at: float

    @classmethod
    def capture(cls, device, *, image: bool = False) -> "Screen": ...

    def find_text(self, text: str, exact=True) -> Node | None: ...
    def find_rid(self, rid: str) -> Node | None: ...
    def find_desc(self, desc: str) -> Node | None: ...
    def find_desc_prefix(self, prefix: str, clickable=None, min_x=0) -> Node | None: ...
    def contains_text(self, *hints: str) -> bool: ...
    def ensure_image(self, device) -> Image.Image: ...
```

- `_iter_nodes()` 从 `pages.py` 下沉到 `screen.py`，全项目只解析一次。
- 识别与控件共享同一份 `xml/nodes`，同一帧内判断不会互相矛盾。
- `image` 懒加载：只有 `ProgressRing`、`StartAction`、`ModalContinue` 需要时才截图。
- `Device` 增加 `snapshot(image=False)`，内部等价于 `app_current()` + `dump()`（必要时 `screenshot()`）。

---

## 4. 模块识别（核心）

### 4.1 接口

```python
# coinpilot/modules/base.py
class ModuleId(str, Enum):
    TASK_CENTER = "task_center"
    VIDEO_FEED = "video_feed"
    AD_VIDEO = "ad_video"
    LIVE = "live"
    AD_VIDEO_FEED = "ad_video_feed"
    SURPRISE_ACTIVITY = "surprise_activity"
    ACTIVITY_PAGE = "activity_page"      # 通用 H5/WebView 活动页
    SHORT_DRAMA = "short_drama"
    NOVEL = "novel"                      # 小说频道 / 阅读页
    SEARCH = "search"                    # 搜索入口页 / 结果页
    OTHER = "other"

@dataclass
class ModuleMatch:
    module: ModuleId
    score: int
    signals: list[str]                   # 命中的证据，便于 --inspect 排障
    overlays: set[str]                   # 该帧检测到的叠加控件

class BaseModule(ABC):
    id: ModuleId
    priority: int                        # 同分时优先级

    @abstractmethod
    def detect(self, screen: Screen) -> ModuleMatch | None:
        """只读判断，返回证据与得分；不修改界面。"""

    def leave(self, nav: "Navigator") -> bool:
        """统一退出策略：把自己所在的页面退回任务中心/上一级。"""
        return nav.default_leave(self)

    def supports(self, capability: str) -> bool: ...
```

`Recognizer`：

```python
class Recognizer:
    def __init__(self, device, modules: list[BaseModule], overlays: OverlayRegistry): ...

    def identify(self, *, image=False) -> ModuleMatch:
        screen = Screen.capture(self.device, image=image)
        best = None
        for m in self.modules:
            match = m.detect(screen)
            if match and (best is None or (match.score, m.priority) > (best.score, ...)):
                best = match
        overlays = self.overlays.detect(screen)   # 与模块无关，附加到结果
        return replace(best or OTHER_MATCH, overlays=overlays)
```

`ModuleRouter` / `Navigator`：

```python
class Navigator:
    def identify(self, image=False) -> ModuleMatch: ...
    def wait_module(self, *ids, timeout=15.0, image=False) -> ModuleMatch | None: ...
    def leave(self, target=ModuleId.TASK_CENTER) -> bool:
        match = self.identify()
        return self.registry[match.module].leave(self)   # ← 按识别结果分发策略
    def restart(self) -> bool: ...
```

### 4.2 识别规则表

按「证据强度」打分，`rid > text/desc > Activity > 视觉特征`。
**禁止只凭 Activity 判定模块**（`PhotoDetailActivity` 是共享的）。

**前置层（不参与模块打分）**：`close_view`、`开宝箱奖励已到账`、`继续赚钱`、`再看1个`
这类弹窗/遮罩会在模块识别前先被 `OverlayRegistry` 检出。`Navigator.leave()` 与
`Navigator.wait_module()` 都先处理前置弹窗，再分发模块策略——否则遮罩会干扰
底层页面的锚点判断（宝箱弹窗压暗起点页就是现成例子）。

| 优先级 | 模块 | Activity / 包 | 关键证据（命中即加分） |
|---|---|---|---|
| 80 | `AD_VIDEO_FEED` | `PhotoDetailActivity` | `rid=…/icon_container` + `rid=…/award_shopping_count_text_view`（`X/Y`） |
| 78 | `LIVE` | `PhotoDetailActivity` 或任意 | `rid=…live_audience_plugin:id/live_close`、`live_audience_plugin` 节点 |
| 75 | `AD_VIDEO` | `AwardVideoPlayActivity` | `rid=…/video_countdown`，且文案命中「后可领取 / 已成功领取」 |
| 74 | `SURPRISE_ACTIVITY` | `AwardVideoPlayActivity` | 文案 `完成全部任务可得` / `金币会场` / `到底啦！`，且**无**有效倒计时 |
| 60 | `TASK_CENTER` | 快手前台 | 文案 `日常任务`；宝箱 `点击领XXX`；`领福利` 行 |
| 55 | `VIDEO_FEED` | `HomeActivity` | `content-desc=tk_uge_red_packet`；或 `暂停视频/未点赞/评论/分享/音乐转盘/作者头像` |
| 70 | `SHORT_DRAMA` | `HomeActivity` / `PhotoDetailActivity` | 左上角 `text="看短剧"`；信息流入口 `看全集` / `观看完整短剧，继续领金币`（62） |
| 70 | `NOVEL`（阅读页） | `ReaderActivityV2` / 小说 Activity | `pageTitleTv`、`pageContentTextView`，或 `上一章/下一章/目录/加入书架` |
| 68 | `NOVEL`（频道页） | `NovelHomeActivity` | `home_root` / `task_recycle` / `task_item_root` 或 `NovelHomeActivity`；兼容旧版 `最近阅读`、`推荐小说`、`book_name` |
| 66 | `NOVEL`（书籍介绍页） | `ReaderActivityV2` | `tv_intro_text`，无 `pageTitleTv`/`pageContentTextView`；左滑进正文 |
| 66 | `SEARCH`（结果页） | `SearchActivity` | `rid=…/search_result_text` 或 `rid=…/pendant_task_status`（放大镜「倒计时 mm:ss」） |
| 62 | `SEARCH`（入口页） | `SearchActivity` | `历史搜索` / `搜索发现` + 顶部 `right_tv`「搜索」 |
| 40 | `ACTIVITY_PAGE` | 快手前台 + 非以上 | WebView 占主导、无视频流/任务中心锚点 |
| 0 | `OTHER` | 任意 | 兜底 |

关键冲突处理：

- `AwardVideoPlayActivity` 同时可能是 `AD_VIDEO` 和 `SURPRISE_ACTIVITY`：
  先判 **是否抓到有效倒计时**；有 → `AD_VIDEO`，无且命中活动文案 → `SURPRISE_ACTIVITY`。
- `PhotoDetailActivity` 同时可能是 `LIVE` 和 `AD_VIDEO_FEED`：
  先看 `icon_container`/计数（广告视频流），再看 `live_close`/直播插件（直播）。
- `TASK_CENTER` 与 `AD_*`：活动页里不会有 `日常任务`，任务中心里不会有倒计时；
  若两者都命中（转场瞬间），以 `日常任务` 为准并等待稳定。
- 所有 `detect()` 必须容忍 dump 为空/转场：返回 `None` 或低分，不得抛异常。

### 4.3 稳定性与性能

- 识别结果缓存 `RECOGNIZE_TTL`（默认 0.5s）内的同一快照，避免循环里连续 dump。
- `wait_module()` 轮询间隔 0.5s；连续 2 帧同结果才认为稳定（可选，调试期先关）。
- 视觉型证据（进度环/起点按钮）只在需要时附加截图，不参与每帧识别。

---

## 5. 基础模块清单与统一交互

```python
# 能力用 mixin / Protocol 表达，模块按需组合
class Dismissible:  def leave(self, nav) -> bool: ...
class Swipeable:    def swipe_next(self, nav) -> bool: ...
class Interactable: def interact(self, nav) -> list[str]: ...
```

| 模块 | 进入方式 | 统一交互 | 退出策略（`leave()`） |
|---|---|---|---|
| `TaskCenter` | 底部「去赚钱」标签 / `ensure()` | `find_daily_task`、`find_chest`、`find_start_action`（视觉） | 已在此页：先关遮罩弹窗，再返回 True |
| `VideoFeed` | 底部「首页」标签 | `swipe_next`、`interact`、`progress_ring` | 点底部「去赚钱」→ 无标签则返回键 → 首页内等待 → 失败重启 |
| `AdVideo` | 任务中心「领福利」 | `countdown` 控件 | 返回键 → `close_view` 弹窗 → 等任务中心 → 失败重启 |
| `Live` | 任务中心「领福利」后落到直播 | `close_button` 控件 | 找 `live_close`/右上角 X → 点击 → 等任务中心；**返回键不可靠** → 失败重启 |
| `AdVideoFeed` | 任务中心第二行「领福利」 | `swipe_next`、`interact`、`progress_ring` + 计数 | 返回键 → 关闭弹窗 → 等任务中心 → 失败重启 |
| `SurpriseActivity` | 任务中心「领福利」后落到活动页 | `close_button` 控件 | 点「广告 \| ✕」胶囊 → `close_view` 确认框 → 不重启 |
| `ActivityPage`（H5） | 任意跳转 | `close_button` 控件 | 先找右上角/`close_view` → 再返回键 → 失败重启 |
| `ShortDrama` | 任务中心「看短剧领金币 → 去领取」 | `swipe_next` / 集数轮询 / 结束 CTA | 顶部返回 → 「确定要离开吗」→ 点「狠心离开」 |
| `Novel` | 任务中心「看小说领金币 → 领福利」 | `open_book` / `turn_page` / `coin_state` | 阅读页返回 → 频道 → 任务中心；有退出确认时点确认 |
| `Search` | 任务中心「搜索赚金币 → 去搜索」 | `tap_search` / `browse_until_done`（放大镜倒计时） | 结果页返回 → 入口页返回（键盘先收）→ 任务中心 |
| `Other` | — | 无 | 返回键直到 `TaskCenter`，失败重启 |

统一原则：

- **退出永远由模块自己定义**，上层只调 `nav.leave()`，不再出现任务内写返回键/重启。
- 退出后必须用 `Recognizer` 确认目标模块（`TASK_CENTER`）出现，而不是「按完就当成功」。
- 「点 X」相关逻辑统一收进 `CloseButtonOverlay`（见下），模块只声明它属于哪类页面。
- 直播 / 广告视频流共用 `PhotoDetailActivity`，但退出策略不同：靠识别结果分流，
  不再靠任务里的 `is_live_form()` 特判。

---

## 6. 叠加控件（Overlay）

```python
class BaseOverlay(ABC):
    key: str
    applies_to: tuple[ModuleId, ...]     # 出现在哪些模块上（仅用于校验/文档）
    def detect(self, screen: Screen) -> OverlayMatch | None: ...
    def dismiss(self, nav) -> bool: ...
```

| 控件 key | 识别证据 | 语义 / 驱动方式 | 现有代码来源 |
|---|---|---|---|
| `countdown` | `rid=…/video_countdown` | `wait_claimed()`：轮询「已成功领取」 | `AdPage.wait_countdown/wait_claimed` |
| `progress_ring` | `tk_uge_red_packet` / `icon_container` + 计数 | `bounds()` + `measure_arc()` 采样 | `WatchFeed.progress`、`AdVideoPage.progress` |
| `close_button` | **候选链**：`close_view` → `live_close` → desc/text 含 close/关闭 → 右上角匿名图标 | `dismiss()` 点最可信候选 | `close_popup` / `find_live_close` / `find_surprise_close` / `_find_close_button`（4 套合并） |
| `reward_modal` | `开宝箱奖励已到账`、`继续赚钱`、`再看1个` | `dismiss()` / `continue()` | `ChestPage.close_reward`、`vision.find_modal_continue`、`close_popup` |
| `chest` | `text` 以 `点击领` 开头且可点击 | `find()` / `tap()` | `ChestPage.find_claim` |
| `daily_task_entry` | 任务标题规则（`spec.TASK_TITLE_RULES`）+ 同垂直重叠的行描述/按钮 | `find_rows_by_rule()` / `find(title)` | `TaskCenter.find_task_row`、`DailyTaskEntryOverlay` |
| `comment_panel` | `editor` / `发条有爱评论~` / `发送` | `open/send/close` | `VideoInteractor` |
| `surprise_close` | 文案「广告」的最小可点击容器 | `dismiss()` | `find_surprise_close/close_surprise_ad` |

**`close_button` 是本次合并的重点**：现在四份代码各找各的 X，
合并后是一个按可信度排序的候选链，所有模块共用：

```python
def find_candidates(screen) -> list[CloseCandidate]:
    # 1) desc == close_view            score 100
    # 2) rid in AD_LIVE_CLOSE_RIDS     score 90
    # 3) desc/text 含 close/关闭        score 70
    # 4) 「广告」胶囊的最小可点击容器     score 60（仅活动页）
    # 5) 右上角匿名 Image、30~150px      score 30（兜底）
```

这样「直播广告右上角 X」「惊喜活动胶囊」「宝箱弹窗 X」「再看1个」都走同一入口，
只是候选链顺序不同（模块可通过参数启用/禁用某几档）。

---

## 7. 任务组合模型

### 7.1 新的 TaskContext

```python
@dataclass
class TaskContext:
    device: Device
    nav: Navigator       # 识别 + 退出 + 重启 + 页面门面
    center: TaskCenter   # 任务中心便捷方法（默认取 nav.center）

# 随机互动仍在 VideoTaskBase 中懒加载：点赞/评论/收藏概率是任务级参数
```

页面对象（`StartPage/WatchFeed/AdPage/ChestPage/AdVideoPage`）已全部下沉：
任务只通过 `ctx.center`、`ctx.nav.view(ModuleId)`、`ctx.nav.overlay(key)` 取能力，
不再直接 `dump()`、判断 Activity 或按返回键。

### 7.2 组合式任务

```python
class WatchAdTask(BaseTask):
    name = "看广告得金币"

    def run(self, ctx):
        for round_no in ...:
            ctx.center.open_daily_task(config.AD_TASK_TITLE)

            match = ctx.nav.wait_module(
                ModuleId.AD_VIDEO, ModuleId.LIVE, ModuleId.SURPRISE_ACTIVITY,
                timeout=config.AD_ENTER_TIMEOUT)

            if match is None:
                ... # 未进入广告页：leave + 计数
                continue

            # 识别到什么模块，就调用什么策略
            if match.module is ModuleId.AD_VIDEO:
                claimed = ctx.nav.overlay("countdown").wait_claimed()
            elif match.module is ModuleId.LIVE:
                ctx.nav.overlay("close_button").dismiss(after_wait=config.AD_LIVE_WAIT)
            elif match.module is ModuleId.SURPRISE_ACTIVITY:
                ctx.nav.overlay("close_button").dismiss()

            ctx.nav.leave(ModuleId.TASK_CENTER)   # 内部按当前模块分发
            ...
```

现有五个任务的映射：

| 任务 | 入口 | 接受模块 | 驱动控件 | 结束条件（不变） |
|---|---|---|---|---|
| `watch-video` | 底部「首页」标签 | `VIDEO_FEED` | `progress_ring`（红包）、`interact` | 连续 5 个无产出 |
| `watch-ad` | 日常任务行 | `AD_VIDEO` / `LIVE` / `SURPRISE_ACTIVITY` | `countdown` / `close_button` | 入口消失 / 连续 5 次无效 |
| `watch-ad-video` | 「刷广告视频赚金币」行 | `AD_VIDEO_FEED`(legacy) | `progress_ring`（广告）+ 计数、`interact` | `X/Y` 达标 / 连续 5 个无进度 |
| `watch-continuous-ad` | 「连续刷广告得金币」行 | `AD_VIDEO_FEED`(feed) | `countdown` / `close_button` | 上滑无下一条 / 连续 3 条未完成 |
| `claim-chest` | 任务中心宝箱挂件 | `TASK_CENTER` | `chest` + `reward_modal` | 领取一次并关弹窗 |

任务代码量预期：`watch_ad.py` 从 332 行降到 ~120 行，识别与退出全部下沉。

---

## 8. 目录结构与接口

```
coinpilot/
  screen.py                 # 新增：Screen / Node / 统一解析
  timing.py                 # 新增：wait_until / pause（统一轮询与随机等待）
  sampler.py                # 新增：FeedSampler（进度环采样判定）
  recognizer.py             # 新增：Recognizer / ModuleMatch / ModuleId
  navigator.py              # Navigator（识别/退出/重启 + 页面门面装配）
  modules/
    __init__.py             # 注册表 + 页面门面导出
    base.py                 # BaseModule + leave_step
    task_center.py          # TaskCenterModule + TaskCenter 门面
    video_feed.py           # VideoFeedModule + VideoFeedView
    ad_video.py             # AdVideoModule + AdVideoView
    ad_video_feed.py        # AdVideoFeedModule + AdVideoFeedView/FeedState
    live.py
    surprise_activity.py
    activity_page.py
    short_drama.py
    novel.py                # 小说频道 / 阅读页
    other.py
  overlays/
    __init__.py             # OverlayRegistry
    base.py
    countdown.py
    progress_ring.py
    close_button.py         # 合并 5 套关闭逻辑
    reward_modal.py
    chest.py
    daily_task_entry.py
  tasks/                    # 只保留业务组合（device + nav + center）
  device.py                 # 增加 snapshot()
  vision.py                 # 不变
```

对外关键接口（稳定契约）：

```python
nav.identify(image=False) -> ModuleMatch
nav.wait_module(*ModuleId, timeout=15.0) -> ModuleMatch | None
nav.ensure(target=ModuleId.TASK_CENTER) -> bool
nav.leave(target=ModuleId.TASK_CENTER) -> bool
nav.restart(target=ModuleId.TASK_CENTER) -> bool
nav.overlay(key) -> BaseOverlay
nav.view(ModuleId) -> 页面门面
nav.center -> TaskCenter

wait_until(cond, timeout, interval=0.5, desc="") -> bool
pause(min_seconds, max_seconds) -> None
FeedSampler.sample(p0, probe, on_tick=None) -> SampleResult
```

---

## 9. 迁移步骤（行为不变，可逐步验收）

### Phase 0：基础设施（不改任务行为）
1. 新增 `screen.py`：把 `pages._iter_nodes` 与 `device._attr/_node_tags` 合并成一套解析；
   `Device.snapshot()`。
2. 新增 `timing.py`：`wait_until` / `poll` / `pause`，把 17 处 `deadline` 轮询和
   7 处 `random.uniform + sleep` 收敛到同一实现（参数原样传入，节奏不变）。
   设备连接内部保留 2 处；页面导航部分已随 Phase 2 的 `Navigator` 收敛为 1 处。
3. 新增 `sampler.py`：`FeedSampler`，把 `watch_video.run` 与 `watch_ad_video.run`
   里的 Δ 判定、进度重置、安全阀、连续无产出抽成一份，两个任务先接上（行为等价）。
4. 新增 `recognizer.py` + `modules/base.py` + `ModuleId`，**只做识别**，不接任务。
5. 新增 CLI `--inspect`：打印当前 `ModuleMatch`（模块、得分、证据、叠加控件）。
   - 验收：在任务中心、视频流、普通广告、直播广告、惊喜活动、广告视频流各抓一次，
     识别结果与人工判断一致；转场时返回 `OTHER` 而不是错误模块；
     全部任务回归日志与重构前一致。

### Phase 1：识别接管现有页面判断
1. `pages.py` 各类的 `is_visible/is_live_form/is_surprise_form/in_activity/is_task_center`
   改为委托 `nav.identify()`。
2. 保留旧方法签名，内部改实现，任务代码零改动。
   - 验收：全部任务全量回归，日志与重构前一致；`--inspect` 结果稳定。

### Phase 2：统一退出与关闭（已完成）
1. 新增 `navigator.py`，按模块实现 `leave_step()`；`restart(target)` 统一
   「重启后恢复到哪个模块」，替换 `StartPage.restart` / `_restart_recover` /
   `_recover_widget` 三处各自编排。
2. 新增 `overlays/close_button.py`，把 5 套「找 X」合并成候选链：
   `close_popup`、`find_live_close`、`find_surprise_close`、`_find_close_button`、
   `_dismiss_blocking_popup` 的调用点全部改为 `overlay.dismiss()`。
3. 把 `_leave_ad`、`_back_on_task_center`、`_restart_recover` 的调用点改为 `nav.leave()`；
   任务层不再出现 `press_back()`。
4. 删除 `pages.py` 中重复的关闭/退出实现。
   - 验收：看视频、看广告（含直播/惊喜页）、广告视频流、宝箱四条路径都能回到任务中心；
     断网/无线抖动时重启兜底仍生效；`grep "press_back()" coinpilot` 只剩
     `modules/*.leave_step` 与评论面板关闭。

落地结果（2026-11-23 真机回归）：

| 新增/修改 | 说明 |
|---|---|
| `navigator.py` | `identify / wait_module / at / ensure / leave / restart`；`_navigate` 每轮「弹窗优先 → 识别 → 模块 `leave_step`」 |
| `overlays/close_button.py` | 6 档候选链：`close_view` → `video_close_icon` → `live_close` → 含 close/关闭 → 「广告\|✕」胶囊 → 右上角匿名图标 |
| `overlays/reward_modal.py` | 宝箱奖励弹窗统一由 Navigator 前置关闭，`StartPage` 不再特判 |
| `overlays/daily_task_entry.py` | 「标题 + 同排按钮」配对从 `StartPage` 下沉 |
| `modules/*.leave_step` | 每个模块只实现一步退出；直播只点 X、任务中心不退出、视频流点「去赚钱」 |
| `StartPage` | 删除 `_navigate_to_start`，`ensure/restart` 委托 Navigator；保留视觉起点判定 |
| 任务层 | `watch_ad` 删除 `_back_on_task_center`；`watch_video`/`watch_continuous_ad` 不再直接按返回 |

验收数据：`grep -rn "press_back()" coinpilot/tasks coinpilot/pages.py` 为 0；
`deadline = time.time()` 只剩设备连接 2 处 + `Navigator._navigate` 1 处；
任务层 `random.uniform` 为 0；关闭候选链只有 `overlays/close_button.py` 一份。

### Phase 3：任务组合化（已完成）
1. 重写 `TaskContext` 为 `device + nav + center`（随机互动仍在 `VideoTaskBase`，
   因为点赞/评论/收藏概率是任务级参数）。
2. 全部任务改为「入口 + 期望模块 + 控件 + 结束条件」；任务只通过
   `ctx.center` / `ctx.nav.view(ModuleId)` / `ctx.nav.overlay(key)` 取能力。
3. `pages.py` 拆分：页面能力进 `modules/`，控件进 `overlays/`，文件已删除。
   - 验收：命令行参数与输出保持兼容；`--max-*` 调试开关语义不变。

落地结果（2026-11-23 真机回归）：

| 原 `pages.py` | 新位置 |
|---|---|
| `StartPage` | `modules/task_center.py` → `TaskCenter`（识别仍是 `TaskCenterModule`） |
| `WatchFeed` / `is_feed_visible` | `modules/video_feed.py` → `VideoFeedView`（识别改用 `Recognizer`） |
| `AdPage` | `modules/ad_video.py` → `AdVideoView`（倒计时/关闭改用 overlay） |
| `AdVideoPage` / `FeedState` | `modules/ad_video_feed.py` → `AdVideoFeedView` / `FeedState` |
| `ChestPage` | `overlays/chest.py` → `ChestOverlay` |
| `AdPage.wait_countdown/wait_claimed` | `overlays/countdown.py` → `CountdownOverlay` |
| `WatchFeed.progress` | `overlays/progress_ring.py` → `ProgressRingOverlay` |

`Navigator` 现在直接装配门面：`nav.center`、`nav.view(TASK_CENTER / VIDEO_FEED /
AD_VIDEO / AD_VIDEO_FEED)`、`nav.overlay(key)`。任务层不再 import 任何页面对象，
也不再出现 Activity 判断或 `dump()` 解析。

### Phase 4：新模块接入
1. 标定短剧播放器：Activity、选集/标题/进度控件、返回行为。
2. 实现 `ShortDramaModule`，注册即可；任务侧无需改识别代码。
3. 通用 H5 活动页先由 `ActivityPage` + `close_button` 兜底。

每个 Phase 单独提交，保留旧实现直到 Phase 3 完成，便于二分回退。

---

## 10. 风险与验证

| 风险 | 处理 |
|---|---|
| 共享 Activity 导致误判 | 识别只认「Activity + 唯一锚点」组合；`--inspect` 把证据打出来 |
| 视觉阈值换机型失效 | `vision.py` 不动；视觉只作为 `progress_ring` / 起点按钮的附加证据 |
| 每帧多次 dump 变慢 | `Screen` 单帧 + `RECOGNIZE_TTL` 缓存；截图懒加载 |
| 直播返回键不可靠 | `Live.leave()` 明确走「点 X → 失败重启」，不依赖返回键 |
| 转场瞬间识别为空 | `wait_module` 轮询；`detect` 永不抛异常；低分 → `OTHER` → 等待 |
| 宝箱遮罩影响起点识别 | `reward_modal` 作为前置层，在 `ensure()` 里先关弹窗再找锚点 |
| 重构改变节奏/成功率 | 采样间隔、epsilon、概率参数保持原值；先 Phase 0/1 只读验证 |

建议补两类测试（当前项目没有测试）：

1. **纯函数测试**：用保存下来的 `ui.xml` 断言 `Recognizer` 返回的 `ModuleId`；
   覆盖直播 vs 广告视频流、普通广告 vs 惊喜活动、任务中心 vs 其他。
2. **快照回归**：`--dump-ui` 产物作为 fixture，跑识别器，避免改锚点后静默回归。

调试入口：

```bash
python main.py --inspect          # 打印当前模块、得分、证据、叠加控件
python main.py --inspect --watch  # 每 2s 打印一次，用于手动切页面观察识别
python main.py --dump-ui debug/   # 保留现有截图 + 控件树导出
```

---

## 11. 接入新模块的固定步骤

以短剧为例：

1. 真机进入短剧页，`python main.py --dump-ui debug/short_drama/`；
2. 记录 Activity、唯一控件（标题/选集/进度/返回按钮）、退出行为；
3. 在 `modules/short_drama.py` 实现 `detect()`（返回证据与得分）+ `leave_step()`；
4. 若退出依赖某个新按钮，在 `overlays/` 新增控件或在 `close_button` 候选链加一档；
5. 在 `modules/__init__.py` 注册；
6. `--inspect` 验证识别，跑一次「进入 → 识别 → 退出」冒烟；
7. 需要时再写组合任务，**不改其它模块和已有任务**。

这样「视频 / 广告 / 直播 / 短剧 / 其他页面」都是同一个插槽里的模块，
任务只声明组合关系，新增页面类型不再影响已有逻辑。

---

## 12. 调用业务流

### 12.1 装配：谁把谁传进去

```python
# cli.py
device = Device(serial)
nav    = Navigator(device)     # 内部装配 overlays / recognizer / modules / views / center

ctx = TaskContext(device=device, nav=nav, center=nav.center)
TaskRunner(ctx, tasks).run()
```

任务按需取能力：`ctx.center`（任务中心）、`ctx.nav.view(ModuleId)`（页面门面）、
`ctx.nav.overlay(key)`（倒计时/关闭/宝箱…）。随机互动仍在 `VideoTaskBase` 里懒加载。

依赖方向固定为单向：

```
task → ctx(nav / center) → navigator → recognizer → screen → device
                              └──→ modules / overlays
```

任务**不允许**直接调 `device.dump()`、`device.press_back()` 或判断 Activity；
这些都收进 Navigator、模块与控件，保证「怎么退」「怎么找」只有一份实现。

### 12.2 Runner 生命周期

```python
TaskRunner.run(ctx):
    nav.ensure(ModuleId.TASK_CENTER)          # 先保证在起点
    for task in tasks:
        if not task.can_start(ctx):  continue # 只读检查
        if not task.start(ctx):      nav.ensure(TASK_CENTER); continue
        try:
            task.run(ctx)                     # 结束条件满足后 return
        except Exception:
            log.exception(...)                # 失败隔离
        finally:
            task.finish(ctx)                  # 默认 nav.ensure(TASK_CENTER)
```

与现在一致：开始条件无副作用、结束条件由 `run()` 自己 `return`、`finish()` 必回起点。

### 12.3 Navigator 的识别/分发（所有流程的公共内核）

```python
class Navigator:
    def identify(self, image=False) -> ModuleMatch:
        return self.recognizer.identify(image=image)

    def wait_module(self, *ids, timeout=15.0) -> ModuleMatch | None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            match = self.identify()
            if match.module in ids:
                return match
            time.sleep(0.5)
        return None

    def ensure(self, target=TASK_CENTER, timeout=..., restarts=...) -> bool:
        for _ in range(restarts + 1):
            if self._navigate(target, timeout):
                return True
            self.restart()                    # force-stop → launch
        return False

    def _navigate(self, target, timeout) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            match = self.identify()           # ① 识别
            if match.module is target:
                return True
            if self.overlays.handle_blocking(self):   # ② 弹窗优先
                continue
            self.modules[match.module].leave_step(self)  # ③ 按模块分发
            time.sleep(0.5)
        return False

    def leave(self, target=TASK_CENTER) -> bool:
        return self._navigate(target, timeout=LEAVE_TIMEOUT)
```

每个模块只实现**一步**退出动作，真正「识别到什么模块 → 调什么策略」就在 `_navigate` 的第 ③ 行：

| 识别结果 | `leave_step()` 做什么 |
|---|---|
| `TASK_CENTER` | 关闭残留的宝箱/奖励弹窗 |
| `VIDEO_FEED` | 有点底部「去赚钱」就点，否则返回键 |
| `AD_VIDEO` | 有右上角 X/`close_view` 就点，否则返回键 |
| `LIVE` | 只找右上角 X 点击（返回键不可靠） |
| `AD_VIDEO_FEED` | 返回键 |
| `SURPRISE_ACTIVITY` | 点「广告 \| ✕」→ `close_view` |
| `ACTIVITY_PAGE` / `OTHER` | 返回键 |

「多步才退得出去」由 `_navigate` 循环解决；「退到一半卡死」由 `ensure()` 重启兜底。
任务里不再出现 `press_back + 等 + 判断 + 再返回 + 重启` 这类代码。

### 12.4 看广告得金币：完整时序

```python
class WatchAdTask(BaseTask):
    def can_start(self, ctx):
        return (ctx.nav.ensure(TASK_CENTER)
                and ctx.overlay("daily_task_entry").find(AD_TASK_TITLE) is not None)

    def start(self, ctx):
        for attempt in range(1, self.max_failures + 1):
            if ctx.nav.identify().module in AD_MODULES:      # 已在广告页
                return True
            ctx.center.open_daily_task(AD_TASK_TITLE)        # ensure + 找行 + 点领福利
            if ctx.nav.wait_module(*AD_MODULES, timeout=AD_ENTER_TIMEOUT):
                return True
            ctx.nav.leave(TASK_CENTER)
        return False

    def run(self, ctx):
        while True:
            match = ctx.nav.wait_module(*AD_MODULES, timeout=AD_ENTER_TIMEOUT)
            if match is None:
                invalid = self._on_invalid(ctx, invalid);  continue
            invalid = AD_HANDLERS[match.module](ctx, match)  # 识别→策略
            if not ctx.nav.leave(TASK_CENTER):
                return
            if ctx.overlay("daily_task_entry").find(AD_TASK_TITLE) is None:
                return                                       # 入口消失
            ...
```

模块 → 消费策略表：

```python
AD_MODULES = (ModuleId.AD_VIDEO, ModuleId.LIVE, ModuleId.SURPRISE_ACTIVITY)

def _consume_ad_video(ctx, match, invalid):
    claimed = ctx.overlay("countdown").wait_claimed()        # 5s 轮询「已成功领取」
    if claimed:
        sleep(random.uniform(AD_BACK_DELAY_MIN, AD_BACK_DELAY_MAX))
    return 0 if claimed else invalid + 1

def _consume_live(ctx, match, invalid):
    ctx.overlay("close_button").dismiss(after_wait=AD_LIVE_WAIT)  # 等 30s 再找 X
    return 0

def _consume_surprise(ctx, match, invalid):
    ctx.overlay("close_button").dismiss()                    # 广告|✕ → close_view
    return invalid + 1

AD_HANDLERS = {
    ModuleId.AD_VIDEO: _consume_ad_video,
    ModuleId.LIVE: _consume_live,
    ModuleId.SURPRISE_ACTIVITY: _consume_surprise,
}
```

一次「点领福利 → 关闭 → 回任务中心」的调用栈：

```
WatchAdTask.run
└─ TaskCenter.open_daily_task("看广告得金币")
   ├─ Navigator.ensure(TASK_CENTER)                  # 识别 → 分发 leave_step
   ├─ overlay("daily_task_entry").find(title)        # 标题 + 领福利 垂直配对
   └─ device.click_bounds(bounds)                    # 随机点
└─ Navigator.wait_module(AD_VIDEO, LIVE, SURPRISE)
   └─ recognizer.identify()                          # Screen.capture 一次
      ├─ AdVideoModule.detect     → video_countdown
      ├─ LiveModule.detect        → live_close / live_audience_plugin
      ├─ SurpriseModule.detect    → 完成全部任务可得
      └─ overlays.detect          → {countdown, close_button, ...}
└─ AD_HANDLERS[match.module](ctx, match)             # 识别结果直接决定策略
   ├─ AD_VIDEO → CountdownOverlay.wait_claimed()
   └─ LIVE     → CloseButtonOverlay.dismiss(after_wait=30)
└─ Navigator.leave(TASK_CENTER)
   ├─ identify() → 当前模块
   ├─ modules[module].leave_step(nav)                # 返回 / 点 X / 点胶囊
   └─ 循环直到 identify() == TASK_CENTER，超时 restart()
```

关键点：**任务里没有一处 `if "AwardVideoPlayActivity" ...` 或 `if 直播 ...`**，
页面差异全部由「识别结果 + 策略表」表达；新增一种广告形态只是多一个模块和一行表项。

### 12.5 看视频任务

```
can_start:
  feed.is_visible()                         # 已在视频流
  feed.home_tab_bounds()                    # 或底部有可点击的「首页」标签

start:
  feed.enter_from_home_tab()                # 点底部「首页」→ 等 VIDEO_FEED
    └─ 进入后 progress_ring 未渲染 → nav.restart(VIDEO_FEED) 重进，最多 RECOVER_ATTEMPTS 次

run（每个视频）:
  overlay("progress_ring").bounds()          # tk_uge_red_packet，无则用标定兜底
  overlay("progress_ring").wait_growth(...)  # 5s 采样，Δ < epsilon 判定无产出
  interactor.interact_if_needed()            # 点赞/收藏/评论
  无产出 → ctx.device.swipe_up()（模块 Swipeable.swipe_next）
  连续 MAX_DEAD_VIDEOS 个无产出 → return

finish:
  nav.ensure(TASK_CENTER)                    # VideoFeed.leave: 点「去赚钱」→ 返回键
```

### 12.6 刷广告视频赚金币

```
can_start: nav.ensure(TASK_CENTER) && center.find_daily_entry(AD_VIDEO_TASK_TITLE)
start:     center.open_daily_task(title) → nav.wait_module(AD_VIDEO_FEED)
run:
  overlay("progress_ring").state()           # icon_container + X/Y 计数
  done >= total → return
  每 5s 测 Δ；Δ < epsilon → AdVideoFeed.swipe_next()
  interactor.interact_if_needed()
  连续 N 个无进度 → return
finish: nav.ensure(TASK_CENTER)
```

### 12.7 领取宝箱

```
can_start: nav.ensure(TASK_CENTER) && overlay("chest").find() is not None
start:     overlay("chest").tap() → overlay("reward_modal").wait("开宝箱奖励已到账")
run:       overlay("reward_modal").dismiss()      # 点右上角 X，不用返回键
finish:    如有残留弹窗先 dismiss → nav.ensure(TASK_CENTER)
```

### 12.8 异常与兜底边界

| 层 | 允许做的事 | 不允许 |
|---|---|---|
| Task | 业务判定、轮次计数、调用控件/模块 | 直接 dump、按返回键、判断 Activity |
| Navigator | 识别、循环退出、重启兜底、等待目标模块 | 业务结束条件 |
| Module | `detect`（只读）、`leave_step`（一步退出）、`swipe_next` | 发起任务、写金币判定 |
| Overlay | `detect`（只读）、`wait`、`dismiss`、`tap` | 决定任务是否结束 |
| Recognizer | 单帧打分、返回证据 | 操作设备 |
| Device | 原子操作、断线重连 | 任何快手业务语义 |

异常策略：

- `Module.detect` / `Overlay.detect` **永不抛异常**，转场/空 dump 返回 `None`；
- 单步退出失败只返回 `False`，由 `Navigator._navigate` 继续尝试；
- 整个目标超时 → `Navigator.ensure` 的 `restart()` 兜底；
- 任务异常 → Runner `log.exception` + `finish()`，继续下一个任务。

### 12.9 调试视角的调用链

```bash
python main.py --inspect
# 输出示例：
# module=ad_video  score=75  activity=AwardVideoPlayActivity
# signals=['rid:video_countdown', 'text:24s后可领取327金币']
# overlays=[countdown, close_button]
```

`--inspect` 走的就是运行时同一条链路：
`Screen.capture → Recognizer.identify → modules[].detect + overlays.detect`，
所以调试时看到的结果与任务实际分发完全一致，不会出现「调试一套、运行另一套」。

---

## 13. 基础能力封装盘点（补齐清单）

> 结论：**设备原子操作与随机互动已经封装得较好；缺的是「页面识别、退出/关闭、
> 采样/轮询」三类公共件。** 本节是 Phase 0 / Phase 2 的任务来源。
> 盘点基于当前代码（`pages.py` 767 行、`watch_ad.py` 332 行）。

### 13.1 已封装，保留复用

| 能力 | 位置 | 说明 |
|---|---|---|
| 设备原子操作 | [device.py](../../coinpilot/device.py) | 截图、dump、点击、滑动、返回、输入、前后台、启动、断线重连 |
| 点击/滑动随机化 | `jittered_point` / `click_bounds` / `swipe_up` | 控件内随机点、随机轨迹与时长 |
| 视觉识别 | [vision.py](../../coinpilot/apps/kuaishou/vision.py) | 起点按钮、继续赚钱、进度环三个纯函数 |
| 随机互动 | [interact.py](../../coinpilot/apps/kuaishou/interact.py) + [tasks/base.py](../../coinpilot/apps/kuaishou/tasks/base.py) | 点赞/收藏/评论、评论面板、概率组合、异常忽略 |
| 进程重启 | [device.py:383](../../coinpilot/device.py#L383) `restart_app` | 只负责「杀进程 + 启动」 |
| 页面级读取 | `countdown_text` / `ring_bounds` / `find_claim` / `state` | 单一用途的读取能力，后续并入控件 |

这些不重写，只搬家：设备层保留；互动层保留，评论面板在 Phase 3 可选下沉为 overlay。

### 13.2 半封装，需要收敛

| 问题 | 现状 | 收敛到 |
|---|---|---|
| 重启目标不统一 | `StartPage.restart` 回起点；`WatchVideoTask._recover_widget` 重启后还要 `enter_watch_task`；`WatchAdTask._restart_recover` 只回任务中心 | `Navigator.restart(target)` |
| 页面识别分散 | 7 处各自 dump：`is_feed_visible`、`is_task_center`、`WatchFeed.is_visible`、`AdPage.is_visible`、`is_live_form`、`is_surprise_form`、`AdVideoPage.in_activity` | `Recognizer.identify()` |
| 轮询重复 | **17 处**手写 `deadline = time.time() + timeout` | `timing.wait_until()` |
| 节点解析两套 | `pages._iter_nodes` 与 `device._attr/_node_tags` | `screen.Screen` |
| 滑动后校验重复 | `watch_video._swipe_next` 与 `watch_ad_video._swipe_next` 两份近似实现 | `Swipeable.swipe_next()` |

### 13.3 未封装，需要新增

| 能力 | 现状散落点 | 新增件 |
|---|---|---|
| 关闭页面 | `close_popup`、`find_live_close`+`wait_live_ad`、`find_surprise_close`+`close_surprise_ad`、`_find_close_button`+`close_reward`、`_dismiss_blocking_popup` | `CloseButtonOverlay` 候选链 |
| 退出编排 | `watch_ad._leave_ad` / `_back_on_task_center` / `_restart_recover`；任务层 6 处直接 `press_back` | `Module.leave_step` + `Navigator._navigate` |
| 进度采样判定 | `watch_video.run` 与 `watch_ad_video.run` 的 Δ/重置/安全阀/连续无产出 | `FeedSampler` |
| 日常任务入口 | 各任务分别按标题/按钮文案查找 | `TaskCenter.find_task_row` + `spec.TASK_TITLE_RULES`（滚动次数作为参数） |
| 随机节奏 | 7 处 `random.uniform + sleep` 写在任务里 | `timing.pause()` |
| 弹窗前置层 | 各页面自己判断 `close_view` / 宝箱弹窗，`ensure()` 里特判 | `RewardModalOverlay` + `Navigator` 前置处理 |

### 13.4 补齐后的基础件与替代关系

| 基础件 | 位置 | 替代 | 验收信号 |
|---|---|---|---|
| `Screen` / `Node` | `screen.py` | `pages._iter_nodes`、`device._attr/_node_tags` | 全项目只有一处控件树解析 |
| `wait_until` / `poll` | `timing.py` | 17 处 deadline 循环 | 除 `timing.py` 外 ≤ 4，且都在连接/导航内部 |
| `pause` | `timing.py` | 7 处 `random.uniform + sleep` | 任务层不再直接 `random.uniform` |
| `FeedSampler` | `sampler.py` | 两份视频采样循环 | 两个视频任务共用同一个采样器 |
| `Navigator.restart(target)` | `navigator.py` | `StartPage.restart`、`_restart_recover`、`_recover_widget` | 恢复目标由参数表达 |
| `CloseButtonOverlay` | `overlays/close_button.py` | 5 套「找 X」 | 全项目只有一个关闭候选链 |
| `DailyTaskEntryOverlay` | `overlays/daily_task_entry.py` | 旧标题+按钮配对入口 | 入口查找 + 滚动策略单一入口（`TaskCenter.find_task_row`） |
| `RewardModalOverlay` | `overlays/reward_modal.py` | `_dismiss_blocking_popup` + 弹窗判断 | `ensure()` 不再特判宝箱 |
| `Swipeable.swipe_next()` | `modules/base.py` | 两份 `_swipe_next` | 视频类模块共用 |

`FeedSampler` 接口（两个任务的差异用回调表达，不再复制循环）：

```python
@dataclass
class SampleResult:
    productive: bool
    reason: str            # growth / stalled / reset / timeout / no_ring / left_page
    last_angle: int | None

class FeedSampler:
    def watch_one(self, *,
                  should_stop=None,   # 例如 done >= total
                  still_here=None) -> SampleResult:
        ...
```

### 13.5 可执行的验收口径

迁移完成后用这几条 grep 验收，避免「重构了但重复又长回来」：

```bash
# 轮询只剩统一入口（timing.py 自身除外）
grep -rn "deadline = time.time()" coinpilot --include=*.py \
  | grep -v timing.py | wc -l                            # 期望 <= 4
# Phase 2 后只剩 3 处：设备连接 2 处 + Navigator._navigate 1 处。

# 任务层不再直接退出页面
grep -rn "press_back()" coinpilot/tasks coinpilot/pages.py       # 期望 0（评论面板除外）

# 任务层不再直接等待
grep -rn "random.uniform" coinpilot/tasks                     # 期望 0

# 关闭按钮只有一份实现
grep -rn "def .*close.*" coinpilot | grep -v overlays         # 期望只剩业务命名

# 控件树解析只有一份
grep -rn "for m in re.finditer(r\"<node" coinpilot           # 期望 1
```

### 13.6 对现有行为的影响

- Phase 0 的 `wait_until` / `poll` / `pause` / `FeedSampler` 只做**等价替换**，
  超时、间隔、epsilon、安全阀全部沿用原参数，日志文案保持可对比；
- `Navigator.restart(target)` 只是把三处「重启后去哪」显式化，默认仍是任务中心；
- 互动层保持原样，`--like-prob` / `--favorite-prob` / `--comment-prob` / `--no-interact`
  语义不变；
- 命令行参数、任务键、中文别名、输出格式均不变，`--inspect` 为新增调试入口。

---

## 14. 真机实测更新（2026-11-23，PCT-AL10 1080×2310）

> 本节记录第一次真机调试与方案不一致的地方。代码已按实测调整。

### 14.1 任务中心入口（实测）

| 任务 | 行标题 | 按钮 | 状态 |
|---|---|---|---|
| 看视频 | 底部「首页」标签 | （无按钮，直接进入视频流） | 可用 |
| 看广告得金币 | `看广告得金币` | `领福利` | 可用 |
| 刷广告视频赚金币 | `刷广告视频赚金币` | `领福利` | 独立任务；本次账号的任务中心未展示该行，入口缺失时正确跳过 |
| 连续刷广告得金币 | `连续刷广告得金币` | `领金币` | 独立任务，可用 |
| 领取宝箱 | — | 宝箱 `点击领36` / `05:41 领36` | 倒计时中正确跳过 |

入口条件调整：

- `can_start` 不再 `ensure()`/重启，只检查「是否在任务中心 + 精确入口存在」；
- 找不到入口直接返回 False，由 runner 记录「开始条件不满足，跳过」；
- `watch-ad-video` 只认「刷广告视频赚金币 + 领福利」，只接受 legacy 形态；
- `watch-continuous-ad` 只认「连续刷广告得金币 + 领金币」，只接受 feed 形态；
- 两者互不回退：哪个入口不存在就跳过哪个，不互相替代；
- `watch-ad` 仍保留 `find_task_row("watch-ad", scrolls=3)` 的滚动查找（日常任务可能在折叠区）。

### 14.2 新广告视频页（连续刷广告得金币）

旧文档里的「X/50 进度环」已不是当前形态。实测页面：

| 项 | 实测值 |
|---|---|
| Activity | `com.yxcorp.gifshow.detail.PhotoDetailActivity` |
| 页面锚点 | `commercial_neo:id/award_video_root_view`、`…/award_video_player_container` |
| 倒计时 | 文案拆成多个 TextView：「观看」「23」「秒后 可得」「19金币」 |
| 识别方式 | 拼接所有 text 后正则 `观看\s*(\d+)\s*秒后\s*可得\s*(\d+)\s*金币` |
| 完成提示 | `+19金币`、`恭喜～金币已到手`（约 2 秒） |
| 继续提示 | `继续上滑得更多金币`（上滑后自动播放下一集广告） |
| 关闭按钮 | `commercial_neo:id/video_close_icon`（左上角 48,165–120,237） |
| 关闭流程 | 点关闭 → 弹「别走！上滑1个」→ 点其 `close_view` → **连广告页一起退出回任务中心** |
| 注意 | 领取 toast 期间整个顶栏消失约 2 秒，关闭按钮也会消失，需等待后再判定 |

代码落点：

- `AdVideoFeedModule` 增加新形态识别（得分 86），旧 X/50 形态保留兜底；
- `AdVideoPage.feed_state()` 一次 dump 解析倒计时/领取/继续/结束；
- 退出流程已从 `AdVideoPage.close_feed()` 搬到 `AdVideoFeedModule.leave_step()`
  （Phase 2）：先等 `video_close_icon`（`AD_VIDEO_FEED_CLOSE_WAIT`），
  再轮询挽留框的 `close_view`，找不到才按返回；
- `WatchContinuousAdTask._wait_settled()` 在领取 toast 后、上滑前等页面恢复
  （出现「继续上滑」或新倒计时），否则滑动会被 toast 动画吞掉；
- 新增独立任务 `WatchContinuousAdTask`（`watch-continuous-ad`）负责新流程；
  `WatchAdVideoTask`（`watch-ad-video`）只负责旧 X/50 流程，两者入口互不回退；
- 单次运行硬上限 `AD_VIDEO_FEED_SAFETY_MAX=50`，连续未完成 3 条结束任务。

### 14.3 真机验证结果

| 场景 | 命令 | 结果 |
|---|---|---|
| 识别任务中心 | `--inspect` | `task_center score=60`，`chest` + `daily_task_entry` |
| 识别新广告页 | `--inspect` | `ad_video_feed score=86`，`countdown` + `close_button` |
| 旧广告视频任务缺入口 | `--tasks watch-ad-video` | 任务中心未展示该行 → 正确跳过，不执行 |
| 连续 2 条广告 | `--tasks watch-continuous-ad --max-ad-videos 2` | 上滑下一条、再看倒计时、领取、关闭回任务中心 |
| 看广告得金币 | `--tasks watch-ad --max-ads 1` | 倒计时 → 已成功领取 → 返回 + 关 `close_view` |
| 看视频 | `--tasks watch-video --max-videos 1` | 进度环 110°→135°，Δ0 判定无产出，正常回起点 |
| 宝箱倒计时/可领取 | `--tasks claim-chest` | 倒计时中正确跳过；变为「点击领36」后领取并关弹窗 |
| 全任务串联 | `--tasks all --max-videos 1 --max-ads 1 --max-ad-videos 1` | 看视频 / 看广告 / 连续刷广告 / 宝箱执行；旧「刷广告视频赚金币」入口缺失跳过 |
| 单元测试 | `python -m unittest discover -s tests` | 66 项通过 |

### 14.4 Phase 2 真机补充（2026-11-23）

- **任务中心 Activity 是 `HomeActivity`**（与视频流相同），所以不能用 Activity
  区分「首页/任务中心」；仍以「日常任务」文本 + 起点页视觉按钮为准。
  `Navigator` 对 `HomeActivity` 里识别为 `OTHER/ACTIVITY_PAGE` 的转场状态只等待、
  不按返回，避免退出应用。
- **「再看1个」挽留框有 1~2 秒入场动画**：按完返回键必须轮询 `close_view`，
  不能连续按返回——连续按会把刚弹出的挽留框按掉，导致 10 秒以上退不出去。
  `AdVideoModule.leave_step` 与 `AdVideoFeedModule.leave_step` 都已改成
  「按一次返回 + 轮询 6s」。
- **广告页不跑起点页视觉识别**：`Activity` 是 `AwardVideoPlayActivity` /
  `PhotoDetailActivity` 时跳过 `find_start_action`，减少每轮截图和误判。
- **退出超时从 12s 提高到 25s**（`runtime_defaults.NAV_LEAVE_TIMEOUT`）：关闭弹窗 + 等任务中心
  渲染需要更长时间，避免刚点完 X 就判定失败并重启。
- 宝箱奖励弹窗现在由 `Navigator._navigate` 的「弹窗优先」统一关闭，
  不再由 `StartPage` 特判；`watch-video` 进入任务时第一次点击被弹窗挡住，
  就是靠这一层自动关掉后重试成功的。

真机回归（`--tasks all --max-videos 1 --max-ads 1 --max-ad-videos 1 --max-watch 12 --no-interact`）：

| 任务 | 结果 |
|---|---|
| 看视频任务 | 进入视频流 → 采样 → 收尾点「去赚钱」回任务中心 |
| 看广告得金币 | 惊喜活动页 → 胶囊 → `close_view` → 任务中心 |
| 刷广告视频赚金币 | 入口缺失，正确跳过 |
| 连续刷广告得金币 | 倒计时 → 领取 → `video_close_icon` → `close_view` → 任务中心 |
| 领取宝箱 | 倒计时中，正确跳过 |
| 普通广告退出 | 领取完成 → 返回 → 轮询到 `close_view` → 任务中心（无重启） |

### 14.5 Phase 3 真机回归与剩余项

2026-11-23 已完成 `pages.py` 拆分并删除，`TaskContext` 收敛为
`device + nav + center`。真机回归
`--tasks all --max-videos 1 --max-ads 1 --max-ad-videos 1 --max-watch 8 --no-interact`：

| 任务 | 结果 |
|---|---|
| 看视频任务 | 进入视频流 → 采样 → 收尾点「去赚钱」 |
| 看广告得金币 | 普通广告倒计时 → 领取 → `close_view` → 任务中心 |
| 刷广告视频赚金币 | 入口缺失，正确跳过 |
| 连续刷广告得金币 | 倒计时 → 领取 → 关闭 → 任务中心 |
| 领取宝箱 | 本次可领取「点击领38」→ 奖励弹窗 → 匿名 X 关闭 |
| 单元测试 | 66 项通过 |

剩余项：

- 两个视频任务的 `_swipe_next` 仍是两份近似实现，可抽成 `Swipeable`；
- `VideoInteractor` 里的评论面板仍是独立实现，未下沉为 `comment_panel` 控件
  （不影响当前功能）。

## 15. 短剧模块真机标定（2026-11，JER-AN20 1080×2340）

短剧频道已完成标定并作为基础模块启用，不再是占位。

### 15.1 识别与退出

| 项 | 实测 |
|---|---|
| Activity | `HomeActivity`（频道）/ `PhotoDetailActivity`（详情页），不能只看 Activity |
| 主锚点 | 左上角 `text="看短剧"`（只有任务入口有），得分 70 |
| 完成态 | 左上角红包变成 `text="查看收益"`（无进度弧）→ 任务完成，得分 70 |
| 详情页锚点 | `nasa_detail_title_serial_info`，得分 68 |
| 集数锚点 | `element_caption_label` 的「第N集」+ `nasa_continue_title`「全M集」，66 |
| 入口按钮 | 「看全集」（无 rid、clickable）/「观看完整短剧，继续领金币」（文字不可点击，按钮容器可点击），62；`find_drama_cta` 优先返回包住文字的可点击容器 |
| 信息流排除 | 旧版用 `tube_panel_episode_name`；新版「第N集/全M集」在 `tube_tk_info_panel` 内且无 rid，按面板 bounds 排除；有「看全集」入口也判为非详情页 |
| 新版详情页 | 标题 `nasa_detail_title_serial_info` 可能不存在，靠 `element_caption_label`「第N集｜剧名」；总集数从「选集 · 全M集」兜底 |
| 返回落点 | 详情页返回通常回 `HomeActivity`（入口仍在，可再次进入），有时先落 `GrowthRnActivity`，再返回一次回首页 |
| 冲突 | 短剧页同样有「暂停视频/未点赞/评论/分享」→ 必须压过 `VIDEO_FEED`(52) |
| 退出 | 频道返回 → 「确定要离开吗」→「狠心离开」；详情页返回直接回信息流 |
| 分享浮层 | `text="分享给朋友"` / `share_to_layout`：长按或 u2 注入式上滑触发，按返回关闭后继续看 |
| 手势注入 | 播放页必须走 adb：u2 注入式 `swipe`/`click` 会长按弹分享浮层（`Device.swipe`/`tap` 已改为 adb 优先） |
| 注意 | 短剧频道没有底部「去赚钱」；部分详情页禁止截屏（截图全黑） |

代码落点：

- `modules/short_drama.py`：`ShortDramaModule`（detect/leave_step）+
  `ShortDramaView`（控件/进度/集数/看全集门面）；
- `overlays/short_drama_ring.py`：`ShortDramaRingOverlay`，从「看短剧」
  文本节点找最小胶囊容器并测量进度弧；
- `vision.py`：`capsule_points()` / `measure_capsule_arc()`；
- `modules/task_center.py`：额外接受「任务中心」标题锚点；
- `overlays/daily_task_entry.py`：按钮文字不可点击时按文字 bounds 点击
  （「去领取」是 WebView 文本，可点击的是整行）；
- `tasks/watch_short_drama.py`：`watch-short-drama` 组合任务。

### 15.2 进度弧语义（实测）

- 胶囊外框 `[51,558][219,639]`，黄色弧从左上角顺时针；胶囊是圆角矩形
  （上下有直线段），不是纯椭圆；
- 无障碍树里还有红包袋 ImageView `[27,399][243,615]`（高约文字 5 倍），
  `find_bounds` 必须排除它；容器缺失时的几何兜底上边要上移 th/2，
  否则采样路径在弧下方，进度恒为 0；采样邻域为 ±3px，允许起点 12 点缺口；
- 弧表示**当前片段/奖励周期**的进度，约 60~70 秒填满，切集归零，**不是
  本集播放进度**；归零后进度还会继续增长；
- **当前任务不看进度弧**：每集看 30~45 秒（`episode_seconds`）就上滑
  下一集；一部短剧累计 30~40 分钟（`rotate_minutes`）后退出并刷新下一部。
  进度弧测量代码（`ShortDramaRingOverlay`）保留备用；
- 信息流/详情页底部有「第N集 / 全M集」：详情页用集数确认切集；信息流的
  `tube_panel_episode_name` 只是信息流字段，不能当成详情页；
- 上滑/切集后常先落到广告/推荐视频（仍是 `PhotoDetailActivity`，底部
  「上滑继续观看短剧」），标题/集数锚点消失但**不是剧终**：任务连续
  `SHORT_DRAMA_LEFT_CONFIRM`（3）次确认后重新找入口/上滑；
- 详情页之外的广告（`commercial_neo` 广告播放器/顶部 `广告` 标识/
  `AwardVideoPlayActivity`）等待 10 秒后尝试上滑跳过；详情页常驻广告容器
  不作为广告依据；
- 分享浮层（`分享给朋友` / `share_to_layout`）会盖住同样的锚点，先按返回
  关闭再继续，不能被当成离开详情页；
- 详情页里没有左上角红包控件（「查看收益」只在信息流出现）：任务每
  `SHORT_DRAMA_STATUS_CHECK_INTERVAL`（180 秒）或每
  `SHORT_DRAMA_STATUS_CHECK_EPISODES`（5 集）按返回回信息流确认一次，
  未完成则重新点击当前出现的入口（看全集 / 完整短剧 CTA）。

### 15.3 真机回归

`python main.py -s <serial> --tasks watch-short-drama --short-drama-minutes 2
--drama-interval 3 --drama-episode-min 5 --drama-episode-max 10`：

```
点击「看短剧领金币」的「去领取」
已进入短剧频道
左下角有「看全集」，进入当前短剧全集
点击「看全集」@ (560, 2092, 695, 2158)
▶ 第 1 部短剧（累计观看 0.0 分钟）
  当前：三百万照见真心2 第1集
  ▶ 第 2 集
  ▶ 第 3 集
累计观看 1.6 分钟，达到 1.5 分钟上限
收尾：按模块策略退出短剧页 → 回到 GrowthRnActivity 任务中心
```

单元测试覆盖详情页集数识别、信息流排除、按「第N集」推进且不读进度弧、
全集入口→剧终退出→上滑下一部。

## 16. 小说模块真机标定（2026-12，1080×2340）

小说作为独立基础模块 `NOVEL` 接入，任务键 `watch-novel`。

### 16.1 识别与页面

| 项 | 实测 |
|---|---|
| 任务中心入口 | 行标题 `看小说领金币` + 右侧按钮 `领福利`（旧版本可能是「去领取」） |
| 频道页 Activity | `com.kuaishou.novel.home.NovelHomeActivity` |
| 频道页锚点 | `growth_novel_plugin` 的 `home_root` / `task_recycle` / `task_item_root`，或 Activity `NovelHomeActivity`；兼容旧版 `最近阅读`、`推荐小说`、`book_name`、`book_module_title`；冷启动无阅读历史时只有福利卡片 + 排行榜（`ug_novel_rank_list_*`），仍可识别 |
| 书名 | `growth_novel_plugin:id/book_name`；同区块有可点击的 `book_group` / `ViewGroup`，点书名文字也能进入 |
| 选书 | **默认只选最近阅读**；部分版本有「排行榜/热门榜」等可点击标签，选书优先 `book_name` 并跳过榜单标签 |
| 阅读页 Activity | `com.kuaishou.novel.home.read.ReaderActivityV2` |
| 阅读页锚点 | `pageTitleTv`（章节标题）、`pageContentTextView`（正文）；底部「上一章/下一章/目录」工具栏会自动隐藏 |
| 金币控件 | `growth_novel_plugin:id/coin_text`（仅识别信号，任务不再依赖金币进度） |
| 顶部福利卡片 | 三张卡片（签到 / 时长 / 阅读）横向排列，顺序不固定、点击后重排、可左右滑动；容器 `task_item_root`、标题 `task_item_title`、副标题 `task_item_sub_title`、按钮 `task_item_button`、阶段 `stage_item_text` |
| 卡片状态 | 签到 `今日签到领X金币`+`立即领取` → `明日签到领X金币`+`明日再来`；时长 `再看N分钟可领X金币`+`去阅读`（阶段 `已领/60分钟/120分钟`）→ `已看N分钟可领X金币`+`立即领取`；阅读 `边看小说边赚金币`+`立即领取` → 按钮变 `去阅读`（`累计获得N金币`） |
| 卡片横向滑动 | 慢速拖动无惯性；**最左端大幅右滑会触发页面返回**，回滚按卡片剩余可见宽度小步进行，最左端 100px 小步过冲不会返回 |
| 翻页 | 正文区域**左滑**（屏宽 85%→15%、屏高 55%）翻下一页；「下一章」按钮常驻，点了会跳章，不能用作翻页 |
| 书籍介绍页 | 推荐小说可能先落在介绍页（`tv_intro_text`，无正文锚点）；左滑进入正文，最多 2 次 |
| 中途广告 | `pageAdPageView` / `fl_ad_container` 卡片；整卡可点，关闭 X 是右上角 30×30 匿名 ImageView（实测 `[873,454][903,484]`） |
| 退出 | 阅读页返回 → 频道；频道返回 → 任务中心；出现退出确认时点「确定/退出」 |

### 16.2 模块与任务

- `modules/novel.py`：
  - `NovelModule.detect()`：阅读页锚点/按钮（70）、频道页区块（68）；
    任务中心里的「看小说领金币」入口不算小说页；
  - `NovelModule.leave_step()`：处理退出确认 → 按返回；
  - `NovelView`：`open_book()`（默认只选最近阅读，推荐小说仅兜底；
    优先 `book_name`、跳过排行榜标签）、`enter_from_intro()`（介绍页左滑）、
    `turn_page()`（正文左滑）、`finished()`，以及两个独立的卡片操作：
    - `read_reading_progress()`：**只横向滑动、不点击卡片**，遍历三张卡片，
      从「时长」卡片解析服务端已读分钟（`已看N分钟` 取 N；`再看N分钟` =
      下一个未领取阶段分钟 - N）；
    - `claim_ready_rewards()`：横向滑动读取每张卡片状态（签到是否已签到、
      时长是否完成、阅读是否领取），逐个点击完整可见的「立即领取」，
      点击后卡片重排/回到最左，每轮重新扫描直到没有可领取项；
  - `scan_cards()` / `_move_to_leftmost()`：卡片是自由滚动的 RecyclerView
    （不吸附），最左端大幅右滑会触发页面返回，因此按被裁切卡片的剩余可见
    宽度右滑，必要时 100px 小步试探，卡片不再移动即到最左；
- `tasks/watch_novel.py`（任务键 `watch-novel`）：
  - `can_start`：在小说页或任务中心都返回 True，由 `start()` 深滚动找入口；
    `is_done` 需要横向滑动卡片才能判断，返回 None；
  - `run`：循环「进入频道 → 读取已读分钟 → 是否完成」：
    - 已读 ≥ 目标（默认 120 分钟）→ 反复调用领奖函数直到都领取 → `DONE`；
    - 时长卡片有已达阶段可领取但已读 < 目标 → 服务端只显示已达阶段分钟数，
      先领奖再重读进度（连续 `NOVEL_CLAIM_STALL_LIMIT` 次进度不变则 `BLOCKED`）；
    - 未完成 → 继续阅读 `目标 - 已读 + goal_buffer_minutes`（默认 3 分钟），
      超过 `max_minutes` 时按 `max_minutes` 读；读完回频道重复上述逻辑；
    - 读不到进度 → 按 `fallback_minutes`（默认 120 分钟）兜底读一轮，下一轮
      仍读不到才结束；兜底期间读到进度就恢复按服务端进度走；
    - 阅读页每 5~10 秒翻页；页面出现完成提示会提前回频道核对进度；
  - 阅读页广告覆盖：识别 `pageAdPageView`/`fl_ad_container` 广告卡片、
    跳过/关闭文案与中间大面积 WebView/VideoView，按「跳过/关闭文字 →
    右上角匿名 X → 广告下沿下方空白区域 → 返回 → 右上角」恢复；下方点击
    限制在广告下沿 +40px、不超过屏高 88%，避开底部进度跳转条。
    没有可读文字时，用正文指纹连续 `NOVEL_PAGE_STALL_CONFIRM` 次不变判断拦截；
  - 结束：已读达到目标并领完奖励 / 读不到进度且兜底读完 / 页面完成提示回频道
    核对 / 调试参数 `--max-novel-pages`、`--max-novel-books` / 连续打不开小说 /
    关不掉广告 / 不在小说页；`find_end_hint` 排除卡片
    （`task_item_title`/`stage_item_text`）的「明日再来」，弱提示必须带
    「小说/阅读/金币/任务」上下文；
- `recognizer.detect_overlays`：小说页附加 `novel_page`，有金币文案时附加
  `novel_coin`（`--inspect` 可看）。

### 16.3 参数

| 参数 | 位置 | 默认值 | 说明 |
|---|---|---|---|
| `NOVEL_TASK_TITLE` | apps/kuaishou/spec.py | 看小说领金币 | 任务中心行标题 |
| `NOVEL_TASK_TITLE_RULE` | apps/kuaishou/spec.py | `{"titles": (NOVEL_TASK_TITLE,)}` | 入口标题匹配规则 |
| `NOVEL_CHANNEL_HINTS/RIDS` | apps/kuaishou/spec.py | 最近阅读、推荐小说… | 频道页锚点 |
| `NOVEL_READER_HINTS/RIDS` | apps/kuaishou/spec.py | 上一章、目录、pageTitleTv… | 阅读页锚点 |
| `NOVEL_READER_COIN_RID` | apps/kuaishou/spec.py | `...:id/coin_text` | 金币控件（仅识别信号） |
| `NOVEL_CARD_*_RID` / `NOVEL_CARD_CLAIM_TEXT` / `NOVEL_CARD_GO_READ_TEXT` | apps/kuaishou/spec.py | `task_item_root` 等 / 立即领取 / 去阅读 | 三张福利卡片控件与按钮状态 |
| `NOVEL_END_HINTS` | apps/kuaishou/spec.py | 今日已完成 / 明天再来… | 任务完成提示 |
| `NOVEL_TURN_SWIPE_*` | apps/kuaishou/spec.py | x 0.85→0.15 / y 0.55 | 左滑翻页轨迹 |
| `NOVEL_INTRO_RIDS/ATTEMPTS` | apps/kuaishou/spec.py | tv_intro_text… / 2 | 介绍页识别与进入正文 |
| `NOVEL_OPEN_SETTLE` | apps/kuaishou/spec.py | 2.0s | 点书后的稳定等待 |
| `NOVEL_AD_SKIP/LABEL/CLOSE_HINTS` | apps/kuaishou/spec.py | 跳过广告/广告/关闭… | 阅读页广告识别与关闭 |
| `NOVEL_AD_MIN_AREA_RATIO` | apps/kuaishou/spec.py | 0.30 | 大面积广告层最小占比 |
| `NOVEL_AD_MAX_FAILURES` | apps/kuaishou/spec.py | 10 | 连续关不掉广告 → 结束 |
| `NOVEL_PAGE_STALL_CONFIRM` | apps/kuaishou/spec.py | 3 | 正文指纹连续不变 → 被拦截 |
| `NOVEL_PAGE_INTERVAL_MIN/MAX` | apps/kuaishou/spec.py | 5 / 10s | 翻页随机间隔 |
| `NOVEL_CARD_SWIPE_*` / `NOVEL_CARD_RIGHT_PROBE_PX` | apps/kuaishou/spec.py | 0.31 / 0.40 / 0.8s / 1.2s / 100px | 卡片横向滑动与安全回滚 |
| `NOVEL_MAX_MINUTES` | apps/kuaishou/spec.py | 0 | 单次阅读最大分钟数（0 = 不限） |
| `NOVEL_READING_TARGET_MINUTES` | apps/kuaishou/spec.py | 120 | 每日阅读目标分钟数 |
| `NOVEL_READING_DONE_RE` / `NOVEL_READING_REMAIN_RE` | apps/kuaishou/spec.py | `已看N分钟` / `再看N分钟` | 时长卡片服务端阅读进度 |
| `NOVEL_READING_GOAL_BUFFER_MINUTES` | apps/kuaishou/spec.py | 3.0 | 目标分钟之外的缓冲 |
| `NOVEL_FALLBACK_MINUTES` | apps/kuaishou/spec.py | 120.0 | 读不到进度时的兜底阅读分钟数 |
| `NOVEL_FALLBACK_MAX_ROUNDS` | apps/kuaishou/spec.py | 1 | 兜底读一轮后仍读不到 → 结束 |
| `NOVEL_CLAIM_STALL_LIMIT` | apps/kuaishou/spec.py | 3 | 已达阶段连续领取后进度仍不变 → 结束 |
