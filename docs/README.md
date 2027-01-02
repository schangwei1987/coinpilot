# 文档索引

`docs/` 按「现行标准 / 架构 / 控制台 / 应用标定 / 归档」分类。阅读顺序建议：

1. 新人先读 [standards/TASK_STANDARD.md](standards/TASK_STANDARD.md)（应用与任务开发标准）与 [standards/TASK_RESULT_STANDARD.md](standards/TASK_RESULT_STANDARD.md)（结果语义）；
2. 理解整体分层读 [architecture/ARCHITECTURE.md](architecture/ARCHITECTURE.md) 与 [architecture/MODULE_ARCHITECTURE.md](architecture/MODULE_ARCHITECTURE.md)；
3. 改控制面/代理/部署读 `architecture/` 下的协议与机制文档；
4. 改 Web 控制台读 `web/`；
5. 写具体应用的任务先看 `apps/<app>/` 下的真机标定。

## standards/ — 开发标准

| 文档 | 说明 |
| --- | --- |
| [TASK_STANDARD.md](standards/TASK_STANDARD.md) | 应用接入与任务开发标准（§7 逐任务清单由测试守卫） |
| [TASK_RESULT_STANDARD.md](standards/TASK_RESULT_STANDARD.md) | 任务结果语义与返回值统一标准（D/L/U/F） |
| [TASK_CATALOG.md](standards/TASK_CATALOG.md) | 任务声明、参数声明与任务目录摘要 |

## architecture/ — 架构与机制

| 文档 | 说明 |
| --- | --- |
| [ARCHITECTURE.md](architecture/ARCHITECTURE.md) | 总体架构、算法、标定与扩展指南 |
| [MODULE_ARCHITECTURE.md](architecture/MODULE_ARCHITECTURE.md) | 模块、叠加控件、页面门面契约 |
| [CONTROL_STORE.md](architecture/CONTROL_STORE.md) | 控制面 SQLite 主库结构 |
| [JOB_FILE.md](architecture/JOB_FILE.md) | 作业文件模式与结果字段 |
| [AGENT_CONNECTION.md](architecture/AGENT_CONNECTION.md) | 代理连接、设备接入与身份 |
| [AGENT_JOBS.md](architecture/AGENT_JOBS.md) | 代理作业进程、日志续传与结果 |
| [DISPATCH_RECOVERY.md](architecture/DISPATCH_RECOVERY.md) | 派发、租约、恢复与人工处理 |
| [SCHEDULING.md](architecture/SCHEDULING.md) | 模板、设备组与定时调度 |
| [DEVICE_SCREEN.md](architecture/DEVICE_SCREEN.md) | 设备截图查看 |
| [SCREEN_LIVE.md](architecture/SCREEN_LIVE.md) | 实时屏幕画面 |
| [DEPLOYMENT_UPGRADE.md](architecture/DEPLOYMENT_UPGRADE.md) | 部署、升级与数据保留策略 |

## web/ — Web 控制台

| 文档 | 说明 |
| --- | --- |
| [WEB_CONSOLE_USAGE.md](web/WEB_CONSOLE_USAGE.md) | 启动、登录与接口使用 |
| [WEB_MODULES.md](web/WEB_MODULES.md) | 模块与功能清单 |
| [WEB_CONSOLE_TASKS.md](web/WEB_CONSOLE_TASKS.md) | 控制台收尾任务清单（剩余人工项） |
| [WEB_ROADMAP.md](web/WEB_ROADMAP.md) | 核心业务完善方案（P0/P2 已实施，P1 起未开始） |

## apps/ — 应用任务标定

### hema（河马剧场）

