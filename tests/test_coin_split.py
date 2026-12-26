# -*- coding: utf-8 -*-
"""投币瓜分百亿金币（coin-split）任务与页面解析测试。"""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from coinpilot.apps.kuaishou import task_matching
from coinpilot.apps.kuaishou.modules import coin_split as page
from coinpilot.apps.kuaishou.tasks.coin_split import CoinSplitTask
from coinpilot.ocr import OcrLine
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import TaskResult, TaskStatus

PKG = "com.kuaishou.nebula"
ACTIVITY = "com.yxcorp.gifshow.webview.KwaiYodaWebViewActivity"


def line(text, x1, y1, x2, y2):
    return OcrLine(text, (x1, y1, x2, y2), 0.99)


def reward_lines():
    return [
        line("瓜分百亿金币", 114, 153, 966, 240),
        line("第1224期", 418, 476, 669, 523),
        line("成功瓜分204482金币", 179, 548, 906, 610),
        line("收益已包括投入金币200000", 315, 675, 767, 708),
        line("开心收下", 423, 1585, 655, 1642),
        line("已存入「我的收益」", 397, 1750, 682, 1787),
        line("3步立赚金币", 87, 1809, 393, 1861),
    ]


def signin_popup_lines():
    return [
        line("瓜分百亿金币", 223, 264, 820, 369),
        line("明日一定来瓜分", 338, 770, 741, 829),
        line("第1225期打卡任务完成", 349, 853, 732, 890),
        line("我知道了", 459, 1385, 617, 1432),
        line("3步立赚金币", 87, 1809, 393, 1861),
    ]


def tier_lines(amounts=(2000, 21800, 61400, 101000, 140600, 200000), balance=491797):
    lines = [
        line("瓜分百亿金币", 411, 174, 669, 214),
        line("1226期金币奖池", 69, 992, 360, 1022),
        line(f"余额：{balance}" if balance is not None else "余额：", 406, 1318, 634, 1355),
    ]
    cols = [150, 471, 800]
    for i, amount in enumerate(amounts):
        r, c = divmod(i, 3)
        x = cols[c]
        y = 1516 + r * 169
        lines.append(line(str(amount), x, y, x + 113, y + 42))
    lines.append(line("立即投币", 438, 1964, 642, 2015))
    return lines


SIGNED_XML = f"""<?xml version='1.0' encoding='UTF-8'?>
<hierarchy><node text="瓜分百亿金币" package="{PKG}" bounds="[114,153][966,240]" />
<node text="3步立赚金币" package="{PKG}" bounds="[88,1813][392,1860]" />
<node text="1225期已打卡 明天一定来瓜分" clickable="true" class="android.widget.Button" package="{PKG}" bounds="[150,1392][600,1557]" />
<node text="报名下期 1226期 投币报名天天拿钱" clickable="true" class="android.widget.Button" package="{PKG}" bounds="[627,1392][924,1557]" />
<node text="打卡任务" package="{PKG}" bounds="[264,2148][444,2202]" />
<node text="明日瓜分" clickable="true" class="android.widget.Button" package="{PKG}" bounds="[738,2151][957,2259]" />
</hierarchy>"""

UNSIGNED_XML = f"""<?xml version='1.0' encoding='UTF-8'?>
<hierarchy><node text="瓜分百亿金币" package="{PKG}" bounds="[114,153][966,240]" />
<node text="3步立赚金币" package="{PKG}" bounds="[88,1813][392,1860]" />
<node text="立即打卡 今日不打卡明日不可瓜分奖池" clickable="true" class="android.widget.Button" package="{PKG}" bounds="[249,1383][831,1548]" />
<node text="打卡任务" package="{PKG}" bounds="[264,2148][444,2202]" />
<node text="去签到" clickable="true" class="android.widget.Button" package="{PKG}" bounds="[738,2151][957,2259]" />
</hierarchy>"""


def make_screen(xml=UNSIGNED_XML, activity=ACTIVITY):
    return Screen(PKG, activity, xml, parse_nodes(xml))


