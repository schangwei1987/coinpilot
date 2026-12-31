# 方案：模板编辑器、模板导入导出与重新提交参数

> **归档**：本文件为历史记录，内容已冻结，不再随代码更新；现行规则与最新文档见 [docs/README.md](../README.md)。

> 状态：方案稿（只做调查与方案，未改代码）。
> 原型：`debug/_proto_shots/plan-editor.html` 与 `plan-*.png`（`debug/` 被 git 忽略，不入库）。
> 基线：当前 `web/app.js`、`coinpilot/control/web_server.py`、`coinpilot/control/templates.py`、`coinpilot/plan.py`。

## 0. 结论摘要

1. **模板编辑改成「步骤优先、参数其次」**：页面上半部分是执行步骤列表（同时也是任务预览），可拖动/↑↓ 排序、停用、复制、删除；选中步骤后，下半部分才显示该步骤的参数。参数面板分「已修改」「全部」两个视图，全部视图里高级参数折叠；每个字段、每个步骤、整个模板都能恢复默认。
2. **保存语义改为只写改过的参数**：与任务声明默认值相同的参数不再落库（稀疏 `params`），步骤带上稳定 `id` 和 `enabled`。`_build_template_snapshot` 原样透传这两个字段；模板创建时固定 `state_key`，改模板名不再重置当天断点。
3. **导入导出直接复用命令行配置格式**：导出文件与 `configs/*.toml` 同构，可直接 `python main.py --config 每日日常.toml`；导入的 TOML/JSON 走同一个 `plan_from_dict` 校验后原样存为模板。新增导出/导入接口和一个只依赖标准库的 TOML 写出器。
4. **收益统计「重新提交」支持编辑参数**：确认框换成带参数面板的弹层（预填上次运行参数、可恢复默认），并修掉参数校验失败时静默改用 `{}` 的问题；任务模式提交支持随机表达式（提交时抽样一次）。
5. **任务中心与模板编辑共用一套组件**：任务中心增加「计划篮」，可把多个任务/参数组成一份计划直接提交，或另存为模板；模板编辑、任务中心、重新提交三处共用同一个参数面板和步骤列表。
6. **不改任务声明、不改表结构**：目录摘要（catalog version）不变，代理无需升级，无数据库迁移；移动端沿用现有 720px 断点，参数编辑在手机上是底部抽屉。

---

## 1. 现状与问题

