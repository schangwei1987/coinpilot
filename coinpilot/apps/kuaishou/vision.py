# -*- coding: utf-8 -*-
"""快手极速版视觉识别（无 OCR）。

快手极速版的任务中心是自绘 WebView，文字不会进入无障碍树，所以本模块直接
在截图像素上找三类东西：

1. find_start_action   起点页「连续看视频」区块的进度条 + 右侧操作按钮
2. find_modal_continue 领金币后的「任务完成奖励」弹窗里的「继续赚钱」按钮
3. measure_arc         看视频页左上角红包挂件外圈的环形进度（黄色圆弧角度）

所有阈值都是在 1080x2310 实机上标定的；换机型/换主题后可能需要重新标定。
"""
import math
import random

from PIL import Image

# ---- 颜色阈值（RGB）----
def _is_track(p):
    """起点页进度条的浅粉底色。"""
    r, g, b = p
    return r >= 250 and 230 <= g <= 239 and 235 <= b <= 243


def _is_hot_pink(p):
    """进度条已填充部分 / 操作按钮的主色。"""
    r, g, b = p
    return r > 235 and g < 185 and b < 195


def _is_yellow(p):
    """红包进度环的黄色圆弧。"""
    r, g, b = p
    return r > 195 and g > 145 and b < 115


def _is_modal_orange(p):
    r, g, b = p
    return r > 225 and 110 < g < 215 and b < 150


def _is_modal_pink(p):
    r, g, b = p
    return r > 225 and g < 130 and 70 < b < 190


def _random_point(x1, y1, x2, y2, inset=0.2):
    """在矩形内部随机取点，留出 inset 比例的安全边距。"""
    mx = max(2, int((x2 - x1) * inset))
    my = max(2, int((y2 - y1) * inset))
    lo_x, hi_x = x1 + mx, x2 - mx
    lo_y, hi_y = y1 + my, y2 - my
    if lo_x > hi_x:
        lo_x = hi_x = (x1 + x2) // 2
    if lo_y > hi_y:
        lo_y = hi_y = (y1 + y2) // 2
    return random.randint(lo_x, hi_x), random.randint(lo_y, hi_y)


def _longest_run(xs, max_gap=2):
    """一维坐标序列里最长的一段（允许 max_gap 的小缺口）。返回 (start, end)。"""
    if not xs:
        return None
    best = None
    start = prev = xs[0]
    for x in xs[1:]:
        if x - prev > max_gap:
            if best is None or prev - start > best[1] - best[0]:
                best = (start, prev)
            start = x
        prev = x
    if best is None or prev - start > best[1] - best[0]:
        best = (start, prev)
    return best


def find_start_action(img: Image.Image):
    """在起点页找「连续看视频」区块右侧的按钮。

    锚点是进度条：一行里同时出现「浅粉底轨」和「强粉填充」，且整体足够宽。
    找到后取同一行右侧的粉色按钮区域，返回按钮中心点；失败返回 None。
    """
    img = img.convert("RGB")
    W, H = img.size
    px = img.load()

    best = None  # (width, span, y)
    for y in range(int(H * 0.18), int(H * 0.70), 2):
        light = [x for x in range(0, int(W * 0.72)) if _is_track(px[x, y])]
        if len(light) < 60:
            continue
        lrun = _longest_run(light)
        if lrun is None:
            continue

        strong = [x for x in range(0, int(W * 0.72)) if _is_hot_pink(px[x, y])]
        srun = _longest_run(strong)
        if srun is None:
            continue

        x1 = min(lrun[0], srun[0])
        x2 = max(lrun[1], srun[1])
        width = x2 - x1
        if width < 220:
            continue
        if best is None or width > best[0]:
            best = (width, (x1, x2), y)

    if best is None:
        return None

    _, (bar_x1, bar_x2), bar_y = best

    # 操作按钮在进度条右侧，垂直方向上与进度条对齐
    pts = []
    for y in range(max(0, bar_y - 70), min(H, bar_y + 70), 2):
        for x in range(bar_x2 + 40, W, 2):
            if _is_hot_pink(px[x, y]):
                pts.append((x, y))
    if not pts:
        return None

    x1 = min(p[0] for p in pts)
    x2 = max(p[0] for p in pts)
    y1 = min(p[1] for p in pts)
    y2 = max(p[1] for p in pts)
    if x2 - x1 < 80 or y2 - y1 < 40:
        return None
    return _random_point(x1, y1, x2, y2)


