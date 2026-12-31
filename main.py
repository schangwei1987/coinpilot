# -*- coding: utf-8 -*-
"""入口：打开应用，在起点页（快手「去赚钱」/ 河马「福利中心」）执行任务。

实际逻辑在 coinpilot 包：
    coinpilot/device.py   设备层（uiautomator2 / adb）
    coinpilot/navigator.py 识别 / 退出 / 重启 + 页面门面
    coinpilot/tasks/      任务实现
    coinpilot/runner.py   调度
    👉 完整设计见 docs/architecture/ARCHITECTURE.md

常用命令：
    python main.py                     # 打开 → 去赚钱 → 依次执行全部任务
    python main.py --tasks watch-ad    # 只跑「看广告得金币」
    python main.py --tasks watch-ad-video  # 只跑「刷广告视频赚金币」（旧 X/50）
    python main.py --tasks watch-continuous-ad  # 只跑「连续刷广告得金币」
    python main.py --tasks watch-short-drama    # 只跑「看短剧领金币」
    python main.py --tasks checkin-phone        # 只跑「连续打卡白拿新款手机」
    python main.py --tasks watch-novel          # 只跑「看小说领金币」
    python main.py --tasks claim-chest # 只跑「领取宝箱」
    python main.py --tasks watch-video # 只跑「看视频任务」
    python main.py --open-only         # 只打开并停在应用起点页（快手去赚钱 / 河马福利中心）
    python main.py --list-tasks        # 列出所有应用的可用任务
    python main.py --list-tasks --app hema  # 只列出河马剧场的可用任务
    python main.py --list-apps         # 列出可用应用
    python main.py --app kuaishou --tasks watch-ad  # 指定应用跑临时任务
    python main.py --app hema --tasks watch-drama       # 河马剧场看剧（v1）
    python main.py --app hema --tasks daily-signin      # 河马剧场今日签到
    python main.py --config configs/daily.toml          # 按配置逐项执行并循环（快手 + 河马）
    python main.py --config configs/daily.toml --only-apps hema  # 只执行河马剧场签到 + 看剧
    python main.py --config configs/daily.toml --fleet configs/devices.toml  # 多设备
    python main.py --config configs/daily.toml --devices 192.168.1.5:5555,192.168.1.6:5555
    python main.py --config configs/daily.toml --status # 查看当天任务级断点
    python main.py --config configs/daily.toml --fresh  # 归档断点后重新开始
    python main.py --config configs/daily.toml --dry-run # 只查看随机抽样结果
    python main.py --config configs/daily.toml --rounds 1 # 临时只跑 1 轮
    python main.py --max-videos 3      # 调试：最多看 3 个视频
    python main.py --max-ads 1         # 调试：最多看 1 个广告
    python main.py --max-ad-videos 3   # 调试：最多看 3 个广告视频
    python main.py -s 192.168.1.5:5555 # 指定无线设备
"""
import sys

from coinpilot.cli import main

if __name__ == "__main__":
    sys.exit(main())
