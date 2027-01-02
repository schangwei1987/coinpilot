# -*- coding: utf-8 -*-
"""Screen 解析与查询的纯函数测试（不需要设备）。"""
import unittest
from xml.etree import ElementTree as ET

from coinpilot.screen import Node, Screen, parse_bounds, parse_nodes

XML = """<hierarchy rotation="0">
<node index="0" text="" resource-id="" class="android.widget.FrameLayout"
      package="com.kuaishou.nebula" content-desc="" clickable="false"
      bounds="[0,0][1080,2310]">
  <node index="1" text="日常任务" resource-id="" class="android.widget.TextView"
        content-desc="" clickable="false" bounds="[165,1338][435,1404]"/>
  <node index="2" text="领福利" resource-id="com.kuaishou.nebula:id/claim"
        class="android.widget.Button" content-desc="" clickable="true"
        bounds="[849,1353][1041,1452]"/>
  <node index="3" text="" resource-id="" class="android.widget.Image"
        content-desc="tk_uge_red_packet" clickable="true"
        bounds="[60,459][210,609]"/>
  <node index="4" text="" resource-id="com.kuaishou.nebula:id/editor"
        class="android.widget.EditText" content-desc="评论框" clickable="false"
        bounds="[33,869][1047,1043]"/>
</node>
</hierarchy>"""


class ScreenParseTest(unittest.TestCase):
    def test_parse_bounds(self):
        self.assertEqual(parse_bounds("[60,459][210,609]"), (60, 459, 210, 609))
        self.assertIsNone(parse_bounds("bad"))

    def test_parse_nodes(self):
        nodes = parse_nodes(XML)
        self.assertEqual(len(nodes), 5)
        claim = [n for n in nodes if n.text == "领福利"][0]
        self.assertTrue(claim.clickable)
        self.assertEqual(claim.rid, "com.kuaishou.nebula:id/claim")
        self.assertEqual(claim.bounds, (849, 1353, 1041, 1452))
        self.assertGreater(claim.area, 0)

    def test_queries(self):
        screen = Screen("com.kuaishou.nebula", "HomeActivity", XML, parse_nodes(XML))
        self.assertIsNotNone(screen.find_text("日常任务"))
        self.assertIsNotNone(screen.find_text("日常", exact=False))
        self.assertIsNone(screen.find_text("日常"))
        self.assertIsNotNone(screen.find_rid("com.kuaishou.nebula:id/editor"))
        self.assertIsNotNone(screen.find_desc("tk_uge_red_packet"))
        self.assertTrue(screen.contains_text("日常任务", "领福利"))

    def test_desc_prefix_clickable_filter(self):
        screen = Screen("com.kuaishou.nebula", "HomeActivity", XML, parse_nodes(XML))
        # 评论框的 desc 匹配前缀，但不可点击
        self.assertIsNone(screen.find_desc_prefix("评论框", clickable=True))
        self.assertIsNotNone(screen.find_desc_prefix("评论框", clickable=False))

    def test_clickable_descs_min_x(self):
        screen = Screen("com.kuaishou.nebula", "HomeActivity", XML, parse_nodes(XML))
        descs = screen.find_clickable_descs(min_x=800)
        self.assertNotIn("tk_uge_red_packet", descs)
        self.assertEqual(descs, {})

    def test_joined_text(self):
        screen = Screen("com.kuaishou.nebula", "HomeActivity", XML, parse_nodes(XML))
        self.assertIn("日常任务领福利", screen.joined_text())

    def test_node_label(self):
        n = Node(text="评论", desc="打开评论")
        self.assertEqual(n.label, "打开评论 评论")

    def test_ignores_system_ui_nodes_in_queries_and_text(self):
        # 状态栏/导航栏节点（com.android.systemui）不属于当前应用页面，
        # 其通知文案不能命中业务锚点。
        xml = """<hierarchy rotation="0">
<node index="0" text="" resource-id="" class="android.widget.FrameLayout"
      package="com.kuaishou.nebula" content-desc="" clickable="false"
      bounds="[0,0][1080,2310]">
  <node index="1" text="" resource-id="com.android.systemui:id/status_bar_container"
        class="android.widget.FrameLayout" package="com.android.systemui"
        content-desc="" clickable="false" bounds="[0,0][1080,117]">
    <node index="0" text="" resource-id="" class="android.widget.ImageView"
          package="com.android.systemui"
          content-desc="云空间通知：【任务中心】您有免费云空间待领取"
          clickable="false" bounds="[448,21][487,108]"/>
  </node>
  <node index="2" text="最近阅读" resource-id="" class="android.widget.TextView"
        content-desc="" clickable="false" bounds="[57,1023][273,1096]"/>
</node>
</hierarchy>"""
        screen = Screen("com.kuaishou.nebula", "NovelHomeActivity",
                        xml, parse_nodes(xml))
        self.assertEqual([n.text for n in screen.nodes if n.text], ["最近阅读"])
        self.assertFalse(screen.contains_text("任务中心"))
        self.assertFalse(screen.contains_text("云空间通知"))
        self.assertTrue(screen.contains_text("最近阅读"))
        self.assertIsNone(screen.find_desc("云空间通知：【任务中心】您有免费云空间待领取"))
        # 过滤后 XML 仍需结构完整、可被弹窗守卫解析（不能留下孤立 </node>）
        root = ET.fromstring(screen.xml)
        self.assertEqual(root.tag, "hierarchy")
        self.assertNotIn("systemui", screen.xml)

    def test_filtering_keeps_wellformed_xml_with_nested_foreign_nodes(self):
        xml = """<hierarchy rotation="0">
<node index="0" class="android.widget.FrameLayout"
      package="com.vivo.upslide" bounds="[0,0][1080,2408]">
  <node index="0" class="android.widget.FrameLayout"
        package="com.vivo.upslide" bounds="[0,0][1080,114]"/>
</node>
<node index="1" class="android.widget.FrameLayout"
      package="com.kuaishou.nebula" bounds="[0,0][1080,2408]">
  <node index="0" class="android.widget.TextView" text="任务中心"
        package="com.kuaishou.nebula" bounds="[0,114][1080,231]"/>
  <node index="1" class="android.widget.FrameLayout"
        package="com.android.systemui" bounds="[0,0][1080,114]">
    <node index="0" class="android.widget.ImageView"
          package="com.android.systemui" bounds="[448,21][487,108]"/>
  </node>
</node>
</hierarchy>"""
        screen = Screen("com.kuaishou.nebula", "HomeActivity",
                        xml, parse_nodes(xml))
        root = ET.fromstring(screen.xml)
        classes = [n.attrib.get("class") for n in root.iter("node")]
        self.assertEqual(classes, ["android.widget.FrameLayout",
                                   "android.widget.TextView"])
        self.assertTrue(screen.contains_text("任务中心"))
        self.assertNotIn("systemui", screen.xml)
        self.assertNotIn("vivo", screen.xml)


if __name__ == "__main__":
    unittest.main()
