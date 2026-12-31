# -*- coding: utf-8 -*-
"""模块识别的快照测试：给定控件树，断言识别出的模块。"""
import unittest

from coinpilot.apps.kuaishou.modules import build_modules
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.overlays.detection import detect_overlays
from coinpilot.runtime.recognizer import Recognizer
from coinpilot.screen import Screen, parse_nodes

PKG = "com.kuaishou.nebula"
HOME = "com.kuaishou.nebula.HomeActivity"
PHOTO = "com.kuaishou.nebula.app.activity.PhotoDetailActivity"
AWARD = "com.kuaishou.nebula.commercial.AwardVideoPlayActivity"

COUNTDOWN_RID = "com.kuaishou.nebula.commercial_neo:id/video_countdown"
AD_VIDEO_WIDGET_RID = "com.kuaishou.nebula:id/icon_container"
AD_COUNTER_RID = ("com.kuaishou.nebula.commercial_neo:id/"
                  "award_shopping_count_text_view")
LIVE_CLOSE_RID = "com.kuaishou.nebula.live_audience_plugin:id/live_close"
AD_FEED_ROOT_RID = "com.kuaishou.nebula.commercial_neo:id/award_video_root_view"
AD_FEED_CLOSE_RID = "com.kuaishou.nebula.commercial_neo:id/video_close_icon"
DRAMA_TITLE_RID = "com.kuaishou.nebula:id/nasa_detail_title_serial_info"
DRAMA_CAPTION_RID = "com.kuaishou.nebula:id/element_caption_label"
DRAMA_TOTAL_RID = "com.kuaishou.nebula:id/nasa_continue_title"


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]", package=None):
    pkg_attr = f' package="{package}"' if package else ""
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"{pkg_attr}/>')


def screen(*nodes, activity=HOME, pkg=PKG):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(pkg, activity, xml, parse_nodes(xml))