class FakeDevice:
    def __init__(self, image=None):
        self.clicks = []
        self.backs = 0
        self.swipes = []
        self.image = image or Image.new("RGB", (1080, 2340), (255, 255, 255))

    def click_bounds(self, bounds):
        self.clicks.append(bounds)

    def press_back(self):
        self.backs += 1

    def swipe(self, *args):
        self.swipes.append(args)

    def window_size(self):
        return (1080, 2340)

    def screenshot(self):
        return self.image


class FakeCenter:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.ensured = True

    def is_task_center(self):
        return True

    def ensure(self):
        return self.ensured

    def find_task_rows(self, key, screen=None):
        assert key == "coin-split"
        return self.rows

    def scroll_to_top(self):
        return True


class FakeNav:
    def __init__(self, device, screen):
        self.device = device
        self.screen = screen
        self.app = SimpleNamespace(home_module="task_center")

    def snapshot(self):
        return self.screen


def make_entry(button="去瓜分", desc="11:20:21 | 快来瓜分大额金币"):
    return SimpleNamespace(
        task_key="coin-split", display_name="投币瓜分百亿金币",
        title="投币瓜分百亿金币", title_bounds=(165, 2043, 517, 2102),
        title_click_bounds=(165, 2043, 328, 2102),
        description=desc, button_text=button,
        button_bounds=(852, 2056, 1039, 2149), button_clickable=True)


def make_ctx(device, screen, center=None):
    return SimpleNamespace(
        device=device, nav=FakeNav(device, screen),
        center=center or FakeCenter(), incident=None)


class TitleRuleTest(unittest.TestCase):
    def test_exact_title_only(self):
        rule = task_matching.task_title_rule("coin-split")
        self.assertTrue(rule.matches("投币瓜分百亿金币", "去瓜分", "快来瓜分"))
        self.assertTrue(rule.matches(" 投币瓜分 百亿金币 ", "去瓜分"))
        # 上方横幅「瓜分百亿」不能命中
        self.assertFalse(rule.matches("瓜分百亿", "去瓜分"))
        self.assertFalse(rule.matches("金币大挑战", "去瓜分"))


class ModuleParseTest(unittest.TestCase):
    def test_popup_classify(self):
        self.assertEqual(page.classify_popup(reward_lines()), page.POPUP_REWARD)
        self.assertEqual(page.classify_popup(signin_popup_lines()), page.POPUP_SIGNIN_DONE)
        self.assertEqual(page.classify_popup(tier_lines()), page.POPUP_SIGNUP_TIERS)
        self.assertEqual(page.classify_popup([]), page.POPUP_NONE)
        self.assertEqual(page.find_dismiss_button_line(reward_lines()).text, "开心收下")
        self.assertEqual(page.find_dismiss_button_line(signin_popup_lines()).text, "我知道了")

    def test_parse_tiers_excludes_non_tiers(self):
        lines = tier_lines()
        # 放入奖池大额与预估区间等干扰数字（在余额行上方），不应被识别为档位
        lines.insert(1, line("313,797,162,000", 270, 605, 806, 663))
        lines.insert(2, line("200000", 430, 710, 650, 750))  # 余额行上方干扰
        tiers = page.parse_tiers(lines)
        self.assertEqual(sorted(t.amount for t in tiers),
                         [2000, 21800, 61400, 101000, 140600, 200000])

    def test_parse_tiers_supports_comma(self):
        lines = tier_lines()
        for l in lines:
            if l.text == "200000":
                idx = lines.index(l)
                lines[idx] = line("200,000", *l.bounds)
        amounts = [t.amount for t in page.parse_tiers(lines)]
        self.assertIn(200000, amounts)

    def test_parse_balance(self):
        self.assertEqual(page.parse_balance(tier_lines(balance=491797)), 491797)
        # OCR 拆分「余额：」和数值两个框
        ls = [l for l in tier_lines() if "余额" not in l.text]
        ls.append(line("余额：", 406, 1318, 520, 1355))
        ls.append(line("491797", 528, 1318, 634, 1355))
        self.assertEqual(page.parse_balance(ls), 491797)

    def test_xml_buttons(self):
        unsigned = make_screen(UNSIGNED_XML)
        self.assertTrue(page.xml_has_page_anchor(unsigned))
        self.assertEqual(page.main_signed_button(unsigned).text, "去签到")
        self.assertFalse(page.is_xml_signed(unsigned))

        signed = make_screen(SIGNED_XML)
        self.assertTrue(page.is_xml_signed(signed))
        self.assertIsNotNone(page.next_signup_button(signed))
        # 「明日瓜分」虽然 clickable=true，但不在去签到按钮里
        self.assertIsNone(page.main_signed_button(signed))

    def test_tier_selected_pixels(self):
        img = Image.new("RGB", (1080, 2340), (255, 255, 255))
        # 给 200000 文本框涂粉红字，其它为黑字
        pink_box = (820, 1685, 986, 1725)
        for x in range(pink_box[0], pink_box[2], 3):
            for y in range(pink_box[1], pink_box[3]):
                for dx in range(2):
                    img.putpixel((x + dx, y), (225, 60, 110))
        tiers = page.parse_tiers(tier_lines())
        selected = {t.amount: page.is_tier_selected(img, t) for t in tiers}
        self.assertEqual([a for a, v in selected.items() if v], [200000])


