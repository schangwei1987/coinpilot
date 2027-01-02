# -*- coding: utf-8 -*-
"""河马剧场「翻卡领积分」：入口定位、浮层解析、广告关闭与任务流程测试。"""
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.hema import HEMA
from coinpilot.apps.hema import spec as config
from coinpilot.apps.hema.modules import ad, welfare
from coinpilot.apps.hema.modules.ids import ModuleId
from coinpilot.apps.hema.modules.welfare import (WelfareTaskRow,
                                                flip_card_dialog,
                                                flip_card_row_state,
                                                flip_card_state_with_locator)
from coinpilot.apps.hema.modules.ad import (find_abandon_confirm_action,
                                            find_skip_action)
from coinpilot.apps.hema.modules.welfare_locator import OcrLine
from coinpilot.apps.hema.tasks import flip_card as flip_module
from coinpilot.apps.hema.tasks.flip_card import FlipCardTask
from coinpilot.apps.hema.tasks.registry import TASK_ALIASES, TASK_SPECS
from coinpilot.cli import build_parser, build_task_params
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import TaskStatus, TaskUnavailableError


WINDOW = (1080, 2340)
ROW_BUTTON = (807, 1012, 1017, 1114)
DIALOG_CONTINUE = (453, 1377, 925, 1504)
DIALOG_LEFT = (155, 1377, 429, 1504)
DIALOG_CLOSE = (896, 609, 965, 678)
SKIP_BOUNDS = (927, 192, 1026, 243)
CONFIRM_EXIT = (554, 1131, 862, 1258)
AD_ACTIVITY = ("com.dz.hmjc/com.bytedance.sdk.openadsdk.core.component."
               "reward.activity.TTRewardVideoActivity")
AD_FULLSCREEN_ACTIVITY = ("com.dz.hmjc/com.bytedance.sdk.openadsdk.core."
                          "component.reward.activity.TTFullScreenVideoActivity")
ADBID_ACTIVITY = "com.dz.hmjc/com.adbid.adx.activity.RewardedVideoActivity"
ADBID_X = (995, 105, 1055, 165)
ADBID_EXIT = (220, 1360, 820, 1450)
MAPLEHAZE_ACTIVITY = ("com.dz.hmjc/com.maplehaze.adsdk.video."
                      "MHRewardVideoNewActivity")
MAPLEHAZE_ABANDON = (408, 1743, 672, 1910)
MAPLEHAZE_COUNTDOWN = (144, 184, 390, 259)
MAPLEHAZE_MUTE = (850, 184, 922, 256)
MAPLEHAZE_CLOSE = (962, 184, 1034, 256)
SIGMOB_ACTIVITY = ("com.dz.hmjc/com.sigmob.sdk.base.common."
                   "PortraitAdActivity")
BEIZI_ACTIVITY = ("com.dz.hmjc/com.beizi.ad.v2.activity."
                  "BeiZiNewRewardVideoActivity")
BEIZI_CLOSE = (598, 203, 1037, 289)
BAIDU_ACTIVITY = ("com.dz.hmjc/com.baidu.mobads.sdk.api."
                  "MobRewardVideoActivity")
UBIX_ACTIVITY = "com.dz.hmjc/com.ubix.ssp.open.comm.UBiXVideoActivity"
OCTOPUS_ACTIVITY = ("com.dz.hmjc/com.octopus.ad.internal.activity."
                    "StopoverDialogActivity")
OCTOPUS_RESUME = (403, 1579, 683, 1626)
CORNER_RIGHT = (972, 164, 1036, 256)
CORNER_LEFT = (43, 164, 107, 256)


def node(text: str = "", bounds: str = "[0,0][10,10]", clickable: bool = False,
         rid: str = "", cls: str = "android.widget.TextView",
         desc: str = "") -> str:
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" bounds="{bounds}" '
            f'clickable="{str(clickable).lower()}" />')


def make_screen(xml: str, activity: str = config.WELFARE_ACTIVITY,
                pkg: str = config.APP_PACKAGE) -> Screen:
    return Screen(pkg, activity, xml, parse_nodes(xml))


def flip_welfare_xml(button: str = "领金币", row_y: int = 1000,
                     chest: bool = False) -> str:
    parts = [
        node("福利中心", bounds="[50,156][273,212]"),
        node("积分余额", bounds="[63,303][540,354]", clickable=True),
        node("日常任务", bounds="[27,522][1053,636]"),
        node("翻卡领积分 最高9999",
             bounds=f"[63,{row_y}][789,{row_y + 69}]"),
        node("翻卡看视频，翻多少张，赢多少位数的积分!",
             bounds=f"[63,{row_y + 75}][729,{row_y + 120}]"),
        node(button, bounds=f"[807,{row_y + 12}][1017,{row_y + 114}]",
             clickable=True),
        node("翻千位", bounds=f"[63,{row_y + 240}][219,{row_y + 282}]"),
        node("翻百位", bounds=f"[327,{row_y + 240}][486,{row_y + 282}]"),
        node("翻十位", bounds=f"[594,{row_y + 240}][753,{row_y + 282}]"),
        node("个位", bounds=f"[861,{row_y + 240}][1017,{row_y + 282}]"),
    ]
    if chest:
        parts.append(node(
            "", bounds="[824,2058][1051,2260]", clickable=True,
            rid="com.dz.hmjc:id/boxTask_ll", cls="android.widget.LinearLayout"))
        parts.append(node(
            "点击领10金币", bounds="[824,2194][1051,2257]",
            rid="com.dz.hmjc:id/boxTaskTv"))
    return "".join(parts)


def cooldown_xml() -> str:
    return (node("福利中心", bounds="[50,156][273,212]")
            + node("日常任务", bounds="[27,522][1053,636]")
            + node("距下次翻卡", bounds="[63,1860][324,1929]")
            + node("00", bounds="[339,1869][384,1917]")
            + node("翻卡看视频，最高可领9999积分",
                   bounds="[63,1944][558,1992]")
            + node("如有疑问参考《活动规则》",
                   bounds="[300,2178][780,2202]"))


def dialog_xml(variant: str = "initial",
               continue_text: str = "继续看视频翻百位",
               has_continue: bool = True) -> str:
    parts = [node(
        "", bounds="[0,0][1080,2340]", clickable=True,
        rid="com.dz.hmjc:id/dlContinueDialog",
        cls="android.view.ViewGroup")]
    if variant == "initial":
        parts.extend([
            node("今天已翻出78金币", bounds="[158,1128][922,1217]",
                 rid="com.dz.hmjc:id/tvCoinTip1"),
            node("还有2次翻卡机会", bounds="[158,1217][922,1306]",
                 rid="com.dz.hmjc:id/tvCoinTip2"),
        ])
        left = "立即领取"
    elif variant == "result":
        parts.extend([
            node("运气爆棚，恭喜你翻出", bounds="[115,1041][965,1118]",
                 rid="com.dz.hmjc:id/tvTitle"),
            node("78", bounds="[380,1100][560,1220]"),
            node("金币", bounds="[589,1242][681,1304]"),
        ])
        left = "放弃翻卡"
    elif variant == "incomplete":
        parts.append(node(
            "你未完成，可继续翻卡获得金币", bounds="[158,1075][922,1213]",
            rid="com.dz.hmjc:id/tvCenterCoinTip"))
        left = "立即领取"
    elif variant == "unlock":
        parts.append(node(
            "恭喜你，开始解锁视频翻金币~ 翻得越多，翻出金币越多！",
            bounds="[158,1112][922,1250]",
            rid="com.dz.hmjc:id/tvCenterCoinTip"))
        left = "放弃翻卡"
    else:
        left = "立即领取"
    parts.append(node(
        left, bounds="[155,1377][429,1504]", clickable=True,
        rid="com.dz.hmjc:id/btnStyle2Left", cls="android.widget.Button"))
    if has_continue:
        parts.append(node(
            continue_text, bounds="[453,1377][925,1504]", clickable=True,
            rid="com.dz.hmjc:id/btnStyle2Right",
            cls="android.widget.Button"))
    parts.append(node(
        "", bounds="[896,609][965,678]", clickable=True,
        rid="com.dz.hmjc:id/imgContinueClose",
        cls="android.widget.ImageView"))
    return "".join(parts)


def ad_xml(skip_text: str = "跳过",
           skip_bounds: str = "[927,192][1026,243]",
           with_skip: bool = True) -> str:
    parts = [node("穿山甲", bounds="[0,138][1080,2202]",
                  cls="android.webkit.WebView")]
    if with_skip:
        parts.append(node(skip_text, bounds=skip_bounds))
    parts.append(node("立即前往", bounds="[99,1566][981,1734]",
                      clickable=True, cls="android.widget.Button"))
    parts.append(node("继续试玩", bounds="[217,1131][525,1258]",
                      clickable=True, cls="android.widget.Button"))
    return "".join(parts)


LIVE_AD_TOP_LEFT_X = (57, 147, 117, 210)
LIVE_AD_SPEAKER = (969, 147, 1023, 201)


def live_ad_xml() -> str:
    """0.202 实测穿山甲全屏直播广告：左上角匿名 X，右上角静音图标。"""
    return (node("", bounds="[57,147][117,210]", clickable=False,
                 cls="android.widget.Image")
            + node("", bounds="[969,147][1023,201]", clickable=False,
                   cls="android.widget.Image")
            + node("直播中", bounds="[33,276][162,336]")
            + node("任务已完成，恭喜你获得奖励", bounds="[220,250][780,320]")
            + node("广告", bounds="[45,2200][120,2240]"))


def adbid_xml(with_dialog: bool = False) -> str:
    parts = [
        node("LM广告", bounds="[45,1775][140,1810]"),
        node("剩余 9s 可获取奖励", bounds="[780,115][980,160]"),
        node("", bounds="[995,105][1055,165]", clickable=True,
             cls="android.widget.ImageView"),
        node("我要更快拿奖", bounds="[220,1300][820,1400]", clickable=True,
             cls="android.widget.Button"),
    ]
    if with_dialog:
        parts.extend([
            node("温馨提示", bounds="[420,850][660,910]"),
            node("继续观看 9s 可获得奖励", bounds="[300,990][780,1050]"),
            node("继续观看", bounds="[220,1220][820,1310]", clickable=True,
                 cls="android.widget.Button"),
            node("坚持退出", bounds="[220,1360][820,1450]", clickable=True,
                 cls="android.widget.Button"),
        ])
    return "".join(parts)


def maplehaze_xml(with_abandon: bool = True) -> str:
    """2026-12-30 现场：Maplehaze 互动激励视频「点击宝箱 解锁福利」浮层。"""
    parts = [
        node("恭喜获得限时福利", bounds="[101,569][979,813]"),
        node("点击宝箱 解锁福利", bounds="[120,980][960,1100]"),
        node("23S后可领取奖励", bounds="[90,150][420,200]"),
        node("", bounds="[0,138][1080,2340]", clickable=True,
             rid="com.dz.hmjc:id/mh_reward_box_layout",
             cls="android.view.ViewGroup"),
    ]
    if with_abandon:
        parts.append(node("放弃福利", bounds="[408,1743][672,1910]",
                          clickable=True,
                          rid="com.dz.hmjc:id/mh_reward_give_up"))
    return "".join(parts)


def maplehaze_countdown_xml(seconds: int = 21) -> str:
    """2027-01-02 现场：Maplehaze 激励视频倒计时页（放弃福利后）。"""
    return (node(f"{seconds}S后可领取奖励", bounds="[144,184][390,259]",
                 rid="com.dz.hmjc:id/sdk_reward_countdown")
            + node("摇动或点击", bounds="[432,1088][647,1146]")
            + node("", bounds="[850,184][922,256]", clickable=True,
                   rid="com.dz.hmjc:id/mh_reward_sdk_reward_mute",
                   cls="android.widget.ImageView")
            + node("", bounds="[962,184][1034,256]", clickable=True,
                   rid="com.dz.hmjc:id/sdk_reward_close",
                   cls="android.widget.ImageView"))


