"""自动签到值守线程：定时巡检今日课堂，按人数阈值与兜底策略提交进行中的签到。"""

import json
import os
import threading
import time
from datetime import datetime

from utils import log

SCAN_INTERVAL = 25.0
IDLE_INTERVAL = 30.0
STALL_GAP = 120
MAX_TRY = 5
CROWD_POLL = 5.0
CROWD_WAIT = 30.0
LAST_CHANCE = 90
WAIT_MAX_AGE = 180

FAST = SCAN_INTERVAL
IDLE = IDLE_INTERVAL

_PENDING = set()
_PENDING_LOCK = threading.Lock()
_STOP = threading.Event()
_THREAD = None
_THREAD_LOCK = threading.Lock()

_CFG_LOCK = threading.Lock()
_CFG = {"enabled": False, "threshold": 10, "aliveAt": 0, "user": ""}
_ATTEMPTS = {}
_STATS = {"date": "", "autoSigned": 0}
CFG_FILE = None

_LAST_SCAN = 0.0
_LAST_OK = 0.0
_LAST_ERR = ""

_LAST_LOOP = 0.0
_LAST_SAVE = 0.0
_STALL_GAP = 0
_STALL_AT = 0


# ---------- 配置持久化 ----------

def _load_cfg():
    global _CFG, _ATTEMPTS, _STATS
    if not CFG_FILE or not os.path.exists(CFG_FILE):
        return
    try:
        with open(CFG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
        _CFG["enabled"] = bool(data.get("enabled"))
        _CFG["threshold"] = int(data.get("threshold") or 0)
        _CFG["aliveAt"] = int(data.get("aliveAt") or 0)
        _CFG["user"] = str(data.get("user") or "")
        a = data.get("attempts") or {}
        if isinstance(a, dict):
            _ATTEMPTS = {k: v for k, v in a.items() if isinstance(v, int)}
        s = data.get("stats") or {}
        if isinstance(s, dict):
            _STATS = {"date": str(s.get("date") or ""), "autoSigned": int(s.get("autoSigned") or 0)}
    except Exception as e:
        log("值守配置读取失败: %s" % e, "WARNING")


def _save_cfg():
    if not CFG_FILE:
        return
    try:
        # attempts 只留最近 300 条，防止常年累积
        items = sorted(_ATTEMPTS.items(), key=lambda kv: kv[0])[-300:]
        with open(CFG_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "enabled": _CFG["enabled"],
                "threshold": _CFG["threshold"],
                "aliveAt": int(_CFG.get("aliveAt") or 0),
                "user": str(_CFG.get("user") or ""),
                "attempts": dict(items),
                "stats": _STATS,
            }, f, ensure_ascii=False)
    except Exception as e:
        log("值守配置保存失败: %s" % e, "WARNING")


def _today_stats():
    """跨天清零：新的一天重新计「今日已自动签」。"""
    today = time.strftime("%Y-%m-%d")
    if _STATS.get("date") != today:
        _STATS["date"] = today
        _STATS["autoSigned"] = 0


# ---------- 可中断等待 ----------

def _sleep(sec):
    return not _STOP.wait(sec)


# ---------- 接口封装 ----------

def _is_sign(act):
    """只认真签到。作业等其它活动混在同一个接口里下发，提交只会失败。"""
    sign_type = str(act.get("signType") or "0")
    if sign_type in ("1", "2", "3"):
        return True
    return sign_type == "0" and str(act.get("activityTypeId") or "") == "2"


def _epoch(t, hour_fallback=None):
    """'2026-11-23 14:42:08' -> epoch 秒；解析失败返回 None。"""
    s = str(t or "")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s[:19] if len(s) >= 19 else s[:16], fmt).timestamp()
        except Exception:
            continue
    return None


def _crowd_ready(client, teach_id, act, class_id=""):
    """等已签人数达阈值再提交；临近截止、超时或接口异常时直接放行。"""
    required_count = int(_CFG.get("threshold") or 0)
    if required_count <= 0 or not teach_id:
        return True

    activity = act or {}
    sign_id = str(activity.get("activityId") or "")
    end_at = _epoch(activity.get("endTime"))
    start_at = _epoch(activity.get("startTime"))
    deadline = time.time() + CROWD_WAIT

    while True:
        now = time.time()
        if (end_at and end_at - now <= LAST_CHANCE) or (start_at and now - start_at > WAIT_MAX_AGE):
            return True
        params = {"teachId": teach_id, "pageNum": "1", "pageSize": "1"}
        if sign_id:
            params["signId"] = sign_id
        if class_id:
            params["classId"] = class_id
        try:
            resp = client.api_get("spoc/courseFaceTeachSignStudent/list", params)
            # 0 为有效值，不能用 `or -1`
            raw_total = resp.get("total") if (isinstance(resp, dict) and resp.get("code") == 200) else None
            signed_count = int(raw_total) if raw_total is not None else -1
        except Exception:
            signed_count = -1
        if signed_count < 0 or signed_count >= required_count:
            return True
        if time.time() >= deadline or not _sleep(CROWD_POLL):
            return False


