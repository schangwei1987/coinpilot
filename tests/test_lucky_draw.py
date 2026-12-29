# -*- coding: utf-8 -*-
"""天天抽大奖：配置解析、页面解析与阶段状态机测试。"""
import unittest

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules import build_modules
from coinpilot.apps.kuaishou.modules.friends import (
    ChatHitRow, ChatRecordRow, ShareRow, find_chat_card, parse_chat_hit_rows,
    parse_chat_record_rows, parse_share_rows)
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.modules.lucky_draw import (
    LuckyDrawModule, find_draw_popup_claim, find_share_button,
    is_lucky_draw_page, parse_state)
from coinpilot.apps.kuaishou.tasks.lucky_draw import (
    LuckyDrawTask, parse_targets_config, resolve_targets_for_device)
from coinpilot.runtime.recognizer import Recognizer
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import TaskFailedError, TaskStatus, TaskUnavailableError

PKG = "com.kuaishou.nebula"
HOME_ACT = "com.yxcorp.gifshow.HomeActivity"
SEARCH_ACT = "com.yxcorp.gifshow.message.search.MessageSearchActivity"
CHAT_SEARCH_ACT = "com.kwai.kds.krn.api.page.KwaiRnActivity"
CHAT_ACT = "com.yxcorp.gifshow.message.imchat.acivity.IMChatActivity"
SHARE_ACT = "com.yxcorp.gifshow.message.imshare.activity.IMSharePanelActivity"
WEB_ACT = "com.yxcorp.gifshow.webview.KwaiYodaWebViewActivity"


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def make_screen(*nodes, activity=HOME_ACT, pkg=PKG):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(pkg, activity, xml, parse_nodes(xml))


def friends_screen():
    return make_screen(
        node("", rid=config.LUCKY_DRAW_FRIENDS_SEARCH_RID, clickable=True,
             bounds="[930,123][1050,243]"),
        node("朋友", clickable=True, bounds="[216,2178][432,2310]"),
        node("去赚钱", clickable=True, bounds="[648,2178][864,2310]"),
    )


def message_search_screen():
    return make_screen(
        node("", clickable=True, bounds="[0,0][1080,2310]"),
        node("抽大奖", cls="android.widget.EditText", clickable=True,
             bounds="[153,153][801,273]"),
        node("聊天记录", bounds="[57,361][1080,426]"),
        node("", clickable=True, bounds="[0,441][1080,657]"),
        node("兔子201", bounds="[261,485][441,550]"),
        node("5条相关聊天记录", bounds="[261,559][579,616]"),
        activity=SEARCH_ACT,
    )


def chat_search_screen():
    return make_screen(
        node("", clickable=True, bounds="[0,0][1080,2310]"),
        node("兔子201", bounds="[246,197][423,254]"),
        node("抽大奖", clickable=True, bounds="[423,183][774,267]"),
        node("聊天记录", bounds="[57,595][1023,660]"),
        node("", clickable=True, bounds="[0,675][1080,891]"),
        node("兔子202", bounds="[267,714][894,779]"),
        node("15:42", bounds="[930,725][1023,779]"),
        node("[链接] 开学季", bounds="[267,788][516,839]"),
        node("抽大奖", bounds="[516,788][642,839]"),
        node("", clickable=True, bounds="[0,891][1080,1107]"),
        node("兔子201", bounds="[267,930][915,995]"),
        node("昨天", bounds="[951,941][1023,995]"),
        node("[链接] 开学季", bounds="[267,1004][516,1055]"),
        node("抽大奖", bounds="[516,1004][642,1055]"),
        activity=CHAT_SEARCH_ACT,
    )


def im_chat_screen(card_title="开学季抽大奖"):
    return make_screen(
        node("兔子201", bounds="[252,131][435,188]"),
        node("昨天 21:31", rid=config.LUCKY_DRAW_CHAT_TIME_RID,
             bounds="[452,914][627,963]"),
        node("", rid=config.LUCKY_DRAW_CHAT_CARD_RID, clickable=True,
             bounds="[180,1017][892,1257]"),
        node(card_title, rid=config.LUCKY_DRAW_CHAT_CARD_TITLE_RID,
             bounds="[408,1055][868,1112]"),
        node("100%中奖，iPhone、黑神话电脑等你来抽",
             bounds="[408,1124][868,1220]"),
        node("15:42", rid=config.LUCKY_DRAW_CHAT_TIME_RID,
             bounds="[493,1605][586,1654]"),
        node("", rid=config.LUCKY_DRAW_CHAT_CARD_RID, clickable=True,
             bounds="[188,1708][900,1948]"),
        node(card_title, rid=config.LUCKY_DRAW_CHAT_CARD_TITLE_RID,
             bounds="[416,1746][876,1803]"),
        node("100%中奖，iPhone、黑神话电脑等你来抽",
             bounds="[416,1815][876,1911]"),
        activity=CHAT_ACT,
    )