| 文档 | 说明 |
| --- | --- |
| [HEMA_TASKS.md](apps/hema/HEMA_TASKS.md) | 河马剧场金币任务分析总览 |
| [HEMA_SIGNIN.md](apps/hema/HEMA_SIGNIN.md) | `daily-signin` 今日签到 |
| [HEMA_SPLIT_COIN.md](apps/hema/HEMA_SPLIT_COIN.md) | `split-coin` 平分金币 |
| [HEMA_SURPRISE_SIGNIN.md](apps/hema/HEMA_SURPRISE_SIGNIN.md) | `surprise-signin` 惊喜签到额外领 |
| [HEMA_WATCH_DRAMA.md](apps/hema/HEMA_WATCH_DRAMA.md) | `watch-drama` 看剧任务 |
| [HEMA_FLIP_CARD.md](apps/hema/HEMA_FLIP_CARD.md) | `flip-card` 翻卡领积分 |
| [HEMA_WELFARE_LOCATOR.md](apps/hema/HEMA_WELFARE_LOCATOR.md) | 福利中心统一定位方案 |
| [HEMA_ALIGNMENT_PLAN.md](apps/hema/HEMA_ALIGNMENT_PLAN.md) | 对齐快手机制的分步实施计划（P5 真机验收待执行） |

### kuaishou（快手极速版）

| 文档 | 说明 |
| --- | --- |
| [KUAISHOU_COIN_SPLIT.md](apps/kuaishou/KUAISHOU_COIN_SPLIT.md) | `coin-split` 投币瓜分百亿金币 |
| [KUAISHOU_LUCKY_DRAW.md](apps/kuaishou/KUAISHOU_LUCKY_DRAW.md) | `lucky-draw` 天天抽大奖 |

### douyin（抖音极速版）

| 文档 | 说明 |
| --- | --- |
| [DOUYIN_SIGNIN.md](apps/douyin/DOUYIN_SIGNIN.md) | `signin` 新人签到领金币（含自绘面板与 OCR 约定） |
| [DOUYIN_RESERVE.md](apps/douyin/DOUYIN_RESERVE.md) | `reserve` 预约领金币/领金币：真机验证记录与实现说明 |
| [DOUYIN_WATCH_AD.md](apps/douyin/DOUYIN_WATCH_AD.md) | `watch-ad` 看广告赚金币：真机验证记录与实现说明 |
| [DOUYIN_WATCH_VIDEO.md](apps/douyin/DOUYIN_WATCH_VIDEO.md) | `watch-video` 看视频赚金币：右上角金币控件标定与领取流程 |

## archive/ — 归档（已实施 / 历史记录）

以下文档描述的工作已完成或为一次性记录，保留作历史参考；现行规则以上面各目录为准。

| 文档 | 归档原因 |
| --- | --- |
| [HEMA_WELFARE_HOME_PLAN.md](archive/HEMA_WELFARE_HOME_PLAN.md) | 已实施（2026-12-17） |
| [HOT_DRAMA_PLAN.md](archive/HOT_DRAMA_PLAN.md) | 看热门短剧任务已实现 |
| [TASK_RECOVERY_PLAN.md](archive/TASK_RECOVERY_PLAN.md) | 结果语义与框架恢复已实施，现行标准见 TASK_RESULT_STANDARD |
| [TASK_STATUS_PLAN.md](archive/TASK_STATUS_PLAN.md) | 已按方案实施（2026-12-18） |
| [UI_UPGRADE_PROPOSAL.md](archive/UI_UPGRADE_PROPOSAL.md) | 已实施（2026-12-25） |
| [WEB_CONSOLE_PLAN.md](archive/WEB_CONSOLE_PLAN.md) | 步骤 0–12 主体已实现 |
| [WEB_CONSOLE_IMPLEMENTATION_ORDER.md](archive/WEB_CONSOLE_IMPLEMENTATION_ORDER.md) | 对应 WEB_CONSOLE_PLAN 的实施顺序，已完成 |
| [WEB_TEMPLATE_EDITOR_PLAN.md](archive/WEB_TEMPLATE_EDITOR_PLAN.md) | 模板编辑器改造已实施 |
| [REPORT_201_2026-12-20.md](archive/REPORT_201_2026-12-20.md) | 一次性故障分析报告 |
| [REGRESSION.md](archive/REGRESSION.md) | 2026-12-11 真机回归记录 |
| [prototypes/stats-ui-redesign.html](archive/prototypes/stats-ui-redesign.html) | 统计页交互原型（静态资源） |