class RecognizerTest(unittest.TestCase):
    def setUp(self):
        self.rec = Recognizer(
            device=None, modules=build_modules(),
            overlay_detector=detect_overlays,
            unknown_module=ModuleId.OTHER)

    def identify(self, *nodes, **kwargs):
        return self.rec.identify_screen(screen(*nodes, **kwargs))

    def test_task_center(self):
        match = self.identify(node(text="日常任务"), node(text="领福利", clickable=True))
        self.assertIs(match.module, ModuleId.TASK_CENTER)
        self.assertIn("text:日常任务", match.signals)

    def test_overlay_detector_can_be_app_specific(self):
        recognizer = Recognizer(
            device=None, modules=[],
            overlay_detector=lambda current_screen: {"app_overlay"})
        match = recognizer.identify_screen(
            screen(node(desc="tk_uge_red_packet")))

        self.assertEqual(match.overlays, {"app_overlay"})

    def test_video_feed_by_red_packet(self):
        match = self.identify(node(desc="tk_uge_red_packet", clickable=True))
        self.assertIs(match.module, ModuleId.VIDEO_FEED)
        self.assertIn("progress_ring", match.overlays)

    def test_video_feed_by_hints(self):
        match = self.identify(node(desc="未点赞", clickable=True))
        self.assertIs(match.module, ModuleId.VIDEO_FEED)

    def test_ad_video(self):
        match = self.identify(
            node(text="24s后可领取327金币", rid=COUNTDOWN_RID), activity=AWARD)
        self.assertIs(match.module, ModuleId.AD_VIDEO)
        self.assertIn("countdown", match.overlays)

    def test_surprise_activity_beats_plain_award_activity(self):
        match = self.identify(node(text="完成全部任务可得"), activity=AWARD)
        self.assertIs(match.module, ModuleId.SURPRISE_ACTIVITY)

    def test_live(self):
        match = self.identify(node(desc="live_audience_plugin"),
                              node(rid=LIVE_CLOSE_RID, clickable=True),
                              activity=PHOTO)
        self.assertIs(match.module, ModuleId.LIVE)
        self.assertIn("close_button", match.overlays)

    def test_ad_video_feed(self):
        match = self.identify(
            node(rid=AD_VIDEO_WIDGET_RID, bounds="[33,585][183,735]"),
            node(text="3/50", rid=AD_COUNTER_RID),
            activity=PHOTO)
        self.assertIs(match.module, ModuleId.AD_VIDEO_FEED)

    def test_ad_video_feed_new_form(self):
        match = self.identify(
            node(desc="暂停视频", rid=AD_FEED_ROOT_RID,
                 bounds="[0,0][1080,2310]"),
            node(text="观看"), node(text="23"),
            node(text="秒后 可得"), node(text="19金币"),
            node(rid=AD_FEED_CLOSE_RID, clickable=True),
            activity=PHOTO)
        self.assertIs(match.module, ModuleId.AD_VIDEO_FEED)
        self.assertIn("rid:" + AD_FEED_ROOT_RID, match.signals)
        self.assertIn("countdown_text", match.signals)
        self.assertIn("countdown", match.overlays)
        self.assertIn("close_button", match.overlays)

    def test_short_drama_widget_beats_video_feed_hints(self):
        match = self.identify(
            node(text="看短剧", bounds="[90,578][180,619]"),
            node(desc="暂停视频", clickable=True),
            node(desc="未点赞", clickable=True))
        self.assertIs(match.module, ModuleId.SHORT_DRAMA)
        self.assertIn("text:看短剧", match.signals)
        self.assertIn("short_drama_ring", match.overlays)

    def test_short_drama_view_earnings_state(self):
        # 任务完成：左上角红包变成「查看收益」
        match = self.identify(
            node(text="查看收益", bounds="[75,578][195,619]"))
        self.assertIs(match.module, ModuleId.SHORT_DRAMA)
        self.assertIn("text:查看收益", match.signals)

    def test_short_drama_cta(self):
        match = self.identify(
            node(text="观看完整短剧，继续领金币",
                 bounds="[119,2070][582,2180]"))
        self.assertIs(match.module, ModuleId.SHORT_DRAMA)

    def test_checkin_page_with_pending_task(self):
        match = self.identify(
            node(text="今日打卡任务"),
            node(text="每日签到"),
            node(text="去签到", cls="android.widget.Button", clickable=True,
                 bounds="[819,1131][1038,1236]"),
            activity="com.kuaishou.nebula.webview.KwaiYodaWebViewActivity")
        self.assertIs(match.module, ModuleId.CHECKIN)
        self.assertIn("text:今日打卡任务", match.signals)
        self.assertIn("checkin_pending", match.overlays)

    def test_checkin_page_title_fallback(self):
        # H5 还在渲染、子任务区没出来：标题锚点兜底
        match = self.identify(node(text="完成365天打卡任务 白拿好礼"),
                              activity="com.kuaishou.nebula.webview.KwaiYodaWebViewActivity")
        self.assertIs(match.module, ModuleId.CHECKIN)

    def test_novel_channel(self):
        match = self.identify(
            node(text="最近阅读", bounds="[40,300][200,340]"),
            node(text="推荐小说", bounds="[40,700][200,740]"))
        self.assertIs(match.module, ModuleId.NOVEL)
        self.assertIn("novel_page", match.overlays)

    def test_new_novel_channel_without_recent_section(self):
        # 冷启动没读过书：没有「最近阅读/推荐小说」，靠插件首页结构识别
        match = self.identify(
            node(rid="com.kuaishou.nebula.growth_novel_plugin:id/home_root"),
            node(text="今日签到领88金币",
                 rid="com.kuaishou.nebula.growth_novel_plugin:id/task_item_title"),
            node(text="排行榜",
                 rid="com.kuaishou.nebula.growth_novel_plugin:id/"
                     "ug_novel_rank_list_module_title"),
            activity="com.kuaishou.novel.home.NovelHomeActivity")
        self.assertIs(match.module, ModuleId.NOVEL)
        self.assertIn("novel_page", match.overlays)

    def test_novel_reader(self):
        match = self.identify(
            node(text="第12章 深夜来电", bounds="[120,150][960,220]"),
            node(text="上一章", clickable=True, bounds="[800,2100][1000,2180]"),
            node(text="本次 +120金币", bounds="[40,80][500,140]"))
        self.assertIs(match.module, ModuleId.NOVEL)
        self.assertIn("novel_coin", match.overlays)

    def test_task_center_novel_entry_is_not_novel_page(self):
        match = self.identify(node(text="任务中心"),
                              node(text="看小说领金币"),
                              node(text="去领取"))
        self.assertIs(match.module, ModuleId.TASK_CENTER)

    def test_system_notification_task_center_does_not_shadow_novel(self):
        # 202 真机：系统通知「云空间通知：【任务中心】您有免费云空间待领取」
        # 曾让通道页被误判为任务中心，导致小说频道识别失败。
        match = self.identify(
            node(desc="云空间通知：【任务中心】您有免费云空间待领取",
                 package="com.android.systemui"),
            node(text="最近阅读"),
            node(text="推荐小说"),
            activity="com.kuaishou.novel.home.NovelHomeActivity")
        self.assertIs(match.module, ModuleId.NOVEL)
        self.assertIn("novel_page", match.overlays)

    def test_system_notification_alone_is_not_task_center(self):
        match = self.identify(
            node(desc="云空间通知：【任务中心】您有免费云空间待领取",
                 package="com.android.systemui"),
            node(text="推荐小说"))
        self.assertIsNot(match.module, ModuleId.TASK_CENTER)

    def test_short_drama_timer_cap_cta(self):
        # 真机实测文案是「查看完整短剧继续计时」
        match = self.identify(
            node(text="查看完整短剧继续计时",
                 rid="com.kuaishou.nebula:id/above_text"),
            node(text="计时已达上限",
                 rid="com.kuaishou.nebula:id/bottom_text"))
        self.assertIs(match.module, ModuleId.SHORT_DRAMA)

    def test_short_drama_detail_without_reward_widget(self):
        # 信息流左下角「看全集」进入：没有「看短剧」领金币控件
        match = self.identify(
            node(text="除夕回村，婆婆劝我逃离", rid=DRAMA_TITLE_RID,
                 bounds="[495,171][1023,236]"),
            node(text="第1集｜除夕回村，婆婆劝我逃离", rid=DRAMA_CAPTION_RID,
                 bounds="[33,2122][637,2171]"),
            node(text="全40集", rid=DRAMA_TOTAL_RID, bounds="[0,0][0,0]"),
            activity=PHOTO)
        self.assertIs(match.module, ModuleId.SHORT_DRAMA)
        self.assertIn("rid:" + DRAMA_TITLE_RID, match.signals)

    def test_short_drama_episode_caption_without_title(self):
        match = self.identify(
            node(text="第3集｜挖断那根杆，全村求我别走",
                 rid=DRAMA_CAPTION_RID),
            node(text="全59集", rid=DRAMA_TOTAL_RID),
            activity=PHOTO)
        self.assertIs(match.module, ModuleId.SHORT_DRAMA)

    def test_full_series_button_alone_is_not_drama_page(self):
        # 信息流左下角「看全集」只是入口，页面本身仍是视频流
        match = self.identify(
            node(text="看全集", clickable=True,
                 bounds="[560,2092][695,2158]"),
            node(desc="暂停视频", clickable=True))
        self.assertIsNot(match.module, ModuleId.SHORT_DRAMA)

    def test_feed_episode_label_is_not_detail_page(self):
        # 短剧频道信息流底部也有「第1集 / 全61集」，不能误判成详情页
        match = self.identify(
            node(text="第1集",
                 rid="com.kuaishou.nebula:id/tube_panel_episode_name",
                 bounds="[591,1918][712,1981]"),
            node(text="第1集", bounds="[110,2070][203,2180]"),
            node(text="全61集", bounds="[242,2070][356,2180]"),
            node(text="看全集", clickable=True,
                 bounds="[560,2092][695,2158]"),
            node(desc="暂停视频", clickable=True))
        self.assertIs(match.module, ModuleId.VIDEO_FEED)

    def test_feed_panel_episode_without_rid_is_not_detail_page(self):
        # 新版信息流：tube_tk_info_panel 内的「第1集/全120集」没有 rid
        match = self.identify(
            node(rid="com.kuaishou.nebula:id/tube_tk_info_panel",
                 bounds="[33,1953][712,2235]"),
            node(text="第1集", bounds="[110,2115][200,2226]"),
            node(text="全120集", bounds="[239,2115][374,2226]"),
            node(text="看全集", clickable=True,
                 bounds="[560,2137][695,2204]"),
            node(desc="暂停视频", clickable=True))
        self.assertIs(match.module, ModuleId.VIDEO_FEED)

    def test_task_center_short_drama_entry_is_not_drama_page(self):
        # 任务中心里的「看短剧领金币」入口不是短剧播放页
        match = self.identify(
            node(text="任务中心"),
            node(text="看短剧领金币"),
            node(text="去领取"))
        self.assertIs(match.module, ModuleId.TASK_CENTER)

    def test_other_package(self):
        match = self.identify(node(text="桌面"), pkg="com.android.launcher")
        self.assertIs(match.module, ModuleId.OTHER)

    def test_detect_never_raises_on_empty_dump(self):
        match = self.rec.identify_screen(Screen("", "", "", ()))
        self.assertIn(match.module, (ModuleId.OTHER, ModuleId.ACTIVITY_PAGE))

    def test_identify_captures_screen_once_without_screenshot(self):
        class FakeDevice:
            calls = {"dump": 0}

            def app_current(self):
                return PKG, AWARD

            def dump(self):
                self.calls["dump"] += 1
                return "<hierarchy>" + node(
                    text="24s后可领取327金币", rid=COUNTDOWN_RID) + "</hierarchy>"

            def screenshot(self):
                raise AssertionError("识别默认不应截图")

        fake = FakeDevice()
        match = Recognizer(
            fake, build_modules(), overlay_detector=detect_overlays,
            unknown_module=ModuleId.OTHER).identify()
        self.assertIs(match.module, ModuleId.AD_VIDEO)
        self.assertEqual(fake.calls["dump"], 1)


if __name__ == "__main__":
    unittest.main()
