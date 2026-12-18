# -*- coding: utf-8 -*-
"""叠加控件测试：关闭候选链、奖励弹窗、日常任务入口、短剧进度环。"""
import unittest
from unittest import mock

from PIL import Image, ImageDraw

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou import vision
from coinpilot.apps.kuaishou.overlays import (
    ChestOverlay, CloseButtonOverlay, CountdownOverlay,
    DailyTaskEntryOverlay, RewardModalOverlay, ShortDramaRingOverlay)
from coinpilot.apps.kuaishou.task_matching import task_title_rule
from coinpilot.screen import Screen, parse_nodes

PKG = "com.kuaishou.nebula"
AWARD = "com.kuaishou.nebula.commercial.AwardVideoPlayActivity"


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


class FakeDevice:
    def __init__(self, xml, activity=AWARD, pkg=PKG, size=(1080, 2310)):
        self.xml = xml
        self.activity = activity
        self.pkg = pkg
        self.size = size
        self.clicks = []
        self.taps = []

    def app_current(self):
        return self.pkg, self.activity

    def dump(self):
        return self.xml

    def window_size(self):
        return self.size

    def screenshot(self):
        raise AssertionError("控件识别不应截图")

    def click_bounds(self, bounds):
        self.clicks.append(bounds)

    def tap(self, x, y):
        self.taps.append((x, y))

    def find_text_by_resource_id(self, rid):
        node = Screen.capture(self).find_rid(rid)
        return None if node is None else node.text


def screen(xml):
    return Screen(PKG, AWARD, xml, parse_nodes(xml))


