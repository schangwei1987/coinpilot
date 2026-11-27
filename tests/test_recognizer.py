# -*- coding: utf-8 -*-
"""模块识别的快照测试：给定控件树，断言识别出的模块。"""
import unittest

from ksauto.modules import ModuleId, build_modules
from ksauto.recognizer import Recognizer
from ksauto.screen import Screen, parse_nodes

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


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def screen(*nodes, activity=HOME, pkg=PKG):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(pkg, activity, xml, parse_nodes(xml))


class RecognizerTest(unittest.TestCase):
    def setUp(self):
        self.rec = Recognizer(device=None, modules=build_modules())

    def identify(self, *nodes, **kwargs):
        return self.rec.identify_screen(screen(*nodes, **kwargs))

    def test_task_center(self):
        match = self.identify(node(text="日常任务"), node(text="领福利", clickable=True))
        self.assertIs(match.module, ModuleId.TASK_CENTER)
        self.assertIn("text:日常任务", match.signals)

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

    def test_short_drama_cta(self):
        match = self.identify(
            node(text="观看完整短剧，继续领金币",
                 bounds="[119,2070][582,2180]"))
        self.assertIs(match.module, ModuleId.SHORT_DRAMA)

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
        match = Recognizer(fake).identify()
        self.assertIs(match.module, ModuleId.AD_VIDEO)
        self.assertEqual(fake.calls["dump"], 1)


if __name__ == "__main__":
    unittest.main()