def share_panel_screen(button_text="分享"):
    return make_screen(
        node("", rid=config.LUCKY_DRAW_SHARE_SEARCH_AREA_RID, clickable=True,
             bounds="[57,213][1023,309]"),
        node("兔子201", rid=config.LUCKY_DRAW_SHARE_ITEM_NAME_RID,
             bounds="[213,356][390,421]"),
        node(button_text, rid=config.LUCKY_DRAW_SHARE_ITEM_BUTTON_RID,
             clickable=True, bounds="[819,369][1023,465]"),
        node("风神 （梦初电竞）", rid=config.LUCKY_DRAW_SHARE_ITEM_NAME_RID,
             bounds="[213,548][610,613]"),
        node("分享", rid=config.LUCKY_DRAW_SHARE_ITEM_BUTTON_RID,
             clickable=True, bounds="[819,561][1023,657]"),
        activity=SHARE_ACT,
    )


def lucky_screen(center_text="抽奖800金币/次"):
    return make_screen(
        node("转盘抽大奖", bounds="[0,0][1080,2310]"),
        node("天天抽大奖", bounds="[306,144][774,237]"),
        node("我的金币:21412", bounds="[345,504][735,576]"),
        node(center_text, clickable=True, bounds="[363,906][717,1323]"),
        node("", clickable=True, bounds="[102,1626][978,1944]"),
        activity=WEB_ACT,
    )


class TargetConfigTest(unittest.TestCase):
    def test_parse_and_resolve(self):
        mapping = parse_targets_config(
            "43.122=兔子201;43.1=兔子202,兔子203")
        self.assertEqual(mapping["43.122"], ["兔子201"])
        self.assertEqual(mapping["43.1"], ["兔子202", "兔子203"])
        self.assertEqual(
            resolve_targets_for_device("192.168.43.122:5555", mapping),
            ["兔子201"])
        self.assertEqual(
            resolve_targets_for_device("192.168.43.1:5555", mapping),
            ["兔子202", "兔子203"])
        # 点号边界：43.1 不能匹配 192.168.43.122
        with self.assertRaises(ValueError):
            resolve_targets_for_device("192.168.43.122:5555",
                                       {"43.1": ["x"]})

    def test_invalid_and_missing(self):
        with self.assertRaises(ValueError):
            parse_targets_config("")
        with self.assertRaises(ValueError):
            parse_targets_config("43.122")
        with self.assertRaises(ValueError):
            parse_targets_config("=兔子201")
        with self.assertRaises(ValueError):
            resolve_targets_for_device("192.168.43.99:5555",
                                       {"43.122": ["兔子201"]})
        with self.assertRaises(ValueError):
            resolve_targets_for_device(
                "192.168.43.122:5555",
                {"43.122": ["a"], "122": ["b"]})


class FriendsParsingTest(unittest.TestCase):
    def test_chat_record_rows(self):
        rows = parse_chat_record_rows(message_search_screen())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].name, "兔子201")
        self.assertEqual(rows[0].count, 5)

    def test_chat_hit_rows_today_filter(self):
        rows = parse_chat_hit_rows(chat_search_screen())
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].sender, "兔子202")
        self.assertEqual(rows[0].time_text, "15:42")
        self.assertTrue(rows[0].is_today)
        self.assertEqual(rows[1].sender, "兔子201")
        self.assertFalse(rows[1].is_today)
        self.assertIn("抽大奖", rows[0].message)

    def test_find_chat_card_uses_today_time(self):
        screen = im_chat_screen()
        card = find_chat_card(screen, "抽大奖", time_text="15:42")
        self.assertIsNotNone(card)
        self.assertEqual(card.bounds, (188, 1708, 900, 1948))
        # 没有时间提示时退回可见区域最上方卡片
        card2 = find_chat_card(screen, "抽大奖")
        self.assertEqual(card2.bounds, (180, 1017, 892, 1257))

    def test_share_rows(self):
        rows = parse_share_rows(share_panel_screen())
        self.assertEqual([r.name for r in rows], ["兔子201", "风神 （梦初电竞）"])
        self.assertEqual(rows[0].button_text, "分享")