def find_modal_continue(img: Image.Image):
    """找「任务完成奖励」弹窗里的「继续赚钱」按钮，返回中心点或 None。

    弹窗按钮是橙→粉的渐变大胶囊：同一批行里同时出现较宽的橙色区和粉色区。
    用「连续行」过滤，避免把普通页面的橙色文字/粉色按钮误判成弹窗。
    """
    img = img.convert("RGB")
    W, H = img.size
    px = img.load()

    rows = []
    for y in range(int(H * 0.42), int(H * 0.80), 2):
        orange, pink = [], []
        for x in range(int(W * 0.10), int(W * 0.90), 2):
            if _is_modal_orange(px[x, y]):
                orange.append(x)
            if _is_modal_pink(px[x, y]):
                pink.append(x)
        if len(orange) > 25 and len(pink) > 25 and max(orange + pink) - min(orange + pink) > W * 0.33:
            rows.append((y, min(orange + pink), max(orange + pink)))

    if not rows:
        return None

    # 只保留连续的行段，弹窗按钮高度约 100~150px
    groups = []
    start = prev = rows[0]
    for row in rows[1:]:
        if row[0] - prev[0] <= 3:
            prev = row
        else:
            groups.append((start, prev))
            start = prev = row
    groups.append((start, prev))

    # rows 的元素是 (y, xmin, xmax)；按连续行段聚合成按钮 bbox
    buttons = []
    for g_start, g_end in groups:
        if g_end[0] - g_start[0] < 80:
            continue
        seg = [r for r in rows if g_start[0] <= r[0] <= g_end[0]]
        buttons.append((
            min(r[1] for r in seg), min(r[0] for r in seg),
            max(r[2] for r in seg), max(r[0] for r in seg),
        ))
    if not buttons:
        return None

    # 取面积最大的一个
    x1, y1, x2, y2 = max(buttons, key=lambda b: (b[2] - b[1]) * (b[3] - b[2]))
    return _random_point(x1, y1, x2, y2)


def measure_arc(img: Image.Image, bounds):
    """测量红包挂件外圈黄色圆弧的角度（0~360°）。

    bounds: 无障碍树里 tk_uge_red_packet 的 (x1, y1, x2, y2)。
    圆弧从正上方（270°）开始顺时针填充。返回填充角度；完全找不到黄色返回 None。
    """
    img = img.convert("RGB")
    W, H = img.size
    px = img.load()

    x1, y1, x2, y2 = bounds
    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0
    radius = max(x2 - x1, y2 - y1) / 2.0
    r_lo = int(radius * 0.80)
    r_hi = int(radius * 0.98)

    covered = []
    for deg in range(360):
        a = math.radians(deg)
        hit = False
        for r in range(r_lo, r_hi + 1):
            x = int(cx + r * math.cos(a))
            y = int(cy + r * math.sin(a))
            if 0 <= x < W and 0 <= y < H and _is_yellow(px[x, y]):
                hit = True
                break
        covered.append(hit)

    if not any(covered):
        return None

    filled, gap = 0, 0
    for i in range(360):
        if covered[(270 + i) % 360]:
            filled = i + 1
            gap = 0
        else:
            gap += 1
            if gap > 3:
                break
    return filled


def capsule_points(bounds, count: int = 360):
    """圆角矩形（胶囊）轮廓上的采样点，从左上角开始顺时针。

    bounds 是胶囊外框；圆角半径取高度的一半，即体育场形状。
    返回 ``[(x, y), ...]``，点数 = count。
    """
    x1, y1, x2, y2 = bounds
    r = max(1.0, (y2 - y1) / 2.0)
    cy = (y1 + y2) / 2.0
    xl = x1 + r
    xr = x2 - r
    top = max(0.0, xr - xl)
    arc = math.pi * r
    total = 2 * top + 2 * arc

    points = []
    for i in range(count):
        d = total * i / count
        if d < top:                                   # 上边：左 → 右
            x, y = xl + d, y1
        elif d < top + arc:                           # 右端半圆：上 → 下
            a = -math.pi / 2 + (d - top) / r
            x, y = xr + r * math.cos(a), cy + r * math.sin(a)
        elif d < 2 * top + arc:                       # 下边：右 → 左
            x, y = xr - (d - top - arc), y2
        else:                                         # 左端半圆：下 → 上
            a = math.pi / 2 + (d - 2 * top - arc) / r
            x, y = xl + r * math.cos(a), cy + r * math.sin(a)
        points.append((x, y))
    return points


def measure_capsule_arc(img: Image.Image, bounds, count: int = 360,
                        tol: int = 3, lead_gap: int = 12):
    """测量短剧「看短剧」胶囊外圈黄色进度弧，返回 0~360 度。

    进度弧从胶囊左上角（上边起点）开始顺时针填充，因此按同一条
    胶囊轮廓顺时针采样，取最远的连续覆盖点。完全找不到黄色返回 None。

    - ``tol``：每个采样点允许在 ±tol 像素内找黄色。胶囊是「圆角矩形 +
      直线段」，无障碍树给的 bounds 可能有 1~2px 偏差，3×3 采样会在
      角落/直线段漏检，导致进度偏小甚至恒为 0；
    - ``lead_gap``：允许起点附近最多这么多个采样点没命中（起点被
      圆角/描边偏移压到时，不要直接判定为 0）。

    与 ``measure_arc`` 的区别：那个用于圆形挂件，这个用于体育场形胶囊。
    """
    img = img.convert("RGB")
    W, H = img.size
    px = img.load()
    tol = max(1, tol)

    covered = []
    for x, y in capsule_points(bounds, count):
        hit = False
        for dx in range(-tol, tol + 1):
            for dy in range(-tol, tol + 1):
                xi, yi = int(round(x + dx)), int(round(y + dy))
                if 0 <= xi < W and 0 <= yi < H and _is_yellow(px[xi, yi]):
                    hit = True
                    break
            if hit:
                break
        covered.append(hit)

    if not any(covered):
        return None

    last, gap = -1, 0
    started = False
    for i, hit in enumerate(covered):
        if hit:
            last, gap = i, 0
            started = True
        elif not started and i < lead_gap:
            continue
        else:
            gap += 1
            if gap > 3:                   # 允许 3° 的采样小缺口
                break
    return int(round((last + 1) / count * 360))