def sigmob_endcard_xml() -> str:
    """2027-01-02 现场：Sigmob 结束卡（Endcard112 WebView，X 不在树里）。"""
    return (node("Endcard112", bounds="[0,117][1080,2310]",
                 cls="android.webkit.WebView")
            + node("b9fe9de9aa98242908cb9e26d44f2e35",
                   bounds="[0,117][1080,2310]", cls="android.widget.Image")
            + node("立即下载", bounds="[186,1980][831,2133]", clickable=True,
                   rid="endcard_btn")
            + node("", bounds="[829,166][959,252]", clickable=True,
                   cls="android.view.View"))


def octopus_stopover_xml() -> str:
    """2027-01-01 0.201 实测 Octopus 插屏「点击去逛 即刻提前领取」浮层。"""
    return (node("点击去逛 即刻提前领取", bounds="[212,759][590,917]")
            + node("15秒", bounds="[471,730][677,853]")
            + node("红果", bounds="[396,1044][488,1202]",
                   rid="com.dz.hmjc:id/tv_ad_title")
            + node("热门漫剧合集轻松找好剧", bounds="[255,1217][695,1271]",
                   rid="com.dz.hmjc:id/tv_ad_description")
            + node("立即前往", bounds="[212,1432][874,1562]", clickable=True,
                   rid="com.dz.hmjc:id/tv_button")
            + node("继续播放视频内容", bounds="[403,1579][683,1626]",
                   clickable=True, rid="com.dz.hmjc:id/tv_continue"))


def beizi_end_card_xml() -> str:
    """2026-12-30 0.202 实测 BeiZi 激励视频结束卡：顶部「已经获得奖励 ｜ 关闭」。"""
    return (node("已经获得奖励 ｜ 关闭", bounds="[598,203][1037,289]",
                 clickable=True,
                 rid="com.dz.hmjc:id/beizi_reward_video_ad_end_car_close_tv")
            + node("快手，拥抱每一种生活", bounds="[300,960][780,1010]")
            + node("点击或摇动跳转网页或APP", bounds="[230,1220][850,1290]")
            + node("广告", bounds="[960,2200][1030,2240]"))


def confirm_xml() -> str:
    return (node("再玩一会", bounds="[108,900][972,981]", desc="title_bottom")
            + node("奖励马上到手", bounds="[351,981][729,1055]",
                   desc="title_top_before")
            + node("继续试玩", bounds="[217,1131][525,1258]", clickable=True,
                   desc="continue_button")
            + node("残忍离开", bounds="[554,1131][862,1258]", clickable=True,
                   desc="exit_button"))


KWAD_ACTIVITY = ("com.dz.hmjc/com.kwad.sdk.api.proxy.app."
                 "KsRewardVideoActivity")
KWAD_SKIP = (919, 174, 999, 228)
KWAD_EXIT = (137, 1282, 523, 1429)
KWAD_REWARD = (558, 1282, 944, 1429)


def kwad_xml(with_dialog: bool = False,
             creative: str = "张姐瞧侽题（回私信）",
             countdown: str = "7秒后可领取奖励",
             jitter: int = 0,
             with_close_ad: bool = False) -> str:
    """2027-01-02 0.201 现场：快手联盟激励视频 KsRewardVideoActivity。

    点「跳过」弹挽留弹窗「体验几秒就能获得奖励 / 确定退出吗？」+
    「坚持退出」/「去领奖励」；右侧信息流素材会轮播（文案与 1px bounds）。
    """
    parts = [
        node(countdown, bounds="[520,161][860,242]"),
        node("跳过", bounds="[919,174][999,228]", clickable=True),
        node(creative, bounds="[106,1226][973,1312]"),
        node("私信咨询",
             bounds=f"[{807 + jitter},2117][{1013 - jitter},2160]",
             clickable=True),
        node("奖励马上到", bounds="[106,728][973,852]"),
        node("广告", bounds="[131,1998][187,2032]"),
    ]
    if with_close_ad:
        parts.append(node("关闭广告", bounds="[203,1569][876,1674]",
                          clickable=True))
    if with_dialog:
        parts.extend([
            node("体验几秒就能获得奖励", bounds="[225,1052][855,1137]"),
            node("确定退出吗？", bounds="[351,1137][729,1213]"),
            node("坚持退出", bounds="[137,1282][523,1429]", clickable=True),
            node("去领奖励", bounds="[558,1282][944,1429]", clickable=True),
        ])
    return "".join(parts)


SMARTDIGIMKT_ACTIVITY = ("com.dz.hmjc/com.smartdigimkt.sdk.basead.ui."
                         "ATPortraitActivity")


def landing_xml() -> str:
    """2027-01-02 深夜现场：smartdigimkt 摇一摇 offer 落地页。

    页面里只有 ``sdm_myoffer_*`` 素材与「点击查看详情」，没有任何关闭/跳过
    控件；点角落或正文都会跳三方应用，返回键也无效。
    """
    return (node("消解一天疲惫，平复心情，夜夜安稳",
                 bounds="[109,1412][971,1473]", clickable=True,
                 rid="sdm_myoffer_tv_banner_title")
            + node("安抚躁动情绪，清空杂念，静享深睡",
                   bounds="[109,1508][971,1549]", clickable=True,
                   rid="sdm_myoffer_tv_banner_desc")
            + node("摇动或点击后跳转三方应用/详情页",
                   bounds="[296,1987][835,2034]",
                   rid="sdm_myoffer_shake_text_hint_title")
            + node("点击查看详情", bounds="[110,2081][970,2202]",
                   cls="android.widget.Button",
                   rid="sdm_myoffer_cta_button_major"))


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def sleep(self, seconds):
        self.now += max(0.001, seconds)

    def monotonic(self):
        return self.now


class FakeView:
    def __init__(self, screen):
        self.screen = screen
        self.closed_modal_bounds = None
        self.on_close_modal = None

    def snapshot(self):
        return self.screen

    def is_visible(self, screen=None):
        return welfare.in_welfare_center_screen(screen or self.screen)

    def enter(self, timeout=None):
        return True

    def close_modal(self, timeout=None, is_open=None):
        is_open = welfare.signin_modal_open if is_open is None else is_open
        if not is_open(self.screen):
            return True
        node = welfare.find_modal_close(self.screen, WINDOW)
        if node is None:
            return False
        self.closed_modal_bounds = tuple(node.bounds)
        if self.on_close_modal is not None:
            self.on_close_modal(tuple(node.bounds))
        return not is_open(self.screen)


class ScriptedDevice:
    def __init__(self, view):
        self.view = view
        self.clicks = []
        self.backs = 0
        self.on_click = None
        self.on_back = None
        self.on_drag = None
        self.dump_xml = None
        self.screenshot_value = None
        self.screenshots = 0

    @contextmanager
    def adb_dump_mode(self):
        yield self

    def app_current(self):
        screen = self.view.screen
        return screen.pkg, screen.activity

    def dump(self):
        if self.dump_xml is not None:
            return self.dump_xml()
        return self.view.screen.xml

    def window_size(self):
        return WINDOW

    def click_bounds(self, bounds):
        self.clicks.append(tuple(bounds))
        if self.on_click is not None:
            self.on_click(tuple(bounds))

    def swipe(self, *args, **kwargs):
        pass

    def scroll_drag(self, x1, y1, x2, y2, duration=0.35, hold=0.18):
        if self.on_drag is not None:
            self.on_drag(x1, y1, x2, y2)

    def press_back(self):
        self.backs += 1
        if self.on_back is not None:
            self.on_back()

    def screenshot(self):
        self.screenshots += 1
        return self.screenshot_value


class FakeNav:
    def __init__(self, view, device):
        self.view_obj = view
        self.device = device
        self.ensure_ok = True
        self.ensure_targets = []

    def snapshot(self):
        return self.view_obj.screen

    def view(self, module_id):
        return self.view_obj if module_id is ModuleId.WELFARE else None

    def ensure(self, target=None, timeout=None, restarts=None):
        self.ensure_targets.append(target)
        if self.ensure_ok:
            self.view_obj.screen = make_screen(flip_welfare_xml())
        return self.ensure_ok


class FakeCtx:
    def __init__(self, view, device, nav):
        self.view = view
        self.device = device
        self.nav = nav
        self.app = HEMA

    def progress(self, label=""):
        return None


def make_ctx(screen=None, xml=None):
    if screen is None:
        screen = make_screen(flip_welfare_xml() if xml is None else xml)
    view = FakeView(screen)
    device = ScriptedDevice(view)
    nav = FakeNav(view, device)
    return FakeCtx(view, device, nav)


def make_task(**kwargs):
    defaults = dict(enter_timeout=0, dialog_timeout=0, ad_enter_timeout=0,
                    ad_wait_seconds=0, close_verify_timeout=0,
                    poll_interval=0.01, max_close_steps=4, max_flips=6,
                    max_incomplete_retries=2, claim_timeout=0,
                    max_attempts=1, max_scrolls=0, scroll_interval=0)
    defaults.update(kwargs)
    return FlipCardTask(**defaults)


def run_with_clock(task, ctx, clock=None):
    clock = clock or FakeClock()
    fake_time = SimpleNamespace(sleep=clock.sleep,
                                monotonic=clock.monotonic)
    with mock.patch.object(flip_module, "time", fake_time), \
            mock.patch.object(config, "WELFARE_CONTENT_WAIT", 0), \
            mock.patch.object(config, "WELFARE_CONTENT_POLL", 0), \
            mock.patch("coinpilot.apps.hema.modules.welfare_locator."
                       "time.sleep"):
        return task.run(ctx)


