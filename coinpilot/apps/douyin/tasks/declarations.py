# -*- coding: utf-8 -*-
"""抖音极速版任务声明：展示信息、参数约束和执行策略。"""
from __future__ import annotations

from ....tasks.declaration import ParamSpec, TaskDeclaration


_SIGNIN = (
    ParamSpec("enter_timeout", "float", "打开面板超时",
              "点击底部「赚钱」浮标后等待赚钱任务面板出现的最长时间。",
              default=8.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("popup_timeout", "float", "签到确认超时",
              "点击「去签到」后等待签到浮层（明日签到/签到奖励）的最长时间。",
              default=8.0, minimum=0, unit="秒"),
    ParamSpec("close_timeout", "float", "关闭浮层超时",
              "关闭签到浮层时的等待时间。",
              default=4.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("scan_swipes", "int", "最多下滑屏数",
              "在赚钱任务面板里找不到签到行时最多下滑几屏。",
              default=4, minimum=0, advanced=True, unit="屏"),
    ParamSpec("scroll_interval", "float", "下滑间隔",
              "面板每滑一屏后的等待时间。",
              default=0.8, minimum=0, advanced=True, unit="秒"),
)


_RESERVE = (
    ParamSpec("enter_timeout", "float", "打开面板超时",
              "点击任务行按钮后等待「天天预约领金币」页出现的最长时间。",
              default=8.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("popup_timeout", "float", "确认弹窗超时",
              "点击「立即预约领取」或「继续预约明日金币」后等待预约/领奖"
              "确认（弹窗或倒计时）的最长时间。",
              default=8.0, minimum=0, unit="秒"),
    ParamSpec("close_timeout", "float", "关闭弹窗超时",
              "关闭「恭喜预约成功」弹窗时的等待时间。",
              default=4.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("scan_swipes", "int", "最多下滑屏数",
              "在赚钱任务面板里找不到预约行时最多下滑几屏。",
              default=4, minimum=0, advanced=True, unit="屏"),
    ParamSpec("scroll_interval", "float", "下滑间隔",
              "面板每滑一屏后的等待时间。",
              default=0.8, minimum=0, advanced=True, unit="秒"),
    ParamSpec("claim_mode", "string", "领取方式",
              "第二天领金币的方式：video=看视频10秒领（收益最大，默认），"
              "direct=直接领（降级）。",
              default="video", choices=("video", "direct"), unit=""),
    ParamSpec("video_timeout", "float", "视频领取超时",
              "看视频领取后等待奖励确认的最长秒数。",
              default=30.0, minimum=0, advanced=True, unit="秒"),
)


_WATCH_AD = (
    ParamSpec("enter_timeout", "float", "打开页面超时",
              "点击「去观看」后等待激励广告页出现、以及回面板复核的最长时间。",
              default=8.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("ad_timeout", "float", "广告超时",
              "等待广告播完（右上角出现「领取成功 ×」/「已领取 ×」）的"
              "最长时间；实测广告 12~20 秒。",
              default=60.0, minimum=0, unit="秒"),
    ParamSpec("close_timeout", "float", "关闭超时",
              "点广告关闭后等挽留弹窗出现、点「坚持退出」后等回到赚钱任务"
              "面板的最长时间。",
              default=8.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("popup_timeout", "float", "奖励弹窗超时",
              "回到面板后等待「恭喜累计获得奖励」弹窗出现的最长时间"
              "（没有弹窗时不点击）。",
              default=3.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("retention_threshold", "int", "续看奖励阈值",
              "挽留弹窗「再看一个视频额外获得 +N金币」的金额 N 大于该值时点"
              "「领取奖励」继续看下一条广告（金币收益最大化），否则点"
              "「坚持退出」；金额读不到按「坚持退出」处理。",
              default=500, minimum=0, unit="金币"),
    ParamSpec("max_rounds", "int", "最多看几条广告",
              "单次任务最多连续看几条广告（含第一条）；达到上限后挽留弹窗"
              "只点「坚持退出」。",
              default=4, minimum=1, unit="条"),
    ParamSpec("scan_swipes", "int", "最多下滑屏数",
              "在赚钱任务面板里找不到看广告行时最多下滑几屏。",
              default=4, minimum=0, advanced=True, unit="屏"),
    ParamSpec("scroll_interval", "float", "下滑间隔",
              "面板每滑一屏后的等待时间。",
              default=0.8, minimum=0, advanced=True, unit="秒"),
)


_WATCH_VIDEO = (
    ParamSpec("enter_timeout", "float", "打开页面超时",
              "回到首页信息流、打开赚钱任务面板、领取后复核的最长秒数。",
              default=8.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("sample_interval", "float", "采样间隔",
              "读取右上角金币控件的间隔（秒）；实测新视频每 5 秒 +40 金币，"
              "间隔过大容易漏判。",
              default=5.0, minimum=1, advanced=True, unit="秒"),
    ParamSpec("epsilon", "int", "产出阈值",
              "两次采样金币累计值差小于该值视为没有产出。",
              default=1, minimum=0, advanced=True, unit="金币"),
    ParamSpec("stall_samples", "int", "无产出确认次数",
              "连续多少次采样没有产出才判定该视频结束并上滑。",
              default=2, minimum=1, advanced=True, unit="次"),
    ParamSpec("grace", "float", "新视频等待",
              "上滑后等新视频开始计费的秒数，期间不采样。",
              default=4.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("max_watch_per_video", "float", "单视频最长观看",
              "单个视频最长观看秒数（安全阀）。",
              default=45.0, minimum=1, advanced=True, unit="秒"),
    ParamSpec("max_videos", "int", "最多看多少个视频",
              "调试用上限；0 表示不限制（按无产出 / 时长结束）。",
              default=0, minimum=0, advanced=True, unit="个"),
    ParamSpec("max_minutes", "float", "最长观看时长",
              "本次任务最长观看分钟数（安全阀）；0 表示不限制。",
              default=30.0, minimum=0, unit="分钟"),
    ParamSpec("max_dead_videos", "int", "连续无产出上限",
              "连续多少个视频没有产生金币后结束任务。",
              default=8, minimum=1, unit="个"),
    ParamSpec("claim_every_videos", "int", "领取检查间隔",
              "每看多少个视频回一次赚钱任务面板检查「立即领取」；0 表示不检查。",
              default=5, minimum=0, unit="个"),
    ParamSpec("claim_max_empty", "int", "空检查上限",
              "连续多少次没有可领奖励后本次不再检查面板。",
              default=3, minimum=1, advanced=True, unit="次"),
    ParamSpec("scan_swipes", "int", "最多下滑屏数",
              "在赚钱任务面板里找不到看视频卡片时最多下滑几屏。",
              default=4, minimum=0, advanced=True, unit="屏"),
    ParamSpec("scroll_interval", "float", "下滑间隔",
              "面板每滑一屏后的等待时间。",
              default=0.8, minimum=0, advanced=True, unit="秒"),
    ParamSpec("swipe_delay_min", "float", "上滑最小间隔",
              "判定无产出到上滑之间的最小随机延时。",
              default=1.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("swipe_delay_max", "float", "上滑最大间隔",
              "判定无产出到上滑之间的最大随机延时。",
              default=3.0, minimum=0, advanced=True, unit="秒"),
)


TASK_DECLARATIONS = {
    "signin": TaskDeclaration(
        key="signin",
        label="新人签到领金币",
        description="在赚钱任务面板完成「新人签到领金币」：点「去签到」后签到"
                    "奖励立即到账，只点一次；已签到（按钮变为「去查看」）时"
                    "直接跳过。",
        resume_policy="checkpoint",
        estimate_minutes=(1, 2),
        params=_SIGNIN,
    ),
    "reserve": TaskDeclaration(
        key="reserve",
        label="预约领金币",
        description="在赚钱任务面板完成「预约领金币 / 领金币」两天循环：第一天"
                    "点「去预约」→「立即预约领取」完成预约；第二天点「去领取」"
                    "按看视频领取（默认，收益最大）或直接领拿到金币后，点"
                    "「继续预约明日金币」直接完成明日预约；已预约（按钮为"
                    "「已预约」）时直接跳过。",
        resume_policy="checkpoint",
        estimate_minutes=(1, 3),
        params=_RESERVE,
    ),
    "watch-ad": TaskDeclaration(
        key="watch-ad",
        label="看广告赚金币",
        description="在赚钱任务面板完成「看广告赚金币」：点「去观看」进入激励"
                    "广告，等广告播完（右上角出现「领取成功 ×」/「已领取 ×」）"
                    "后点关闭；挽留弹窗「再看一个视频额外获得 +N金币」按"
                    "收益最大化处理（N 大于阈值时点「领取奖励」再看一条，"
                    "否则点「坚持退出」）；回面板关掉可能出现的奖励弹窗并确认"
                    "行进入 20 分钟冷却（按钮变倒计时）；冷却中（按钮为 MM:SS）"
                    "时直接跳过。",
        resume_policy="checkpoint",
        estimate_minutes=(1, 2),
        params=_WATCH_AD,
    ),
    "watch-video": TaskDeclaration(
        key="watch-video",
        label="看视频赚金币",
        description="在首页信息流连续看视频：右上角金币控件每 5 秒读一次累计值，"
                    "不涨就上滑下一个；每看若干个视频回赚钱任务面板看"
                    "「连续看视频30天赚44元」卡片，按钮为「立即领取」时领取当日"
                    "里程碑奖励（弹窗「开心收下」）；没有完成态，按视频数、"
                    "时长或无产出上限结束。",
        resume_policy="always",
        estimate_minutes=(10, 60),
        params=_WATCH_VIDEO,
    ),
    "coin-balance": TaskDeclaration(
        key="coin-balance",
        label="读取金币余额",
        description="读取赚钱任务面板顶部「金币收益」的金币余额快照，供收益"
                    "统计使用；只读、不点击、不领取，绝不读取「现金收益」。",
        resume_policy="always",
        estimate_minutes=(0, 1),
        params=(),
    ),
}