class CloseButtonTest(unittest.TestCase):
    def test_close_view_beats_anonymous(self):
        xml = ("<hierarchy>"
               + node(desc="close_view", clickable=True, bounds="[0,0][60,60]")
               + node(cls="android.widget.Image", clickable=True,
                      bounds="[950,100][1010,160]")
               + "</hierarchy>")
        cand = CloseButtonOverlay(FakeDevice(xml)).find()
        self.assertEqual(cand.kind, "close_view")

    def test_live_close_rid(self):
        xml = ("<hierarchy>"
               + node(rid=config.AD_LIVE_CLOSE_RIDS[0], clickable=True,
                      bounds="[900,100][980,180]")
               + "</hierarchy>")
        cand = CloseButtonOverlay(FakeDevice(xml)).find()
        self.assertEqual(cand.kind, "live_rid")

    def test_feed_close_rid(self):
        xml = ("<hierarchy>"
               + node(rid=config.AD_VIDEO_FEED_CLOSE_RID, clickable=True,
                      bounds="[40,200][140,300]")
               + "</hierarchy>")
        cand = CloseButtonOverlay(FakeDevice(xml)).find()
        self.assertEqual(cand.kind, "feed_rid")

    def test_surprise_capsule_taps_right_side(self):
        xml = ("<hierarchy>"
               + node(text="广告", bounds="[910,100][950,140]")
               + node(clickable=True, bounds="[900,80][1010,160]")
               + "</hierarchy>")
        cand = CloseButtonOverlay(FakeDevice(xml)).find(kinds=("surprise",))
        self.assertEqual(cand.kind, "surprise")
        x, y = cand.tap_point
        self.assertGreater(x, (910 + 950) // 2)
        self.assertEqual(y, 120)

    def test_anonymous_must_be_top_right(self):
        xml = ("<hierarchy>"
               + node(cls="android.widget.Image", clickable=True,
                      bounds="[100,100][160,160]")  # 左上角，不可用
               + "</hierarchy>")
        cand = CloseButtonOverlay(FakeDevice(xml)).find(kinds=("anonymous",))
        self.assertIsNone(cand)

    def test_dismiss_clicks_candidate(self):
        device = FakeDevice("<hierarchy>"
                            + node(desc="close_view", clickable=True)
                            + "</hierarchy>")
        overlay = CloseButtonOverlay(device)
        with mock.patch("coinpilot.apps.kuaishou.overlays.close_button.time.sleep"):
            self.assertTrue(overlay.dismiss(timeout=1.0, kinds=("close_view",)))
        self.assertEqual(device.clicks, [(0, 0, 100, 100)])


class RewardModalTest(unittest.TestCase):
    def test_dismiss_until_title_gone(self):
        device = FakeDevice(
            "<hierarchy>" + node(text=config.CHEST_REWARD_TITLE)
            + node(cls="android.widget.Image", clickable=True,
                   bounds="[980,120][1040,180]")
            + "</hierarchy>")
        overlay = RewardModalOverlay(device, CloseButtonOverlay(device))

        def click(bounds):
            device.clicks.append(bounds)
            device.xml = "<hierarchy></hierarchy>"

        device.click_bounds = click
        with mock.patch("coinpilot.apps.kuaishou.overlays.reward_modal.time.sleep"), \
                mock.patch("coinpilot.timing.time.sleep"):
            self.assertTrue(overlay.dismiss(timeout=1.0))
        self.assertEqual(len(device.clicks), 1)

    def test_dismiss_uses_labeled_close_button(self):
        # 新版冷却/奖励弹窗的 X 是 content-desc="关闭弹窗" 的 Button
        device = FakeDevice(
            "<hierarchy>" + node(text=config.CHEST_COOLDOWN_TITLE)
            + node(desc=config.CHEST_CLOSE_DESC, clickable=True,
                   cls="android.widget.Button", bounds="[936,428][1009,501]")
            + "</hierarchy>")
        overlay = RewardModalOverlay(device, CloseButtonOverlay(device))
        self.assertTrue(overlay.visible())

        def click(bounds):
            device.clicks.append(bounds)
            device.xml = "<hierarchy></hierarchy>"

        device.click_bounds = click
        with mock.patch("coinpilot.apps.kuaishou.overlays.reward_modal.time.sleep"), \
                mock.patch("coinpilot.timing.time.sleep"):
            self.assertTrue(overlay.dismiss(timeout=1.0))
        self.assertEqual(device.clicks, [(936, 428, 1009, 501)])


class DailyTaskEntryTest(unittest.TestCase):
    def test_pairs_title_with_same_row_button(self):
        xml = ("<hierarchy>"
               + node(text="看广告得金币", bounds="[100,500][400,560]")
               + node(text="领福利", clickable=True, bounds="[800,510][1000,570]")
               + node(text="领福利", clickable=True, bounds="[800,900][1000,960]")
               + "</hierarchy>")
        overlay = DailyTaskEntryOverlay(FakeDevice(xml))
        self.assertEqual(overlay.find("看广告得金币", "领福利"),
                         (800, 510, 1000, 570))

    def test_pairs_non_clickable_webview_button(self):
        # 「看短剧领金币」的「去领取」是 WebView 文本，可点击的是整行容器
        xml = ("<hierarchy>"
               + node(text="看短剧领金币", bounds="[165,1708][429,1767]")
               + node(text="去领取", clickable=False,
                      bounds="[896,1746][995,1790]")
               + node(text="去领取", clickable=False,
                      bounds="[896,2222][995,2266]")
               + "</hierarchy>")
        overlay = DailyTaskEntryOverlay(FakeDevice(xml))
        self.assertEqual(overlay.find("看短剧领金币", "去领取"),
                         (896, 1746, 995, 1790))

    def test_pairs_desc_only_button(self):
        # 「连续打卡白拿新款手机」的「去领取」文案在 content-desc，text 为空
        xml = ("<hierarchy>"
               + node(text="连续打卡白拿新款手机", bounds="[165,663][605,722]")
               + node(desc="去领取", clickable=True,
                      bounds="[852,676][1039,769]")
               + "</hierarchy>")
        overlay = DailyTaskEntryOverlay(FakeDevice(xml))
        self.assertEqual(overlay.find("连续打卡白拿新款手机", "去领取"),
                         (852, 676, 1039, 769))

    def test_missing_title_returns_none(self):
        xml = ("<hierarchy>"
               + node(text="领福利", clickable=True, bounds="[800,510][1000,570]")
               + "</hierarchy>")
        overlay = DailyTaskEntryOverlay(FakeDevice(xml))
        self.assertIsNone(overlay.find("看广告得金币", "领福利"))

    def test_rule_row_prefers_left_part_of_title(self):
        # 点击整行可点的标题左侧，避开右侧宝箱/按钮遮挡
        xml = ("<hierarchy>"
               + node(text="看广告得金币", bounds="[165,1323][429,1382]")
               + node(desc="领福利", clickable=True,
                      bounds="[852,1336][1039,1429]")
               + "</hierarchy>")
        overlay = DailyTaskEntryOverlay(FakeDevice(xml))
        rows = overlay.find_rows_by_rule(
            task_title_rule("watch-ad"), "watch-ad", "看广告得金币")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].title_click_bounds, (165, 1323, 270, 1382))

    def test_rule_row_keeps_button_text_as_status_info(self):
        # 按钮文案不再限制入口匹配，作为任务行状态信息交给任务处理
        xml = ("<hierarchy>"
               + node(text="看广告得金币", bounds="[165,1323][429,1382]")
               + node(text="已完成", clickable=True,
                      bounds="[852,1336][1039,1429]")
               + "</hierarchy>")
        overlay = DailyTaskEntryOverlay(FakeDevice(xml))
        rows = overlay.find_rows_by_rule(
            task_title_rule("watch-ad"), "watch-ad", "看广告得金币")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "已完成")