class FlipCardRowTest(unittest.TestCase):
    def test_title_rule_and_row_state(self):
        rule = welfare.task_title_rule("flip-card")
        self.assertTrue(rule.matches_title("翻卡领积分 最高9999"))
        self.assertTrue(rule.matches_title("翻卡领金币 最高9999"))
        self.assertFalse(rule.matches_title("开红包领积分 最高5万"))
        self.assertEqual(
            flip_card_row_state(WelfareTaskRow(
                title="翻卡领积分 最高9999", button_text="领金币")),
            "pending")
        self.assertEqual(
            flip_card_row_state(WelfareTaskRow(
                title="翻卡领积分 最高9999", button_text="领积分")),
            "pending")
        self.assertEqual(
            flip_card_row_state(WelfareTaskRow(
                title="翻卡领积分 最高9999", button_text="去领取")),
            "pending")
        self.assertEqual(
            flip_card_row_state(WelfareTaskRow(
                title="翻卡领积分 最高9999", button_text="已完成")),
            "done")
        self.assertEqual(
            flip_card_row_state(WelfareTaskRow(
                title="翻卡领积分 最高9999", button_text="去抽奖")),
            "unsupported")

    def test_non_clickable_entry_button_paired(self):
        """0.202 实测「领金币」节点 clickable=false，仍应识别为任务行。"""
        xml = (node("福利中心", bounds="[50,156][273,212]")
               + node("日常任务", bounds="[27,522][1053,636]")
               + node("翻卡领积分 最高9999",
                      bounds="[63,930][789,996]")
               + node("翻卡看视频，翻多少张，赢多少位数的积分!",
                      bounds="[63,1002][729,1047]")
               + node("领金币", bounds="[807,945][1017,1035]",
                      clickable=False))
        screen = make_screen(xml)
        locator = welfare.WelfareTaskLocator(
            mock.Mock(window_size=lambda: WINDOW), snapshot=lambda: screen,
            use_ocr=False)
        rows = [row for row in locator.visible_rows(screen)
                if welfare.FLIP_CARD_ROW_QUERY.matches(row)]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "领金币")
        self.assertEqual(rows[0].button_bounds, (807, 945, 1017, 1035))
        self.assertFalse(rows[0].button_clickable)
        self.assertEqual(flip_card_row_state(rows[0]), "pending")

    def test_non_clickable_go_complete_button_paired(self):
        """2026-12-30 实测：翻卡行右侧按钮变为置灰「去完成」，按标题仍能定位。"""
        xml = (node("福利中心", bounds="[50,156][273,212]")
               + node("日常任务", bounds="[27,522][1053,636]")
               + node("翻卡领积分 最高9999",
                      bounds="[63,708][789,774]")
               + node("翻卡看视频，翻多少张，赢多少位数的积分!",
                      bounds="[63,780][729,825]")
               + node("去完成", bounds="[807,723][1017,813]",
                      clickable=False)
               + node("翻个位", bounds="[861,987][1017,1029]"))
        screen = make_screen(xml)
        locator = welfare.WelfareTaskLocator(
            mock.Mock(window_size=lambda: WINDOW), snapshot=lambda: screen,
            use_ocr=False)
        rows = locator.visible_rows(screen, query=welfare.FLIP_CARD_ROW_QUERY)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "去完成")
        self.assertFalse(rows[0].button_clickable)
        self.assertEqual(rows[0].button_bounds, (807, 723, 1017, 813))
        self.assertEqual(flip_card_row_state(rows[0]), "pending")
        self.assertIsNotNone(
            locator.find(welfare.FLIP_CARD_QUERY, screen=screen,
                         allow_ocr=False))

    def test_title_anchored_lookup_ignores_unknown_button_text(self):
        """任务身份只看标题：右侧按钮文案换了/不在白名单也仍能找到该行。"""
        for button in ("去完成", "全新按钮文案", "立即翻牌"):
            xml = (node("福利中心", bounds="[50,156][273,212]")
                   + node("日常任务", bounds="[27,522][1053,636]")
                   + node("翻卡领积分 最高9999",
                          bounds="[63,708][789,774]")
                   + node("翻卡看视频，翻多少张，赢多少位数的积分!",
                          bounds="[63,780][729,825]")
                   + node(button, bounds="[807,723][1017,813]",
                          clickable=False))
            screen = make_screen(xml)
            locator = welfare.WelfareTaskLocator(
                mock.Mock(window_size=lambda: WINDOW),
                snapshot=lambda: screen, use_ocr=False)
            row = locator.find(welfare.FLIP_CARD_ROW_QUERY, screen=screen,
                               allow_ocr=False)
            self.assertIsNotNone(row, button)
            self.assertEqual(row.title, "翻卡领积分 最高9999")
            self.assertEqual(row.button_text, button)
        # 没有右侧动作节点视为行未渲染完整，不产出任务行。
        title_only = make_screen(
            node("日常任务", bounds="[27,522][1053,636]")
            + node("翻卡领积分 最高9999", bounds="[63,708][789,774]"))
        locator = welfare.WelfareTaskLocator(
            mock.Mock(window_size=lambda: WINDOW),
            snapshot=lambda: title_only, use_ocr=False)
        self.assertIsNone(locator.find(
            welfare.FLIP_CARD_ROW_QUERY, screen=title_only, allow_ocr=False))

    def test_start_card_bounds_for_disabled_button(self):
        xml = (node("福利中心", bounds="[50,156][273,212]")
               + node("日常任务", bounds="[27,522][1053,636]")
               + node("翻卡领积分 最高9999",
                      bounds="[63,1260][789,1326]")
               + node("翻卡看视频，翻多少张，赢多少位数的积分!",
                      bounds="[63,1332][729,1377]")
               + node("领金币", bounds="[807,1275][1017,1365]",
                      clickable=False)
               + node("", bounds="[861,1413][1017,1602]", clickable=True,
                      cls="android.view.View")
               + node("翻个位", bounds="[861,1539][1017,1581]")
               + node("", bounds="[594,1413][753,1602]", clickable=True,
                      cls="android.view.View")
               + node("翻十位", bounds="[594,1539][753,1581]"))
        screen = make_screen(xml)
        self.assertEqual(
            welfare.flip_card_start_card_bounds(screen, WINDOW),
            (861, 1413, 1017, 1602))
        plain = make_screen(node("翻卡领积分 最高9999",
                                 bounds="[63,1260][789,1326]"))
        self.assertIsNone(
            welfare.flip_card_start_card_bounds(plain, WINDOW))

    def test_start_card_open_detection(self):
        """未翻卡片显示「开」：DOM 与 OCR 两种来源都要能判断首次状态。"""
        dom_xml = (node("福利中心", bounds="[50,156][273,212]")
                   + node("领金币", bounds="[807,1275][1017,1365]",
                          clickable=True)
                   + node("开", bounds="[880,1440][1000,1520]")
                   + node("", bounds="[861,1413][1017,1602]", clickable=True,
                          cls="android.view.View")
                   + node("翻个位", bounds="[861,1539][1017,1581]"))
        self.assertTrue(welfare.flip_card_start_card_open(
            make_screen(dom_xml), WINDOW))
        # OCR：节点只有文字，「开」在「翻个位」上方。
        ocr_xml = (node("福利中心", bounds="[50,156][273,212]")
                   + node("开", bounds="[900,1440][1000,1510]", cls="ocr")
                   + node("翻个位", bounds="[861,1539][1017,1581]", cls="ocr"))
        self.assertTrue(welfare.flip_card_start_card_open(
            make_screen(ocr_xml), WINDOW))
        # 已翻过（显示数字，没有「开」）→ False。
        flipped_xml = (node("福利中心", bounds="[50,156][273,212]")
                       + node("7", bounds="[900,1440][1000,1510]", cls="ocr")
                       + node("翻个位", bounds="[861,1539][1017,1581]",
                              cls="ocr"))
        self.assertFalse(welfare.flip_card_start_card_open(
            make_screen(flipped_xml), WINDOW))

    def test_row_parser_pairs_title_desc_button(self):
        screen = make_screen(flip_welfare_xml())
        locator = welfare.WelfareTaskLocator(
            mock.Mock(window_size=lambda: WINDOW, swipe=lambda *a, **k: None),
            snapshot=lambda: screen, use_ocr=False)
        rows = [row for row in locator.visible_rows(screen)
                if welfare.FLIP_CARD_ROW_QUERY.matches(row)]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.title, "翻卡领积分 最高9999")
        self.assertEqual(row.description,
                         "翻卡看视频，翻多少张，赢多少位数的积分!")
        self.assertEqual(row.button_text, "领金币")
        self.assertEqual(row.button_bounds, ROW_BUTTON)

    def test_state_with_locator(self):
        for button, expected in (("领金币", "pending"),
                                 ("已完成", "done"),
                                 ("奇怪按钮", "unsupported")):
            screen = make_screen(flip_welfare_xml(button=button))
            locator = welfare.WelfareTaskLocator(
                mock.Mock(window_size=lambda: WINDOW),
                snapshot=lambda: screen, use_ocr=False)
            state, row = flip_card_state_with_locator(locator, screen)
            self.assertEqual(state, expected)
            self.assertIsNotNone(row)
        other = make_screen(node("今日签到 3888",
                                 bounds="[63,663][789,729]"))
        locator = welfare.WelfareTaskLocator(
            mock.Mock(window_size=lambda: WINDOW), snapshot=lambda: other,
            use_ocr=False)
        self.assertEqual(flip_card_state_with_locator(locator, other),
                         ("unknown", None))

    def test_chest_container_is_blocked_region(self):
        screen = make_screen(flip_welfare_xml(row_y=1980, chest=True))
        locator = welfare.WelfareTaskLocator(
            mock.Mock(window_size=lambda: WINDOW), snapshot=lambda: screen,
            use_ocr=False)
        row = locator.find(welfare.FLIP_CARD_QUERY, screen=screen,
                           allow_ocr=False)
        self.assertIsNotNone(row)
        # 行按钮与 boxTask_ll 重叠：不安全，必须滚动调整
        self.assertIsNone(locator.safe_click_bounds(row, screen=screen))

    def test_scroll_to_middle_moves_bottom_row_up(self):
        state = {"row_y": 1900}

        def rebuild():
            return make_screen(flip_welfare_xml(row_y=state["row_y"]))

        device = mock.Mock()
        device.window_size.return_value = WINDOW
        device.drag_calls = []

        def on_drag(x1, y1, x2, y2, **kwargs):
            device.drag_calls.append((x1, y1, x2, y2))
            state["row_y"] -= (y1 - y2)

        device.scroll_drag.side_effect = on_drag
        locator = welfare.WelfareTaskLocator(
            device, snapshot=rebuild, use_ocr=False)
        screen = rebuild()
        row = locator.find(welfare.FLIP_CARD_QUERY, screen=screen,
                           allow_ocr=False)
        self.assertIsNotNone(row)
        new_row, new_screen = locator.scroll_to_middle(
            welfare.FLIP_CARD_QUERY, row, screen=screen,
            y_min_ratio=config.FLIP_CARD_SAFE_Y_MIN_RATIO,
            y_max_ratio=config.FLIP_CARD_SAFE_Y_MAX_RATIO)
        self.assertIsNotNone(new_row)
        cy = (new_row.bounds[1] + new_row.bounds[3]) / 2.0
        self.assertGreaterEqual(cy, WINDOW[1] * 0.30)
        self.assertLessEqual(cy, WINDOW[1] * 0.65)
        self.assertGreaterEqual(len(device.drag_calls), 1)


class FlipCardDialogTest(unittest.TestCase):
    def test_variants_and_bounds(self):
        initial = flip_card_dialog(make_screen(dialog_xml("initial")))
        self.assertIsNotNone(initial)
        self.assertEqual(initial.variant, "initial")
        self.assertEqual(initial.continue_bounds, DIALOG_CONTINUE)
        self.assertEqual(initial.continue_text, "继续看视频翻百位")
        self.assertEqual(initial.claim_bounds, DIALOG_LEFT)
        self.assertIsNone(initial.abandon_bounds)
        self.assertEqual(initial.close_bounds, DIALOG_CLOSE)

        result = flip_card_dialog(make_screen(dialog_xml("result")))
        self.assertEqual(result.variant, "result")
        self.assertEqual(result.abandon_bounds, DIALOG_LEFT)
        self.assertIsNone(result.claim_bounds)

        incomplete = flip_card_dialog(make_screen(dialog_xml("incomplete")))
        self.assertEqual(incomplete.variant, "incomplete")
        self.assertEqual(incomplete.continue_bounds, DIALOG_CONTINUE)
        self.assertEqual(incomplete.claim_bounds, DIALOG_LEFT)

        final = flip_card_dialog(make_screen(
            dialog_xml("initial", has_continue=False)))
        self.assertEqual(final.variant, "initial")
        self.assertIsNone(final.continue_bounds)
        self.assertEqual(final.claim_bounds, DIALOG_LEFT)

        plain = flip_card_dialog(make_screen(flip_welfare_xml()))
        self.assertIsNone(plain)

        unlock = flip_card_dialog(make_screen(
            dialog_xml("unlock", continue_text="解锁看视频翻个位")))
        self.assertEqual(unlock.variant, "unlock")
        self.assertEqual(unlock.continue_text, "解锁看视频翻个位")
        self.assertEqual(unlock.continue_bounds, DIALOG_CONTINUE)
        self.assertEqual(unlock.abandon_bounds, DIALOG_LEFT)


