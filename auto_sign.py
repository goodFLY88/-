"""自动签到值守线程。

扫描与提交节奏设计：

- 每 25 秒扫一轮。
- 只看「今天的课堂」：一次请求拿全部课堂(60 秒缓存由调用侧控制)，每节课再拉
  一次活动列表。请求量 = 1 + 今天节数，与值守多少门课程无关，所以不用做课程选择。
- 发现进行中且自己无记录的签到，交给独立线程提交，扫描节奏不被等待阻塞；
  同一场签到用 _PENDING 防止重复排队。
- 「等人数」模式：阈值 > 0 时，每 5 秒问一次已签人数，最多等 30 秒；
  等不够就本轮放弃(不消耗重试次数)，下一轮再看。三条兜底——
  窗口只剩 90 秒、签到开始已超 3 分钟(小班人数可能永远不够阈值)、
  人数接口拿不到——直接交，宁可早也不漏。
- 同一条签到最多自动试 5 次(按 signId 记账)；服务端明确说「已签过/已结束」
  直接停手。失败不写完成标记，下一轮自然重试。
- 本模块只在应用进程存活时有效。息屏保活靠 TaskService（前台服务 +
  WakeLock 续期）撑着；进程被系统回收时由开机接收器和看门狗闹钟拉回来，
  再调 resume_autowatch() 恢复本线程。
"""

import json
import os
import threading
import time
from datetime import datetime

from utils import log

# ---------- 策略常量 ----------
FAST = 25.0          # 扫描间隔(秒)，开关开着就按这个节奏，不做时段区分
IDLE = 30.0          # 未登录时的空等间隔(秒)。只查本地登录态，不发请求；
                     # 放短一点，登录完成后值守能在半分钟内接上
STALL_GAP = 120      # 两轮之间超过这个间隔，就认为进程被系统冻过（正常一轮 25~30 秒）
MAX_TRY = 5          # 同一条签到最多自动尝试次数
CROWD_POLL = 5.0     # 人数轮询间隔(秒)
CROWD_WAIT = 30.0    # 单轮内等人最多等多久
LAST_CHANCE = 90     # 窗口只剩这么多秒时无条件交
WAIT_MAX_AGE = 180   # 签到开始超过这么多秒后无条件交

_PENDING = set()                 # 正在提交的 signId，防重复排队
_PENDING_LOCK = threading.Lock()
_STOP = threading.Event()
_THREAD = None
_THREAD_LOCK = threading.Lock()

_CFG_LOCK = threading.Lock()
_CFG = {"enabled": False, "threshold": 10, "aliveAt": 0}
_ATTEMPTS = {}                   # signId -> 已尝试次数
_STATS = {"date": "", "autoSigned": 0}   # 今天自动签成的条数
CFG_FILE = None                  # start() 时赋值: APP_DIR/autowatch.json

# 心跳：最近一次扫描完成的时间（epoch 秒）。界面和通知栏用它判断值守是否还活着。
_LAST_SCAN = 0.0
_LAST_OK = 0.0
_LAST_ERR = ""

# 停摆检测：进程被系统冻结/杀掉时循环会中断，恢复后按两轮之间的空档判断。
# 这是唯一能自动发现「用户没开自启动/后台高耗电」的信号，界面据此提示去设置。
_LAST_LOOP = 0.0
_LAST_SAVE = 0.0
_STALL_GAP = 0       # 最近一次停摆时长(秒)，0 表示没发现
_STALL_AT = 0        # 发现停摆的时刻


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


def _crowd_ready(client, teach_id, act):
    """等班里签够 N 人再交。返回 False 表示本轮先不交(不消耗重试次数)。"""
    need = int(_CFG.get("threshold") or 0)
    if need <= 0 or not teach_id:
        return True

    end_at = _epoch(act.get("endTime"))
    start_at = _epoch(act.get("startTime"))
    deadline = time.time() + CROWD_WAIT

    while True:
        now = time.time()
        left = (end_at - now) if end_at else None
        if left is not None and left <= LAST_CHANCE:
            return True                              # 兜底 1：快截止了
        if start_at and now - start_at > WAIT_MAX_AGE:
            return True                              # 兜底 2：已经等太久
        try:
            d = client.api_get("spoc/courseFaceTeachSignStudent/list",
                               {"teachId": teach_id, "pageNum": "1", "pageSize": "1"})
            signed = int((d or {}).get("total") or -1)
        except Exception:
            signed = -1
        if signed < 0:
            return True                              # 兜底 3：人数拿不到，签到优先于隐蔽
        if signed >= need:
            return True
        if time.time() >= deadline:
            return False                             # 本轮等不够，下轮再看
        if not _sleep(CROWD_POLL):
            return False                             # 值守被关，别再提交


