# -*- coding: utf-8 -*-
"""投币瓜分百亿金币 H5 活动页识别（XML 主页面 + OCR 弹窗）。

页面形态（43.1 / JER-AN20 1080x2340 实测）：

1. 无弹窗时页面主体在无障碍树里完整可读：
   - 主按钮 ``Button`` 文案以「立即打卡」开头，或已打卡后变为双按钮
     「1225期已打卡 …」+「报名下期 1226期 …」；
   - 下方「打卡任务」行右侧按钮文案「去签到」→ 已打卡后变「明日瓜分」。
2. 三类弹窗（收益弹窗、打卡成功弹窗、报名下期档位浮层）完全不进入
   无障碍树，必须靠 OCR 文本与像素特征定位，不能靠 XML clickable 判断，
   也不能固定坐标盲点。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .. import spec as config
from ....screen import Node, Screen

# 弹窗分类
POPUP_NONE = ""
POPUP_REWARD = "reward"                # 上一期瓜分收益弹窗（开心收下）
POPUP_SIGNIN_DONE = "signin_done"      # 打卡任务完成弹窗（我知道了）
POPUP_SIGNUP_TIERS = "signup_tiers"    # 报名下期档位浮层（立即投币）
POPUP_UNKNOWN = "unknown"

_AMOUNT_RE = re.compile(r"^\d{3,7}$")


def compact(text: str) -> str:
    return "".join((text or "").split())


@dataclass(frozen=True)
class TierOption:
    """报名下期浮层里的一个投币档位。"""

    amount: int
    bounds: tuple[int, int, int, int]

    @property
    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.bounds
        return (x1 + x2) // 2, (y1 + y2) // 2


# ---------------------------------------------------------------------------
# XML 主页面（仅在确认无弹窗时使用）
# ---------------------------------------------------------------------------

def is_coin_split_activity(screen: Screen) -> bool:
    """Activity 是否为快手的 Yoda H5 容器（不排除其它 H5，需再核页面锚点）。"""
    return (screen.pkg == config.APP_PACKAGE
            and config.COIN_SPLIT_ACTIVITY_HINT in (screen.activity or ""))


def xml_has_page_anchor(screen: Screen) -> bool:
    text = screen.joined_text()
    compact_xml = compact(text)
    return all(compact(anchor) in compact_xml
               for anchor in config.COIN_SPLIT_PAGE_ANCHORS)


def has_page_anchor(screen: Screen, lines: list | None = None) -> bool:
    if xml_has_page_anchor(screen):
        return True
    for line in lines or ():
        if "瓜分百亿金币" in compact(line.text):
            return True
    return False


def find_xml_button(screen: Screen, *, exact=(), contains=()) -> Node | None:
    """查找主页面可点击按钮（要求文案匹配，排除纯装饰 clickable View）。"""
    exact_c = {compact(t) for t in exact}
    contains_c = [compact(t) for t in contains]
    matches = []
    for node in screen.nodes:
        if not node.clickable or not node.bounds or node.bounds[2] <= node.bounds[0]:
            continue
        label = compact(node.text or node.desc)
        if not label:
            continue
        if label in exact_c or any(k in label for k in contains_c):
            # 同名节点去重（父子容器同时 clickable 时取面积最小的那个）
            matches.append(node)
    if not matches:
        return None
    matches.sort(key=lambda n: n.area)
    return matches[0]


def main_signed_button(screen: Screen) -> Node | None:
    return find_xml_button(screen, exact=config.COIN_SPLIT_SIGNIN_BUTTON_TEXTS)


def main_instant_signin_button(screen: Screen) -> Node | None:
    return find_xml_button(screen, contains=config.COIN_SPLIT_MAIN_SIGNIN_HINTS)


def is_xml_signed(screen: Screen) -> bool:
    # 已打卡标志：出现「期已打卡」或打卡任务行右侧按钮变「明日瓜分」
    for node in screen.nodes:
        label = compact(node.text or node.desc)
        if not label:
            continue
        if re.search(r"\d+期已打卡", label):
            return True
        if node.clickable and label == "明日瓜分":
            return True
    return False


def next_signup_button(screen: Screen) -> Node | None:
    return find_xml_button(screen, contains=(config.COIN_SPLIT_NEXT_SIGNUP_TEXT,))


# ---------------------------------------------------------------------------
# OCR 文本匹配（弹窗与页面辅助）
# ---------------------------------------------------------------------------

def _line_compact(line) -> str:
    return compact(line.text)


def find_ocr_line(lines: list, *needles: str, contains_all: bool = True):
    for line in lines or ():
        text = _line_compact(line)
        if contains_all and all(compact(n) in text for n in needles):
            return line
        if not contains_all and any(compact(n) in text for n in needles):
            return line
    return None


def find_dismiss_button_line(lines: list):
    """在收益/签到完成弹窗里找「开心收下 / 我知道了」等关闭按钮文字。"""
    for preferred in config.COIN_SPLIT_POPUP_DISMISS_TEXTS:
        for line in lines or ():
            if _line_compact(line) == compact(preferred):
                return line
    return None


def classify_popup(lines: list, image_size: tuple[int, int] | None = None) -> str:
    """根据 OCR 文本行识别当前弹窗类型。"""
    if not lines:
        return POPUP_NONE
    # 1) 档位浮层：有「立即投币」且能解析出档位网格
    submit = _find_submit_line(lines)
    if submit is not None and parse_tiers(lines):
        return POPUP_SIGNUP_TIERS
    # 2) 上一期收益弹窗
    if find_ocr_line(lines, "开心收下") is not None:
        if find_ocr_line(lines, *config.COIN_SPLIT_REWARD_POPUP_HINTS,
                         contains_all=False) is not None:
            return POPUP_REWARD
    # 3) 打卡任务完成弹窗
    if find_ocr_line(lines, *config.COIN_SPLIT_SIGNIN_POPUP_ANCHORS) is not None:
        if find_ocr_line(lines, *config.COIN_SPLIT_SIGNIN_POPUP_HINTS,
                         contains_all=False) is not None:
            return POPUP_SIGNIN_DONE
    # 4) 已知关闭按钮（其它普通提示浮层）→ 可安全点掉的通用提示
    if find_dismiss_button_line(lines) is not None:
        return POPUP_UNKNOWN
    return POPUP_NONE


def _find_submit_line(lines: list):
    """精确优先、容错其次地找「立即投币」按钮文字。"""
    exact = find_ocr_line(lines, config.COIN_SPLIT_SIGNUP_SUBMIT_TEXT)
    if exact is not None:
        return exact
    for line in lines or ():
        text = _line_compact(line)
        # 容忍 OCR 把「即」认成近形字；字数须接近 4 字，避免命中底部说明文案
        if len(text) <= 5 and text.startswith("立") and "投币" in text:
            return line
    return None


def find_submit_button_line(lines: list):
    return _find_submit_line(lines)


def parse_tiers(lines: list) -> list[TierOption]:
    """从档位浮层 OCR 行里解析投币档位。

    只取「余额」行下方、「立即投币」上方的纯数字行（允许千分位逗号），
    并做行聚类校验（同一行金额高度接近），排除奖池总额、预估瓜分区间、
    余额等非档位数字。
    """
    submit = _find_submit_line(lines)
    if submit is None:
        return []
    balance = find_ocr_line(lines, config.COIN_SPLIT_BALANCE_PREFIX)
    upper_y = (balance.bounds[3] + 10) if balance is not None else (submit.bounds[1] - 900)
    lower_y = submit.bounds[1] - 20

    candidates = []
    for line in lines or ():
        text = compact(line.text).replace("，", "").replace(",", "")
        if not _AMOUNT_RE.fullmatch(text):
            continue
        y1 = line.bounds[1]
        y2 = line.bounds[3]
        if y1 < upper_y or y2 > lower_y:
            continue
        amount = int(text)
        if amount < 100:
            continue
        candidates.append(TierOption(amount, line.bounds))

    # 按垂直中心聚类成行（同一行 y 中心差 < 50px），按 x 排序
    rows: list[list[TierOption]] = []
    for opt in sorted(candidates, key=lambda o: (o.center[1], o.center[0])):
        cy = opt.center[1]
        placed = False
        for row in rows:
            row_cy = sum(o.center[1] for o in row) / len(row)
            if abs(cy - row_cy) < 50:
                row.append(opt)
                placed = True
                break
        if not placed:
            rows.append([opt])

    result = []
    for row in rows:
        # 同一行出现重复金额（同一数字被拆行重读）按 x 去重
        seen_x = []
        for opt in sorted(row, key=lambda o: o.center[0]):
            if any(abs(opt.center[0] - x) < 40 for x in seen_x):
                continue
            seen_x.append(opt.center[0])
            result.append(opt)
    result.sort(key=lambda o: o.amount)
    return result


def parse_balance(lines: list) -> int | None:
    """读取「余额：491797」（允许冒号后空格/逗号）。"""
    line = find_ocr_line(lines, config.COIN_SPLIT_BALANCE_PREFIX)
    if line is None:
        return None
    text = line.text.replace("，", "").replace(",", "")
    idx = text.find(config.COIN_SPLIT_BALANCE_PREFIX)
    tail = text[idx + len(config.COIN_SPLIT_BALANCE_PREFIX):]
    m = re.search(r"\d+", tail)
    if m:
        return int(m.group(0))
    # 兜底：OCR 把「余额：」与数值拆成两个文本框
    lx1, ly1, lx2, ly2 = line.bounds
    best = None
    for other in lines or ():
        t = compact(other.text).replace("，", "").replace(",", "")
        if not t.isdigit():
            continue
        ox1, oy1, ox2, oy2 = other.bounds
        if ox1 < lx2 - 10:
            continue
        overlap = min(ly2, oy2) - max(ly1, oy1)
        if overlap > 0 and (best is None or ox1 < best[0]):
            best = (ox1, int(t))
    return best[1] if best else None


# ---------------------------------------------------------------------------
# 像素校验（选中态 / 灰色关闭圆）
# ---------------------------------------------------------------------------

def is_tier_selected(image, tier: TierOption) -> bool:
    """通过档位文字颜色判断是否选中：选中为粉红字，未选中为深灰/黑字。"""
    if image is None or tier.bounds is None:
        return False
    x1, y1, x2, y2 = tier.bounds
    w, h = image.size
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w, x2), min(h, y2)
    if x2 <= x1 or y2 <= y1:
        return False
    crop = image.convert("RGB").crop((x1, y1, x2, y2))
    raw = crop.tobytes()
    total = len(raw) // 3
    if total <= 0:
        return False
    pink = 0
    dark = 0
    for i in range(0, len(raw), 3):
        r, g, b = raw[i], raw[i + 1], raw[i + 2]
        if r > 200 and g < 130 and r - g > 70 and b < 175:
            pink += 1
        elif r < 110 and g < 110 and b < 110:
            dark += 1
    return pink / total > 0.04 and pink > dark


def find_modal_close_circle(image, lines: list) -> tuple[int, int] | None:
    """在档位浮层右上区域找灰色圆底深灰 × 的关闭按钮中心坐标。"""
    submit = _find_submit_line(lines)
    if image is None or submit is None:
        return None
    w, h = image.size
    # 浮层顶部黄条与右侧 X 位于「立即投币」上方约 700~1150 px 区间
    sy1 = max(0, submit.bounds[1] - 1180)
    sy2 = min(h, submit.bounds[1] - 680)
    sx1 = int(w * 0.84)
    sx2 = min(w, sx1 + 140)
    if sy2 <= sy1 or sx2 <= sx1:
        return None

    gray = set()
    px = image.convert("RGB").load()
    for y in range(sy1, sy2, 2):
        for x in range(sx1, sx2, 2):
            r, g, b = px[x, y]
            if 120 <= r <= 190 and max(r, g, b) - min(r, g, b) <= 18:
                gray.add((x, y))

    best = None
    while gray:
        seed = gray.pop()
        stack = [seed]
        comp = [seed]
        while stack:
            x, y = stack.pop()
            for dx in (-2, 0, 2):
                for dy in (-2, 0, 2):
                    q = (x + dx, y + dy)
                    if q in gray:
                        gray.remove(q)
                        stack.append(q)
                        comp.append(q)
        if len(comp) < 400:
            continue
        xs = [p[0] for p in comp]
        ys = [p[1] for p in comp]
        bw, bh = max(xs) - min(xs), max(ys) - min(ys)
        if bw < 40 or bh < 40 or bw > 140 or bh > 140:
            continue
        if bw / max(1, bh) < 0.7 or bh / max(1, bw) < 0.7:
            continue
        area_score = bw * bh
        if best is None or area_score > best[0]:
            best = (area_score, (min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2)
    if best is not None:
        return best[1], best[2]
    # 找不到灰圆时退回找「关闭 X」文字（部分版本可能渲染文本 X）
    for line in lines or ():
        if compact(line.text) in ("×", "X", "x", "✕", "关闭"):
            cx, cy = line.center
            if cx > w * 0.8 and submit.bounds[1] - 1200 < cy < submit.bounds[1] - 600:
                return line.center
    return None


# ---------------------------------------------------------------------------
# 累计参与里程碑（副任务奖励）
# ---------------------------------------------------------------------------

def find_milestone_cells(lines: list, screen: Screen) -> list[Node]:
    """返回「累计参与额外得金币」区域可点击且未「已领取」的里程碑 XML 容器。

    该卡片在 XML 中有 clickable View（子节点含金额和「已领取 / 投币N期」），
    只在 OCR 确认该区域标题可见时处理，避免点到浮层。
    """
    if find_ocr_line(lines, config.COIN_SPLIT_MILESTONE_HEADER) is None:
        return []
    header_line = find_ocr_line(lines, config.COIN_SPLIT_MILESTONE_HEADER)
    header_bottom = header_line.bounds[3]
    results = []
    for node in screen.nodes:
        if not node.clickable or not node.bounds or node.area < 3000:
            continue
        x1, y1, x2, y2 = node.bounds
        if y1 < header_bottom - 20:
            continue
        # 卡片高度一般在 120~260 px，包含金额和状态两段文字
        label = compact(node.text or node.desc)
        texts = []
        for child in screen.nodes:
            cb = child.bounds
            if not cb or cb[1] < y1 or cb[3] > y2 + 5:
                continue
            if cb[0] >= x1 - 5 and cb[2] <= x2 + 5 and (child.text or "").strip():
                texts.append(child.text.strip())
        joined = compact("".join(texts) or label)
        if config.COIN_SPLIT_MILESTONE_DONE_TEXT in joined:
            continue
        if re.search(config.COIN_SPLIT_MILESTONE_REQUIRE_RE, joined):
            results.append(node)
    # 优先靠下的已达成里程碑（未达成的点击也不会扣币，但只点一次最小序号未领项即可）
    results.sort(key=lambda n: n.bounds[1])
    return results