| # | 现象 | 代码位置 |
| --- | --- | --- |
| 1 | 模板编辑器每个步骤把任务声明的**全部参数**平铺在表单里，不区分基础/高级（任务中心有 `advanced` 折叠，模板没有）。`hema/watch-drama` 有 26 个参数、`kuaishou/watch-video` 10 个（9 个高级），两三步就是几屏输入框 | [web/app.js:2874](../../web/app.js#L2874) `renderTemplateField`、[web/app.js:2894](../../web/app.js#L2894) `templateStepHtml`、[web/app.js:2920](../../web/app.js#L2920) `renderTemplateEditor` |
| 2 | 步骤只能追加和移除，**不能调整顺序**；没有步骤摘要，也看不到整个计划的执行顺序和预计耗时 | [web/app.js:3029](../../web/app.js#L3029) `collectTemplateStepsFromDom`、[web/app.js:3052](../../web/app.js#L3052) `submitTemplateForm` |
| 3 | 没有「恢复默认」：改过的参数只能手工改回声明默认值 | 同上 |
| 4 | 编辑器保存时把**所有参数**（包括等于默认值的）都写进模板；模板越大，「哪些是特意改的」越难看出 | [web/app.js:3029](../../web/app.js#L3029) 收集全部 `[data-param]` |
| 5 | 计划格式支持每步 `id` / `enabled`（`_ITEM_KEYS`），但模板快照构建只写 `app/task/params`，编辑保存会丢掉导入配置里的 `id` 和 `enabled` | [coinpilot/plan.py:50](../../coinpilot/plan.py#L50)、[coinpilot/control/web_server.py:291](../../coinpilot/control/web_server.py#L291) `_build_template_snapshot` |
| 6 | 没有 `id` 时 `item_id = app:key:index+1`，**重排步骤会改变步骤身份**，同一天断点状态和任务记录按 `item_id` 关联，重排后已完成步骤会被当成新步骤重跑 | [coinpilot/plan.py:511](../../coinpilot/plan.py#L511)、[coinpilot/runtime/checkpoint.py:129](../../coinpilot/runtime/checkpoint.py#L129) |
| 7 | `state_key` 未写时默认取方案名（即模板名），**模板改名会换断点状态目录**，当天进度清零 | [coinpilot/plan.py:569](../../coinpilot/plan.py#L569) |
| 8 | `task_interval` 在模板快照里只接受数字，而命令行配置支持表达式（`configs/daily.toml` 是 `"random(5, 15)"`）；导入 daily.toml 后在编辑器里 `Number(...)` 变 NaN，保存失败 | [coinpilot/control/web_server.py:302](../../coinpilot/control/web_server.py#L302)、[web/app.js:3480](../../web/app.js#L3480) `editorFromTemplate` |
| 9 | 没有导入/导出接口。`templates.py` 已有 `plan_definition_from_file` / `import_plan_template`，但只有测试在用 | [coinpilot/control/templates.py:13](../../coinpilot/control/templates.py#L13)、[coinpilot/control/templates.py:42](../../coinpilot/control/templates.py#L42) |
| 10 | 依赖里没有 TOML 写出器（标准库 `tomllib` 只读） | `requirements.txt` |
| 11 | 收益统计「重新提交」只能确认，不能改参数；参数取自最近一次作业快照的**配置值**（可能是 `random(...)` 表达式），任务模式校验 `validate_task_params` 不接受表达式，失败后前端**静默改用 `{}`**，用户以为按原参数重跑，实际变成默认参数 | [web/app.js:4150](../../web/app.js#L4150)、[web/app.js:4177](../../web/app.js#L4177)、[coinpilot/control/web_server.py:2082](../../coinpilot/control/web_server.py#L2082) |
| 12 | 任务中心是「单任务 + 单设备」，没有多步骤计划；参数表单渲染和模板编辑器各写了一份，行为不一致（高级折叠、表达式、默认值提示） | [web/app.js:1751](../../web/app.js#L1751) `renderParamField`、[web/app.js:1777](../../web/app.js#L1777) `renderTaskForm` |
| 13 | 任务列表模板行的步骤摘要显示 `app/task` 原始键，不显示中文任务名 | [web/app.js:2988](../../web/app.js#L2988) |

---

## 2. 设计目标与原则

1. **步骤优先**：打开编辑器第一眼看到的是「按什么顺序执行哪些任务」，参数按需展开。
2. **一套组件**：任务中心、模板编辑、重新提交、作业详情「再提交」共用同一个参数面板、同一个步骤列表、同一套默认值/修改判定。
3. **声明是唯一事实源**：默认值、范围、选项、高级标记全部来自 `/api/catalog`，前端不硬编码任务知识。
4. **与命令行配置双向兼容**：模板快照就是 CLI 配置的 JSON 形态；导出即配置文件，导入即模板。
5. **不改任务声明**：catalog 摘要是代理兼容性依据（[coinpilot/control/compat.py:22](../../coinpilot/control/compat.py#L22)），本次不新增/修改声明字段，代理无需升级。
6. **身份稳定**：步骤 `id`、模板 `state_key` 稳定，排序、改名、导入导出都不破坏当天断点和历史记录的对应关系。
7. **移动端同功能**：窄屏单列、底部抽屉、触控目标 ≥ 44px，不依赖拖拽（改用 ↑↓）。

---

## 3. 模板编辑器：步骤优先

### 3.1 页面结构（桌面 ≥ 1100px 两栏）

```text
┌ 编辑模板  [每日日常]  修订 3 · 4 步 · 预计 2h10m~3h50m      [导入][导出▾][⋯][取消][保存模板] ┐
│ ┌ 执行步骤 · 4 步（启用 3）              [+ 添加步骤] ┐ ┌ 步骤 2 · 看广告得金币   [快手极速版] ┐ │
│ │ ⠿ 1  看视频任务        [最多视频 20][点赞概率 random(0.2, 0.4)]  ↑↓⧉✕ │ │ 预计 5~30 分钟 · 断点 auto        │ │
│ │ ⠿ 2  看广告得金币  ◀选中  [最大轮数 6][采样间隔 random(4, 8)]     ↑↓⧉✕ │ │ [已修改 2] [全部 12]  恢复本步骤默认 │ │
│ │ ⠿ 3  连续打卡白拿好礼  已停用 · 默认参数                          ↑↓⧉✕ │ │ 最大轮数（轮） [6]      默认 0  ↺ │ │
│ │ ⠿ 4  今日签到 [河马]    默认参数                                  ↑↓⧉✕ │ │ 采样间隔（秒） [random(4, 8)] ƒ  默认 5 ↺ │ │
│ │ 启用 3 步 · 1 轮 · 任务间隔 0 秒          预计 2h10m~3h50m         │ │ 其余 10 项使用默认值 → 查看全部参数 │ │
│ └──────────────────────────────────────────────────────────────────┘ └──────────────────────────────┘ │
│ ┌ 计划设置（可折叠）：轮数 / 任务间隔 / 应用分组 / 断点续跑 / state_key / 日切小时（只读显示保留字段）┐ │
└──────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

- 头部：返回、模板名（行内输入）、修订号、步骤数与预计总耗时（声明 `estimated_minutes` 求和 × 轮数，缺失显示「—」）、导入/导出/更多（恢复全部默认、删除模板）、取消、保存。
- 左栏「执行步骤」就是任务预览：顺序、每步任务名（中文标签 + 应用徽标）、**已修改参数摘要**（最多显示 2~3 个 chip，其余 +N）、预计耗时、启用/停用状态、行内操作（↑ ↓ 复制 删除）。拖动整行排序（桌面）；↑↓ 始终可用（键盘、触屏）。
- 右栏「步骤参数」只显示当前选中步骤；未选中时显示引导「从左侧选择步骤」。
- 「计划设置」：轮数、任务间隔（支持数字或 `random(...)` 表达式）、应用分组、断点续跑、`state_key`、日切小时；`resume/logging/recovery` 等表单不管理的字段只读展示「来自导入配置，保存时原样保留」。
- 手机（≤720px）：单列。头部压缩为「← 名称 保存」；步骤列表全宽卡片；点一行从底部弹出参数抽屉（约 88dvh，顶部把手 + 标题 + 关闭，内容滚动，底部固定「恢复本步骤默认 / 完成」）；底部固定「+ 添加步骤」。拖拽关闭，改用行内 ⋯ 菜单里的上移/下移/停用/复制/删除。

### 3.2 步骤列表行为

| 操作 | 说明 |
| --- | --- |
| 选中 | 点击行选中并在右栏/抽屉显示参数；再点取消选中 |
| 排序 | 桌面拖动（HTML5 drag 或 pointer 事件，不引库）；↑↓ 按钮始终可用，移动端用 ↑↓ |
| 删除 | 行内 ✕，立即从草稿移除（保存前不落库）；可撤销（toast 里「撤销」5 秒） |
| 复制 | 复制任务与参数，生成新 `id`，插到原步骤后面 |
| 停用 | `enabled: false`，执行时跳过（`orchestrator` 已支持）；行变灰 + 「已停用」徽标，参数保留 |
| 添加 | 打开任务选择器：按应用分组、带搜索、显示说明/参数数/预计耗时；插入到选中步骤之后，未选中则追加到末尾 |
| 空计划 | 至少保留 1 步；最后一步删除时给确认 |

### 3.3 步骤身份（`id`）与断点

- 新步骤生成稳定 `id`（如 `s-3f9a1c2e`），保存到 `tasks[].id`，排序/复制/导出都保留；`enabled` 同理。
- 打开**旧模板**（快照里没有 `id`）时，编辑器为每步补上与当前隐式值一致的 `id`：`{app}:{task}:{index+1}`（[coinpilot/plan.py:511](../../coinpilot/plan.py#L511)），这样首次保存写显式 `id` 后，当天断点和任务记录仍能对上；之后排序不再改变身份。
- `_build_template_snapshot` 透传 `id`、`enabled`；校验 `id` 为非空字符串、≤ 64 字符、步骤内唯一（`plan_from_dict` 已有重复检查）。缺省仍按旧规则生成。
- 模板创建时若方案没有 `state_key`，写入 `state_key = 模板名`（与当前默认解析结果一致）；以后改名不改 `state_key`，断点不重置。导入的配置保留文件里的 `state_key`。

### 3.4 校验与错误定位

- 客户端按声明做即时校验（类型、min/max、choices；表达式只校验括号/函数名形态）；错误显示在字段下方。
- 服务端保存仍走 `plan_from_dict`；`PlanError` 文案含 `tasks[i]`，前端映射到对应步骤并自动选中、滚动到字段。
- 保存前若有错误，头部显示「N 个参数需要修正」，不提交。

---

## 4. 参数面板：已修改 / 全部、恢复默认

### 4.1 两个视图

- **已修改（N）**：只列出当前值 ≠ 声明默认值的参数（表达式永远算已修改）；默认打开此视图，N=0 时显示空态「该步骤全部参数为默认值」+ 「查看全部参数」。
- **全部（M）**：基础参数（`advanced=false`）在前；`advanced=true` 的参数收进可折叠的「高级参数（K）」，展开后与基础参数一致。
- 视图切换只影响显示，不改数据；选中步骤记住各自的视图。
- 字段行：名称（含单位）→ 输入控件 → 「默认 X」提示 → 已修改时出现 ↺「恢复默认」；表达式值显示 `ƒ 随机表达式` 徽标 + 说明「每轮执行时重新抽样」。
- 数值参数支持表达式：输入框直接接受 `random(a, b)` / `randint(a, b)` / `uniform(a, b)` / `choice(...)`（服务端 `_is_plan_expression` 已支持）；输入以这些函数名开头时按表达式校验，否则按数值校验。可选加一个「随机」快捷按钮（两个数 → `random(a, b)`），P2。

### 4.2 恢复默认

| 级别 | 入口 | 行为 |
| --- | --- | --- |
| 单字段 | 字段行尾 ↺ | 删除该参数覆盖，显示回默认值 |
| 单步骤 | 参数面板「恢复本步骤默认」 | 清空该步骤 `params`（有修改时先确认） |
| 全模板 | 头部 ⋯ →「恢复全部默认参数」 | 清空所有步骤 `params`，保留步骤顺序/启用/计划设置（确认） |

### 4.3 保存语义：只写覆盖值

- 草稿里 `step.params` 只保存与声明默认不同的值（或表达式）；保存时同样只提交这些键。
- 服务端 `_build_template_snapshot` 已允许缺省参数（任务构造用默认值），无需改动。
- **旧模板兼容**：旧编辑器保存的模板每个参数都是显式的。打开时与声明默认值比较，相等视为未修改（已修改视图不显示），下次保存自然去掉；与默认值相同的显式值不再保留（若声明默认值以后变化，模板跟随新默认——这正是「恢复默认」的语义，需在文档说明）。
- 好处：模板更小、导出配置只含覆盖项（与 `configs/*.toml` 风格一致）、「已修改」判断简单可靠。

---

## 5. 任务预览与排序/删除（「一个位置」）

- 左栏「执行步骤」即唯一预览位置：**从上到下就是执行顺序**；行内显示任务中文名、应用、已修改参数 chip、预计耗时、启用状态；头部/底部显示总步数、启用数、轮数、总耗时。
- 快速操作全部在行内：拖动、↑↓、复制、删除、停用；点行选中并在右侧调参——「先知道顺序、快速调整/删除步骤，再调参数」。
- 提示（非阻塞）：
  - 步骤之间切换应用时提示「步骤 2 → 3 切换应用，按 app_switch_interval 等待」；
  - 同一任务出现多次时提示「同一任务有 2 步，各自独立执行」；
  - `gold-challenge` 这类 0 参数任务：参数面板显示「该任务没有可配置参数」，步骤 chip 显示「默认参数」；
  - 所有步骤停用时提示「全部步骤已停用，提交后不会执行任何任务」。
- 模板列表行：步骤摘要改为中文任务名 `看视频任务 → 看广告得金币 → …`（超过 3 步折叠为「等 N 步」）。

---

## 6. 模板导入 / 导出（与命令行配置互兼容）

### 6.1 格式

导出的内容就是模板 `definition.plan`，与 `configs/*.toml` 同一套键：

```toml
# coinpilot 计划配置（由 Web 控制台导出）
# 命令行执行：python main.py --config 每日日常.toml
version = 2
name = "每日日常"
default_app = "kuaishou"
state_key = "每日日常"
rounds = 1
task_interval = 0

[[tasks]]
id = "s-3f9a1c2e"
app = "kuaishou"
task = "watch-video"
[tasks.params]
max_videos = 20
like_prob = "random(0.2, 0.4)"

[[tasks]]
id = "s-7b2d4e10"
app = "kuaishou"
task = "watch-ad"
[tasks.params]
max_rounds = 6
sample_interval = "random(4, 8)"
```

- 顶层 `resume` / `logging` / `recovery` / `round_interval` / `app_grouping` / `day_reset_hour` 等字段若存在则原样写出；每步 `id` / `enabled` 原样写出。
- 表达式以字符串形式写出（`"random(0.2, 0.4)"`），对象写法（`{random = [10, 20]}`）写成内联表。
- TOML 注释无法从解析结果还原：导入再导出会丢失原文件注释，导出时写入统一的两行头部注释。JSON 导出无此问题。

### 6.2 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/templates/{id}/export?format=toml\|json` | 返回文件下载（`Content-Disposition: attachment`，UTF-8 文件名 `<模板名>.toml`），复用 `_send_bytes`（参考附件下载 [web_server.py:1578](../../coinpilot/control/web_server.py#L1578)） |
| POST | `/api/templates/import` | body `{content, format?: "toml"\|"json", name?, overwrite?: bool}`；前端用 `FileReader` 读文件文本或粘贴文本后提交，无需 multipart |
| POST | `/api/jobs`（已有） | 见 §7，增加 `plan` 形态 |

- 导入：`templates.py` 拆出 `plan_definition_from_text(content, fmt)`（`plan_definition_from_file` 调用它），用 `plan_from_dict(raw, source=filename)` 校验；通过后 `store.create_template(name, {"plan": raw})` **原样保存**（保留全部顶层键、`id`、`enabled`）。名称优先级：请求 `name` > `plan.name` > 文件名。
- 重名：默认返回 409 `template_exists` 并带建议名（`<name> 副本`），前端提供「另存为副本 / 覆盖现有（传 `overwrite: true` + `template_id`）」。覆盖走 `update_template`，定义变化时 `revision + 1`（[store.py:1209](../../coinpilot/control/store.py#L1209)）。
- 校验失败返回 400 `invalid_params` 与 `PlanError` 原文（含未知顶层键、未知参数、表达式语法、重复 `id`）；`configs/devices.toml` 这类多设备清单会得到「未知顶层配置 devices」，前端提示「这不是计划配置文件」。
- 大小：沿用 `_read_body` 的 1 MiB 限制（[web_server.py:525](../../coinpilot/control/web_server.py#L525)），超限 413。
- 权限：导出 GET 需登录会话；导入 POST 需登录 + CSRF（与其他写接口一致），写 `template_imported` 事件。

### 6.3 TOML 写出器

- 新增 `coinpilot/plan_export.py`：`dump_plan_toml(plan: Mapping) -> str`，只依赖标准库，覆盖本配置子集：
  - 顶层标量（str/int/float/bool）→ 先输出；顶层 dict（`resume`/`logging`/`recovery`）→ `[section]`；`tasks` → `[[tasks]]` + `[tasks.params]`；
  - 值类型：字符串（JSON 风格转义，TOML basic string 兼容）、整数、浮点（`repr` 保证带小数点）、布尔、数组、内联表（表达式对象）；
  - 键顺序稳定（先 `version/name/default_app/state_key/rounds/task_interval`，其余按字母序），保证同样输入导出字节一致。
- 备选：`requirements.txt` 增加 `tomli-w`（纯 Python，无传递依赖）。推荐自写 + 往返测试，保持「标准库优先」。
- 往返测试：对 `configs/{daily,all_tasks,gold_challenge,smoke}.toml` 执行 `tomllib.loads` → `dump_plan_toml` → `tomllib.loads`，结果与原 dict 深度相等；`devices.toml` 排除。

### 6.4 UI

- 模板列表页头：`导入模板`、`新建模板`；行内 ⋯：`导出 TOML`、`导出 JSON`、`复制`、`删除`。编辑器头部同样有 `导出`（导出已保存内容；有未保存修改时提示先保存或提供「导出当前草稿」）。
- 导出弹窗：格式分段（TOML 推荐 / JSON）、内容预览（等宽、可滚动）、`复制`、`下载 <模板名>.toml`。
- 导入弹窗：拖放/选择 `.toml/.json` 或粘贴文本 → 解析预览（名称、步骤列表、轮数、预计耗时、警告）→ 重名时选择「另存为副本 / 覆盖现有」→ `导入模板`。移动端用文件选择器 + 文本粘贴。

### 6.5 兼容性验收

1. 任意模板导出 `.toml` 后 `python main.py --config 文件 --dry-run` 通过（`load_plan` + `format_plan`）。
2. `configs/daily.toml` 导入 → 编辑器打开 → 不改直接保存 → 导出 → 再导入：`plan` 深度相等（忽略注释与键顺序）。
3. 导入配置里的 `id` / `enabled` / `resume` / `logging` / `recovery` / `state_key` 在编辑器保存后仍存在。
4. `devices.toml`、未知任务、未知参数、重复 `id`、表达式区间写反都被拒绝并给出中文错误。

---

## 7. 收益统计「重新提交」支持参数

### 7.1 交互

- 统计详情点「重新提交」不再弹确认框，而是打开弹层（桌面居中对话框，手机底部抽屉）：
  - 标题：`重新提交 · 看广告得金币`；副标题：`手机-01 · 快手极速版 · 上次 08:12 失败：…`（取 `statsRecords[0]`）。
  - 参数面板复用 §4：预填最近一次记录的 `params`（来自作业快照的配置值），标注「来自上次运行」；`已修改 / 全部` 视图、高级折叠、单字段/全部恢复默认；含表达式的字段显示 `ƒ` 徽标和「提交时抽样一次」提示。
  - 可改目标设备（默认当前单元格设备，下拉可选其他在线设备）、优先级。
  - 底部：`使用默认参数`、`取消`、`提交到队列`。
- 提交失败时在弹层内显示服务端错误（字段级 + 顶部），**不再静默改用 `{}`**。
- 设备被结果未知作业封锁时按钮保持禁用并提示。

### 7.2 服务端支持表达式（任务模式）

- 现状：`/api/jobs` 的 `tasks` 模式用 `validate_task_params` 严格校验，`"random(0.2, 0.4)"` 这类字符串会被拒绝；前端捕获 `invalid_params` 后用 `{}` 重试（[web/app.js:4177](../../web/app.js#L4177)）。
- 方案：`_api_submit_job` 的 `tasks` 分支对每个参数值先判断 `_is_plan_expression`，是表达式则用 `plan.resolve_value` 抽样一次得到具体值，再用 `validate_task_params` 校验并**把抽样结果写入作业快照**。单任务作业只跑一次，提交时抽样与执行时抽样等价，且作业详情能看到本次实际参数。
- 作业文件/代理侧不变：快照里是具体值，`job_mode._parse_tasks` 仍严格校验。
- 顺带：作业详情页的「重新提交/再试一次」复用同一个弹层（`plan_snapshot` 里取出参数）。

---

## 8. 任务中心同步设计

### 8.1 共享模型与组件

- 前端抽出计划草稿模型：`{name, rounds, taskInterval, steps: [{id, taskKey, enabled, params}]}`，以及三个渲染函数：`renderStepList`（§3.2）、`renderParamPanel`（§4）、`renderPlanSummary`（预计耗时/步数/轮数）。
- 三处复用：模板编辑（草稿 ↔ 模板 `definition.plan`）、任务中心计划篮（草稿 ↔ 作业 `plan` 快照）、重新提交（单步草稿）。
- 现在重复的 `renderParamField` / `renderTemplateField` / `collectParams` 合并为一套。`web/app.js` 已 5400+ 行，建议新增 `web/plan.js`（普通脚本，挂在 `window.CoinpilotPlan`，`index.html` 在 `app.js` 之前引入；无构建、CSP 不变）。不强制做 ES module 拆分。

### 8.2 任务中心（计划篮）

```text
┌ 任务中心 ─────────────────────────────────────────────────────────────┐
│ ┌ 选择任务 ─────────┐ ┌ 任务参数 · 看广告得金币 ──────────┐            │
│ │ ▾ 快手极速版      │ │ [已修改 0] [全部 12]  恢复本步骤默认│            │
│ │   看视频任务  ✓   │ │ 基础参数 …  高级参数（10）▸        │            │
│ │   看广告得金币 2/5│ │                                   │            │
│ │ ▾ 河马剧场        │ │            [加入计划] [直接提交]   │            │
│ └───────────────────┘ └───────────────────────────────────┘            │
│ ┌ 计划篮 · 2 步 ─────────────────────────────────────────────────────┐ │
│ │ ⠿ 1 看视频任务   [最多视频 20]            ↑ ↓ ✕                    │ │
│ │ ⠿ 2 金币大挑战   默认参数                  ↑ ↓ ✕                    │ │
│ │ 轮数 [1] 任务间隔 [random(5, 15)]  目标 [手机-01 ×][手机-02 ×] +    │ │
│ │                         [保存为模板]  [提交到 2 台设备]              │ │
│ └────────────────────────────────────────────────────────────────────┘ │
└────────────────────────────────────────────────────────────────────────┘
```

- `加入计划`：把当前任务 + 参数作为一步加入计划篮（同一任务可加多次，各自独立 `id`）；`直接提交` 保持单任务快速路径（一步计划）。
- 计划篮复用步骤列表（排序/停用/复制/删除/选中调参）；轮数、任务间隔；目标支持多设备/设备组（`/api/jobs` 已支持 `device_ids` / `group_id`）。
- `保存为模板`：把计划篮存成模板并跳到模板编辑；模板编辑/模板列表的「从模板载入」把模板步骤载入计划篮。
- 任务列表可显示该设备今日状态徽标（数据来自已有 `/api/task-status`）。

### 8.3 服务端：`POST /api/jobs` 支持 `plan`

- 现有 `tasks` 模式要求单应用（[web_server.py:2179](../../coinpilot/control/web_server.py#L2179)）且没有轮数/间隔，无法直接提交多步多应用计划。
- 增加 `plan` body（与 `tasks`、`template_id` 三选一）：用 `plan_from_dict` 校验，快照存 `{"plan": plan}`；`title` 取 `plan.name` 或 `_job_title_from_snapshot`；`resume` 允许 `continue`/`fresh`；多设备/设备组按现有逻辑生成多个作业。
- `plan` 模式与模板提交共用同一条执行链路（`dispatcher._start_payload` 已支持 `snapshot["plan"]`）。
- 不传 `state_key` 时服务端不自动生成（保持 `plan_from_dict` 由 `name` 推导），但**必须**有 `name` 或 `state_key`，否则拒绝（避免落到默认 `<memory>` 导致所有匿名计划共用断点）；任务中心计划篮默认带一个名称（如「手动计划 · 10:30」）。

---

## 9. 移动端

- 断点沿用 720px（[web/style.css:1327](../../web/style.css#L1327)），模板编辑两栏在窄屏变单列：
  - 头部：`←`、模板名、保存（主按钮）；导入/导出/恢复默认收进 ⋯ 菜单。
  - 步骤列表全宽；行操作收起，只保留拖拽手柄（触屏不启用拖拽）与 ⋯ 菜单（上移/下移/停用/复制/删除）；点击整行打开参数抽屉。
  - 参数抽屉：底部弹出、约 88dvh、圆角顶部 + 把手；头部固定（步骤名、已改数量、关闭），内容滚动，底部固定「恢复本步骤默认 / 完成」；`已修改 / 全部` 分段与桌面一致；字段单列。
  - 底部固定操作条：`+ 添加步骤`（保存在主按钮）。
  - 触控目标 ≥ 44px；输入框字号 ≥ 16px 防止 iOS 聚焦缩放；表达式文本 `overflow-wrap:anywhere`，不横向滚动。
- 导入导出：导出用下载链接（失败时「复制内容」）；导入用 `<input type="file" accept=".toml,.json">` + 粘贴框；弹窗全屏。
- 重新提交弹层：底部抽屉，参数面板同上，提交按钮固定在底部安全区之上。
- 任务中心计划篮：底部条「计划篮（2 步）」点击弹出抽屉，提交按钮固定。
- 验收：390×844 与 360×740 无整页横向滚动；弹窗打开时背景不可滚动。

---

## 10. 接口与数据变更清单

| 类别 | 变更 | 位置 |
| --- | --- | --- |
| 快照构建 | `_build_template_snapshot` 接受并透传 `tasks[].id`、`tasks[].enabled`；校验 `id` 唯一；`task_interval`/`rounds` 接受表达式字符串（用 `plan_from_dict` 校验） | [web_server.py:291](../../coinpilot/control/web_server.py#L291) |
| 模板创建 | 方案无 `state_key` 时写入 `state_key = 模板名`，改名不再重置断点 | [web_server.py:1797](../../coinpilot/control/web_server.py#L1797) |
| 导入导出 | `GET /api/templates/{id}/export?format=toml\|json`、`POST /api/templates/import` | `web_server.py`、`templates.py` |
| TOML 写出 | 新增 `coinpilot/plan_export.py`（`dump_plan_toml`） | 新文件 |
| 作业提交 | `POST /api/jobs` 增加 `plan` 形态；`tasks` 模式支持表达式（提交时抽样） | [web_server.py:2082](../../coinpilot/control/web_server.py#L2082) |
| 模板编辑 | 步骤优先布局、已修改/全部视图、恢复默认、排序/停用/复制、`id` 生成、稀疏参数、导入导出弹窗 | `web/app.js`（新 `web/plan.js`） |
| 统计重提 | 参数弹层、去掉静默 `{}` 回退、可选目标设备与优先级 | `web/app.js` |
| 任务中心 | 计划篮、多设备/设备组、保存为模板/从模板载入 | `web/app.js` |
| 数据库 | 无迁移（`definition` 为 JSON，新增字段为可选键） | — |
| 任务声明 | 不改（catalog version 不变，代理无需升级） | — |

---

## 11. 兼容性、风险与边界

1. **断点身份**：显式 `id` + 创建时固定 `state_key` 是本方案的关键；旧模板首次保存会写入与隐式值相同的 `id`，不会改变已有关联。需要测试：旧模板保存前后 `PlanItem.item_id` 一致。
2. **稀疏参数**：等于默认值的显式值在下次保存时被去掉，模板跟随任务默认值变化；若用户需要「钉死」默认值，可显式填同一个值——当前无法区分「显式默认」与「未设置」，按未设置处理（文档说明）。
3. **表达式**：模板与计划模式保留表达式逐轮抽样；单任务提交在提交时抽样一次并写入快照，作业详情可核对。
4. **TOML 写出**：只支持计划配置子集，不输出注释；用 `configs/*.toml` 全量往返测试兜底；若后续出现新值类型（如 datetime）需扩展或改用 `tomli-w`。
5. **导入安全**：只解析文本，不写文件、不执行；1 MiB 限制；`plan_from_dict` 拒绝未知键；导入的 `logging.dir`/`recovery.incident_dir` 等路径在作业模式下被代理运行目录覆盖（[job_mode.py:256](../../coinpilot/job_mode.py#L256)），不产生越权写路径。
6. **目录版本**：不改任务声明，避免「加字段 = 换目录版本 = 所有代理停止接单」（见 [WEB_ROADMAP.md](../web/WEB_ROADMAP.md) P1-2）。
7. **并发编辑**：同一模板两人同时编辑，后保存覆盖先保存；P2 可加 `base_revision` 乐观锁（不一致返回 409）。
8. **不做**：自定义任务/脚本；模板版本历史回滚；表达式图形化编辑器（只提供输入与校验）；无限轮数 `rounds=0` 在编辑器里仍限制 1~100（导入的 0 轮模板只读提示，保存时要求改为 ≥1）。

---

## 12. 分批实施与测试

| 批次 | 内容 | 验收 |
| --- | --- | --- |
| P0 | 快照透传 `id`/`enabled`、表达式间隔、创建固定 `state_key`；参数面板（已修改/全部/高级折叠/恢复默认/表达式）、步骤列表（排序/停用/复制/删除/添加选择器）、稀疏参数保存、旧模板补 `id` | 旧模板保存后 `item_id` 不变；改过的参数才出现在快照；`hema/watch-drama` 26 参数步骤默认只显示已修改或折叠的高级参数 |
| P0 | 统计重提参数弹层；`/api/jobs` `tasks` 模式表达式抽样；去掉静默 `{}` | 含 `random(...)` 的记录可直接重提，快照记录抽样值；校验失败弹层内提示 |
| P1 | `plan_export.py`、导出/导入接口与弹窗、重名处理、往返测试 | 导出文件 `--dry-run` 通过；daily.toml 导入→保存→导出→导入语义相等 |
| P1 | 移动端抽屉与底部操作条、导入导出/重提抽屉、无横向滚动 | 390×844 / 360×740 截图回归 |
| P2 | 任务中心计划篮、`/api/jobs` `plan` 形态、多设备/设备组、保存为模板/从模板载入；`base_revision` 乐观锁；作业详情复用重提弹层 | 多步多应用计划可直接提交；计划篮与模板编辑行为一致 |

测试清单（`tests/`）：
- `test_web_server.py`：模板保存透传 `id`/`enabled`、表达式 `task_interval`、重复 `id` 拒绝、导出响应头/内容、导入成功/重名/非法文件/超限、`/api/jobs` 表达式抽样与 `plan` 提交、模板改名 `state_key` 不变。
- `test_plan_export.py`：`configs/*.toml` 往返、字符串转义、浮点、内联表、`[[tasks]]` 顺序。
- `test_plan.py`：`state_key`、`item_id` 兼容规则。
- 原型截图：`debug/_proto_shots/plan-editor-desktop.png`、`plan-editor-all-params.png`、`plan-editor-export.png`、`plan-editor-import.png`、`plan-resubmit.png`、`plan-task-center-basket.png`、`plan-editor-mobile.png`、`plan-editor-mobile-sheet.png`。

---

## 13. 原型

- 交互原型：`debug/_proto_shots/plan-editor.html`（顶部切换：模板编辑 / 全部参数 / 导出 / 导入 / 重新提交 / 任务中心计划篮 / 移动端；支持 `#editor` 等 hash 直达）。
- 截图见同目录 `plan-*.png`（1440 宽桌面 + 390 宽手机）。
- 说明：原型的「挑战参数」理解为「查看/调整参数」；`金币大挑战` 任务声明无参数，步骤参数面板显示「该任务没有可配置参数」。

---

## 14. 实施记录（P0 + P1 + P2 已完成）

> 2026-12-20：按本方案一次性落地，未改任务声明、无数据库迁移。

### 14.1 后端

| 变更 | 位置 |
| --- | --- |
| 模板快照透传 `tasks[].id` / `tasks[].enabled`，校验 id 唯一与长度；`rounds` / `task_interval` 接受随机表达式；支持 `round_interval` / `app_grouping` / `app_switch_interval` / `state_key` / `day_reset_hour` / `resume` 表单字段，其余计划字段（`logging` / `recovery` / `description` 等）保存时原样保留 | [web_server.py](../../coinpilot/control/web_server.py) `_build_template_snapshot` |
| 模板创建时固定 `state_key = 模板名`（已写则用原值），改名不再重置断点 | 同上 |
| 模板部分更新（只带 `rounds` / `tasks` 等）从原快照补齐其余计划字段 | `_api_template_update` |
| `GET /api/templates/{id}/export?format=toml\|json`：下载文件，UTF-8 文件名，TOML 与 `configs/*.toml` 同构 | `_api_template_export` |
| `POST /api/templates/import`：`{content, format, name, dry_run, overwrite, template_id}`；`dry_run` 只返回预览；同名默认 409，可覆盖（定义变化才递增修订） | `_api_template_import` |
| `POST /api/jobs` 支持 `plan` 形态（多步多应用、可 `resume=fresh`，必须带 `name` 或 `state_key`）；`tasks` 模式的随机表达式在提交时抽样一次并写入快照 | `_api_submit_job` |
| 新增 `coinpilot/plan_export.py`：标准库 TOML 写出器（`dump_plan_toml`），空参数表写 `params = {}` | 新文件 |
| `templates.py` 拆出 `plan_definition_from_text`，导入统一走 `plan_from_dict` 校验后原样保存 | [templates.py](../../coinpilot/control/templates.py) |

### 14.2 前端

| 变更 | 位置 |
| --- | --- |
| 新增共享组件 `web/plan.js`（参数面板、步骤列表、表达式校验、覆盖值收集、预计耗时） | 新文件 |
| 模板编辑改为「步骤优先」：左栏步骤列表（拖动/↑↓/停用/复制/删除/添加选择器），右栏参数（已修改/全部、高级折叠、字段级恢复默认、表达式徽标）；计划设置区；移动端参数抽屉 | `web/app.js` `renderTemplateEditor` 等 |
| 模板列表：步骤摘要改中文任务名，行尾菜单加导出 TOML/JSON；页头加导入 | `renderTemplateList` |
| 导入弹窗：文件选择/粘贴 → 解析预览 → 可改名称 → 同名时另存副本或覆盖 | `importDialogHtml` 等 |
| 导出弹窗：TOML/JSON 切换、预览、复制、下载 | `exportDialogHtml` |
| 收益统计「重新提交」改为参数弹层：预填上次参数、恢复默认、可选设备与优先级；不再静默回退 `{}` | `resubmitDialogHtml` / `submitResubmit` |
| 任务中心改为「任务选择 + 参数面板 + 计划篮」：加入计划、编辑计划篮步骤、从模板载入、多设备/设备组、保存为模板、直接提交 | `renderTasks` 等 |
| 移除 `renderParamField` / `renderTaskForm` / `collectParams` / `collectTemplateStepsFromDom` 等重复实现 | — |
| 新增样式（计划编辑器、参数面板、弹窗、计划篮、移动端抽屉） | `web/style.css` |

### 14.3 测试

- `tests/test_web_server.py`：模板 `id`/`enabled`/表达式/`state_key`、导出 TOML/JSON、导入（成功/预览/重名/副本/覆盖/非法/空内容）、`plan` 提交与表达式抽样、`plan.js` 静态托管。
- `tests/test_plan_export.py`：`configs/*.toml` 全量往返、转义/浮点/内联表/空参数、拒绝非法值。
- 浏览器冒烟（本地临时控制面 + Playwright）：新建模板 → 添加步骤 → 改参数（含表达式与非法值提示）→ 排序/停用/复制/删除 → 保存 → 导出 TOML/JSON → 导入并改名 → 同名冲突与覆盖 → 任务中心加入计划/载入模板 → 重新提交弹层（改参数、恢复默认、提交）→ 390px 移动端抽屉；全程无页面错误与 CSP 违规。

### 14.4 已知边界

- `rounds = 0`（无限循环）仍只允许在命令行配置里使用；网页编辑器要求 1~100，
  导入的 0 轮模板在保存时会提示修正。
- 模板与计划篮的随机表达式在每轮执行时抽样；单任务提交（`tasks` 模式）
  在提交时抽样一次并写入快照，作业详情可核对实际参数。
- TOML 导出不保留原文件注释；导出/导入往返保证计划内容一致。
- 同一模板两人同时编辑，后保存覆盖先保存；乐观锁（`base_revision`）未实现。
