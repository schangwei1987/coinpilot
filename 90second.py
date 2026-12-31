import re
import time
import uiautomator2 as u2

# ==================== 参数配置 ====================
APP_PACKAGE = "com.kuaishou.nebula"   # 快手极速版
TASK_ROUNDS = 3                        # ★ 任务执行次数，按需修改
MAX_SCROLL_UP = 15                     # 向上查找任务的最大次数
SCROLL_DURATION = 0.4                  # 滑动时长(s)
WAIT_AFTER_LAUNCH = 4                  # 启动后等待刷新(s)
WAIT_AFTER_CLICK = 4                   # 点击“去赚钱”后等待(s)

# 倒计时结束判定参数
COUNTDOWN_POLL_INTERVAL = 5            # 每隔 5 秒读取一次倒计时
COUNTDOWN_END_THRESHOLD = 5            # 读到的剩余秒数 ≤ 5 时认为接近结束
COUNTDOWN_EXTRA_WAIT = 3               # 额外等待 3 秒后判定任务结束

# 滑动坐标按屏幕比例动态计算，避免硬编码分辨率
SWIPE_UP_Y1_RATIO = 0.67
SWIPE_UP_Y2_RATIO = 0.25
SWIPE_DOWN_Y1_RATIO = 0.25
SWIPE_DOWN_Y2_RATIO = 0.67
SWIPE_X_RATIO = 0.5


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}")


def get_swipe_points(d, direction):
    """根据屏幕尺寸计算滑动起终点"""
    w, h = d.window_size()
    x = int(w * SWIPE_X_RATIO)
    if direction == "up":
        y1, y2 = int(h * SWIPE_UP_Y1_RATIO), int(h * SWIPE_UP_Y2_RATIO)
    else:  # down
        y1, y2 = int(h * SWIPE_DOWN_Y1_RATIO), int(h * SWIPE_DOWN_Y2_RATIO)
    return x, y1, x, y2


# ==================== 入口 ====================
def main():
    d = u2.connect()                     # 多设备时传入序列号，如 u2.connect("10AF4Y0TL70064X")
    d.implicitly_wait(5.0)

    # 1. 启动快手极速版
    d.app_start(APP_PACKAGE, stop=True)
    time.sleep(WAIT_AFTER_LAUNCH)        # 2. 等待刷新

    # 3. 点击“去赚钱”
    earn = d(resourceId="android:id/text1", text="去赚钱")
    if earn.exists:
        earn.click()
        log("点击“去赚钱”")
    else:
        earn_fb = d(textContains="去赚钱")
        if earn_fb.exists:
            earn_fb.click()
            log("点击“去赚钱”（兜底匹配）")
        else:
            log("未找到“去赚钱”，可能已在任务中心")
    time.sleep(WAIT_AFTER_CLICK)         # 4. 等待页面刷新

    # 5–7. 确保回到任务中心顶端
    ensure_task_center_top(d)

    # ==================== 主循环 ====================
    for round_num in range(1, TASK_ROUNDS + 1):
        log(f"\n========== 第 {round_num}/{TASK_ROUNDS} 轮 ==========")

        # 8–10. 查找“看直播90秒”
        task_info = find_live_task(d)
        if task_info is None:
            log("累计查找 15 次未找到“看直播90秒”，结束循环")
            break

        seconds = task_info["seconds"]
        log(f"找到任务，时长：{seconds} 秒")

        # 9. 点击“看精彩直播领金币”进入
        enter_btn = d(text="看精彩直播领金币")
        if enter_btn.exists:
            enter_btn.click()
            log("点击“看精彩直播领金币”，进入直播间")
        else:
            log("未找到“看精彩直播领金币”按钮，跳过本轮")
            continue

        # 11–12. 等待任务完成（以倒计时为结束条件）
        wait_task_finish(d, seconds)

        # 13. 退出直播间
        exit_live_room(d)

        time.sleep(1.5)                  # 缓冲，等待回到任务中心

    log("脚本执行完毕")