class AdCloseHelperTest(unittest.TestCase):
    def test_skip_variants(self):
        for xml, expected in (
                (ad_xml("跳过", "[927,192][1026,243]"),
                 ("跳过", SKIP_BOUNDS)),
                (ad_xml("跳过", "[450,192][549,243]"),
                 ("跳过", (450, 192, 549, 243))),
                (ad_xml("| 跳过", "[885,186][1008,243]"),
                 ("| 跳过", (885, 186, 1008, 243)))):
            action = find_skip_action(make_screen(xml, AD_ACTIVITY), WINDOW)
            self.assertEqual(action, expected)
        self.assertIsNone(find_skip_action(
            make_screen(ad_xml(with_skip=False), AD_ACTIVITY), WINDOW))

    def test_skip_ignores_bottom_region(self):
        xml = ad_xml("跳过", "[900,1900][1000,1950]")
        self.assertIsNone(find_skip_action(make_screen(xml, AD_ACTIVITY),
                                           WINDOW))

    def test_abandon_confirm_carings(self):
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        self.assertEqual(find_abandon_confirm_action(confirm),
                         ("残忍离开", CONFIRM_EXIT))
        # 不能把「继续试玩」当确认按钮
        self.assertNotEqual(
            (find_abandon_confirm_action(confirm) or ("",))[0], "继续试玩")

    def test_abandon_confirm_sigmob_and_tencent(self):
        sigmob = make_screen(
            node("是否放弃领奖？", bounds="[200,900][880,1000]")
            + node("否", bounds="[150,1200][450,1300]", clickable=True)
            + node("是", bounds="[550,1200][850,1300]", clickable=True),
            AD_ACTIVITY)
        self.assertEqual(find_abandon_confirm_action(sigmob),
                         ("是", (550, 1200, 850, 1300)))
        tencent = make_screen(
            node("完整观看即可获得奖励 确认要离开吗？",
                 bounds="[150,900][930,1000]")
            + node("继续观看", bounds="[150,1200][450,1300]",
                   clickable=True)
            + node("放弃奖励离开", bounds="[550,1200][930,1300]",
                   clickable=True),
            AD_ACTIVITY)
        self.assertEqual(find_abandon_confirm_action(tencent),
                         ("放弃奖励离开", (550, 1200, 930, 1300)))

    def test_abandon_confirm_more_seconds_prompt(self):
        """2026-12-30 实测：穿山甲挽留弹窗「再看45秒可得奖励」+ 坚持退出。"""
        screen = make_screen(
            node("再看45秒可得奖励", bounds="[200,900][880,1000]")
            + node("继续观看", bounds="[137,1244][942,1386]",
                   clickable=True)
            + node("坚持退出", bounds="[413,1432][666,1570]",
                   clickable=True),
            AD_ACTIVITY)
        self.assertEqual(find_abandon_confirm_action(screen),
                         ("坚持退出", (413, 1432, 666, 1570)))

    def test_abandon_confirm_kwad_exit_dialog(self):
        """2027-01-02 0.201 实测：快手联盟挽留弹窗「确定退出吗？」。"""
        confirm = make_screen(kwad_xml(with_dialog=True), KWAD_ACTIVITY)
        self.assertEqual(find_abandon_confirm_action(confirm),
                         ("坚持退出", KWAD_EXIT))
        # 只有「去领奖励」/「跳过」的普通广告页不能被当成挽留弹窗
        self.assertIsNone(find_abandon_confirm_action(
            make_screen(kwad_xml(), KWAD_ACTIVITY)))

    def test_abandon_confirm_kwad_ignores_trap_button(self):
        """「去领奖励」是陷阱按钮，绝不作为确认按钮返回。"""
        confirm = make_screen(kwad_xml(with_dialog=True), KWAD_ACTIVITY)
        action = find_abandon_confirm_action(confirm)
        self.assertNotEqual(action[1], KWAD_REWARD)

    def test_live_ad_close_x_candidates(self):
        screen = make_screen(live_ad_xml(), AD_FULLSCREEN_ACTIVITY)
        candidates = ad.find_ad_close_candidates(screen, WINDOW)
        bounds = [item[1] for item in candidates]
        self.assertIn(LIVE_AD_TOP_LEFT_X, bounds)
        self.assertIn(LIVE_AD_SPEAKER, bounds)
        self.assertIsNone(find_skip_action(screen, WINDOW))
        self.assertEqual(ad.find_ad_close_x(screen, WINDOW),
                         ("关闭X", LIVE_AD_SPEAKER))

    def test_adbid_close_x_and_confirm(self):
        ad_screen = make_screen(adbid_xml(), ADBID_ACTIVITY)
        self.assertTrue(ad.is_ad_activity(ADBID_ACTIVITY))
        self.assertEqual(ad.find_ad_close_x(ad_screen, WINDOW),
                         ("关闭X", ADBID_X))
        self.assertIsNone(find_skip_action(ad_screen, WINDOW))
        self.assertIsNone(find_abandon_confirm_action(ad_screen))
        confirm = make_screen(adbid_xml(with_dialog=True), ADBID_ACTIVITY)
        self.assertEqual(find_abandon_confirm_action(confirm),
                         ("坚持退出", ADBID_EXIT))

    def test_no_confirm_without_prompt(self):
        xml = node("是", bounds="[550,1200][850,1300]", clickable=True)
        self.assertIsNone(find_abandon_confirm_action(
            make_screen(xml, AD_ACTIVITY)))

    def test_direct_abandon_maplehaze_overlay(self):
        """Maplehaze 互动福利浮层：无「跳过」、无节点 X，只有「放弃福利」。"""
        screen = make_screen(maplehaze_xml(), MAPLEHAZE_ACTIVITY)
        self.assertTrue(ad.is_ad_activity(MAPLEHAZE_ACTIVITY))
        self.assertIsNone(find_skip_action(screen, WINDOW))
        self.assertIsNone(ad.find_labeled_close_action(screen))
        self.assertEqual(ad.find_ad_close_candidates(screen, WINDOW), [])
        self.assertEqual(ad.find_direct_abandon_action(screen),
                         ("放弃福利", MAPLEHAZE_ABANDON))
        # 节点不可点时（部分 SDK 自绘）也按文案兜底
        loose = make_screen(
            node("放弃福利", bounds="[408,1743][672,1910]"),
            MAPLEHAZE_ACTIVITY)
        self.assertEqual(ad.find_direct_abandon_action(loose),
                         ("放弃福利", MAPLEHAZE_ABANDON))
        self.assertIsNone(ad.find_direct_abandon_action(
            make_screen(ad_xml(), AD_ACTIVITY)))

    def test_beizi_end_card_close_button(self):
        """0.202 实测 BeiZi 结束卡：带前缀的「已经获得奖励 ｜ 关闭」也要识别。"""
        screen = make_screen(beizi_end_card_xml(), BEIZI_ACTIVITY)
        self.assertTrue(ad.is_ad_activity(BEIZI_ACTIVITY))
        self.assertIsNone(find_skip_action(screen, WINDOW))
        self.assertEqual(ad.find_labeled_close_action(screen),
                         ("已经获得奖励 ｜ 关闭", BEIZI_CLOSE))
        task = FlipCardTask()
        self.assertEqual(task._ocr_close_action(
            [OcrLine("已经获得奖励 | 关闭", (598, 203, 1037, 289))],
            1080, 2340), ("关闭X", (598, 203, 1037, 289)))

    def test_abandon_confirm_baidu_accelerate_prompt(self):
        """2026-12-31 0.201 实测：百度挽留弹窗「确认要放弃本次加速机会吗？」。

        弹窗后仍残留顶部「跳过」节点，必须识别成 confirm 并点「残忍离开」。
        """
        screen = make_screen(
            node("确认要放弃本次加速机会吗？", bounds="[108,798][972,855]")
            + node("继续观看", bounds="[242,1398][838,1527]", clickable=True)
            + node("残忍离开", bounds="[448,1590][632,1644]", clickable=True)
            + node("跳过", bounds="[876,198][1020,282]", clickable=True),
            BAIDU_ACTIVITY)
        self.assertEqual(find_abandon_confirm_action(screen),
                         ("残忍离开", (448, 1590, 632, 1644)))
        self.assertNotEqual(
            (find_abandon_confirm_action(screen) or ("",))[0], "继续观看")

    def test_ubix_end_card_non_clickable_close_ad(self):
        """2026-12-31 0.201 实测：UBiX 结束卡「关闭广告」节点 clickable=false。"""
        screen = make_screen(
            node("", bounds="[990,165][1050,225]", clickable=True,
                 cls="android.widget.ImageView")
            + node("", bounds="[30,153][114,237]", clickable=True,
                   cls="android.widget.ImageView")
            + node("恭喜获得奖励", bounds="[203,694][876,834]")
            + node("查看详情", bounds="[266,2078][748,2184]", clickable=True)
            + node("关闭广告", bounds="[203,1569][876,1674]"),
            UBIX_ACTIVITY)
        self.assertIsNone(find_skip_action(screen, WINDOW))
        self.assertEqual(ad.find_labeled_close_action(screen),
                         ("关闭广告", (203, 1569, 876, 1674)))
        # 可点节点仍优先于不可点节点
        prefer = make_screen(
            node("关闭广告", bounds="[203,1569][876,1674]")
            + node("关闭", bounds="[900,200][1040,300]", clickable=True),
            UBIX_ACTIVITY)
        self.assertEqual(ad.find_labeled_close_action(prefer),
                         ("关闭", (900, 200, 1040, 300)))
        # 只是包含「关闭」的广告正文不误判
        self.assertIsNone(ad.find_labeled_close_action(make_screen(
            node("点击关闭按钮继续观看", bounds="[100,900][900,1000]"),
            UBIX_ACTIVITY)))

    def test_octopus_stopover_resume_action(self):
        """2027-01-01 0.201 实测 Octopus 插屏：退出按钮是「继续播放视频内容」。"""
        screen = make_screen(octopus_stopover_xml(), OCTOPUS_ACTIVITY)
        self.assertTrue(ad.is_ad_activity(OCTOPUS_ACTIVITY))
        self.assertIsNone(find_skip_action(screen, WINDOW))
        self.assertIsNone(ad.find_labeled_close_action(screen))
        self.assertEqual(ad.find_resume_action(screen),
                         ("继续播放视频内容", OCTOPUS_RESUME))
        # 只在 Octopus 插屏下生效：其它广告的「继续播放」不能当退出按钮
        other = make_screen(
            node("继续播放视频内容", bounds="[403,1579][683,1626]",
                 clickable=True, rid="com.dz.hmjc:id/tv_continue"),
            AD_ACTIVITY)
        self.assertIsNone(ad.find_resume_action(other))
        self.assertIsNone(ad.find_resume_action(screen,
                                                config.WELFARE_ACTIVITY))

    def test_sigmob_endcard_close_action(self):
        """2027-01-02 0.202 实测：Sigmob 结束卡 X 在 WebView 画布上，按角落点。"""
        screen = make_screen(sigmob_endcard_xml(), SIGMOB_ACTIVITY)
        self.assertTrue(ad.is_endcard_screen(screen))
        self.assertIsNone(find_skip_action(screen, WINDOW))
        self.assertIsNone(ad.find_labeled_close_action(screen))
        self.assertEqual(ad.find_ad_close_candidates(screen, WINDOW), [])
        self.assertEqual(ad.find_endcard_close_action(screen, WINDOW),
                         ("关闭X(结束卡)", CORNER_RIGHT))
        self.assertIsNone(ad.find_endcard_close_action(
            make_screen(ad_xml(), AD_ACTIVITY), WINDOW))

    def test_ad_activity_hints(self):
        self.assertTrue(ad.is_ad_activity(AD_ACTIVITY))
        self.assertTrue(ad.is_ad_activity(AD_FULLSCREEN_ACTIVITY))
        self.assertTrue(ad.is_ad_activity(OCTOPUS_ACTIVITY))
        self.assertFalse(ad.is_ad_activity(config.WELFARE_ACTIVITY))

    def test_ad_activity_hints_cover_more_sdks(self):
        """2027-01-02 深夜：快手/百度/smartdigimkt/UBiX 之前都不算广告页。"""
        for activity in (KWAD_ACTIVITY, BAIDU_ACTIVITY,
                         SMARTDIGIMKT_ACTIVITY, UBIX_ACTIVITY,
                         BEIZI_ACTIVITY):
            self.assertTrue(ad.is_ad_activity(activity), activity)

    def test_landing_screen_detection(self):
        """摇一摇 offer 落地页（sdm_myoffer_*）不能当普通广告页盲点角落。"""
        screen = make_screen(landing_xml(), SMARTDIGIMKT_ACTIVITY)
        self.assertTrue(ad.is_ad_landing_screen(screen))
        self.assertIsNone(find_skip_action(screen, WINDOW))
        self.assertIsNone(ad.find_labeled_close_action(screen))
        self.assertEqual(ad.find_ad_close_candidates(screen, WINDOW), [])
        self.assertFalse(ad.is_ad_landing_screen(
            make_screen(ad_xml(), AD_ACTIVITY)))


