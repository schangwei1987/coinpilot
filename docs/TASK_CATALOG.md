# 任务声明与任务目录

任务目录由程序里的任务声明生成，是后续接口、网页表单和作业校验的共同
依据。网页不保存任务定义，也不从命令行选项反推参数。

## 1. 声明位置

- 公共结构：`coinpilot/tasks/declaration.py`
- 目录生成和参数校验：`coinpilot/tasks/catalog.py`
- 快手极速版：`coinpilot/apps/kuaishou/tasks/declarations.py`
- 河马剧场：`coinpilot/apps/hema/tasks/declarations.py`

每个应用的 `AppProfile.task_declarations` 保存该应用的任务声明。任务目录
通过 `build_catalog()` 生成，结果为可直接序列化为 JSON 的对象，同时返回
整个目录的 `version`（SHA-256 摘要）。

## 2. 任务声明

每项任务声明包含：

| 字段 | 说明 |
| --- | --- |
| `key` | 稳定任务键，必须与 `TaskSpec.key` 一致 |
| `label` | 展示名称，必须与任务规格一致 |
| `description` | 任务做什么、何时结束 |
| `revision` | 声明修订号，从 1 开始；任务行为或参数含义变化时递增 |
| `resume_policy` | 与任务规格的 `resume_policy` 一致：`auto` / `checkpoint` / `always` |
| `auto_retry` | 队列表层是否允许自动重试；当前任务都保守设为 `false`，不改变现有恢复和断点重试 |
| `estimate_minutes` | 预计耗时范围 `(最小, 最大)`，无可靠估计时为 `null` |
| `params` | 参数声明元组，必须与任务构造函数参数完全一致 |

`auto_retry` 只描述后续队列调度能否在结果未知或失败后自动再次执行，当前
所有任务都可能产生金币领取等副作用，因此全部为 `false`。任务内部恢复
阶梯和计划级断点重试仍按原有配置工作，不受该字段影响。

## 3. 参数声明

每个参数必须显式声明，不从函数签名推断：

| 字段 | 说明 |
| --- | --- |
| `name` | 构造函数参数名 |
| `type` | `int` / `float` / `bool` / `string` |
| `label`、`description` | 表单显示名称和说明 |
| `default` | 与任务实际默认行为一致的默认值；不可为空 |
| `minimum`、`maximum` | 数值范围，可省略 |
| `choices` | 字符串或数值的可选值，可省略 |
| `advanced` | 是否放在网页“高级设置”中 |
| `unit` | 单位，如“秒”“次”“金币”，可省略 |

所有参数都是可选的。校验时传入 `null` 表示使用默认值；具体默认值由任务
构造函数决定，但声明中的 `default` 必须与其一致，测试会构造任务并比对
实际属性。

校验规则：

- 未知参数直接拒绝；
- `int` 拒绝布尔值和带小数点的数字，`float` 接受整数和浮点数；
- 概率类参数限制在 0 到 1；
- 计数、时间等参数按声明设置下限，明确要求的次数设置正整数下限；
- 有 `choices` 时只接受列出的值；
- 跨参数关系，例如最短时间不大于最长时间，仍由任务构造函数校验。

`validate_task_params(app, task, params)` 支持任务键、别名或名称解析到
规范任务，并返回校验后的参数字典。当前作业文件的任务模式已经使用这条
规则，因此网页、控制面和作业校验使用同一份声明。

## 4. 完整性约束

生成目录或执行校验时会检查：

- 注册表中的每项任务都有声明，声明不能引用不存在的任务；
- 任务名称、恢复策略与 `TaskSpec` 一致；
- 声明参数与构造函数参数一一对应，不能少也不能多；
- 参数默认值符合自身类型、范围和选项；
- 任务键在声明中唯一，参数名不重复；
- 预计耗时范围合法，修订号为正整数。

任何一项不满足都会抛出 `TaskCatalogError`，不会生成不完整目录。新增任务
或给任务增加参数时必须同时更新声明，否则现有目录测试失败。

## 5. 目录内容和摘要

目录结构：

```text
{
  "schema": 1,
  "version": "<整个目录的 SHA-256>",
  "apps": [
    {
      "key": "kuaishou",
      "label": "快手极速版",
      "package": "com.kuaishou.nebula",
      "tasks": [
        {
          "key": "search-coin",
          "label": "搜索赚金币",
          "description": "...",
          "revision": 1,
          "resume_policy": "auto",
          "auto_retry": false,
          "estimated_minutes": [3, 10],
          "aliases": ["search_coin", "search", "搜索", "搜索赚金币", "去搜索"],
          "params": [
            {
              "name": "max_rounds",
              "label": "最大轮数",
              "type": "int",
              "description": "...",
              "default": 6,
              "minimum": 0,
              "maximum": null,
              "choices": [],
              "advanced": false,
              "unit": "轮"
            }
          ]
        }
      ]
    }
  ]
}
```

摘要按规范化 JSON 计算，包含应用信息、任务声明、别名和全部参数定义。
修改名称、说明、默认值、范围、修订号或参数集合都会产生新的摘要；相同
代码重复生成结果不变。

## 6. 修改规则

- 任务键和已有参数名是外部引用，不随文案修改。
- 修改任务行为、参数默认值或参数含义时递增该任务的 `revision`，后续
  代理版本匹配据此判断声明是否兼容。
- 只修正说明文字可保留修订号，但目录摘要仍会变化，网页会取得新内容。
- 当前阶段尚未把任务目录摘要写入作业文件；目录版本匹配在代理协议接入
  后使用本字段，不能以任务名相同代替版本校验。