class TaskFlowTest(unittest.TestCase):
    def test_entry_done_with_signup_next_enters_to_check(self):
        """开启下期报名时，入口显示明天再来也要进活动页检查下期是否已报名。"""
        task = CoinSplitTask(signup_next=True, handle_milestones=False)
        device = FakeDevice()
        entry = make_entry(button="明天再来", desc="打卡成功，明天记得来瓜分金币")
        ctx = make_ctx(device, make_screen(SIGNED_XML),
                       FakeCenter([entry]))
        self.assertTrue(task.can_start(ctx))
        self.assertIsNone(task.is_done(ctx))
        self.assertTrue(task.start(ctx))
        # 已点标题进入活动页
        self.assertTrue(any(b == (165, 2043, 328, 2102) for b in device.clicks))
        device.clicks.clear()

        # 模拟：页面已签到、无「报名下期」（已报名状态）
        already_screen = make_screen(SIGNED_XML.replace("报名下期 1226期 投币报名天天拿钱", "已报名"))
        signed_lines = [line("瓜分百亿金币", 223, 264, 821, 372),
                        line("1225期已打卡", 230, 1414, 521, 1461),
                        line("已报名", 687, 1423, 864, 1488),
                        line("3步立赚金币", 88, 1813, 392, 1860)]
        task._wait_coin_page = lambda c, t: True
        task._clear_known_popups = lambda c, max_rounds=3: True
        ctx.nav.screen = already_screen
        task._snapshot_ocr = lambda c: (already_screen, signed_lines, page.POPUP_NONE)
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "今日已打卡且下期已报名")
        # 没有点签到、没有点投币
        self.assertEqual(device.clicks, [])

    def test_entry_done_without_signup_next_skips_enter(self):
        task = CoinSplitTask(signup_next=False)
        device = FakeDevice()
        ctx = make_ctx(device, make_screen(),
                       FakeCenter([make_entry(button="明天再来", desc="打卡成功，明天记得来瓜分金币")]))
        can = task.can_start(ctx)
        self.assertEqual(can.status, TaskStatus.DONE)
        self.assertEqual(can.code, "done.already_done")
        self.assertTrue(task.start(ctx))
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(device.clicks, [])

    def test_entry_button_variants_all_enter(self):
        """122 实测入口按钮为「去打卡」（描述：完成打卡明天可瓜分），也应点标题进入。"""
        for button, desc in [("去打卡", "10:25:31 完成打卡明天可瓜分"),
                             ("去瓜分", "11:20:21 | 快来瓜分大额金币"),
                             ("去报名", "完成挑战瓜分金币")]:
            task = CoinSplitTask()
            device = FakeDevice()
            ctx = make_ctx(device, make_screen(),
                           FakeCenter([make_entry(button=button, desc=desc)]))
            self.assertTrue(task.start(ctx))
            self.assertEqual(device.clicks, [(165, 2043, 328, 2102)])

    def test_choose_tier_highest_even_if_low_default(self):
        """默认选中最低档 2000 时，必须点选最高档 200000 再点立即投币。"""
        task = CoinSplitTask(require_balance_enough=True)
        image = Image.new("RGB", (1080, 2340), (255, 255, 255))
        # 先给 2000 涂粉红（默认低档被选中）
        for x in range(154, 267, 3):
            for y in range(1516, 1558):
                img_put = image.putpixel
                img_put((x, y), (225, 60, 110))
        device = FakeDevice(image)
        # 记录点击坐标：在 200000 区域点击后把 200000 涂粉红（模拟选中切换）
        orig_click = device.click_bounds

        def on_click(bounds):
            orig_click(bounds)
            cx = (bounds[0] + bounds[2]) // 2
            cy = (bounds[1] + bounds[3]) // 2
            if 800 < cx < 1000 and 1660 < cy < 1750:
                # 模拟选中切换到 200000：把 2000 涂白、200000 涂粉红
                for x in range(140, 280):
                    for y in range(1505, 1570):
                        image.putpixel((x, y), (255, 255, 255))
                for x in range(818, 990, 3):
                    for y in range(1680, 1725):
                        image.putpixel((x, y), (225, 60, 110))
            if 420 < cx < 660 and 1950 < cy < 2030:
                # 点击立即投币后浮层关闭，回到已报名主页（出现已投入200000）
                task._ocr_frames.append((make_screen(SIGNED_XML), [
                    line("瓜分百亿金币", 114, 153, 966, 240),
                    line("已投入200000", 483, 918, 701, 952),
                    line("1225期已打卡", 231, 1415, 520, 1458),
                    line("3步立赚金币", 88, 1813, 392, 1860),
                ], page.POPUP_NONE))

        device.click_bounds = on_click
        ctx = make_ctx(device, make_screen(SIGNED_XML))
        task._ocr_frames = [
            (make_screen(SIGNED_XML), tier_lines(), page.POPUP_SIGNUP_TIERS),
            (make_screen(SIGNED_XML), tier_lines(), page.POPUP_SIGNUP_TIERS),  # 选档后复查
        ]
        orig_snapshot_ocr = task._snapshot_ocr
        task._snapshot_ocr = lambda c: (
            task._ocr_frames.pop(0) if task._ocr_frames else (
                make_screen(SIGNED_XML), [], page.POPUP_NONE))

        ret = task._choose_and_submit_tier(ctx)
        self.assertIsInstance(ret, dict)
        self.assertEqual(ret.get("signed_amount"), 200000)
        # 第一次点击应落在最高档 200000 附近，最后一次是「立即投币」
        self.assertTrue(any(
            800 < (b[0] + b[2]) / 2 < 1000 and 1660 < (b[1] + b[3]) / 2 < 1750
            for b in device.clicks), f"未点击最高档: {device.clicks}")
        submit_clicks = [b for b in device.clicks
                         if 420 < (b[0] + b[2]) / 2 < 660 and 1950 < (b[1] + b[3]) / 2 < 2030]
        self.assertEqual(len(submit_clicks), 1)

    def test_balance_insufficient_never_submits(self):
        task = CoinSplitTask(require_balance_enough=True)
        device = FakeDevice()
        ctx = make_ctx(device, make_screen(SIGNED_XML))
        modal = (make_screen(SIGNED_XML), tier_lines(balance=50000), page.POPUP_SIGNUP_TIERS)
        closed = (make_screen(SIGNED_XML), [], page.POPUP_NONE)
        seq = [modal, closed]
        task._snapshot_ocr = lambda c: seq.pop(0) if seq else closed

        ret = task._choose_and_submit_tier(ctx)
        self.assertIsNotNone(ret)
        self.assertEqual(ret.status, TaskStatus.LIMIT)
        self.assertEqual(ret.evidence.get("skip_reason"), "balance_insufficient")
        # 不能有点击「立即投币」(y~1990) 的记录
        for b in device.clicks:
            self.assertFalse(b[1] > 1900 and b[3] < 2100, f"误点立即投币: {b}")

    def test_min_bet_coins_default_200k_skips_lower_top_tier(self):
        """默认下限 20 万：页面最高只有 140600 时绝不降级投 140600。"""
        task = CoinSplitTask()
        self.assertEqual(task.min_bet_coins, 200000)
        device = FakeDevice()
        ctx = make_ctx(device, make_screen(SIGNED_XML))
        low_tiers = tier_lines(amounts=(2000, 10000, 21800, 30000, 61400, 140600))
        modal = (make_screen(SIGNED_XML), low_tiers, page.POPUP_SIGNUP_TIERS)
        closed = (make_screen(SIGNED_XML), [], page.POPUP_NONE)
        seq = [modal, closed]
        task._snapshot_ocr = lambda c: seq.pop(0) if seq else closed

        ret = task._choose_and_submit_tier(ctx)
        self.assertEqual(ret.status, TaskStatus.LIMIT)
        self.assertEqual(ret.evidence.get("skip_reason"), "bet_bounds_unmatched")
        for b in device.clicks:
            self.assertFalse(b[1] > 1900 and b[3] < 2100, f"误点立即投币: {b}")

    def test_min_bet_coins_zero_allows_highest_available(self):
        """下限设为 0 时，最高档不足 20 万也按最高档投。"""
        task = CoinSplitTask(min_bet_coins=0)
        self.assertEqual(task.min_bet_coins, 0)
        image = Image.new("RGB", (1080, 2340), (255, 255, 255))
        # 最高档为 140600（tier_lines 第 6 项默认在右下 x=800,y=1516+169）
        for x in range(795, 945, 3):
            for y in range(1680, 1725):
                for dx in range(2):
                    image.putpixel((x + dx, y), (225, 60, 110))
        device = FakeDevice(image)
        ctx = make_ctx(device, make_screen(SIGNED_XML))
        fixed = tier_lines(amounts=(2000, 10000, 21800, 30000, 61400, 140600))
        modal_screen = make_screen(SIGNED_XML)
        modal = (modal_screen, fixed, page.POPUP_SIGNUP_TIERS)
        after_screen = make_screen(SIGNED_XML)
        after_lines = [line("瓜分百亿金币", 223, 264, 821, 372),
                       line("已投入140600", 483, 918, 701, 952)]
        seq = [modal, (after_screen, after_lines, page.POPUP_NONE), (after_screen, after_lines, page.POPUP_NONE)]
        task._snapshot_ocr = lambda c: seq.pop(0) if seq else (after_screen, after_lines, page.POPUP_NONE)

        ret = task._choose_and_submit_tier(ctx)
        self.assertIsInstance(ret, dict)
        self.assertEqual(ret.get("signed_amount"), 140600)

    def test_bottom_scrolled_page_scrolls_top_and_finds_signup(self):
        """122 复现场景：里程碑不存在时不得乱滑；签到后从底部回到顶部找「报名下期」。"""
        top_xml = f"""<?xml version='1.0' encoding='UTF-8'?>
<hierarchy><node text="瓜分百亿金币" package="{PKG}" bounds="[114,153][966,240]" />
<node text="3步立赚金币" package="{PKG}" bounds="[88,1813][392,1860]" />
<node text="1225期已打卡 明天一定来瓜分" clickable="true" class="android.widget.Button" package="{PKG}" bounds="[150,1392][600,1557]" />
<node text="报名下期 1226期 投币报名天天拿钱" clickable="true" class="android.widget.Button" package="{PKG}" bounds="[627,1392][924,1557]" />
<node text="打卡任务" package="{PKG}" bounds="[264,2148][444,2202]" />
<node text="明日瓜分" clickable="true" class="android.widget.Button" package="{PKG}" bounds="[738,2151][957,2259]" />
</hierarchy>"""
        # 底部滚动后 XML 只有下方的「已报名」STEP 标签，顶部按钮不在 DOM 里
        bottom_xml = f"""<?xml version='1.0' encoding='UTF-8'?>
<hierarchy><node text="瓜分百亿金币" package="{PKG}" bounds="[408,169][672,214]" />
<node text="3步立赚金币" package="{PKG}" bounds="[88,261][392,313]" />
<node text="已报名" package="{PKG}" bounds="[198,390][300,432]" />
<node text="打卡任务" package="{PKG}" bounds="[264,600][444,654]" />
<node text="明日瓜分" clickable="true" class="android.widget.Button" package="{PKG}" bounds="[738,603][957,711]" />
<node text="我的收益" package="{PKG}" bounds="[80,1900][400,1960]" />
</hierarchy>"""
        top_screen = make_screen(top_xml)
        bottom_screen = make_screen(bottom_xml)
        task = CoinSplitTask(signup_next=True, handle_milestones=True)
        self.assertFalse(task._at_top_controls(bottom_screen))
        self.assertFalse(task._is_next_period_already_signed_up(bottom_screen))
        self.assertTrue(task._at_top_controls(top_screen))

        device = FakeDevice()
        ctx = make_ctx(device, bottom_screen)
        state = {"at_top": False}

        def fake_snap():
            return top_screen if state["at_top"] else bottom_screen

        ctx.nav.snapshot = fake_snap
        orig_swipe = device.swipe

        def on_swipe(x1, y1, x2, y2, d=0.35):
            orig_swipe(x1, y1, x2, y2, d)
            if y2 > y1:  # 下拉手势
                state["at_top"] = True

        device.swipe = on_swipe
        # 里程碑处理不应滑动（XML 无「累计参与额外得金币」），随后报名流程先回滚到顶并点到「报名下期」
        task._claim_milestones(ctx)
        self.assertEqual(device.swipes, [], "没有里程碑卡片时不应滚动页面")

        clicked = []

        def record_click(bounds):
            clicked.append(bounds)
            if bounds[0] >= 600:  # 点了报名下期，模拟弹出档位浮层
                state["modal"] = True
        device.click_bounds = record_click

        # 模拟 _choose_and_submit_tier 走真实签名校验不重复关键字即可
        task._wait_signup_modal = lambda c: True
        captured = {}

        def fake_choose(c):
            # 验证不会与外层 run() 的 signup_next 冲突
            return {"signed_amount": 200000, "signup_next": True, "already_signed_up": False}

        task._choose_and_submit_tier = fake_choose
        task._snapshot_ocr = lambda c: (top_screen, [], page.POPUP_NONE)
        # 跑 run() 检查 kwarg 合并不抛 TypeError
        task._wait_coin_page = lambda c, t: True
        task._clear_known_popups = lambda c, max_rounds=3: True
        res = task.run(ctx)
        self.assertEqual(res.status, TaskStatus.DONE)
        self.assertTrue(res.evidence.get("signup_next"))
        # 点到了顶部的「报名下期」按钮 bounds
        self.assertIn((627, 1392, 924, 1557), clicked)

    def test_submit_unconfirmed_never_retries(self):
        task = CoinSplitTask()
        # 余额充足、默认选中最高档（涂粉红 200000）
        image = Image.new("RGB", (1080, 2340), (255, 255, 255))
        for x in range(818, 990, 3):
            for y in range(1680, 1725):
                for dx in range(2):
                    image.putpixel((x + dx, y), (225, 60, 110))
        device = FakeDevice(image)
        ctx = make_ctx(device, make_screen(SIGNED_XML))
        modal = (make_screen(SIGNED_XML), tier_lines(), page.POPUP_SIGNUP_TIERS)
        task._snapshot_ocr = lambda c: modal
        # 缩短轮询超时以加快测试
        with patch("coinpilot.apps.kuaishou.tasks.coin_split.config.COIN_SPLIT_SIGNUP_POLL_TIMEOUT", 1.0), \
                patch("time.sleep", return_value=None):
            ret = task._choose_and_submit_tier(ctx)
        self.assertEqual(ret.status, TaskStatus.FAILED)
        self.assertTrue(ret.evidence.get("submit_unconfirmed"))
        submit_clicks = [b for b in device.clicks
                         if 420 < (b[0] + b[2]) / 2 < 660 and 1950 < (b[1] + b[3]) / 2 < 2030]
        self.assertEqual(len(submit_clicks), 1, f"投币按钮不能点第二次: {submit_clicks}")


if __name__ == "__main__":
    unittest.main()