class LuckyPageParsingTest(unittest.TestCase):
    def test_state_cost_and_chances(self):
        cost = parse_state(lucky_screen("抽奖800金币/次"))
        self.assertEqual((cost.kind, cost.value), ("cost", 800))
        chances = parse_state(lucky_screen("抽奖可抽1次"))
        self.assertEqual((chances.kind, chances.value), ("chances", 1))
        unknown = parse_state(lucky_screen("加载中"))
        self.assertEqual(unknown.kind, "unknown")

    def test_share_button_and_popup_claim(self):
        screen = lucky_screen()
        button = find_share_button(screen)
        self.assertIsNotNone(button)
        self.assertEqual(button.bounds, (102, 1626, 978, 1944))
        popup = make_screen(
            node("恭喜你", bounds="[0,591][1080,684]"),
            node("抽中神秘大奖", bounds="[0,696][1080,789]"),
            node("+1088", bounds="[438,1368][642,1455]"),
            node("开心收下", clickable=True, bounds="[264,1557][816,1749]"),
            activity=WEB_ACT,
        )
        claim = find_draw_popup_claim(popup)
        self.assertIsNotNone(claim)
        self.assertEqual(claim.text, "开心收下")

    def test_page_and_module_detection(self):
        screen = lucky_screen()
        self.assertTrue(is_lucky_draw_page(screen))
        match = LuckyDrawModule().detect(screen)
        self.assertIsNotNone(match)
        self.assertIs(match.module, ModuleId.LUCKY_DRAW)

    def test_recognizer_picks_new_modules(self):
        rec = Recognizer(device=None, modules=build_modules(),
                         overlay_detector=lambda s: set(),
                         unknown_module=ModuleId.OTHER)
        self.assertIs(rec.identify_screen(friends_screen()).module,
                      ModuleId.FRIENDS)
        self.assertIs(rec.identify_screen(message_search_screen()).module,
                      ModuleId.MESSAGE_SEARCH)
        self.assertIs(rec.identify_screen(chat_search_screen()).module,
                      ModuleId.CHAT_SEARCH)
        self.assertIs(rec.identify_screen(im_chat_screen()).module,
                      ModuleId.IM_CHAT)
        self.assertIs(rec.identify_screen(share_panel_screen()).module,
                      ModuleId.IM_SHARE)
        self.assertIs(rec.identify_screen(lucky_screen()).module,
                      ModuleId.LUCKY_DRAW)


class FakeDayState:
    def __init__(self):
        self.data = {}

    def get(self, task, key, default=None):
        return self.data.get(task, {}).get(key, default)

    def update(self, task, **values):
        self.data.setdefault(task, {}).update(values)
        return dict(self.data[task])


class FakeCenter:
    def __init__(self, in_center=True):
        self.in_center = in_center

    def is_task_center(self):
        return self.in_center

    def ensure(self):
        return True


class FakeFriends:
    def __init__(self, record=True, today_hit=True, share_result="shared",
                 open_page=True):
        self.record = record
        self.today_hit = today_hit
        self.share_result = share_result
        self.open_page = open_page
        self.assisted_calls = []
        self.share_calls = []
        self.record_rows = ([ChatRecordRow("兔子201", 5, (0, 441, 1080, 657))]
                            if record else [])
        self.hit_rows = ([ChatHitRow("兔子201", "15:42",
                                     "[链接] 开学季 抽大奖",
                                     (0, 675, 1080, 891), True)]
                         if today_hit else [])

    def ensure_friends_tab(self):
        return True

    def open_message_search(self):
        return True

    def search_chat_records(self, keyword):
        return None

    def is_message_search(self):
        return True

    def back_to_message_search(self):
        return True

    def chat_record_rows(self, screen=None):
        return list(self.record_rows)

    def open_chat_record(self, row):
        return None

    def chat_hit_rows(self, screen=None):
        return list(self.hit_rows)

    def open_chat_hit(self, row):
        return None

    def click_chat_card(self, keyword, time_text=""):
        self.assisted_calls.append((keyword, time_text))
        return True

    def open_lucky_draw_page(self, keyword):
        return self.open_page

    def refresh_lucky_draw(self, keyword):
        if getattr(self, "draw", None) is not None:
            self.draw.after_refresh()
        return True

    def open_share_sheet(self):
        return True

    def tap_private_message(self):
        return True

    def share_to_friend(self, name):
        self.share_calls.append(name)
        if self.share_result == "shared" and getattr(self, "draw", None):
            self.draw.after_refresh()
        return self.share_result

    def clear_share_search(self):
        return None

    def close_share_panel(self):
        return True