def _auto_sign_one(client, course_session, activity):
    sign_id = activity.get("activityId") or ""
    teach_id = course_session.get("id") or ""
    label = "%s · %s" % (course_session.get("courseName") or "课程", course_session.get("classSection") or "")
    try:
        with _CFG_LOCK:
            if _ATTEMPTS.get(sign_id, 0) >= MAX_TRY:
                return
        if not _crowd_ready(client, teach_id, activity, course_session.get("classId") or ""):
            return

        with _CFG_LOCK:
            _ATTEMPTS[sign_id] = _ATTEMPTS.get(sign_id, 0) + 1
            _save_cfg()

        from sign import one_click_sign
        gesture = activity.get("gesture") or ""
        if str(activity.get("signType") or "") == "2" and not gesture:
            try:
                detail = client.api_get("spoc/courseFaceTeachSign/%s" % sign_id)
                gesture = ((detail or {}).get("data") or {}).get("gesture") or ""
            except Exception:
                gesture = ""
        res = one_click_sign(client, {
            "signId": sign_id,
            "signType": str(activity.get("signType") or ""),
            "teachId": teach_id,
            "classId": course_session.get("classId") or "",
            "courseId": course_session.get("courseId") or "",
            "courseInfoId": course_session.get("courseInfoId") or "",
            "isEnded": False,
            "allowMakeup": False,
            "gesture": gesture,
        })
        if res.get("code") == 200:
            with _CFG_LOCK:
                _today_stats()
                _STATS["autoSigned"] += 1
                _save_cfg()
            log("自动签到成功: %s (%s)" % (label, res.get("msg", "")), "SUCCESS")
            return

        msg = str(res.get("msg") or "")
        if any(word in msg for word in ("已签", "已结束", "已过", "过期")):
            with _CFG_LOCK:
                _ATTEMPTS[sign_id] = MAX_TRY
                _save_cfg()
        elif _ATTEMPTS.get(sign_id, 0) >= MAX_TRY:
            log("自动签到失败(已试满 %d 次): %s · %s" % (MAX_TRY, label, msg), "WARNING")
        else:
            log("自动签到未成功，下轮重试: %s · %s" % (label, msg), "WARNING")
    except Exception as exc:
        log("自动签到异常: %s · %s" % (label, exc), "WARNING")
    finally:
        with _PENDING_LOCK:
            _PENDING.discard(sign_id)


def _scan_class(client, course_session):
    """扫描单节课，返回待处理的进行中签到数。"""
    teach_id = course_session.get("id") or ""
    if not teach_id:
        return 0
    try:
        resp = client.api_get_web("spoc/courseFaceTeachInfo/v2/student/info", {
            "classId": course_session.get("classId") or "",
            "courseId": course_session.get("courseId") or "",
            "id": teach_id,
            "requireType": "2",
            "teachId": teach_id,
            "courseInfoId": course_session.get("courseInfoId") or "",
        })
    except Exception as exc:
        log("值守拉取活动失败 %s: %s" % (course_session.get("courseName"), exc), "WARNING")
        return 0
    if not isinstance(resp, dict) or resp.get("code") != 200:
        err_msg = resp.get("msg", "无响应") if isinstance(resp, dict) else "无响应"
        code = resp.get("code") if isinstance(resp, dict) else None
        log("值守拉取活动异常 %s: code=%s msg=%s" % (course_session.get("courseName"), code, str(err_msg)[:50]), "WARNING")
        return 0

    activities = resp.get("data")
    if not isinstance(activities, list):
        return 0

    pending_count = 0
    for activity in activities:
        if not _is_sign(activity) or str(activity.get("state") or "") != "1":
            continue
        raw_result = activity.get("signResultType")
        if str(raw_result if raw_result is not None else "") not in ("", "0"):
            continue
        sign_id = activity.get("activityId") or ""
        with _CFG_LOCK:
            if _ATTEMPTS.get(sign_id, 0) >= MAX_TRY:
                continue
        pending_count += 1
        if not _CFG.get("enabled"):
            continue
        with _PENDING_LOCK:
            if sign_id in _PENDING:
                continue
            _PENDING.add(sign_id)
        threading.Thread(
            target=_auto_sign_one,
            args=(client, course_session, activity),
            daemon=True,
            name="autosign-%s" % sign_id[:8],
        ).start()
    return pending_count


def _round(client):
    """扫一轮：今天的全部课堂。"""
    today = time.strftime("%Y-%m-%d")
    d = client.api_get("spoc/courseFaceTeachInfo/student/list", {
        "startTime": today, "endTime": today, "pageNum": "1", "pageSize": "200"})
    rows = client.extract_rows(d) or []
    if not rows:
        return
    for cls in rows:
        if _STOP.is_set():
            return
        _scan_class(client, cls)