class CountdownTest(unittest.TestCase):
    def test_wait_valid_and_claimed(self):
        rid = config.AD_COUNTDOWN_RID
        device = FakeDevice("<hierarchy>"
                            + node(text="24s后可领取327金币", rid=rid)
                            + "</hierarchy>")
        overlay = CountdownOverlay(device)
        with mock.patch("coinpilot.timing.time.sleep"):
            self.assertEqual(overlay.wait_valid(timeout=0.2), "24s后可领取327金币")
            device.xml = ("<hierarchy>"
                          + node(text="已成功领取327金币", rid=rid)
                          + "</hierarchy>")
            self.assertTrue(overlay.wait_claimed(timeout=0.2, interval=0))

    def test_page_gone_returns_empty(self):
        device = FakeDevice("<hierarchy></hierarchy>")
        overlay = CountdownOverlay(device)
        with mock.patch("coinpilot.timing.time.sleep"):
            self.assertEqual(overlay.wait_valid(timeout=0.2, still=lambda: False),
                             "")


class ChestTest(unittest.TestCase):
    def test_find_claim_only_when_clickable_with_number(self):
        xml = ("<hierarchy>"
               + node(text="点击领176", clickable=True,
                      bounds="[780,1251][1023,1320]")
               + node(text="19:55 领58", clickable=True,
                      bounds="[780,900][1023,960]")
               + "</hierarchy>")
        chest = ChestOverlay(FakeDevice(xml))
        self.assertEqual(chest.find_claim(), (780, 1251, 1023, 1320))
        self.assertEqual(chest.claim_text(), "点击领176")

    def test_find_claim_split_across_right_side_nodes(self):
        xml = ("<hierarchy>"
               + node(text="点击", bounds="[852,1147][918,1199]")
               + node(text="领", bounds="[918,1147][951,1199]")
               + node(text="204", bounds="[951,1147][1029,1199]")
               + "</hierarchy>")
        chest = ChestOverlay(FakeDevice(xml))
        self.assertEqual(chest.find_claim(), (852, 1147, 1029, 1199))
        self.assertEqual(chest.claim_text(), "点击领204")

    def test_find_non_clickable_claim_label_in_chest_area(self):
        xml = ("<hierarchy>"
               + node(text="点击领204", bounds="[852,1147][1029,1199]")
               + "</hierarchy>")
        chest = ChestOverlay(FakeDevice(xml))
        self.assertEqual(chest.find_claim(), (852, 1147, 1029, 1199))
        self.assertEqual(chest.claim_text(), "点击领204")

    def test_no_claim_during_countdown(self):
        xml = ("<hierarchy>"
               + node(text="19:55 领58", clickable=True)
               + "</hierarchy>")
        chest = ChestOverlay(FakeDevice(xml))
        self.assertIsNone(chest.find_claim())
        self.assertEqual(chest.find_countdown(), "19:55 领58")

    def test_find_higher_video_reward_choice(self):
        xml = ("<hierarchy>"
               + node(text="开宝箱奖励 52金币")
               + node(text="再看30秒视频")
               + node(text="直接领")
               + node(text="看视频领更多", clickable=True,
                      bounds="[540,500][980,600]")
               + "</hierarchy>")
        chest = ChestOverlay(FakeDevice(xml))
        self.assertEqual(chest.find_video_choice(), (540, 500, 980, 600))

    def test_choice_without_accessible_title_is_detected(self):
        xml = ("<hierarchy>"
               + node(text="开宝箱奖励", bounds="[100,500][500,600]")
               + node(text="直接领", bounds="[100,700][500,800]")
               + node(text="再看30秒视频", bounds="[540,500][980,600]")
               + "</hierarchy>")
        chest = ChestOverlay(FakeDevice(xml))
        self.assertEqual(chest.find_video_choice(), (540, 500, 980, 600))

    def test_video_text_without_reward_dialog_is_not_a_choice(self):
        xml = ("<hierarchy>"
               + node(text="看更多视频 领金币", clickable=True,
                      bounds="[540,500][980,600]")
               + "</hierarchy>")
        chest = ChestOverlay(FakeDevice(xml))
        self.assertIsNone(chest.find_video_choice())

    def test_find_image_only_chest_widget(self):
        # 新版宝箱是纯图片：文字不进无障碍树，只能按位置/结构识别。
        xml = ("<hierarchy>"
               # 顶部「看广告」红包：y 太靠上，排除
               + node(cls="android.view.ViewGroup", clickable=True,
                      bounds="[806,339][1048,545]")
               # 「领福利」按钮：高度不够，排除
               + node(text="领福利", clickable=True,
                      bounds="[852,1299][1039,1392]")
               # 宝箱浮层：匿名可点击容器 + 等大 ImageView
               + node(cls="android.view.ViewGroup", clickable=True,
                      bounds="[836,1136][1044,1344]")
               + node(cls="android.widget.ImageView",
                      bounds="[836,1136][1044,1344]")
               + "</hierarchy>")
        chest = ChestOverlay(FakeDevice(xml, size=(1080, 2340)))
        self.assertEqual(chest.find_claim(), (836, 1136, 1044, 1344))

    def test_wait_claim_response_detects_cooling(self):
        xml = ("<hierarchy>"
               + node(text=config.CHEST_COOLDOWN_TITLE)
               + "</hierarchy>")
        chest = ChestOverlay(FakeDevice(xml))
        self.assertEqual(chest.wait_claim_response(timeout=0.2), "cooling")