def _auto_sign_one(client, cls, act):
    """提交一场签到(在独立线程里跑)。"""
    sign_id = act.get("activityId") or ""
    teach_id = cls.get("id") or ""
    label = "%s · %s" % (cls.get("courseName") or "课程", cls.get("classSection") or "")
    try:
        with _CFG_LOCK:
            done = _ATTEMPTS.get(sign_id, 0)
            if done >= MAX_TRY:
                return
        if not _crowd_ready(client, teach_id, act):
            return

        with _CFG_LOCK:
            _ATTEMPTS[sign_id] = _ATTEMPTS.get(sign_id, 0) + 1
            _save_cfg()

        from sign import one_click_sign
        # 手势签到（signType=2）必须带手势。活动列表接口的 gesture 恒为 null，
        # 只有签到详情里有，所以这里单独补一次（只对手势签多发一个请求）。
        gesture = act.get("gesture") or ""
        if str(act.get("signType") or "") == "2" and not gesture:
            try:
                d = client.api_get("spoc/courseFaceTeachSign/%s" % sign_id)
                gesture = ((d or {}).get("data") or {}).get("gesture") or ""
            except Exception:
                gesture = ""
        res = one_click_sign(client, {
            "signId": sign_id,
            "signType": str(act.get("signType") or ""),
            "teachId": teach_id,
            "classId": cls.get("classId") or "",
            "courseId": cls.get("courseId") or "",
            "courseInfoId": cls.get("courseInfoId") or "",
            "isEnded": False,
            "gesture": gesture,
        })
        if res.get("code") == 200:
            with _CFG_LOCK:
                _today_stats()
                _STATS["autoSigned"] += 1
                _save_cfg()
            log("自动签到成功: %s (%s)" % (label, res.get("msg", "")), "SUCCESS")
        else:
            msg = str(res.get("msg") or "")
            # 服务端明确说死(已签过/已结束/已过时间)：再试也没用，直接停手
            if "已签" in msg or "已结束" in msg or "已过" in msg or "过期" in msg:
                with _CFG_LOCK:
                    _ATTEMPTS[sign_id] = MAX_TRY
                    _save_cfg()
            elif _ATTEMPTS.get(sign_id, 0) >= MAX_TRY:
                log("自动签到失败(已试满 %d 次): %s · %s" % (MAX_TRY, label, msg), "WARNING")
            else:
                log("自动签到未成功，下轮重试: %s · %s" % (label, msg), "WARNING")
    except Exception as e:
        log("自动签到异常: %s · %s" % (label, e), "WARNING")
    finally:
        with _PENDING_LOCK:
            _PENDING.discard(sign_id)


def _scan_class(client, cls):
    """处理一节课：返回该节课「进行中且我无记录」的签到数。"""
    teach_id = cls.get("id") or ""
    if not teach_id:
        return 0
    try:
        d = client.api_get("spoc/courseFaceTeachInfo/v2/student/info", {
            "classId": cls.get("classId") or "",
            "courseId": cls.get("courseId") or "",
            "id": teach_id,
            "requireType": "2",
            "teachId": teach_id,
            "courseInfoId": cls.get("courseInfoId") or "",
        })
    except Exception as e:
        log("值守拉取活动失败 %s: %s" % (cls.get("courseName"), e), "WARNING")
        return 0
    acts = (d or {}).get("data") or []
    if not isinstance(acts, list):
        return 0

    mine = 0
    for a in acts:
        if not _is_sign(a):
            continue
        if str(a.get("state") or "") != "1":
            continue                                  # 只处理进行中的
        result = str(a.get("signResultType") if a.get("signResultType") is not None else "")
        if result not in ("", "0"):
            continue                                  # 已有记录(已签/迟到/请假…)
        sign_id = a.get("activityId") or ""
        with _CFG_LOCK:
            if _ATTEMPTS.get(sign_id, 0) >= MAX_TRY:
                continue
        mine += 1
        if not _CFG.get("enabled"):
            continue                                  # 只提醒不提交的场景暂无，预留
        with _PENDING_LOCK:
            if sign_id in _PENDING:
                continue
            _PENDING.add(sign_id)
        t = threading.Thread(target=_auto_sign_one, args=(client, cls, a),
                             daemon=True, name="autosign-%s" % sign_id[:8])
        t.start()
    return mine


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


def notify_login():
    """切换/恢复账号后调用：清掉上个账号的提交现场，按新配置重新拉起。"""
    global _ATTEMPTS, _STATS
    with _PENDING_LOCK:
        _PENDING.clear()
    with _CFG_LOCK:
        _ATTEMPTS = {}
        _STATS = {"date": "", "autoSigned": 0}
    _load_cfg()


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