def _loop(client_getter):
    global _LAST_SCAN, _LAST_OK, _LAST_ERR, _LAST_LOOP, _LAST_SAVE, _STALL_GAP, _STALL_AT
    log("自动签到值守已开启", "INFO")
    fail_streak = 0
    while not _STOP.is_set():
        now = time.time()
        # 空档判断：正常一轮 25~30 秒。冻结/被杀之后，循环恢复时能看出这段空档。
        # 超过 30 分钟的只可能是应用本来就没开（隔夜等），不当成冻结报警。
        prev = _LAST_LOOP or float(_CFG.get("aliveAt") or 0)
        gap = (now - prev) if prev else 0
        if STALL_GAP < gap <= 1800:
            _STALL_GAP = int(gap)
            _STALL_AT = int(now)
            log("值守停摆 %d 秒，疑似息屏后被系统冻结；请开启「自启动」和「后台高耗电」"
                % _STALL_GAP, "WARNING")
        _LAST_LOOP = now
        _CFG["aliveAt"] = int(now)
        if now - _LAST_SAVE >= 60:
            _LAST_SAVE = now
            with _CFG_LOCK:
                _save_cfg()
        client = None
        try:
            client = client_getter()
        except Exception:
            client = None
        if not client:
            _LAST_SCAN = time.time()                  # 未登录也算活着，只是没活可干
            _sleep(IDLE)
            continue
        try:
            _round(client)
            _LAST_OK = time.time()
            fail_streak = 0
        except Exception as e:
            fail_streak += 1
            _LAST_ERR = str(e)
            if fail_streak <= 2 or fail_streak % 10 == 0:
                log("值守扫描异常(%d 次): %s" % (fail_streak, e), "WARNING")
        _LAST_SCAN = time.time()
        _sleep(FAST)
    log("自动签到值守已关闭", "INFO")


def is_alive():
    """值守线程是否还活着。看门狗/服务重启时用它判断需不需要重建。"""
    t = _THREAD
    return bool(t is not None and t.is_alive())


# ---------- 对外接口 ----------

def start(client_getter):
    """开启值守(幂等)。client_getter: () -> ZjyClient 或 None。"""
    global _THREAD, _LAST_LOOP
    with _THREAD_LOCK:
        if _THREAD and _THREAD.is_alive():
            return
        _STOP.clear()
        if CFG_FILE:
            _load_cfg()
        if not _CFG.get("enabled"):
            return                                    # 配置里没开，就不拉线程
        # 重新拉起时不要拿上一个线程的时间戳判空档，改用落盘的 aliveAt
        _LAST_LOOP = 0.0
        _THREAD = threading.Thread(target=_loop, args=(client_getter,),
                                   daemon=True, name="autosign-loop")
        _THREAD.start()


def stop(clear_enabled=True):
    global _THREAD
    with _THREAD_LOCK:
        if clear_enabled:
            _CFG["enabled"] = False
            _save_cfg()
        _STOP.set()
        t = _THREAD
        _THREAD = None
    if t:
        t.join(timeout=3)


def restart(client_getter):
    """配置变更后重启。"""
    stop(clear_enabled=False)
    start(client_getter)


def notify_login(user=""):
    """切换/恢复账号后调用：切号时清掉上个账号的提交现场，同号恢复时保留当日计数。"""
    global _ATTEMPTS, _STATS
    user = str(user or "")
    with _PENDING_LOCK:
        _PENDING.clear()
    with _CFG_LOCK:
        _load_cfg()
        prev_user = str(_CFG.get("user") or "")
        if not user or prev_user != user:
            _ATTEMPTS = {}
            _STATS = {"date": "", "autoSigned": 0}
            _CFG["user"] = user
            _save_cfg()


def configure(enabled=None, threshold=None, client_getter=None):
    """改配置并落盘。enabled/threshold 传 None 表示不变。"""
    global _STALL_GAP, _STALL_AT
    with _CFG_LOCK:
        if enabled is not None:
            _CFG["enabled"] = bool(enabled)
            # 开关是用户主动开的：之前的停摆记录不再算数，aliveAt 也从现在起算
            _STALL_GAP = 0
            _STALL_AT = 0
            _CFG["aliveAt"] = int(time.time())
        if threshold is not None:
            _CFG["threshold"] = max(0, int(threshold))
        _today_stats()
        _save_cfg()
    if client_getter is not None:
        if _CFG.get("enabled"):
            start(client_getter)
        else:
            stop(clear_enabled=False)


def state():
    with _CFG_LOCK:
        _today_stats()
        return {
            "enabled": bool(_CFG.get("enabled")),
            "threshold": int(_CFG.get("threshold") or 0),
            "autoSigned": int(_STATS.get("autoSigned") or 0),
            "pending": len(_PENDING),
            "alive": is_alive(),
            "lastScan": int(_LAST_SCAN or 0),
            "lastErr": _LAST_ERR,
            "stallGap": int(_STALL_GAP or 0),
            "stallAt": int(_STALL_AT or 0),
        }