class FlipCardTaskTest(unittest.TestCase):
    def test_flip_all_then_claim(self):
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(ad_xml(), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        result_next = make_screen(
            dialog_xml("result", continue_text="继续看视频翻千位"))
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        state = {"row_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = ad_screen
            elif bounds == SKIP_BOUNDS:
                ctx.view.screen = confirm
            elif bounds == CONFIRM_EXIT:
                # 第一次翻卡结果 → result_next；第二次翻卡结果 → result_last
                ctx.view.screen = (result_next
                                   if len([c for c in ctx.device.clicks
                                           if c == CONFIRM_EXIT]) == 1
                                   else result_last)
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click

        result = run_with_clock(make_task(), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "翻卡领取成功")
        self.assertEqual(result.evidence.get("flips"), 2)
        self.assertEqual(len(result.evidence.get("ad_events")), 2)
        self.assertEqual(ctx.device.clicks.count(SKIP_BOUNDS), 2)
        self.assertEqual(ctx.device.clicks.count(CONFIRM_EXIT), 2)
        self.assertEqual(state["row_clicks"], 2)

    def test_incomplete_retries_then_success(self):
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(ad_xml(), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        incomplete = make_screen(
            dialog_xml("incomplete", continue_text="继续看视频翻十位"))
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        state = {"ad_closes": 0, "row_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = ad_screen
            elif bounds == SKIP_BOUNDS:
                ctx.view.screen = confirm
            elif bounds == CONFIRM_EXIT:
                state["ad_closes"] += 1
                if state["ad_closes"] == 1:
                    ctx.view.screen = incomplete
                else:
                    ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                if welfare.flip_card_dialog(ctx.view.screen) is not None:
                    dialog = welfare.flip_card_dialog(ctx.view.screen)
                    if dialog.abandon_bounds is not None:
                        ctx.view.screen = welfare_screen
                    else:
                        ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "翻卡领取成功")
        # 未完成一次 + 结果一次 = 2 次广告关闭
        self.assertEqual(state["ad_closes"], 2)
        # 结果浮层无继续按钮 → 放弃翻卡 → 重新点入口 → 立即领取
        self.assertEqual(state["row_clicks"], 2)

    def test_external_app_jump_recovered(self):
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(ad_xml(), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        state = {"left": False, "row_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = ad_screen
            elif bounds == SKIP_BOUNDS:
                state["left"] = True
                ctx.view.screen = make_screen(
                    node("抖音", bounds="[0,0][1080,2340]"),
                    activity="com.huawei.appmarket/.MarketActivity",
                    pkg="com.huawei.appmarket")
            elif bounds == CONFIRM_EXIT:
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click

        def on_back():
            if state["left"]:
                state["left"] = False
                ctx.view.screen = confirm
        ctx.device.on_back = on_back

        result = run_with_clock(make_task(), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "翻卡领取成功")
        self.assertGreaterEqual(result.evidence["ad_events"][0]
                                ["recovered_left"], 1)
        self.assertEqual(ctx.device.backs, 1)

    def test_ad_cannot_close_returns_blocked(self):
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        stuck_ad = make_screen(ad_xml(with_skip=False), AD_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = initial
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = stuck_ad
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_close_steps=2), ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.reason, "翻卡广告无法关闭")
        self.assertEqual(result.evidence.get("state"), "ad_close_failed")
        self.assertGreaterEqual(ctx.device.backs, 2)

    def test_ocr_skip_fallback(self):
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(ad_xml(with_skip=False), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        ctx.device.screenshot_value = object()
        state = {"row_clicks": 0}
        skip_bounds = welfare.text_slice_bounds(
            (885, 186, 1008, 243), "43s | 跳过", "跳过")

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = ad_screen
            elif bounds == skip_bounds:
                ctx.view.screen = confirm
            elif bounds == CONFIRM_EXIT:
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        task = make_task()
        task._ocr_engine = SimpleNamespace(recognize=lambda image: [
            OcrLine("43s | 跳过", (885, 186, 1008, 243))])
        result = run_with_clock(task, ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertTrue(result.evidence["ad_events"][0]["ocr_used"])
        self.assertIn(skip_bounds, ctx.device.clicks)

    def test_maplehaze_direct_abandon_closes_ad(self):
        """2026-12-30 现场：Maplehaze 广告无跳过/X、返回无效，点「放弃福利」。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(maplehaze_xml(), MAPLEHAZE_ACTIVITY)
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        state = {"row_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = ad_screen
            elif bounds == MAPLEHAZE_ABANDON:
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_attempts=1), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertIn(MAPLEHAZE_ABANDON, ctx.device.clicks)
        self.assertEqual(ctx.device.backs, 0)
        info = result.evidence["ad_events"][0]
        self.assertEqual(info["close_method"], "放弃福利")
        self.assertEqual(info["steps"][0]["action"], "放弃福利")

    def test_beizi_end_card_closes_ad(self):
        """0.202 现场：BeiZi 广告返回键无效，点「已经获得奖励 ｜ 关闭」关闭。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(beizi_end_card_xml(), BEIZI_ACTIVITY)
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        state = {"row_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = ad_screen
            elif bounds == BEIZI_CLOSE:
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_attempts=1), ctx)
        self.assertEqual(result.status, TaskStatus.DONE,
                         (result.reason, result.evidence))
        self.assertEqual(result.code, "done.completed")
        self.assertIn(BEIZI_CLOSE, ctx.device.clicks)
        self.assertEqual(ctx.device.backs, 0)
        info = result.evidence["ad_events"][0]
        self.assertEqual(info["close_method"], "已经获得奖励 ｜ 关闭")

    def test_ocr_close_x_fallback(self):
        """节点树没有关闭 X 时，OCR 识别顶部角落 X 点击关闭。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(ad_xml(with_skip=False), AD_ACTIVITY)
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        ctx.device.screenshot_value = object()
        state = {"row_clicks": 0}
        x_bounds = (987, 213, 1053, 279)

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = ad_screen
            elif bounds == x_bounds:
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        task = make_task(max_attempts=1)
        task._ocr_engine = SimpleNamespace(
            recognize=lambda image: [OcrLine("X", x_bounds)])
        result = run_with_clock(task, ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertIn(x_bounds, ctx.device.clicks)
        info = result.evidence["ad_events"][0]
        self.assertTrue(info["ocr_used"])
        self.assertEqual(info["close_method"], "关闭X")

    def test_last_step_close_is_confirmed(self):
        """最后一步才关掉广告也要再探测一次，不能直接按步数用尽判失败。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(ad_xml(with_skip=False), AD_ACTIVITY)
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        ctx.device.screenshot_value = object()
        state = {"row_clicks": 0}
        x_bounds = (987, 213, 1053, 279)

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = ad_screen
            elif bounds == x_bounds:
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        task = make_task(max_attempts=1, max_close_steps=1)
        task._ocr_engine = SimpleNamespace(
            recognize=lambda image: [OcrLine("X", x_bounds)])
        result = run_with_clock(task, ctx)
        self.assertEqual(result.status, TaskStatus.DONE,
                         (result.reason, result.evidence))
        self.assertEqual(result.code, "done.completed")
        info = result.evidence["ad_events"][0]
        self.assertTrue(info.get("closed_on_last_step"))
        self.assertNotIn("error", info)

    def test_ocr_abandon_fallback(self):
        """无障碍树丢节点时，OCR 识别「放弃福利」点击关闭。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(maplehaze_xml(with_abandon=False),
                                MAPLEHAZE_ACTIVITY)
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        ctx.device.screenshot_value = object()
        state = {"row_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = ad_screen
            elif bounds == MAPLEHAZE_ABANDON:
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        task = make_task(max_attempts=1)
        task._ocr_engine = SimpleNamespace(recognize=lambda image: [
            OcrLine("放弃福利", MAPLEHAZE_ABANDON)])
        result = run_with_clock(task, ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertIn(MAPLEHAZE_ABANDON, ctx.device.clicks)
        info = result.evidence["ad_events"][0]
        self.assertTrue(info["ocr_used"])
        self.assertEqual(info["close_method"], "放弃福利")

    def test_back_ineffective_escalates_to_corner_x(self):
        """返回键连续无效（画面不变）后兜底点右上角关闭 X。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        # 只有广告正文，无任何可识别关闭控件；返回键无效。
        ad_screen = make_screen(node("广告", bounds="[45,2200][120,2240]"),
                                AD_ACTIVITY)
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        state = {"row_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = ad_screen
            elif bounds == CORNER_RIGHT:
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        result = run_with_clock(
            make_task(max_attempts=1, max_close_steps=6), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.backs, 2)
        self.assertIn(CORNER_RIGHT, ctx.device.clicks)
        steps = result.evidence["ad_events"][0]["steps"]
        self.assertEqual([s["action"] for s in steps],
                         ["back", "back", "关闭X(角落)"])

    def test_back_ineffective_gives_up_early(self):
        """返回键和角落兜底都无效时提前结束，交框架恢复而不是耗满步数。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        stuck_ad = make_screen(node("广告", bounds="[45,2200][120,2240]"),
                               AD_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = initial
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = stuck_ad
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_close_steps=10), ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.reason, "翻卡广告无法关闭")
        info = result.evidence["ad"]
        self.assertEqual(info["error"], "back_ineffective")
        self.assertEqual(ctx.device.backs, 2)
        self.assertIn(CORNER_RIGHT, ctx.device.clicks)
        self.assertIn(CORNER_LEFT, ctx.device.clicks)
        steps = [s["action"] for s in info["steps"]]
        self.assertEqual(steps, ["back", "back", "关闭X(角落)",
                                 "关闭X(角落)"])
        self.assertEqual(len(steps), 4)

    def test_ad_signature_ignores_countdown_digits(self):
        a = make_screen(node("23S后可领取奖励", bounds="[90,150][420,200]"),
                        AD_ACTIVITY)
        b = make_screen(node("5S后可领取奖励", bounds="[90,150][420,200]"),
                        AD_ACTIVITY)
        c = make_screen(node("放弃福利", bounds="[408,1743][672,1910]"),
                        AD_ACTIVITY)
        sig = FlipCardTask._ad_screen_signature
        self.assertEqual(sig("ad", AD_ACTIVITY, a),
                         sig("ad", AD_ACTIVITY, b))
        self.assertNotEqual(sig("ad", AD_ACTIVITY, a),
                            sig("ad", AD_ACTIVITY, c))

    def test_ad_signature_ignores_content_hash(self):
        """结束卡图片节点的 text 是每次渲染都变的内容哈希，不能影响画面指纹。"""
        a = make_screen(node("b9fe9de9aa98242908cb9e26d44f2e35",
                             cls="android.widget.Image"), AD_ACTIVITY)
        b = make_screen(node("deadbeefdeadbeefdeadbeefdeadbeef",
                             cls="android.widget.Image"), AD_ACTIVITY)
        sig = FlipCardTask._ad_screen_signature
        self.assertEqual(sig("ad", AD_ACTIVITY, a),
                         sig("ad", AD_ACTIVITY, b))

    def test_ad_signature_ignores_rotating_creative(self):
        """快手联盟素材轮播（文案 + 1px 抖动）不改变指纹，弹窗出现要改变。"""
        a = make_screen(kwad_xml(creative="张姐瞧侽题（回私信）",
                                 countdown="7秒后可领取奖励", jitter=0),
                        KWAD_ACTIVITY)
        b = make_screen(kwad_xml(creative="哈尔滨李姐（可俬信）",
                                 countdown="10秒后可领取奖励", jitter=1),
                        KWAD_ACTIVITY)
        dialog = make_screen(kwad_xml(with_dialog=True), KWAD_ACTIVITY)
        sig = FlipCardTask._ad_screen_signature
        self.assertEqual(sig("ad", KWAD_ACTIVITY, a),
                         sig("ad", KWAD_ACTIVITY, b))
        self.assertNotEqual(sig("ad", KWAD_ACTIVITY, a),
                            sig("ad", KWAD_ACTIVITY, dialog))

    def test_maplehaze_countdown_waits_before_closing_x(self):
        """2027-01-02 0.201 实测：倒计时结束前点 X 会打开落地页，必须先等待。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        clock = FakeClock()
        state = {"row_clicks": 0, "ad_enter": None, "early_click": False}
        ctx.view.screen = welfare_screen

        def remaining_xml():
            elapsed = (clock.now - state["ad_enter"]
                       if state["ad_enter"] is not None else 0.0)
            return maplehaze_countdown_xml(max(0, 21 - int(elapsed)))

        ctx.device.dump_xml = remaining_xml

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                state["ad_enter"] = clock.now
                ctx.view.screen = make_screen(
                    maplehaze_countdown_xml(21), MAPLEHAZE_ACTIVITY)
            elif bounds == MAPLEHAZE_CLOSE:
                if state["ad_enter"] is None or \
                        clock.now - state["ad_enter"] < 21.0:
                    state["early_click"] = True
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        task = make_task(poll_interval=0.5, max_close_steps=6)
        result = run_with_clock(task, ctx, clock)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertFalse(state["early_click"])
        self.assertIn(MAPLEHAZE_CLOSE, ctx.device.clicks)
        self.assertNotIn(MAPLEHAZE_MUTE, ctx.device.clicks)
        info = result.evidence["ad_events"][0]
        steps = [s["action"] for s in info["steps"]]
        self.assertEqual(steps[0], "wait_countdown")
        self.assertIn("关闭X", steps)
        self.assertGreaterEqual(clock.now - state["ad_enter"], 21.0)

    def test_sigmob_endcard_closes_via_corner_x(self):
        """2027-01-02 0.202 实测：Sigmob 结束卡走角落 X，不等 OCR/返回键。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        endcard = make_screen(sigmob_endcard_xml(), SIGMOB_ACTIVITY)
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        state = {"row_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = endcard
            elif bounds == CORNER_RIGHT:
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_close_steps=4), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.clicks.count(CORNER_RIGHT), 1)
        self.assertEqual(ctx.device.backs, 0)
        info = result.evidence["ad_events"][0]
        self.assertEqual(info["close_method"], "关闭X(结束卡)")

    def test_dismiss_blocking_popups_closes_stay_promo_and_signin_modal(self):
        """2027-01-02 0.202 实测：翻倍任务开启弹窗 + 签到浮层挡住列表。"""
        signin_only = (flip_welfare_xml()
                       + node("连续签到得积分", bounds="[156,795][930,870]")
                       + node("立即签到 +2888积分",
                              bounds="[156,1581][924,1713]", clickable=True)
                       + node("", bounds="[894,507][966,579]", clickable=True,
                              cls="android.widget.Image"))
        stay_popup = (signin_only
                      + node("看内容领取金币", bounds="[411,1014][670,1065]",
                             rid="com.dz.hmjc:id/tv_stay_subtitle")
                      + node("去看内容", bounds="[154,1522][926,1660]",
                             clickable=True,
                             rid="com.dz.hmjc:id/tv_stay_sure")
                      + node("", bounds="[861,566][965,670]", clickable=True,
                             rid="com.dz.hmjc:id/iv_stay_close",
                             cls="android.widget.ImageView"))
        clean = make_screen(flip_welfare_xml())
        ctx = make_ctx(xml=stay_popup)
        view = ctx.view
        view.on_close_modal = lambda bounds: setattr(view, "screen", clean)

        def on_click(bounds):
            if bounds == (861, 566, 965, 670):
                view.screen = make_screen(signin_only)
        ctx.device.on_click = on_click
        task = make_task()
        with mock.patch.object(config, "WELFARE_POPUP_CLICK_WAIT", 0.0), \
                mock.patch.object(config, "WELFARE_POPUP_VERIFY_TIMEOUT",
                                  0.05):
            task._dismiss_blocking_popups(ctx, view)
        self.assertIn((861, 566, 965, 670), ctx.device.clicks)
        self.assertEqual(view.closed_modal_bounds, (894, 507, 966, 579))
        self.assertFalse(welfare.signin_modal_open(view.screen))

    def test_ocr_matchers_corner_x_and_abandon(self):
        task = FlipCardTask()
        # 角落 X 命中；正文/底部的 X 与倒计时文字不算
        self.assertEqual(task._ocr_close_action(
            [OcrLine("X", (987, 213, 1053, 279)),
             OcrLine("X", (500, 1200, 560, 1260))], 1080, 2340),
            ("关闭X", (987, 213, 1053, 279)))
        self.assertEqual(task._ocr_close_action(
            [OcrLine("关闭", (960, 140, 1030, 210))], 1080, 2340),
            ("关闭X", (960, 140, 1030, 210)))
        self.assertIsNone(task._ocr_close_action(
            [OcrLine("X", (500, 1200, 560, 1260))], 1080, 2340))
        self.assertIsNone(task._ocr_close_action(
            [OcrLine("X", (980, 1500, 1040, 1560))], 1080, 2340))
        # 右侧不够靠边（约 79% 屏宽）的 X 不算关闭按钮，避免误点广告内容
        self.assertIsNone(task._ocr_close_action(
            [OcrLine("X", (850, 184, 922, 256))], 1080, 2340))
        self.assertEqual(task._ocr_abandon_action(
            [OcrLine("放弃福利", MAPLEHAZE_ABANDON)]),
            ("放弃福利", MAPLEHAZE_ABANDON))

    def test_ad_wait_seconds_before_closing(self):
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(ad_xml(), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        clock = FakeClock()
        state = {"row_clicks": 0, "skip_at": None}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = ad_screen
            elif bounds == SKIP_BOUNDS:
                state["skip_at"] = clock.now
                ctx.view.screen = confirm
            elif bounds == CONFIRM_EXIT:
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        task = make_task(ad_wait_seconds=5.0, poll_interval=0.5)
        result = run_with_clock(task, ctx, clock)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertIsNotNone(state["skip_at"])
        self.assertGreaterEqual(state["skip_at"] - 1000.0, 5.0)
        self.assertGreaterEqual(
            result.evidence["ad_events"][0]["waited_seconds"], 5.0)

    def test_disabled_button_starts_from_card(self):
        """0.202 实测：领金币置灰时先点「翻个位」卡片，浮层是解锁看视频。"""
        card_bounds = (861, 1413, 1017, 1602)
        xml = (node("福利中心", bounds="[50,156][273,212]")
               + node("日常任务", bounds="[27,522][1053,636]")
               + node("翻卡领积分 最高9999",
                      bounds="[63,1260][789,1326]")
               + node("翻卡看视频，翻多少张，赢多少位数的积分!",
                      bounds="[63,1332][729,1377]")
               + node("领金币", bounds="[807,1275][1017,1365]",
                      clickable=False)
               + node("", bounds="[861,1413][1017,1602]", clickable=True,
                      cls="android.view.View")
               + node("翻个位", bounds="[861,1539][1017,1581]")
               + node("", bounds="[594,1413][753,1602]", clickable=True,
                      cls="android.view.View")
               + node("翻十位", bounds="[594,1539][753,1581]"))
        welfare_screen = make_screen(xml)
        unlock = make_screen(
            dialog_xml("unlock", continue_text="解锁看视频翻个位"))
        ad_screen = make_screen(ad_xml(), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        result_next = make_screen(
            dialog_xml("result", continue_text="解锁看视频翻十位"))
        cooldown = make_screen(cooldown_xml())
        ctx = make_ctx(screen=welfare_screen)
        state = {"confirm_clicks": 0}

        def on_click(bounds):
            if bounds == card_bounds:
                ctx.view.screen = unlock
            elif bounds == DIALOG_CONTINUE:
                if state["confirm_clicks"] >= 1:
                    ctx.view.screen = cooldown
                else:
                    ctx.view.screen = ad_screen
            elif bounds == SKIP_BOUNDS:
                ctx.view.screen = confirm
            elif bounds == CONFIRM_EXIT:
                state["confirm_clicks"] += 1
                ctx.view.screen = result_next
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_attempts=1), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence.get("flips"), 1)
        self.assertIn(card_bounds, ctx.device.clicks)
        self.assertNotIn(ROW_BUTTON, ctx.device.clicks)

    def test_grey_go_complete_row_starts_from_card_label(self):
        """2026-12-30 实测：置灰「去完成」+ 无「开」/无可点容器的卡片标签，仍能进浮层。"""
        card_label_bounds = (861, 1539, 1017, 1581)
        xml = (node("福利中心", bounds="[50,156][273,212]")
               + node("日常任务", bounds="[27,522][1053,636]")
               + node("翻卡领积分 最高9999",
                      bounds="[63,1260][789,1326]")
               + node("翻卡看视频，翻多少张，赢多少位数的积分!",
                      bounds="[63,1332][729,1377]")
               + node("去完成", bounds="[807,1275][1017,1365]",
                      clickable=False)
               + node("翻千位", bounds="[63,1539][219,1581]")
               + node("翻百位", bounds="[327,1539][486,1581]")
               + node("翻十位", bounds="[594,1539][753,1581]")
               + node("翻个位", bounds="[861,1539][1017,1581]"))
        welfare_screen = make_screen(xml)
        unlock = make_screen(
            dialog_xml("unlock", continue_text="解锁看视频翻个位"))
        ad_screen = make_screen(ad_xml(), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        result_next = make_screen(
            dialog_xml("result", continue_text="解锁看视频翻十位"))
        cooldown = make_screen(cooldown_xml())
        ctx = make_ctx(screen=welfare_screen)
        state = {"confirm_clicks": 0}

        def on_click(bounds):
            if bounds == card_label_bounds:
                ctx.view.screen = unlock
            elif bounds == DIALOG_CONTINUE:
                if state["confirm_clicks"] >= 1:
                    ctx.view.screen = cooldown
                else:
                    ctx.view.screen = ad_screen
            elif bounds == SKIP_BOUNDS:
                ctx.view.screen = confirm
            elif bounds == CONFIRM_EXIT:
                state["confirm_clicks"] += 1
                ctx.view.screen = result_next
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_attempts=1), ctx)
        self.assertEqual(result.status, TaskStatus.DONE,
                         (result.reason, result.evidence, ctx.device.clicks))
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence.get("flips"), 1)
        self.assertIn(card_label_bounds, ctx.device.clicks)
        self.assertNotIn((807, 1275, 1017, 1365), ctx.device.clicks)

    def test_ocr_first_time_clicks_start_card_not_disabled_button(self):
        """0.202 现场：OCR 行 button_clickable 恒为 True，但卡片是「开」时
        必须先点「翻个位」卡片，不能点置灰的「领金币」。"""
        card_bounds = (861, 1539, 1017, 1581)
        native = (node("福利中心", bounds="[50,156][273,212]")
                  + node("", bounds="[0,0][1080,2340]",
                         cls="android.webkit.WebView"))
        welfare_screen = make_screen(native)
        ocr_lines = [
            OcrLine("日常任务", (27, 522, 200, 560)),
            OcrLine("翻卡领积分 最高9999", (63, 1260, 789, 1326)),
            OcrLine("翻卡看视频，翻多少张，赢多少位数的积分!",
                    (63, 1332, 729, 1377)),
            OcrLine("领金币", (807, 1275, 1017, 1365)),
            OcrLine("开", (900, 1440, 1000, 1510)),
            OcrLine("翻个位", (861, 1539, 1017, 1581)),
        ]
        unlock = make_screen(
            dialog_xml("unlock", continue_text="解锁看视频翻个位"))
        ad_screen = make_screen(ad_xml(), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        result_next = make_screen(
            dialog_xml("result", continue_text="解锁看视频翻十位"))
        cooldown = make_screen(cooldown_xml())
        ctx = make_ctx(screen=welfare_screen)
        ctx.device.screenshot_value = object()
        state = {"confirm_clicks": 0}

        def on_click(bounds):
            if bounds == card_bounds:
                ctx.view.screen = unlock
            elif bounds == DIALOG_CONTINUE:
                if state["confirm_clicks"] >= 1:
                    ctx.view.screen = cooldown
                else:
                    ctx.view.screen = ad_screen
            elif bounds == SKIP_BOUNDS:
                ctx.view.screen = confirm
            elif bounds == CONFIRM_EXIT:
                state["confirm_clicks"] += 1
                ctx.view.screen = result_next

        ctx.device.on_click = on_click
        fake_ocr = SimpleNamespace(recognize=lambda image: ocr_lines)
        with mock.patch("coinpilot.apps.hema.modules.welfare_locator."
                        "default_ocr_engine", return_value=fake_ocr):
            result = run_with_clock(make_task(max_attempts=1), ctx)
        self.assertEqual(result.status, TaskStatus.DONE,
                         (result.reason, result.evidence, ctx.device.clicks))
        self.assertEqual(result.code, "done.completed")
        self.assertIn(card_bounds, ctx.device.clicks)
        self.assertNotIn((807, 1275, 1017, 1365), ctx.device.clicks)

    def test_dialog_timeout_falls_back_to_start_card(self):
        """OCR 没认出「开」时先点领金币没反应，应兜底改点「翻个位」卡片。"""
        card_bounds = (861, 1413, 1017, 1602)
        xml = (node("福利中心", bounds="[50,156][273,212]")
               + node("日常任务", bounds="[27,522][1053,636]")
               + node("翻卡领积分 最高9999",
                      bounds="[63,1260][789,1326]")
               + node("翻卡看视频，翻多少张，赢多少位数的积分!",
                      bounds="[63,1332][729,1377]")
               + node("领金币", bounds="[807,1275][1017,1365]",
                      clickable=True)
               + node("", bounds="[861,1413][1017,1602]", clickable=True,
                      cls="android.view.View")
               + node("翻个位", bounds="[861,1539][1017,1581]"))
        welfare_screen = make_screen(xml)
        unlock = make_screen(
            dialog_xml("unlock", continue_text="解锁看视频翻个位"))
        ad_screen = make_screen(ad_xml(), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        result_next = make_screen(
            dialog_xml("result", continue_text="解锁看视频翻十位"))
        cooldown = make_screen(cooldown_xml())
        ctx = make_ctx(screen=welfare_screen)
        state = {"confirm_clicks": 0}

        def on_click(bounds):
            if bounds == card_bounds:
                ctx.view.screen = unlock
            elif bounds == DIALOG_CONTINUE:
                if state["confirm_clicks"] >= 1:
                    ctx.view.screen = cooldown
                else:
                    ctx.view.screen = ad_screen
            elif bounds == SKIP_BOUNDS:
                ctx.view.screen = confirm
            elif bounds == CONFIRM_EXIT:
                state["confirm_clicks"] += 1
                ctx.view.screen = result_next

        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_attempts=1), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertIn(card_bounds, ctx.device.clicks)
        self.assertIn((807, 1275, 1017, 1365), ctx.device.clicks)

    def test_adbid_close_x_then_exit(self):
        """0.202 实测 AdBid 广告：右上角 X → 温馨提示 → 坚持退出。"""
        card_bounds = (861, 1413, 1017, 1602)
        xml = (node("福利中心", bounds="[50,156][273,212]")
               + node("日常任务", bounds="[27,522][1053,636]")
               + node("翻卡领积分 最高9999",
                      bounds="[63,1260][789,1326]")
               + node("翻卡看视频，翻多少张，赢多少位数的积分!",
                      bounds="[63,1332][729,1377]")
               + node("领金币", bounds="[807,1275][1017,1365]",
                      clickable=False)
               + node("", bounds="[861,1413][1017,1602]", clickable=True,
                      cls="android.view.View")
               + node("翻个位", bounds="[861,1539][1017,1581]"))
        welfare_screen = make_screen(xml)
        unlock = make_screen(
            dialog_xml("unlock", continue_text="解锁看视频翻个位"))
        ad_screen = make_screen(adbid_xml(), ADBID_ACTIVITY)
        confirm = make_screen(adbid_xml(with_dialog=True), ADBID_ACTIVITY)
        result_next = make_screen(
            dialog_xml("result", continue_text="解锁看视频翻十位"))
        cooldown = make_screen(cooldown_xml())
        ctx = make_ctx(screen=welfare_screen)
        state = {"confirm_clicks": 0}

        def on_click(bounds):
            if bounds == card_bounds:
                ctx.view.screen = unlock
            elif bounds == DIALOG_CONTINUE:
                if state["confirm_clicks"] >= 1:
                    ctx.view.screen = cooldown
                else:
                    ctx.view.screen = ad_screen
            elif bounds == ADBID_X:
                ctx.view.screen = confirm
            elif bounds == ADBID_EXIT:
                state["confirm_clicks"] += 1
                ctx.view.screen = result_next
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_attempts=1), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence.get("flips"), 1)
        self.assertIn(ADBID_X, ctx.device.clicks)
        self.assertIn(ADBID_EXIT, ctx.device.clicks)

    def test_live_ad_tries_speaker_then_top_left_x(self):
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        live_ad = make_screen(live_ad_xml(), AD_FULLSCREEN_ACTIVITY)
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        state = {"row_clicks": 0, "x_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = live_ad
            elif bounds == LIVE_AD_SPEAKER:
                pass  # 静音按钮：不关闭广告
            elif bounds == LIVE_AD_TOP_LEFT_X:
                state["x_clicks"] += 1
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_attempts=1), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(state["x_clicks"], 1)
        steps = result.evidence["ad_events"][0]["steps"]
        actions = [s["action"] for s in steps]
        self.assertEqual(actions[:2], ["关闭X", "关闭X"])
        self.assertEqual(steps[0]["bounds"], list(LIVE_AD_SPEAKER))
        self.assertEqual(steps[1]["bounds"], list(LIVE_AD_TOP_LEFT_X))

    def test_cooldown_card_means_already_done(self):
        ctx = make_ctx(screen=make_screen(cooldown_xml()))
        result = run_with_clock(make_task(max_scrolls=0), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已翻完")
        self.assertEqual(ctx.device.clicks, [])

    def test_last_flip_then_cooldown_completes(self):
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(ad_xml(), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        result_last = make_screen(
            dialog_xml("result", continue_text="继续看视频翻千位"))
        cooldown = make_screen(cooldown_xml())
        ctx = make_ctx(screen=welfare_screen)
        state = {"confirm_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = initial
            elif bounds == DIALOG_CONTINUE:
                # 翻完最后一位后再点「继续看视频翻X位」：不再进广告，
                # 页面变成冷却卡片。
                if state["confirm_clicks"] >= 1:
                    ctx.view.screen = cooldown
                else:
                    ctx.view.screen = ad_screen
            elif bounds == SKIP_BOUNDS:
                ctx.view.screen = confirm
            elif bounds == CONFIRM_EXIT:
                state["confirm_clicks"] += 1
                ctx.view.screen = result_last
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_attempts=1), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.reason, "翻卡完成")
        self.assertEqual(result.evidence.get("flips"), 1)
        self.assertEqual(result.evidence.get("state"), "cooldown")

    def test_octopus_stopover_closes_with_resume(self):
        """2027-01-01 0.201 现场：Octopus 插屏无跳过/X、返回无效，点「继续播放视频内容」。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(octopus_stopover_xml(), OCTOPUS_ACTIVITY)
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        state = {"row_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = ad_screen
            elif bounds == OCTOPUS_RESUME:
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_attempts=1), ctx)
        self.assertEqual(result.status, TaskStatus.DONE,
                         (result.reason, result.evidence))
        self.assertEqual(result.code, "done.completed")
        self.assertIn(OCTOPUS_RESUME, ctx.device.clicks)
        self.assertEqual(ctx.device.backs, 0)
        info = result.evidence["ad_events"][0]
        self.assertEqual(info["close_method"], "继续播放视频内容")

    def test_repeated_skip_click_escalates_to_close_ad(self):
        """「跳过」连点无效时升级：不再空耗步数，改点「关闭广告」。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        skip_bounds = (876, 198, 1020, 282)
        close_bounds = (203, 1569, 876, 1674)
        stuck_ad = make_screen(
            node("跳过", bounds="[876,198][1020,282]", clickable=True)
            + node("恭喜获得奖励", bounds="[203,694][876,834]")
            + node("关闭广告", bounds="[203,1569][876,1674]"),
            BAIDU_ACTIVITY)
        result_last = make_screen(dialog_xml("result", has_continue=False))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        state = {"row_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = stuck_ad
            elif bounds == close_bounds:
                ctx.view.screen = result_last
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_attempts=1, max_close_steps=6),
                                ctx)
        self.assertEqual(result.status, TaskStatus.DONE,
                         (result.reason, result.evidence))
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(ctx.device.clicks.count(skip_bounds), 2)
        self.assertIn(close_bounds, ctx.device.clicks)
        steps = result.evidence["ad_events"][0]["steps"]
        self.assertEqual([s["action"] for s in steps[:3]],
                         ["跳过", "跳过", "关闭广告"])

    def test_kwad_exit_dialog_closes_ad(self):
        """2027-01-02 0.201 实测：快手联盟「跳过」→「确定退出吗？」→「坚持退出」。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(kwad_xml(), KWAD_ACTIVITY)
        confirm = make_screen(kwad_xml(with_dialog=True), KWAD_ACTIVITY)
        result_next = make_screen(
            dialog_xml("result", continue_text="继续看视频翻十位"))
        cooldown = make_screen(cooldown_xml())
        ctx = make_ctx(screen=welfare_screen)
        state = {"exits": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = initial
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = cooldown if state["exits"] else ad_screen
            elif bounds == KWAD_SKIP:
                ctx.view.screen = confirm
            elif bounds == KWAD_EXIT:
                state["exits"] += 1
                ctx.view.screen = result_next
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_attempts=1), ctx)
        self.assertEqual(result.status, TaskStatus.DONE,
                         (result.reason, result.evidence))
        self.assertEqual(result.code, "done.completed")
        steps = result.evidence["ad_events"][0]["steps"]
        self.assertEqual([s["action"] for s in steps], ["跳过", "坚持退出"])
        self.assertNotIn(KWAD_REWARD, ctx.device.clicks)

    def test_skip_escalates_when_kwad_creative_rotates(self):
        """素材轮播时「跳过」连点无效仍要升级：不能因为文案变化一直空点。"""
        close_ad = (203, 1569, 876, 1674)
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(
            kwad_xml(with_close_ad=True), KWAD_ACTIVITY)
        result_next = make_screen(
            dialog_xml("result", continue_text="继续看视频翻十位"))
        cooldown = make_screen(cooldown_xml())
        ctx = make_ctx(screen=welfare_screen)
        state = {"dumps": 0, "closed": 0}

        def dump_xml():
            state["dumps"] += 1
            creative = ("张姐瞧侽题（回私信）" if state["dumps"] % 2
                        else "哈尔滨李姐（可俬信）")
            return kwad_xml(with_close_ad=True, creative=creative,
                            countdown=f"{7 - state['dumps'] % 5}秒后可领取奖励",
                            jitter=state["dumps"] % 2)
        ctx.device.dump_xml = dump_xml

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = initial
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = (cooldown if state["closed"]
                                   else ad_screen)
            elif bounds == close_ad:
                state["closed"] += 1
                ctx.view.screen = result_next
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_attempts=1, max_close_steps=6),
                                ctx)
        self.assertEqual(result.status, TaskStatus.DONE,
                         (result.reason, result.evidence))
        self.assertEqual(ctx.device.clicks.count(KWAD_SKIP), 2)
        self.assertIn(close_ad, ctx.device.clicks)
        steps = result.evidence["ad_events"][0]["steps"]
        self.assertEqual([s["action"] for s in steps[:3]],
                         ["跳过", "跳过", "关闭广告"])

    def test_stuck_scan_after_flips_completes(self):
        """扫描判 stuck（unconfirmed）但本次已翻出 1 位 → 按已完成，不再 failed。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(ad_xml(), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        result_next = make_screen(
            dialog_xml("result", continue_text="继续看视频翻十位"))
        stuck = make_screen(
            node("福利中心", bounds="[50,156][273,212]")
            + node("日常任务", bounds="[27,522][1053,636]")
            + node("看小视频领积分 最高930", bounds="[63,663][789,729]")
            + node("去观看", bounds="[807,672][1017,774]", clickable=True))
        left_page = make_screen(
            node("首页", bounds="[62,2231][154,2285]"),
            activity=config.HOME_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)
        state = {"continue_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = initial
            elif bounds == DIALOG_CONTINUE:
                state["continue_clicks"] += 1
                ctx.view.screen = (ad_screen
                                   if state["continue_clicks"] == 1
                                   else left_page)
            elif bounds == SKIP_BOUNDS:
                ctx.view.screen = confirm
            elif bounds == CONFIRM_EXIT:
                ctx.view.screen = result_next
        ctx.device.on_click = on_click

        def ensure(target=None, timeout=None, restarts=None):
            ctx.nav.ensure_targets.append(target)
            ctx.view.screen = stuck
            return True
        ctx.nav.ensure = ensure

        result = run_with_clock(make_task(max_attempts=2, max_scrolls=3), ctx)
        self.assertEqual(result.status, TaskStatus.DONE,
                         (result.reason, result.evidence))
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.reason, "翻卡完成")
        self.assertEqual(result.evidence.get("state"),
                         "scan_unconfirmed_after_flips")
        self.assertEqual(result.evidence.get("flips"), 1)

    def test_entry_gone_after_flips_completes(self):
        """翻出结果后入口行消失且读不到冷却文案 → 按已完成，不再报 unavailable。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(ad_xml(), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        result_next = make_screen(
            dialog_xml("result", continue_text="继续看视频翻千位"))
        gone = make_screen(
            node("福利中心", bounds="[50,156][273,212]")
            + node("日常任务", bounds="[27,522][1053,636]")
            + node("看小视频领积分 最高930", bounds="[63,663][789,729]")
            + node("去观看", bounds="[807,672][1017,774]", clickable=True)
            + node("如有疑问参考《活动规则》", bounds="[300,2178][780,2202]"))
        left_page = make_screen(
            node("首页", bounds="[62,2231][154,2285]"),
            activity=config.HOME_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)
        state = {"continue_clicks": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = initial
            elif bounds == DIALOG_CONTINUE:
                state["continue_clicks"] += 1
                ctx.view.screen = (ad_screen
                                   if state["continue_clicks"] == 1
                                   else left_page)
            elif bounds == SKIP_BOUNDS:
                ctx.view.screen = confirm
            elif bounds == CONFIRM_EXIT:
                ctx.view.screen = result_next
        ctx.device.on_click = on_click

        def ensure(target=None, timeout=None, restarts=None):
            ctx.nav.ensure_targets.append(target)
            ctx.view.screen = gone
            return True
        ctx.nav.ensure = ensure

        result = run_with_clock(make_task(max_attempts=2, max_scrolls=0), ctx)
        self.assertEqual(result.status, TaskStatus.DONE,
                         (result.reason, result.evidence))
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.reason, "翻卡完成")
        self.assertEqual(result.evidence.get("state"),
                         "entry_gone_after_flips")
        self.assertEqual(result.evidence.get("flips"), 1)

    def test_cooldown_card_on_later_page_means_already_done(self):
        """入口行不在首屏、下滑后才看到冷却卡片 → done.already_done。"""
        top = make_screen(
            node("福利中心", bounds="[50,156][273,212]")
            + node("日常任务", bounds="[27,522][1053,636]")
            + node("看小视频领积分 最高930", bounds="[63,663][789,729]")
            + node("去观看", bounds="[807,672][1017,774]", clickable=True))
        cooldown = make_screen(cooldown_xml())
        ctx = make_ctx(screen=top)

        def on_drag(x1, y1, x2, y2):
            ctx.view.screen = cooldown
        ctx.device.on_drag = on_drag

        result = run_with_clock(make_task(max_scrolls=3), ctx)
        self.assertEqual(result.status, TaskStatus.DONE,
                         (result.reason, result.evidence))
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已翻完")
        self.assertEqual(result.evidence.get("state"), "cooldown")
        self.assertEqual(result.evidence.get("done_hint"), "距下次翻卡")

    def test_max_positions_stops_clicking_continue(self):
        """4 位翻满后浮层仍给「继续看视频翻X位」→ 不再盲点，直接领取/收尾。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(ad_xml(), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        result_next = make_screen(
            dialog_xml("result", continue_text="继续看视频翻千位"))
        reopen_dialog = make_screen(
            dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)
        state = {"row_clicks": 0, "flips": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                state["row_clicks"] += 1
                ctx.view.screen = (initial if state["row_clicks"] == 1
                                   else reopen_dialog)
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = ad_screen
            elif bounds == SKIP_BOUNDS:
                ctx.view.screen = confirm
            elif bounds == CONFIRM_EXIT:
                state["flips"] += 1
                ctx.view.screen = result_next
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_attempts=1), ctx)
        self.assertEqual(result.status, TaskStatus.DONE,
                         (result.reason, result.evidence))
        self.assertEqual(result.reason, "翻卡领取成功")
        self.assertEqual(result.evidence.get("flips"), 4)
        self.assertEqual(ctx.device.clicks.count(DIALOG_CONTINUE), 4)
        self.assertEqual(state["row_clicks"], 2)

    def test_done_row_skips_without_click(self):
        ctx = make_ctx(xml=flip_welfare_xml(button="已完成"))
        result = run_with_clock(make_task(), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "今日已翻卡")
        self.assertEqual(ctx.device.clicks, [])

    def test_unsupported_button_fails(self):
        ctx = make_ctx(xml=flip_welfare_xml(button="去抽奖"))
        result = run_with_clock(make_task(), ctx)
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.reason, "翻卡领积分入口按钮未定义")
        self.assertEqual(ctx.device.clicks, [])

    def test_missing_entry_unavailable(self):
        xml = node("日常任务", bounds="[27,522][1053,636]") + node(
            "今日签到 3888", bounds="[63,663][789,729]")
        ctx = make_ctx(xml=xml)
        # 扫描到底（活动规则）且无该标题 → 抛 TaskUnavailableError
        ctx.view.screen = make_screen(
            xml + node("《活动规则》", bounds="[27,2000][300,2040]"))
        with self.assertRaises(TaskUnavailableError) as cm:
            run_with_clock(make_task(max_scrolls=0), ctx)
        self.assertEqual(cm.exception.code, "unavailable.entry_missing")

    def test_flips_total_survives_framework_recovery(self):
        """框架恢复对同一实例再次 run()，不能把已翻位数清零。"""
        xml = (node("日常任务", bounds="[27,522][1053,636]")
               + node("今日签到 3888", bounds="[63,663][789,729]")
               + node("《活动规则》", bounds="[27,2000][300,2040]"))
        ctx = make_ctx(xml=xml)
        task = make_task(max_scrolls=0)
        task._flips_total = 3       # 恢复前已翻出 3 位（奖励已到账）
        result = run_with_clock(task, ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "翻卡完成")
        self.assertEqual(result.evidence.get("state"),
                         "entry_gone_after_flips")
        self.assertEqual(result.evidence.get("flips"), 3)

    def test_ad_close_failed_after_flips_finishes_done(self):
        """广告关不掉但本次已翻出位：按完成收尾，不再 blocked 重启丢进度。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        ad_screen = make_screen(ad_xml(), AD_ACTIVITY)
        confirm = make_screen(confirm_xml(), AD_ACTIVITY)
        result_next = make_screen(
            dialog_xml("result", continue_text="继续看视频翻百位"))
        stuck_ad = make_screen(ad_xml(with_skip=False), AD_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)
        state = {"continues": 0}

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = initial
            elif bounds == DIALOG_CONTINUE:
                state["continues"] += 1
                ctx.view.screen = (ad_screen if state["continues"] == 1
                                   else stuck_ad)
            elif bounds == SKIP_BOUNDS:
                ctx.view.screen = confirm
            elif bounds == CONFIRM_EXIT:
                ctx.view.screen = result_next
            elif bounds in (DIALOG_LEFT, DIALOG_CLOSE):
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_close_steps=3), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "翻卡完成")
        self.assertEqual(result.evidence.get("state"),
                         "ad_close_failed_after_flips")
        self.assertEqual(result.evidence.get("flips"), 1)
        self.assertEqual(result.evidence["ad_events"][-1]["error"],
                         "max_steps")

    def test_landing_page_recovers_without_clicking(self):
        """摇一摇落地页没有可点关闭控件：不盲点，直接拉回福利中心。"""
        welfare_screen = make_screen(flip_welfare_xml())
        initial = make_screen(dialog_xml("initial"))
        landing = make_screen(landing_xml(), SMARTDIGIMKT_ACTIVITY)
        claim_dialog = make_screen(dialog_xml("initial", has_continue=False))
        ctx = make_ctx(screen=welfare_screen)

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = initial
            elif bounds == DIALOG_CONTINUE:
                ctx.view.screen = landing
            elif bounds == DIALOG_LEFT:
                ctx.view.screen = welfare_screen
        ctx.device.on_click = on_click

        def ensure(target=None, timeout=None, restarts=None):
            ctx.nav.ensure_targets.append(target)
            ctx.view.screen = claim_dialog
            return True
        ctx.nav.ensure = ensure

        result = run_with_clock(make_task(), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "翻卡领取成功")
        info = result.evidence["ad_events"][0]
        self.assertTrue(info["landing"])
        self.assertEqual(info["close_method"], "landing")
        # 不再盲点顶部角落 X / 静音图标，也不空按返回
        self.assertNotIn(CORNER_RIGHT, ctx.device.clicks)
        self.assertNotIn(CORNER_LEFT, ctx.device.clicks)
        self.assertEqual(ctx.device.backs, 0)

    def test_wait_ad_early_detection_without_activity_hint(self):
        """Activity 不在 hints 里时，等广告期间靠快照识别提前返回。"""
        activity = "com.dz.hmjc/.NewPlayDetailActivity"
        ctx = make_ctx(screen=make_screen(ad_xml(), activity))
        task = make_task()
        clock = FakeClock()
        fake_time = SimpleNamespace(sleep=clock.sleep,
                                    monotonic=clock.monotonic)
        with mock.patch.object(flip_module, "time", fake_time), \
                mock.patch.object(config, "FLIP_CARD_AD_SCREEN_POLL", 0):
            got = task._wait_ad(ctx, timeout=20.0)
        self.assertEqual(got, (config.APP_PACKAGE, activity))
        self.assertLess(clock.now - 1000.0, 1.0)

    def test_finish_closes_dialog_with_abandon_or_x(self):
        for variant, expected in (("result", DIALOG_LEFT),
                                  ("incomplete", DIALOG_CLOSE)):
            dialog_screen = make_screen(dialog_xml(variant))
            ctx = make_ctx(screen=dialog_screen)
            ctx.view.screen = dialog_screen
            task = make_task()
            task.finish(ctx)
            self.assertIn(expected, ctx.device.clicks)


class FlipCardRegistrationTest(unittest.TestCase):
    def test_registry_and_cli(self):
        self.assertIn("flip-card", TASK_SPECS)
        self.assertEqual(TASK_SPECS["flip-card"].label, "翻卡领积分")
        self.assertEqual(TASK_ALIASES.get("翻卡"), "flip-card")
        parser = build_parser(HEMA)
        args = parser.parse_args(["--tasks", "flip-card"])
        params = build_task_params(args, app=HEMA)["flip-card"]
        self.assertEqual(params["ad_wait_seconds"], 32.0)
        self.assertEqual(params["max_flips"], 6)
        self.assertEqual(params["max_incomplete_retries"], 5)

    def test_defaults_are_32_seconds_and_flip_all(self):
        self.assertEqual(config.FLIP_CARD_AD_WAIT_SECONDS, 32.0)
        self.assertGreaterEqual(config.FLIP_CARD_MAX_FLIPS, 4)
        task = FlipCardTask()
        self.assertEqual(task.ad_wait_seconds, 32.0)
        with self.assertRaises(ValueError):
            FlipCardTask(max_flips=0)
        with self.assertRaises(ValueError):
            FlipCardTask(ad_wait_seconds=-1)

    def test_invalid_params_rejected(self):
        for kwargs in (dict(max_close_steps=0), dict(max_attempts=0),
                       dict(poll_interval=0), dict(max_scrolls=-1),
                       dict(max_incomplete_retries=-1),
                       dict(claim_timeout=-1)):
            with self.assertRaises(ValueError):
                FlipCardTask(**kwargs)


if __name__ == "__main__":
    unittest.main()