class FakeDraw:
    def __init__(self, initial="cost", chances_after_refresh=1):
        self.mode = initial
        self.chances = (chances_after_refresh if initial == "chances" else 0)
        self.chances_after_refresh = chances_after_refresh
        self.draw_clicks = 0
        self.claim_clicks = 0
        self.popup_pending = False

    def is_visible(self):
        return True

    def wait_state(self, timeout=None):
        from coinpilot.apps.kuaishou.modules.lucky_draw import LuckyDrawState
        if self.mode == "chances" and self.chances > 0:
            return LuckyDrawState("chances", self.chances, None,
                                  f"抽奖可抽{self.chances}次")
        if self.mode == "cost":
            return LuckyDrawState("cost", 800, None, "抽奖800金币/次")
        return LuckyDrawState("unknown", 0, None, "")

    def after_refresh(self):
        if self.chances_after_refresh > 0:
            self.mode = "chances"
            self.chances = self.chances_after_refresh

    def click_draw(self):
        if self.mode != "chances" or self.chances <= 0:
            raise AssertionError("付费状态被点击")
        self.draw_clicks += 1
        self.popup_pending = True
        return True

    def wait_draw_popup(self, timeout=None):
        return object() if self.popup_pending else None

    def claim_draw_result(self, screen=None):
        self.claim_clicks += 1
        self.popup_pending = False
        self.chances -= 1
        if self.chances <= 0:
            self.mode = "cost"
        return True


class FakeNav:
    def __init__(self, friends, draw):
        self.friends = friends
        self.draw = draw
        friends.draw = draw

    def view(self, module_id):
        if module_id is ModuleId.FRIENDS:
            return self.friends
        if module_id is ModuleId.LUCKY_DRAW:
            return self.draw
        raise KeyError(module_id)

    def snapshot(self):
        return lucky_screen()


class FakeDevice:
    serial = "192.168.43.122:5555"


class FakeCtx:
    def __init__(self, friends, draw, day_state=None):
        self.device = FakeDevice()
        self.center = FakeCenter()
        self.nav = FakeNav(friends, draw)
        self.day_state = day_state if day_state is not None else FakeDayState()


class LuckyDrawTaskTest(unittest.TestCase):
    def make_task(self, targets="43.122=兔子201"):
        return LuckyDrawTask(targets=targets, max_assist_passes=2)

    def test_run_full_flow_done(self):
        friends = FakeFriends()
        draw = FakeDraw(initial="cost", chances_after_refresh=1)
        ctx = FakeCtx(friends, draw)
        result = self.make_task().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(friends.assisted_calls,
                         [("抽大奖", "15:42")])
        self.assertEqual(friends.share_calls, ["兔子201"])
        self.assertEqual(draw.draw_clicks, 1)
        self.assertEqual(draw.claim_clicks, 1)
        self.assertEqual(ctx.day_state.get("lucky-draw", "assisted"),
                         ["兔子201"])
        self.assertEqual(ctx.day_state.get("lucky-draw", "shared"),
                         ["兔子201"])
        self.assertEqual(ctx.day_state.get("lucky-draw", "drawn"), 1)

    def test_run_no_chances_returns_limit(self):
        friends = FakeFriends()
        draw = FakeDraw(initial="cost", chances_after_refresh=0)
        ctx = FakeCtx(friends, draw)
        result = self.make_task().run(ctx)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.incomplete")
        self.assertEqual(draw.draw_clicks, 0)
        self.assertEqual(friends.share_calls, ["兔子201"])

    def test_run_skips_assist_without_today_hit(self):
        friends = FakeFriends(today_hit=False)
        draw = FakeDraw(initial="chances", chances_after_refresh=1)
        ctx = FakeCtx(friends, draw)
        result = self.make_task().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(friends.assisted_calls, [])
        self.assertEqual(friends.share_calls, [])
        self.assertEqual(draw.draw_clicks, 1)

    def test_run_already_done(self):
        friends = FakeFriends()
        draw = FakeDraw(initial="cost")
        day_state = FakeDayState()
        day_state.data["lucky-draw"] = {"drawn": 1}
        ctx = FakeCtx(friends, draw, day_state)
        result = self.make_task().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(friends.assisted_calls, [])

    def test_run_invalid_config_fails(self):
        friends = FakeFriends()
        draw = FakeDraw(initial="cost")
        ctx = FakeCtx(friends, draw)
        with self.assertRaises(TaskFailedError):
            self.make_task(targets="").run(ctx)
        with self.assertRaises(TaskFailedError):
            self.make_task(targets="43.999=兔子201").run(ctx)

    def test_run_missing_entry_unavailable(self):
        friends = FakeFriends(open_page=False)
        draw = FakeDraw(initial="cost", chances_after_refresh=0)
        draw.is_visible = lambda: False
        ctx = FakeCtx(friends, draw)
        with self.assertRaises(TaskUnavailableError):
            self.make_task().run(ctx)

    def test_is_done(self):
        task = self.make_task()
        day_state = FakeDayState()
        ctx = FakeCtx(FakeFriends(), FakeDraw(), day_state)
        self.assertFalse(task.is_done(ctx))
        day_state.data["lucky-draw"] = {"drawn": 1}
        self.assertTrue(task.is_done(ctx))


if __name__ == "__main__":
    unittest.main()