class ShortDramaRingTest(unittest.TestCase):
    def test_finds_capsule_container(self):
        xml = ("<hierarchy>"
               + node(bounds="[0,0][1080,2340]")
               + node(text="看短剧", bounds="[90,578][180,619]")
               + node(cls="android.view.ViewGroup", bounds="[51,558][219,639]")
               + "</hierarchy>")
        device = FakeDevice(xml, size=(1080, 2340))
        overlay = ShortDramaRingOverlay(device)
        self.assertEqual(overlay.find_bounds(screen(xml)), (51, 558, 219, 639))
        self.assertTrue(overlay.visible(screen(xml)))

    def test_widget_outside_top_left_is_ignored(self):
        xml = ("<hierarchy>"
               + node(bounds="[0,0][1080,2340]")
               + node(text="看短剧", bounds="[500,1600][590,1640]")
               + "</hierarchy>")
        overlay = ShortDramaRingOverlay(FakeDevice(xml, size=(1080, 2340)))
        self.assertIsNone(overlay.find_bounds(screen(xml)))

    def test_bag_container_is_ignored_and_fallback_covers_arc(self):
        # 无障碍树只有红包袋图片容器（高约文字的 5 倍）时，不能把它当胶囊，
        # 否则量的是图片的椭圆区域，进度恒为 0；应使用文字几何兜底，且
        # 兜底矩形上边要包含进度弧（实测胶囊 [51,558][219,639]）。
        xml = ("<hierarchy>"
               + node(bounds="[0,0][1080,2340]")
               + node(text="看短剧", bounds="[90,578][180,619]")
               + node(cls="android.widget.ImageView", bounds="[27,399][243,615]")
               + "</hierarchy>")
        device = FakeDevice(xml, size=(1080, 2340))
        overlay = ShortDramaRingOverlay(device)
        bounds = overlay.find_bounds(screen(xml))
        self.assertEqual(bounds, (49, 558, 221, 639))

        # 用真实胶囊位置画 50% 黄色弧，验证兜底 bounds 能读到进度
        img = Image.new("RGB", (1080, 2340), (0, 0, 0))
        draw = ImageDraw.Draw(img)
        for x, y in vision.capsule_points((51, 558, 219, 639), 360)[:180]:
            draw.ellipse([x - 3, y - 3, x + 3, y + 3], fill=(255, 200, 0))
        angle = vision.measure_capsule_arc(img, bounds)
        self.assertGreater(angle, 100)
        # 旧兜底 y1 没有上移，起点落在弧下方，恒为 0
        self.assertEqual(
            vision.measure_capsule_arc(img, (49, 578, 221, 639)), 0)


class CapsuleArcTest(unittest.TestCase):
    def test_measure_fraction(self):
        bounds = (100, 100, 400, 250)
        img = Image.new("RGB", (500, 400), (0, 0, 0))
        draw = ImageDraw.Draw(img)
        points = vision.capsule_points(bounds, 360)
        for x, y in points[:90]:          # 画满 25%
            draw.ellipse([x - 1, y - 1, x + 1, y + 1], fill=(255, 200, 0))
        angle = vision.measure_capsule_arc(img, bounds)
        self.assertIsNotNone(angle)
        self.assertAlmostEqual(angle / 360.0, 0.25, delta=0.05)

    def test_no_yellow_returns_none(self):
        img = Image.new("RGB", (500, 400), (0, 0, 0))
        self.assertIsNone(
            vision.measure_capsule_arc(img, (100, 100, 400, 250)))


if __name__ == "__main__":
    unittest.main()