# ==================== 确保任务中心顶端 ====================
def ensure_task_center_top(d):
    if d(text="任务中心").exists:
        log("已在任务中心顶端")
        return

    for i in range(10):
        x1, y1, x2, y2 = get_swipe_points(d, "down")
        d.swipe(x1, y1, x2, y2, SCROLL_DURATION)
        time.sleep(0.6)
        if d(text="任务中心").exists:
            log(f"第 {i+1} 次下滑后回到任务中心顶端")
            return

    log("警告：多次下滑仍未发现“任务中心”，可能不在任务中心页面")


# ==================== 查找直播任务 ====================
def find_live_task(d):
    for i in range(1, MAX_SCROLL_UP + 1):
        task90 = d(text="看直播90秒")
        task_live = d(text="看精彩直播领金币")

        if task90.exists or task_live.exists:
            seconds = extract_seconds(d, task90)
            return {"seconds": seconds}

        # 10. 找不到就上滑一次
        x1, y1, x2, y2 = get_swipe_points(d, "up")
        d.swipe(x1, y1, x2, y2, SCROLL_DURATION)
        time.sleep(0.6)
        log(f"已上滑第 {i}/{MAX_SCROLL_UP} 次，继续查找...")

    return None


def extract_seconds(d, task90):
    """从“看直播90秒”中提取数字；失败则返回默认 90"""
    if task90.exists:
        txt = task90.get_text()
        m = re.search(r"(\d+)", txt or "")
        if m:
            return int(m.group(1))

    log("未能从文本提取秒数，使用默认值 90")
    return 90


# ==================== 解析倒计时 ====================
def parse_countdown(text):
    """
    解析 MM:SS 格式倒计时为秒数。
    例如 "01:28" -> 88，"00:05" -> 5。
    解析失败返回 None。
    """
    if not text:
        return None
    m = re.search(r"(\d{1,2}):(\d{2})", text.strip())
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    return None


# ==================== 等待任务完成（以倒计时为结束条件） ====================
def wait_task_finish(d, expected_seconds):
    """
    每隔 5 秒读取一次 pendant_task_status 的倒计时文本：
    - 读到的剩余秒数 <= 5 时，额外等待 3 秒即判定任务结束；
    - 若读取倒计时控件后其消失（之前成功读过），也判定任务结束；
    - 兜底超时 = 任务时长 + 30 秒。
    """
    start = time.time()
    timeout = expected_seconds + 30
    seen_countdown = False

    while time.time() - start < timeout:
        status = d(resourceId="com.kuaishou.nebula:id/pendant_task_status")
        time_text = None
        remaining = None

        if status.exists:
            time_text = status.get_text()
            if time_text:
                remaining = parse_countdown(time_text)
                if remaining is not None:
                    seen_countdown = True

        # 读到 ≤5 秒 → 额外 3 秒 → 判定结束
        if remaining is not None and remaining <= COUNTDOWN_END_THRESHOLD:
            log(f"倒计时：{time_text}，剩余 {remaining}s，"
                f"额外等待 {COUNTDOWN_EXTRA_WAIT}s 后判定任务结束")
            time.sleep(COUNTDOWN_EXTRA_WAIT)
            return True

        # 日志输出
        if time_text:
            log(f"倒计时：{time_text}")
        else:
            # 控件不存在或文本为空
            if seen_countdown:
                log("倒计时控件消失（此前已成功读取过倒计时），等待 2s 后判定任务结束")
                time.sleep(2)
                return True

        time.sleep(COUNTDOWN_POLL_INTERVAL)

    log("等待超时，强制继续")
    return False


# ==================== 退出直播间 ====================
def exit_live_room(d):
    # 13. 返回键回退一次
    d.press("back")
    time.sleep(0.8)                         # 0.5–1s 等待对话框

    exit_btn = d(text="退出直播间")
    if exit_btn.exists:
        exit_btn.click()
        log("点击“退出直播间”，返回任务中心")
    else:
        fallback = d(textMatches=".*退出直播.*")
        if fallback.exists:
            fallback.click()
            log("通过兜底匹配点击“退出直播”")
        else:
            log("未找到“退出直播间”按钮，再回退一次")
            d.press("back")


if __name__ == "__main__":
    main()