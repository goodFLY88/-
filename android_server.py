"""安卓端本地服务：把原有 Python 业务模块包成 HTTP JSON 接口，供 WebView 前端调用。

设计要点：
- 不改动原有模块逻辑，只在导入前打补丁（日志收集、账号文件路径、AES 兼容层）
- 服务只监听 127.0.0.1，不对外暴露
- 登录沿用"SSO 重定向 → 本地回调端口 9527"方案，回调成功后自动跳回主界面
"""

import hashlib
import json
import os
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote, unquote

# ==================== 运行时状态 ====================

APP_DIR = None
PORT = 8931
CALLBACK_PORT = 9527
CALLBACK_HOST = "127.0.0.1"
CALLBACK_URL = "http://%s:%d" % (CALLBACK_HOST, CALLBACK_PORT)
LOGIN_TIMEOUT = 300

# 界面上显示的版本号：APK 内运行时读系统包信息（与 build.gradle.kts 的
# versionName 自动一致）；本地预览无 Android 环境时回落到下面的兜底值。
_FALLBACK_VERSION = "2.14.0"


def _app_version():
    try:
        from com.chaquo.python import Python
        ctx = Python.getPlatform().getApplication()
        return str(ctx.getPackageManager()
                   .getPackageInfo(ctx.getPackageName(), 0).versionName)
    except Exception:
        return _FALLBACK_VERSION

_LOGS = []
_LOG_LOCK = threading.Lock()
_LOG_MAX = 1500
_SEQ = [0]

_STATE = {
    "client": None,
    "courses": [],
    "signs": [],
    "task": None,
    "login": {"pending": False, "url": "", "error": ""},
    # 启动时的自动登录进度：none 未尝试 / pending 恢复中 / ok 成功 / fail 失败
    "auto": "none",
    # 正在尝试自动恢复的账号名，用于判断磁盘缓存能不能先拿来垫界面
    "autoName": "",
}
_LOCK = threading.RLock()
_CB_TOKEN = [None]
# 每次发起/取消登录都 +1，回调线程发现自己那轮已被作废就直接退出
_LOGIN_GEN = [0]
# 刷课停止信号，跨线程共享
_SPEED_STOP = threading.Event()

# 签到列表缓存：courseInfoId -> {"ts": 时间戳, "signs": [...]}
# 一次签到查询要打几十个接口，缓存能让重复进入近乎瞬时
_SIGN_CACHE = {}
SIGN_TTL = 90
# 同一门课的签到查询正在跑时，后来的请求直接等它的结果，避免重复打几十个接口
_SIGN_LOCKS = {}

# 课程列表缓存：登录后第一次拉取后写入，退出登录或手动刷新才失效
# user 记录这份缓存属于哪个账号，用来判断"自动登录"到底算不算换人
_COURSE_CACHE = {"ts": 0.0, "raw": [], "user": ""}
COURSE_TTL = 600

# 封面图缓存目录（磁盘级，重启不丢）
_IMG_DIR = None
_IMG_LOCKS = {}
_IMG_LOCK = threading.Lock()

# 课程封面映射：courseInfoId -> 封面 URL（空串代表"查过了但没有"）
# 强制刷新课程列表会重新拿到一批不带封面的原始 dict，没有这份映射就会
# 每刷新一次都把所有缺封面的课再查一遍（实测连刷 4 次就有 4 轮重复请求）
_COVER_MAP = {}
_COVER_FILLING = [False]

_DISK_CACHE_LOCK = threading.Lock()


# ==================== 日志收集 ====================

def _append(level, msg):
    ts = time.strftime("%H:%M:%S")
    with _LOG_LOCK:
        _SEQ[0] += 1
        _LOGS.append({"n": _SEQ[0], "t": ts, "l": level, "m": str(msg)})
        if len(_LOGS) > _LOG_MAX:
            del _LOGS[:len(_LOGS) - _LOG_MAX]
    # 落盘。注意不能用 utils.log：下面 375 行把 utils.log 换成了本函数，
    # 再调回去就是无限递归（异常还会被这里吞掉，表现为日志文件永远不生成）。
    # 直接调底层的 _write_file，绕过这个别名。
    try:
        import utils as _u
        _u._write_file(level, str(msg))
    except Exception:
        pass


def _log(msg, level="INFO"):
    _append(level, msg)


def _preload_logs(path, limit=200):
    """把磁盘日志的尾部灌回内存环形缓冲。

    进程被系统杀掉重启后，界面上的「运行日志」不该从空白开始——
    用户要看的恰恰是停摆前那几行。
    """
    import re as _re
    try:
        if not path or not os.path.exists(path):
            return
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-limit:]
    except Exception:
        return
    pat = _re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}) \[(\w+)\] (.*)$")
    for raw in lines:
        raw = raw.rstrip("\n")
        if not raw:
            continue
        m = pat.match(raw)
        ts, level, msg = (m.group(2), m.group(3), m.group(4)) if m else ("", "INFO", raw)
        with _LOG_LOCK:
            _SEQ[0] += 1
            _LOGS.append({"n": _SEQ[0], "t": ts, "l": level, "m": msg})
    if len(_LOGS) > _LOG_MAX:
        del _LOGS[:len(_LOGS) - _LOG_MAX]


def _keep_alive(on, text="正在执行任务…"):
    """任务运行期间挂一个前台服务，退到后台/锁屏时不被冻结或回收。

    只做保活，不碰业务。Chaquopy 的 java 桥接只在 Android 运行时存在，
    本地 venv 里跑测试会 ImportError，静默跳过即可。
    """
    try:
        from java import jclass
        from com.chaquo.python import Python
        ctx = Python.getPlatform().getApplication()
        if ctx is None:
            return
        svc = jclass("app.icvetoolkit.TaskService")
        if on:
            text = text or "正在执行任务…"
            # 服务已在前台跑着就只刷文案：再 startForegroundService 在 Android 12+
            # 的后台会被拒，进度就再也不更新了
            if svc.isRunning():
                svc.update(ctx, text)
            else:
                svc.start(ctx, text)
        else:
            svc.stop(ctx)
    except Exception as e:
        if on and not _KA_ERR[0]:
            _KA_ERR[0] = True
            try:
                _log("前台服务启动失败: %r" % (e,), "WARNING")
            except Exception:
                pass


_KA_ERR = [False]


def _aw_enabled():
    try:
        return bool((auto_sign.state() or {}).get("enabled"))
    except Exception:
        return False


_AW_KA = {"stop": None, "thread": None}
_AW_TICK = 60       # 续锁/巡检间隔(秒)。远小于 WakeLock 的 12 小时上限即可


def _aw_notify_text():
    """通知栏文案：带上最近一次扫描时间，用户一眼能看出值守有没有停摆。"""
    try:
        last = int((auto_sign.state() or {}).get("lastScan") or 0)
    except Exception:
        last = 0
    if last <= 0:
        return "自动签到值守中 · 等待首轮扫描"
    return "自动签到值守中 · 最近扫描 %s" % time.strftime("%H:%M", time.localtime(last))


def _aw_tick():
    """续前台服务 + 巡检值守线程。线程意外退出时就地重建。"""
    try:
        from java import jclass
        from com.chaquo.python import Python
        ctx = Python.getPlatform().getApplication()
        if ctx is not None:
            jclass("app.icvetoolkit.TaskService").update(ctx, _aw_notify_text())
    except Exception:
        pass
    # 线程因为异常/系统冻结而消失时，app 里仍显示「已开启」，实际早已停摆。
    # 这里主动重建，不用等用户回来看。
    try:
        if _aw_enabled() and not auto_sign.is_alive():
            auto_sign.start(_client)
            _log("值守线程不在，已重新拉起", "WARNING")
    except Exception:
        pass


def _aw_keepalive_start():
    """值守期间定时刷新前台服务（通知 + WakeLock 续期 + 线程巡检）。

    幂等：重复调用不会叠加线程（之前每次登录/改设置都新起一个，旧线程
    会一直挂着刷通知）。
    """
    t = _AW_KA.get("thread")
    if t is not None and t.is_alive():
        return
    ev = threading.Event()

    def ticker():
        while not ev.wait(_AW_TICK):
            _aw_tick()

    th = threading.Thread(target=ticker, daemon=True, name="aw-ka")
    _AW_KA["stop"] = ev
    _AW_KA["thread"] = th
    th.start()


def _aw_keepalive_stop():
    ev = _AW_KA.get("stop")
    if ev is not None:
        ev.set()
    _AW_KA["stop"] = None
    _AW_KA["thread"] = None


def resume_autowatch():
    """由 Java 后台服务调用（开机 / 看门狗 / 服务重建）：不依赖界面恢复值守。

    返回给 Java 侧一个简单结果，失败不影响进程继续跑。
    """
    try:
        if not _aw_enabled():
            _aw_keepalive_stop()
            return {"ok": True, "enabled": False, "alive": False}
        _keep_alive(True, _aw_notify_text())
        _aw_keepalive_start()
        started = False
        if not auto_sign.is_alive():
            auto_sign.start(_client)
            started = True
        # 进程重启后登录态可能还没恢复：补一次静默登录（已有恢复线程时不重复起）
        with _LOCK:
            restoring = _STATE.get("auto") == "pending"
            has_client = _STATE.get("client") is not None
        if not has_client and not restoring:
            saved = _load_auto()
            try:
                saved_ok = bool(saved and accounts.get_account(saved))
            except Exception:
                saved_ok = False
            if saved_ok:
                with _LOCK:
                    _STATE["auto"] = "pending"
                    _STATE["autoName"] = saved
                threading.Thread(target=_auto_login, args=(saved,),
                                 name="auto-login", daemon=True).start()
        # 看门狗每分钟会调一次，只有真正把线程拉起来时才记日志，否则日志会被刷满
        if started:
            _log("后台恢复值守", "INFO")
        return {"ok": True, "enabled": True, "alive": auto_sign.is_alive()}
    except Exception as e:
        _log("后台恢复值守失败: %r" % (e,), "WARNING")
        return {"ok": False, "enabled": False, "alive": False}


def _battery_whitelisted():
    """当前是否已在电池优化白名单中；查询失败时返回 None。"""
    try:
        from com.chaquo.python import Python
        ctx = Python.getPlatform().getApplication()
        pm = ctx.getSystemService("power")
        return bool(pm.isIgnoringBatteryOptimizations(ctx.getPackageName()))
    except Exception:
        return None


def api_battery_whitelist():
    """引导加入电池优化白名单：部分厂商（vivo/OPPO）会连前台服务一起清。
    已在白名单里时不再弹系统窗，直接返回 already=True 让前端提示"已设置"。"""
    try:
        if _battery_whitelisted() is True:
            return {"ok": True, "already": True}
        from java import jclass
        from com.chaquo.python import Python
        ctx = Python.getPlatform().getApplication()
        jclass("app.icvetoolkit.TaskService").requestIgnoreBattery(ctx)
        return {"ok": True, "already": False}
    except Exception as e:
        _log("电池优化白名单请求失败: %r" % (e,), "WARNING")
        return {"ok": False, "msg": "无法打开系统设置，请稍后重试"}


def api_battery_status():
    """前端自检用：只查白名单状态，不弹任何窗。"""
    ignored = _battery_whitelisted()
    return {"ok": ignored is not None, "ignored": bool(ignored)}


def api_open_perm(kind):
    """把用户送到厂商的后台权限页。

    实测 vivo 息屏 20 秒就会冻结整个进程，应用内保活全部失效；只有把「自启动」
    和「后台高耗电」打开才能继续扫描。这两个开关只能在系统设置里改，这里负责跳转。
    kind: autostart / highpower / appinfo
    """
    try:
        from java import jclass
        from com.chaquo.python import Python
        ctx = Python.getPlatform().getApplication()
        if ctx is None:
            return {"ok": False, "msg": "无法打开系统设置，请稍后重试"}
        hit = jclass("app.icvetoolkit.PermGuide").open(ctx, str(kind or ""))
        return {"ok": True, "target": bool(hit)}
    except Exception as e:
        _log("打开系统权限页失败: %r" % (e,), "WARNING")
        return {"ok": False, "msg": "无法打开系统设置，请稍后重试"}


def api_keepalive_probe():
    """诊断用：直接试一次启动前台服务，把失败原因原样返回。"""
    info = {"sdk": "", "ctx": "", "cls": ""}
    try:
        from android.os import Build
        info["sdk"] = str(Build.VERSION.SDK_INT)
    except Exception as e:
        info["sdk"] = "? (%r)" % (e,)
    try:
        from java import jclass
        from com.chaquo.python import Python
        ctx = Python.getPlatform().getApplication()
        info["ctx"] = str(ctx)
        if ctx is None:
            return {"ok": False, "step": "context", "info": info}
        try:
            svc = jclass("app.icvetoolkit.TaskService")
            info["cls"] = str(svc)
            svc.start(ctx, "诊断：前台服务")
            return {"ok": True, "info": info}
        except Exception as e:
            return {"ok": False, "step": "start", "error": repr(e),
                    "etype": type(e).__name__, "info": info}
    except Exception as e:
        return {"ok": False, "step": "import", "error": repr(e),
                "etype": type(e).__name__, "info": info}


class _StreamTap(object):
    """把 print() / traceback 的输出一并收进日志缓冲，同时透传给原 stdout。"""

    def __init__(self, raw):
        self.raw = raw
        self.buf = ""

    def write(self, s):
        try:
            if self.raw is not None:
                self.raw.write(s)
        except Exception:
            pass
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                _append("OUT", line.rstrip())
        return len(s)

    def flush(self):
        try:
            if self.raw is not None:
                self.raw.flush()
        except Exception:
            pass

    def isatty(self):
        return False


# 关键顺序：先改 utils.log，再导入业务模块（它们用 from utils import log 绑定了函数对象）
import utils  # noqa: E402

utils.log = _log
sys.stdout = _StreamTap(sys.stdout)
sys.stderr = _StreamTap(sys.stderr)

import requests  # noqa: E402

import accounts  # noqa: E402
import auth  # noqa: E402
import auto_sign  # noqa: E402
import sign as sign_mod  # noqa: E402
import speed_course  # noqa: E402
import evaluate as evaluate_mod  # noqa: E402
from zjy_client import ZjyClient, SSO_BASE  # noqa: E402


# ==================== 业务封装 ====================

def _client():
    with _LOCK:
        return _STATE["client"]


def _need_login():
    if not _client():
        raise RuntimeError("请先登录")


def _course_by_index(idx):
    with _LOCK:
        courses = list(_STATE["courses"])
    if idx < 0 or idx >= len(courses):
        raise RuntimeError("课程编号超出范围")
    return courses[idx]


def _slim_course(i, c):
    # 封面：SPOC/资源库在 imageUrl，MOOC 在 photo；个别课程两者都空，前端用渐变占位
    cover = (c.get("imageUrl") or c.get("photo") or c.get("courseCover")
             or c.get("coverUrl") or c.get("imgUrl") or "")
    teacher = (c.get("presidingTeacher") or c.get("teacherName")
               or c.get("createByName") or "")
    speed = c.get("studySpeed")
    try:
        speed = int(float(speed)) if speed not in (None, "") else None
    except Exception:
        speed = None
    return {
        "i": i,
        "name": c.get("courseName", "未知课程"),
        "type": c.get("_courseType", "") or c.get("ctype", "") or "?",
        "classId": c.get("classId", ""),
        "courseInfoId": c.get("courseInfoId", ""),
        "courseId": c.get("courseId", ""),
        "cover": cover,
        "teacher": teacher,
        "className": c.get("className", "") or c.get("projectName", ""),
        "progress": speed if speed is not None else -1,
        "week": c.get("weekStr", "") or c.get("semesterName", ""),
    }


# ==================== 磁盘缓存工具 ====================

def _cache_path(name):
    if not APP_DIR:
        return None
    return os.path.join(APP_DIR, name)


def _prune_img_cache(d, limit=400):
    """封面缓存没有过期机制，启动时按文件数上限清一批最旧的，防止无限增长。"""
    try:
        files = [os.path.join(d, f) for f in os.listdir(d)]
    except Exception:
        return
    files = [f for f in files if os.path.isfile(f)]
    if len(files) <= limit:
        return
    try:
        files.sort(key=lambda p: os.path.getmtime(p))
        for p in files[:len(files) - limit]:
            os.remove(p)
    except Exception:
        pass


def _save_json(name, obj):
    p = _cache_path(name)
    if not p:
        return
    try:
        tmp = p + ".tmp"
        with _DISK_CACHE_LOCK:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False)
            os.replace(tmp, p)
    except Exception:
        pass


def _load_json(name):
    p = _cache_path(name)
    if not p or not os.path.exists(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _clear_user_cache():
    """换账号时必须清掉上一个账号的课程/签到缓存，避免串号。"""
    with _LOCK:
        _COURSE_CACHE["raw"] = []
        _COURSE_CACHE["ts"] = 0
        _COURSE_CACHE["user"] = ""
        _SIGN_CACHE.clear()
        _STATE["courses"] = []
        _STATE["signs"] = []
    for f in ("courses_cache.json", "signs_cache.json"):
        p = _cache_path(f)
        try:
            if p and os.path.exists(p):
                os.remove(p)
        except Exception:
            pass


def _cache_belongs_to(name):
    with _LOCK:
        return bool(_COURSE_CACHE["raw"]) and _COURSE_CACHE.get("user") == name


def _maybe_clear_user_cache(name):
    """只有真正换人才清缓存。

    以前每次登录（包括冷启动的自动登录）都无条件清空，等于把刚读回来的
    磁盘缓存立刻删掉，冷启动必然重新走一次网络拿课程列表。同一个账号回来
    时保留缓存，首屏才能真正"秒开"。
    """
    if _cache_belongs_to(name):
        return False
    _clear_user_cache()
    with _LOCK:
        _COURSE_CACHE["user"] = name
    return True


def api_state():
    c = _client()
    user = {}
    if c and c.user_info:
        user = {
            "nick": c.user_info.get("nickName", ""),
            "no": c.user_info.get("userName", ""),
        }
    accs = []
    try:
        for name, info in accounts.list_accounts():
            accs.append({"name": name, "no": (info or {}).get("userName", "")})
    except Exception:
        pass
    with _LOCK:
        task = _STATE["task"]
        login = dict(_STATE["login"])
        auto = _STATE.get("auto", "none")
    return {
        "loggedIn": bool(c),
        "user": user,
        "accounts": accs,
        "task": task,
        "login": login,
        "auto": auto,
        "port": PORT,
        "version": _app_version(),
    }


def _cover_key(c):
    return str(c.get("courseInfoId") or c.get("courseId") or "")


def _load_cover_map():
    d = _load_json("covers_map.json")
    if isinstance(d, dict):
        for k, v in d.items():
            if isinstance(v, str):
                _COVER_MAP[k] = v


def _apply_covers(courses):
    """把已知封面贴回课程 dict，避免每次刷新都重新查一遍详情。"""
    for c in courses:
        if c.get("imageUrl") or c.get("photo"):
            continue
        k = _cover_key(c)
        if k and k in _COVER_MAP:
            c["_coverChecked"] = True
            if _COVER_MAP[k]:
                c["imageUrl"] = _COVER_MAP[k]


def _fill_missing_covers(courses):
    """列表接口不返回封面的课程，补查一次课程详情。

    职教云的 myCourseList 只有部分课程带 imageUrl/photo，但是
    spoc/courseInfo/{courseInfoId} 详情里多数还有图。这里并发补一遍并打标记，
    结果同时写进常驻映射，结果随课程缓存一起落盘，下次不再重复查。
    """
    _apply_covers(courses)
    todo = [c for c in courses if not (c.get("imageUrl") or c.get("photo"))
            and not c.get("_coverChecked")]
    if not todo:
        return 0

    client = _client()
    if not client:
        return 0

    def _one(c):
        c["_coverChecked"] = True
        cid = c.get("courseInfoId") or c.get("courseId") or ""
        if not cid:
            return
        try:
            r = client.api_get("spoc/courseInfo/" + str(cid))
            d = (r or {}).get("data") or {}
            u = d.get("imageUrl") or d.get("photo") or d.get("coverUrl") or ""
            _COVER_MAP[str(cid)] = u
            if u:
                c["imageUrl"] = u
        except Exception:
            pass

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_one, todo))
    _save_json("covers_map.json", _COVER_MAP)
    hit = sum(1 for c in todo if c.get("imageUrl") or c.get("photo"))
    _log("已补充 %d/%d 门课程的封面" % (hit, len(todo)), "INFO")
    return hit


def _bg_fill_covers(courses):
    """后台补封面：不阻塞首屏返回，补完直接更新缓存，前端下次拉取就能看到。"""
    with _LOCK:
        if _COVER_FILLING[0]:
            return          # 已经有一轮在跑，别重复起线程
        _COVER_FILLING[0] = True
    try:
        _fill_missing_covers(courses)
        _save_json("courses_cache.json",
                   {"ts": _COURSE_CACHE["ts"], "courses": courses,
                    "user": _nick()})
    except Exception as e:
        _log("后台补充封面失败: %s" % e, "WARNING")
    finally:
        with _LOCK:
            _COVER_FILLING[0] = False


def _nick():
    c = _client()
    return ((c.user_info or {}).get("nickName", "") if c else "") or ""


def _preview_ok():
    """未登录、但正在恢复的就是缓存所属账号时，允许先把缓存列表端上去。

    自动恢复要打一次网络验 Token，通常 1 秒上下；这段时间界面本来只能转圈，
    而课程列表早就在磁盘里了。先给内容、后台继续恢复，冷启动观感差别很大。
    """
    with _LOCK:
        return (_STATE.get("auto") == "pending"
                and bool(_COURSE_CACHE["raw"])
                and bool(_COURSE_CACHE.get("user"))
                and _COURSE_CACHE.get("user") == _STATE.get("autoName"))


def api_courses(force=False):
    if not _client():
        if _preview_ok():
            with _LOCK:
                raw = list(_COURSE_CACHE["raw"])
            return {
                "ok": True,
                "courses": [_slim_course(i, c) for i, c in enumerate(raw)],
                "cached": True,
                "preview": True,
                "coversPending": False,
                "age": int(time.time() - _COURSE_CACHE["ts"]),
            }
        raise RuntimeError("请先登录")
    now = time.time()
    fresh = _COURSE_CACHE["raw"] and (now - _COURSE_CACHE["ts"] < COURSE_TTL)

    if fresh and not force:
        with _LOCK:
            _STATE["courses"] = list(_COURSE_CACHE["raw"])
        _apply_covers(_COURSE_CACHE["raw"])
        pending = any(not (c.get("imageUrl") or c.get("photo")) and not c.get("_coverChecked")
                      for c in _COURSE_CACHE["raw"])
        if pending:
            threading.Thread(target=_bg_fill_covers, args=(_COURSE_CACHE["raw"],),
                             name="covers", daemon=True).start()
        return {
            "ok": True,
            "courses": [_slim_course(i, c) for i, c in enumerate(_COURSE_CACHE["raw"])],
            "cached": True,
            "age": int(now - _COURSE_CACHE["ts"]),
            "coversPending": pending,
        }

    courses = _client().get_my_courses() or []
    _apply_covers(courses)
    _COURSE_CACHE["raw"] = courses
    _COURSE_CACHE["ts"] = time.time()
    _COURSE_CACHE["user"] = _nick()
    with _LOCK:
        _STATE["courses"] = list(courses)
    # 落盘：下次冷启动可直接秒开，不用等网络
    _save_json("courses_cache.json", {"ts": _COURSE_CACHE["ts"], "courses": courses,
                                      "user": _COURSE_CACHE["user"]})

    # 缺封面的课程丢到后台补，不拖慢首屏
    pending = any(not (c.get("imageUrl") or c.get("photo")) and not c.get("_coverChecked")
                  for c in courses)
    if pending:
        threading.Thread(target=_bg_fill_covers, args=(courses,), name="covers",
                         daemon=True).start()

    return {"ok": True, "courses": [_slim_course(i, c) for i, c in enumerate(courses)],
            "cached": False, "coversPending": pending}



def _restore_course_cache():
    """进程启动时把上次的课程列表读回来，冷启动也能瞬间出列表。"""
    data = _load_json("courses_cache.json")
    if not data:
        return
    try:
        item = data[0] if isinstance(data, list) else data
        courses = item.get("courses") or []
        if courses:
            _COURSE_CACHE["raw"] = courses
            _COURSE_CACHE["ts"] = float(item.get("ts") or 0)
            _COURSE_CACHE["user"] = item.get("user") or ""
            _log("已载入本地课程缓存（%d 门）" % len(courses), "INFO")
    except Exception:
        pass


_SIGN_TYPE_MAP = {"1": "普通", "2": "手势", "3": "二维码"}
_SIGN_STATUS_MAP = {"0": "未签到", "1": "已签到", "2": "迟到", "3": "请假", "4": "病假", "5": "事假"}


def _slim_signs(signs):
    out = []
    for i, s in enumerate(signs or []):
        st = str(s.get("myStatus", "0"))
        out.append({
            "i": i,
            "sid": s.get("signId", ""),
            "date": s.get("teachDate", ""),
            "title": s.get("teachTitle", ""),
            "type": _SIGN_TYPE_MAP.get(str(s.get("signType", "")), "?"),
            "signType": str(s.get("signType", "")),
            "status": st,
            "statusText": _SIGN_STATUS_MAP.get(st, "?"),
            "time": s.get("mySignTime", ""),
            "start": s.get("startTime", ""),
            "end": s.get("endTime", ""),
        })
    return out


def _save_sign_cache():
    """签到缓存落盘，App 重启后仍能秒开上次的签到列表。"""
    with _LOCK:
        items = [(k, v) for k, v in _SIGN_CACHE.items()]
    items.sort(key=lambda kv: kv[1].get("ts", 0), reverse=True)
    _save_json("signs_cache.json", {k: v for k, v in items[:8]})


def _restore_sign_cache():
    data = _load_json("signs_cache.json")
    if isinstance(data, dict):
        with _LOCK:
            for k, v in data.items():
                if isinstance(v, dict) and v.get("signs"):
                    _SIGN_CACHE[k] = v
        if data:
            _log("已载入 %d 门课程的签到缓存" % len(data), "INFO")


def api_sign_list(idx, force=False, full=False):
    _need_login()
    course = _course_by_index(idx)
    key = course.get("courseInfoId", "") or str(idx)
    now = time.time()

    if not force:
        hit = _SIGN_CACHE.get(key)
        if hit:
            # 缓存存在就立刻返回（哪怕过期），前端随后再静默拉一次最新的。
            # 这样点"签到"是瞬时打开，不会先卡 2 秒白屏。
            with _LOCK:
                _STATE["signs"] = list(hit["signs"])
            return {
                "ok": True,
                "signs": _slim_signs(hit["signs"]),
                "course": _slim_course(idx, course),
                "cached": True,
                "stale": (now - hit["ts"]) > SIGN_TTL,
                "age": int(now - hit["ts"]),
            }

    # 同一门课同时只跑一次全量查询：用户连点刷新 / 前端自动补一次，
    # 都不会重复打几十个接口（原来是两份并发在打架，越点越慢）。
    with _SIGN_LOCKS.setdefault(key, threading.Lock()):
        hit = _SIGN_CACHE.get(key)
        if hit and hit["ts"] >= now:
            with _LOCK:
                _STATE["signs"] = list(hit["signs"])
            return {"ok": True, "signs": _slim_signs(hit["signs"]),
                    "course": _slim_course(idx, course), "cached": True, "stale": False}

        client = _client()
        # 带上上一份结果做增量：老课堂、已终态且早已结束的签到不再重复查询
        signs = sign_mod.get_signs(
            client,
            course.get("classId", ""),
            course.get("courseInfoId", ""),
            course.get("courseId", ""),
            # 手动刷新走全量：增量会跳过很久以前的课堂，那些课堂如果被
            # 老师事后开了补签是看不到的，所以"用户主动刷新"必须查全
            prev=None if full else (hit or {}).get("signs"),
        ) or []
        _SIGN_CACHE[key] = {"ts": time.time(), "signs": signs}
        with _LOCK:
            _STATE["signs"] = list(signs)
        _save_sign_cache()
        absent = sum(1 for s in signs if str(s.get("myStatus")) == "0")
        log_line = "签到记录已更新：%d 条" % len(signs)
        if absent:
            log_line += "，未签 %d 条" % absent
        _log(log_line, "SUCCESS")
    return {"ok": True, "signs": _slim_signs(signs),
            "course": _slim_course(idx, course), "cached": False, "stale": False}


def _signs_for(course, idx):
    """按课程取签到原始数据，不再依赖全局 _STATE["signs"]。

    全局那份会被"最后完成的请求"覆盖：A 课刚查完、用户已切到 B 课，
    这时点补签就会拿 A 的签到配上 B 的 classId 请求，属于串课。
    """
    key = course.get("courseInfoId", "") or str(idx)
    hit = _SIGN_CACHE.get(key)
    if hit and hit.get("signs"):
        return list(hit["signs"])
    return sign_mod.get_signs(_client(), course.get("classId", ""),
                              course.get("courseInfoId", ""),
                              course.get("courseId", "")) or []



def _mark_signed(course, sign_ids, idx=-1):
    """补签成功后就地更新缓存状态，避免下次进入又走一遍几十个接口的慢查询。"""
    key = course.get("courseInfoId", "") or (str(idx) if idx >= 0 else "")
    hit = _SIGN_CACHE.get(key)
    if not hit:
        return
    ids = set(sign_ids)
    for s in hit["signs"]:
        if s.get("signId") in ids:
            s["myStatus"] = "1"
            s["mySignTime"] = s.get("mySignTime") or time.strftime("%Y-%m-%d %H:%M:%S")
    hit["ts"] = time.time()
    _save_sign_cache()


def _pick_sign(course, idx, sign_idx=0, sid=""):
    """定位到具体某条签到：优先按 signId，没有才退回序号。

    列表是并发查询出来的，同一天有好几条时先后顺序并不固定；
    前端如果只传序号，刷新一次就可能指到隔壁那条上（补签会写错记录）。
    """
    signs = _signs_for(course, idx)
    sid = str(sid or "")
    if sid:
        for i, s in enumerate(signs):
            if str(s.get("signId") or "") == sid:
                return signs, i
        raise RuntimeError("这条签到已不在列表里，请刷新后重试")
    try:
        i = int(sign_idx)
    except Exception:
        raise RuntimeError("签到序号无效")
    if i < 0 or i >= len(signs):
        raise RuntimeError("签到项超出范围，请先刷新签到列表")
    return signs, i


def api_sign_roster(idx, sign_idx, sid=""):
    """某次签到的全班花名册：谁签了、几点签的、谁没签。

    服务端把名单拆成两个接口存：
    - courseFaceTeachSignStudent/page/listAll：只返回"已有考勤记录"的人
      （已签到 / 迟到 / 请假），没签到的人压根不在里面
    - courseFaceTeachSignStudent/page/notSign：只返回没签到的人
    两边按 studentId 合并才是完整花名册，单看一个会以为全班都签了。
    """
    _need_login()
    course = _course_by_index(idx)
    signs, sign_idx = _pick_sign(course, idx, sign_idx, sid)
    s = signs[sign_idx]
    sign_id = s.get("signId") or ""
    if not sign_id:
        raise RuntimeError("这条签到缺少 signId，请刷新列表")

    class_id = course.get("classId", "")
    client = _client()
    me_id = str(course.get("studentId") or client.stu_id or "")

    def _fetch(path):
        try:
            r = client.api_get(path, {
                "signId": sign_id, "classId": class_id,
                "pageNum": "1", "pageSize": "300",
            })
            return client.extract_rows(r) or []
        except Exception as e:
            _log("花名册查询失败(%s): %s" % (path.rsplit("/", 1)[-1], e), "WARNING")
            return []

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_have = pool.submit(_fetch, "spoc/courseFaceTeachSignStudent/page/listAll")
        f_miss = pool.submit(_fetch, "spoc/courseFaceTeachSignStudent/page/notSign")
        have, miss = f_have.result(), f_miss.result()

    merged = {}
    for r in have + miss:
        sid = str(r.get("studentId") or "")
        if not sid or sid in merged:
            continue
        st = r.get("signResultType")
        st = str(st) if st is not None else "0"
        merged[sid] = {
            "name": r.get("studentName") or "",
            "no": r.get("studentNo") or "",
            "status": st,
            "time": r.get("createTime") or r.get("signTime") or "",
            "me": sid == me_id,
        }

    students = sorted(merged.values(), key=lambda x: (x.get("no") or "", x.get("name") or ""))
    stats = {"total": len(students), "signed": 0, "late": 0, "leave": 0, "absent": 0}
    for x in students:
        st = x["status"]
        if st == "1":
            stats["signed"] += 1
        elif st == "2":
            stats["late"] += 1
        elif st in ("3", "4", "5"):
            stats["leave"] += 1
        else:
            stats["absent"] += 1
        x["statusText"] = _SIGN_STATUS_MAP.get(st, "未知")

    me = next((x for x in students if x.get("me")), None)
    return {
        "ok": True,
        "sign": {
            "date": s.get("teachDate", ""),
            "title": s.get("teachTitle", ""),
            "type": _SIGN_TYPE_MAP.get(str(s.get("signType", "")), "?"),
            "start": s.get("startTime", ""),
            "end": s.get("endTime", ""),
        },
        "stats": stats,
        "students": students,
        "me": me,
    }


def api_sign_set_status(idx, sign_idx, sid="", status="1"):
    """改签：把自己这条签到记录的出勤状态改成指定值。

    只改自己——传进来的 studentId 一律按当前账号覆盖，不信任前端给的。
    能改的时间窗和签到自己一样窄：服务端对已结束的签到连更新一起拒，
    所以签到一结束，这里会和补签一样失败。
    """
    _need_login()
    st = str(status)
    if st not in ("1", "2", "3", "4", "5"):
        raise RuntimeError("状态值不合法")

    course = _course_by_index(idx)
    signs, sign_idx = _pick_sign(course, idx, sign_idx, sid)
    s = signs[sign_idx]
    sign_id = s.get("signId") or ""
    if not sign_id:
        raise RuntimeError("这条签到缺少 signId，请刷新列表")

    class_id = course.get("classId", "")
    client = _client()
    me_id = str(course.get("studentId") or client.stu_id or "")
    info = client.user_info or {}

    rec = {}
    for path in ("spoc/courseFaceTeachSignStudent/page/listAll",
                 "spoc/courseFaceTeachSignStudent/page/notSign"):
        try:
            r = client.api_get(path, {
                "signId": sign_id, "classId": class_id, "studentId": me_id,
                "pageNum": "1", "pageSize": "100",
            })
            rows = client.extract_rows(r) or []
        except Exception as e:
            _log("改签查记录失败(%s): %s" % (path.rsplit("/", 1)[-1], e), "WARNING")
            continue
        # 服务端可能忽略 studentId 过滤，本地再筛一遍，别改到同学头上
        rows = [x for x in rows
                if not me_id or not x.get("studentId") or str(x.get("studentId")) == me_id]
        # 优先取带 id 的正式考勤行，只有它走得通 PUT 更新
        pick = next((x for x in rows if x.get("id")), rows[0] if rows else None)
        if pick:
            rec = pick
            break

    payload = {
        "id": rec.get("id") or "",
        "signId": sign_id,
        "signResultType": st,
        "classId": class_id,
        "courseId": course.get("courseId", ""),
        "courseInfoId": course.get("courseInfoId", ""),
        "teachId": s.get("teachId") or "",
        "studentId": me_id,
        "studentName": rec.get("studentName") or info.get("nickName", ""),
        "studentNo": rec.get("studentNo") or info.get("userName", ""),
        "gesture": s.get("gesture") or "",
    }
    res = sign_mod.do_sign_action(client, payload)
    ok = bool(res and res.get("code") == 200)
    if ok:
        # 本地缓存跟着改，否则列表还显示旧状态，用户会以为没生效
        with _LOCK:
            s["myStatus"] = st
            if st != "0":
                s["mySignTime"] = s.get("mySignTime") or time.strftime("%Y-%m-%d %H:%M:%S")
        _save_sign_cache()
    _log("[改签] signId=%s -> %s: %s" % (sign_id, st, res.get("msg", "")),
         "INFO" if ok else "WARNING")
    return {"ok": ok, "code": res.get("code") if res else 0,
            "msg": (res or {}).get("msg", "请求失败"),
            "status": st}


def api_sign_one(idx, sign_idx, sid=""):
    """补签：给一条「已结束、本人没有考勤记录」的签到补上。

    硬闯「新建记录」这条路已经被服务端封死了（POST 一律返回
    「签到时间已结束！」），所以这里走的是另一条实测可行的路：
    临时把签到自身的 endTime 推到未来 → POST 建记录 → 立刻改回原值。

    服务端的时间校验只认 endTime、不看 state（改完 endTime 后 state 仍是 2，
    POST 照样放行），这是整条链路成立的原因。改动细节在
    ZjyClient._open_sign_window / _restore_sign_window 里。

    注意：窗口期（默认 60 秒）内同班其他人也能签到，所以窗口开得短，
    并且无论 POST 成功与否都会在 finally 里恢复原时间。
    """
    _need_login()
    course = _course_by_index(idx)
    signs, sign_idx = _pick_sign(course, idx, sign_idx, sid)
    s = signs[sign_idx]
    sign_id = str(s.get("signId") or "")
    if not sign_id:
        raise RuntimeError("这条签到缺少 signId，请刷新列表")

    status = s.get("myStatus")
    if status is None:
        status = s.get("status")
    if str(status) == "1":
        return {"ok": True, "msg": "已签到，无需补签", "sid": sign_id, "skipped": True}

    client = _client()
    sign_type = str(s.get("signType") or "")
    gesture = str(s.get("gesture") or "")
    # 手势签到必须带服务端下发的轨迹，列表里通常是空的，单独补一次详情
    if sign_type == "2" and not gesture:
        try:
            d = client.api_get("spoc/courseFaceTeachSign/%s" % sign_id)
            gesture = ((d or {}).get("data") or {}).get("gesture") or ""
        except Exception:
            gesture = ""

    res = sign_mod.one_click_sign(client, {
        "signId": sign_id,
        "signType": sign_type,
        "teachId": s.get("teachId") or "",
        "classId": course.get("classId", ""),
        "courseId": course.get("courseId", ""),
        "courseInfoId": course.get("courseInfoId", ""),
        "isEnded": True,
        "gesture": gesture,
    }) or {}
    ok = bool(res.get("code") == 200)
    msg = res.get("msg", "请求失败")
    if not ok and "未开始" in msg:
        # 还没开始的签到本来就签不了，别让用户以为补签坏了
        msg = "这次签到还没开始，到点直接签到即可"
    if ok:
        _mark_signed(course, [sign_id], idx)
    _log("[补签] signId=%s: %s" % (sign_id, res.get("msg", "")),
         "SUCCESS" if ok else "WARNING")
    return {"ok": ok, "code": res.get("code", 0), "msg": msg, "sid": sign_id}


def _qr_matrix(payload):
    """把扫码内容编成二维码矩阵（1=黑），交给前端 canvas 画。

    用 qrcode 库而不是自己写编码器：版本选择、纠错块、掩码都是容易错的地方。
    库不可用时返回 (None, 0)，前端会退化成只显示原始文本，不假装画了一个假码。
    """
    try:
        import qrcode
    except Exception as e:
        _log("二维码库不可用：%s" % e, "WARNING")
        return None, 0
    try:
        q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                          box_size=1, border=0)
        q.add_data(payload)
        q.make(fit=True)
        m = q.get_matrix()
        return [[1 if c else 0 for c in row] for row in m], len(m)
    except Exception as e:
        _log("二维码生成失败：%s" % e, "WARNING")
        return None, 0


def _qr_stamp(number):
    """qrCodeNumber 是毫秒时间戳，反推这张码是什么时候刷出来的。"""
    try:
        v = int(str(number)[:13])
    except Exception:
        return ""
    if v < 1000000000000:
        return ""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(v / 1000.0))


def _qr_obj(resp):
    """把 generateQrCode 的各种返回形状统一成一个 dict。

    实测返回 {code:200, msg:"{...}", data:null}，msg 是 JSON 字符串；
    老版本和别的域见过 data 直接给对象、或整个响应就是对象，都兜一下。
    """
    if not isinstance(resp, dict):
        return None
    for key in ("msg", "data"):
        v = resp.get(key)
        if isinstance(v, dict) and v.get("qrCodeNumber"):
            return v
        if isinstance(v, str) and v.strip().startswith("{"):
            try:
                o = json.loads(v)
                if isinstance(o, dict) and o.get("qrCodeNumber"):
                    return o
            except Exception:
                pass
    if resp.get("qrCodeNumber"):
        return resp
    return None


def api_sign_ticket(idx, sign_idx, sid=""):
    """单次签到的"凭证"：手势轨迹 / 二维码内容。

    数据来源都是签到详情 spoc/courseFaceTeachSign/{signId}：
    - 手势 gesture 只在详情里有，列表接口 attendClass 恒为 null，形如 [0,3,6,7,8,5]
    - 二维码 qrCode 是 JSON 字符串，qrCodeNumber 才是真正的扫码内容

    二维码分两种情况：
    - 进行中（state=1）：详情里那张可能是几十分钟前刷的，已经失效。
      这时调 generateQrCode 向平台要当前这张（官方每 20 秒换一次）。
      这个接口只是"取当前码"，不会把老师投屏上的码顶掉，可以放心调。
    - 已结束（state=2）：平台不再刷新，详情里就是当时最后一张，调 generateQrCode
      反而会拿到一个"现在"的时间戳，扫了也是无效的，所以不再请求。
    """
    _need_login()
    course = _course_by_index(idx)
    signs, sign_idx = _pick_sign(course, idx, sign_idx, sid)
    s = signs[sign_idx]
    sign_id = s.get("signId") or ""
    if not sign_id:
        raise RuntimeError("这条签到缺少 signId，请刷新列表")

    client = _client()
    d = client.api_get("spoc/courseFaceTeachSign/%s" % sign_id)
    if not d or str(d.get("code")) != "200" or not d.get("data"):
        raise RuntimeError((d or {}).get("msg") or "取签到详情失败")
    dd = d["data"]

    sign_type = str(dd.get("signType") or s.get("signType") or "")
    start = dd.get("startTime") or s.get("startTime") or ""
    end = dd.get("endTime") or s.get("endTime") or ""
    state = str(dd.get("state") if dd.get("state") is not None else "")
    teach_id = dd.get("teachId") or s.get("teachId") or ""

    if state in ("0", "1", "2"):
        # 0 未开始 / 1 进行中 / 2 已结束，平台自己维护得比时间窗准
        live = state == "1"
    else:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        live = (not start or now >= str(start)) and (not end or now <= str(end))

    out = {
        "ok": True,
        "signId": sign_id,
        "signType": sign_type,
        "type": _SIGN_TYPE_MAP.get(sign_type, "?"),
        "title": dd.get("title") or s.get("teachTitle") or "",
        "start": start,
        "end": end,
        "state": state,
        "live": live,
        "signCount": dd.get("signCount"),
    }

    if sign_type == "2":
        # gesture 转成 1-based 的九宫格序号串：行优先 1 2 3 / 4 5 6 / 7 8 9
        raw = dd.get("gesture") or s.get("gesture") or ""
        seq = sign_mod.convert_gesture(raw) if raw else ""
        seq = "".join(ch for ch in str(seq) if ch.isdigit()) if seq else ""
        out["gesture"] = seq
        out["gestureText"] = " → ".join(seq) if seq else ""
        if not seq:
            out["note"] = "这条签到没有记录手势轨迹，可能老师发起的是免手势的普通签到"

    if sign_type == "3":
        payload = ""
        obj = None
        if live:
            try:
                obj = _qr_obj(client.api_get(
                    "spoc/courseFaceTeachSign/generateQrCode/%s" % sign_id,
                    {"teachId": teach_id}))
            except Exception as e:
                _log("取当前二维码失败：%s" % e, "WARNING")
        if not obj:
            raw = dd.get("qrCode") or ""
            if raw:
                try:
                    obj = json.loads(raw) if isinstance(raw, str) else raw
                except Exception:
                    obj = None
                if not isinstance(obj, dict):
                    payload = str(raw)
        if obj and not payload:
            # 扫码认的就是这串：平台把签到 id 和编号一起编进码里，
            # 学生端扫到后直接 parse 就知道是哪次签到、哪个编号
            payload = json.dumps(obj, separators=(",", ":"), ensure_ascii=False)
            out["refreshSec"] = obj.get("time") or 0
            out["autoRefresh"] = str(obj.get("isRefresh") or "0") == "1"

        number = str((obj or {}).get("qrCodeNumber") or dd.get("qrCodeNumber") or "")
        out["qrPayload"] = payload
        out["qrNumber"] = number
        out["qrStamp"] = _qr_stamp(number)
        out["fromLive"] = bool(live and obj and obj.get("qrCodeNumber"))
        if payload:
            mat, size = _qr_matrix(payload)
            out["qrMatrix"] = mat
            out["qrSize"] = size
        else:
            out["note"] = "服务端没有返回这张签到的二维码内容"

    return out


# ==================== 作业 / 考试 ====================

def _exam_state_of(submit, score):
    """0 未提交 / 1 已提交待批改 / 2 已批改出分。"""
    if not submit:
        return 0
    sc = str(score if score is not None else "").strip()
    if sc and sc not in ("-", "None"):
        return 2
    return 1


def _exam_choice_letter(i):
    return chr(65 + i) if 0 <= i < 26 else str(i)


def _exam_time_window(client, course, exam_id):
    """读作业当前的时间窗设置（未开始/已截止也能读到）。读不到返回 None。"""
    vo = client.api_post("spoc/classExam/v2/examTimeInfo", {
        "classId": course.get("classId", ""), "courseId": course.get("courseId", ""),
        "courseInfoId": course.get("courseInfoId", ""),
        "examId": exam_id, "isGroup": 0,
    }) or {}
    t = ((vo.get("data") or {}).get("timeSettingVo") or {})
    if not t.get("startTime") or not t.get("endTime"):
        return None
    return t


def _exam_row(client, course, exam_id):
    """在 answeredExamList 里找到这份作业的原始行（name/typeId/categoryId 等）。"""
    for cat in ("1", "2", "3"):
        r = client.api_get("spoc/exam/answeredExamList", {
            "classId": course.get("classId", ""), "courseInfoId": course.get("courseInfoId", ""),
            "courseId": course.get("courseId", ""), "categoryId": cat, "flag": "-1",
            "pageNum": "1", "pageSize": "100",
        }) or {}
        for row in (r.get("rows") or []):
            if str(row.get("id") or "") == str(exam_id):
                return row
    return None


def _exam_out_of_window(start, end):
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    return bool((start and str(start) > now) or (end and str(end) < now))


def _exam_window_open(client, course, exam_id, seconds=600):
    """临时把作业时间窗放开：已截止→把 endTime 推到未来；未开始→把 startTime 提前到现在。

    和补签同一思路（平台的时间校验只认作业自身的时间窗）。
    拿不到原值或本来就处于作答时间内则不动，返回 None；成功返回原值 dict 供恢复。
    """
    t = _exam_time_window(client, course, exam_id)
    if not t:
        return None
    orig_start, orig_end = str(t.get("startTime")), str(t.get("endTime"))
    if not _exam_out_of_window(orig_start, orig_end):
        return None
    now = time.time()
    now_s = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
    new_start, new_end = orig_start, orig_end
    if orig_end < now_s:
        new_end = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now + seconds))
    if orig_start > now_s:
        new_start = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - 60))
    row = _exam_row(client, course, exam_id) or {}
    body = {
        "categoryId": str(row.get("categoryId") or "1"),
        "classId": course.get("classId", ""), "courseId": course.get("courseId", ""),
        "courseInfoId": course.get("courseInfoId", ""),
        "examId": exam_id, "examName": str(row.get("name") or ""),
        "startTime": new_start, "endTime": new_end,
        "state": str(t.get("state") or "0"),
        "typeId": str(row.get("typeId") or "1"),
        "isEvaluation": t.get("isEvaluation") or None,
        "isPL": 1,
    }
    res = client.api_post("spoc/classExam", body) or {}
    if res.get("code") != 200:
        return None
    return {
        "start": orig_start, "end": orig_end,
        "state": str(t.get("state") or "0"),
        "typeId": str(row.get("typeId") or "1"),
        "categoryId": str(row.get("categoryId") or "1"),
        "name": str(row.get("name") or ""),
        "isEvaluation": t.get("isEvaluation") or None,
    }


def _exam_window_restore(client, course, exam_id, orig):
    """把作业时间窗改回原值。返回是否成功。"""
    if not orig:
        return True
    body = {
        "categoryId": orig.get("categoryId", "1"),
        "classId": course.get("classId", ""), "courseId": course.get("courseId", ""),
        "courseInfoId": course.get("courseInfoId", ""),
        "examId": exam_id, "examName": orig.get("name", ""),
        "startTime": orig["start"], "endTime": orig["end"],
        "state": orig.get("state", "0"),
        "typeId": orig.get("typeId", "1"),
        "isEvaluation": orig.get("isEvaluation"),
        "isPL": 1,
    }
    try:
        res = client.api_post("spoc/classExam", body) or {}
        return res.get("code") == 200
    except Exception:
        return False


def api_exam_list(idx):
    """当前课程的作业 / 考试 / 测验列表。"""
    _need_login()
    course = _course_by_index(idx)
    client = _client()
    ctype = str(course.get("_courseType") or "SPOC").upper()
    from answer import get_course_exams_list
    exams = get_course_exams_list(
        client, course.get("classId", ""), course.get("courseInfoId", ""),
        course.get("courseId", ""), ctype) or []
    out = []
    for i, e in enumerate(exams):
        out.append({
            "i": i,
            "id": str(e.get("examId") or e.get("id") or ""),
            "title": str(e.get("title") or ""),
            "type": str(e.get("type") or "作业"),
            "categoryId": str(e.get("categoryId") or "1"),
            "state": _exam_state_of(bool(e.get("submit")), e.get("score")),
            "score": str(e.get("score") or "-"),
            "totalScore": str(e.get("totalScore") or ""),
            "startTime": str(e.get("startTime") or ""),
            "endTime": str(e.get("endTime") or ""),
            "submitTime": str(e.get("submitTime") or ""),
        })
    return {"ok": True, "exams": out, "course": _slim_course(idx, course)}


def _exam_fetch_questions(client, cid, exam_id, record):
    """取一份作业的题目（含答案/我的作答）。只读，不创建作答记录。

    返回 (questions, rec_err)：rec_err 非空表示平台读这条记录的作答时返回了错误
    （例如提交时作答没存进去，平台回「操作失败，请刷新重试」）。
    """
    task_id = str((record or {}).get("id") or "")
    questions = []
    rec_err = ""
    if not task_id:
        # 只读进入：拿 taskId + 题面，不会留下作答记录（已实测）
        rd = client.api_post("spoc/file/exam/detail/with/student", {
            "examId": exam_id, "classId": cid, "device": "2", "groupId": "0"}) or {}
        task_id = str((rd.get("data") or {}).get("taskId") or "")
    if task_id:
        pr = client.api_get("spoc/taskExamProblemRecord/examRecordPaperList", {
            "taskId": task_id, "groupId": "", "examId": exam_id,
            "classId": cid, "userId": str(client.stu_id or "")}) or {}
        data = pr.get("data")
        if isinstance(data, list):
            questions = data
        elif record and pr.get("code") not in (None, 200):
            rec_err = str(pr.get("msg") or "平台读取作答记录失败")
    if not questions:
        # 只读兜底：不带答案的题面（考试类可能因未到作答时间而拿不到）
        pr = client.api_get("spoc/exam/paper", {"id": exam_id, "classId": cid}) or {}
        questions = pr.get("questions") or []
    return questions, rec_err


def api_exam_detail(idx, exam_id):
    """单份作业详情：题目、我的作答、标准答案。只读，不创建作答记录。"""
    _need_login()
    course = _course_by_index(idx)
    client = _client()
    cid = course.get("classId", "")
    cii = course.get("courseInfoId", "")
    coid = course.get("courseId", "")
    ctype = str(course.get("_courseType") or "SPOC").upper()
    exam_id = str(exam_id or "").strip()
    if not exam_id:
        raise RuntimeError("缺少作业编号")
    if ctype != "SPOC":
        raise RuntimeError("暂只支持 SPOC 课程")

    ir = client.api_get("spoc/exam/info", {
        "id": exam_id, "classId": cid, "courseId": coid, "courseInfoId": cii}) or {}
    info = ir.get("data") or {}

    rl = client.api_get("spoc/exam/record/list", {"examId": exam_id, "classId": cid}) or {}
    rows = client.extract_rows(rl) or []
    record = rows[0] if rows else None

    questions, rec_err = _exam_fetch_questions(client, cid, exam_id, record)
    if not questions and not record:
        # 已截止 / 未开始：平台返回「非作答时间禁止进入！」→ 临时放开时间窗读一次，读完立即恢复
        win = _exam_window_open(client, course, exam_id, seconds=180)
        if win:
            try:
                questions, rec_err = _exam_fetch_questions(client, cid, exam_id, record)
            finally:
                _exam_window_restore(client, course, exam_id, win)

    out_q = []
    for qi, q in enumerate(questions):
        if not isinstance(q, dict):
            continue
        tid = str(q.get("typeId") or "")
        opts = []
        dj = q.get("dataJson")
        try:
            arr = json.loads(dj) if isinstance(dj, str) else (dj or [])
        except Exception:
            arr = []
        ans_text = "" if q.get("answer") is None else str(q.get("answer"))
        if tid == "7":
            # 匹配/选填：answer 字段其实是候选列表 optionAnswer(JSON)，不是正确答案。
            # 候选当选项展示；正确作答是 dataJson 每空的 optionSelectContent(SortOrder 逗号连接)
            cand = q.get("answer")
            try:
                cand = json.loads(cand) if isinstance(cand, str) else (cand or [])
            except Exception:
                cand = []
            if isinstance(cand, dict):
                cand = cand.get("right") or []
            if isinstance(cand, list) and cand:
                try:
                    cand = sorted([x for x in cand if isinstance(x, dict)],
                                  key=lambda x: int(x.get("SortOrder") or 0))
                except Exception:
                    pass
                for ci, o in enumerate(cand):
                    opts.append({"label": _exam_choice_letter(ci),
                                 "text": str(o.get("optionAnswerContent") or ""),
                                 "sort": str(o.get("SortOrder"))})
            picks = []
            if isinstance(arr, list):
                for it in arr:
                    if isinstance(it, dict):
                        v = it.get("optionSelectContent")
                        picks.append("" if v in (None, "") else str(v))
            ans_text = ",".join(picks) if any(picks) else ""
        elif isinstance(arr, list) and arr:
            try:
                arr = sorted([x for x in arr if isinstance(x, dict)],
                             key=lambda x: int(x.get("SortOrder") or 0))
            except Exception:
                pass
            for oi, o in enumerate(arr):
                opts.append({"label": _exam_choice_letter(oi),
                             "text": str(o.get("Content") or "")})
        out_q.append({
            "no": qi + 1,
            "typeId": tid,
            "title": str(q.get("title") or ""),
            "options": opts,
            "answer": ans_text,
            "recordAnswer": "" if q.get("recordAnswer") is None else str(q.get("recordAnswer")),
            "isRight": q.get("isRight"),
            "score": q.get("score"),
        })

    state = 0
    if record:
        rstat = str(record.get("status") or "")
        score = record.get("score")
        has_score = score not in (None, "", "-", "None")
        state = 2 if (rstat == "2" or has_score) else 1

    out = {
        "ok": True,
        "exam": {
            "id": exam_id,
            "title": str(info.get("name") or (record or {}).get("examName") or ""),
            "totalScore": str(info.get("totalScore") or ""),
            "startTime": str(info.get("startTime") or ""),
            "endTime": str(info.get("endTime") or ""),
            "state": state,
            "score": (str(record.get("score")) if record and record.get("score") is not None else ""),
            "submitTime": str((record or {}).get("submitTime") or ""),
            "examTime": (record or {}).get("examTime"),
            "submitCnt": info.get("answerCount"),
            "hasAnswer": any(bool(q["answer"]) for q in out_q),
        },
        "questions": out_q,
    }
    if record and rec_err:
        # 记录在，但平台读不出这份作答（常见于提交没存进去）→ 明确提示，别让页面显示成一堆空白题
        out["warn"] = (f"平台没有返回这份作业的作答记录（平台提示：{rec_err}），"
                       f"这次提交可能没有保存成功，建议到平台官方端核对。")
    return out


def api_exam_submit(idx, exam_id, category_id="1", title=""):
    """单份作业/考试：复用自动答题链路提交。"""
    _need_login()
    course = _course_by_index(idx)
    client = _client()
    cid = course.get("classId", "")
    cii = course.get("courseInfoId", "")
    coid = course.get("courseId", "")
    ctype = str(course.get("_courseType") or "SPOC").upper()
    exam_id = str(exam_id or "").strip()
    if not exam_id:
        raise RuntimeError("缺少作业编号")

    # 已批改出分的不支持重做；待批改（已提交但未批改）允许重新作答提交
    if ctype == "SPOC":
        rl = client.api_get("spoc/exam/record/list", {"examId": exam_id, "classId": cid}) or {}
        for row in (client.extract_rows(rl) or []):
            stat = str(row.get("status") or "")
            sc = row.get("score")
            if stat == "2" or (sc is not None and str(sc).strip() not in ("", "-", "None")):
                raise RuntimeError("这份已经批改出分了，不支持重做")

    # 已截止 / 未开始：临时放开时间窗，提交完（或失败）立即恢复原值
    win = None
    if ctype == "SPOC":
        win = _exam_window_open(client, course, exam_id, seconds=600)
    ok, msg = False, ""
    try:
        from answer import do_auto_answer_single_exam
        nickname = (client.user_info or {}).get("nickName") or ""
        ok, msg = do_auto_answer_single_exam(
            client, nickname, exam_id, cid, cii, coid, ctype, str(title or ""),
            str(category_id or "1"))
    finally:
        restored = _exam_window_restore(client, course, exam_id, win) if win else True
    if not ok:
        raise RuntimeError(str(msg or "提交失败")[:60])
    out = {"ok": True, "msg": msg or "提交成功"}
    if not restored:
        out["msg"] = (out["msg"] + "（注意：作业时间窗未能恢复原值）")
    return out


# ==================== 课前测验（课堂教学 → 课前 → 测验） ====================
# 与作业是两套接口：作业走 answeredExamList / examRecordPaperList，
# 课前测验走 courseFaceTeachInfo + spoc/test/*（需 Web 头，见 zjy_client.api_get_web）。

def _test_guard(course):
    ctype = str(course.get("_courseType") or "SPOC").upper()
    if ctype != "SPOC":
        raise RuntimeError("暂只支持 SPOC 课程的课前测验")


def api_test_list(idx):
    """当前课程的课前测验列表。"""
    _need_login()
    course = _course_by_index(idx)
    ctype = str(course.get("_courseType") or "SPOC").upper()
    if ctype != "SPOC":
        return {"ok": True, "tests": [], "note": "仅 SPOC 课程有课前测验",
                "course": _slim_course(idx, course)}
    from test_quiz import get_course_tests
    tests = get_course_tests(
        _client(), course.get("classId", ""), course.get("courseId", ""),
        course.get("courseInfoId", "")) or []
    out = []
    for i, t in enumerate(tests):
        out.append({
            "i": i,
            "id": str(t.get("id") or ""),
            "activityId": str(t.get("activityId") or ""),
            "title": str(t.get("title") or ""),
            "teachId": str(t.get("teachId") or ""),
            "teachTitle": str(t.get("teachTitle") or ""),
            "teachDate": str(t.get("teachDate") or ""),
            "startTime": str(t.get("startTime") or ""),
            "endTime": str(t.get("endTime") or ""),
            "totalScore": str(t.get("totalScore") or ""),
            "frequency": t.get("frequency"),
            "answerCount": t.get("answerCount"),
            "state": t.get("state", 0),
            "score": str(t.get("score") or "-"),
            "submitTime": str(t.get("submitTime") or ""),
            "examTime": t.get("examTime"),
            "windowOpen": bool(t.get("windowOpen")),
            "canSubmit": bool(t.get("canSubmit")),
        })
    return {"ok": True, "tests": out, "course": _slim_course(idx, course)}


def api_test_detail(idx, test_id):
    """单次课前测验详情：题目、标准答案、我的作答与得分。只读。"""
    _need_login()
    course = _course_by_index(idx)
    _test_guard(course)
    test_id = str(test_id or "").strip()
    if not test_id:
        raise RuntimeError("缺少测验编号")
    from test_quiz import get_test_detail
    d = get_test_detail(
        _client(), course.get("classId", ""), course.get("courseId", ""),
        course.get("courseInfoId", ""), test_id)
    out = {"ok": True, "kind": "test"}
    out.update(d)
    return out


def api_test_submit(idx, test_id, title="", teach_id="", activity_id=""):
    """自动作答并提交一次课前测验（未作答即可；已截止会先临时开放时间窗再关闭）。"""
    _need_login()
    course = _course_by_index(idx)
    _test_guard(course)
    test_id = str(test_id or "").strip()
    if not test_id:
        raise RuntimeError("缺少测验编号")
    from test_quiz import submit_test
    ok, msg = submit_test(
        _client(), course.get("classId", ""), course.get("courseId", ""),
        course.get("courseInfoId", ""), test_id, str(title or ""),
        str(teach_id or ""), str(activity_id or ""))
    if not ok:
        raise RuntimeError(str(msg or "提交失败")[:60])
    return {"ok": True, "msg": msg or "提交成功"}


_NET_NOISE = (
    "timed out", "timeout", "Connection", "connection", "HTTP 5", "Remote end closed",
    "Max retries", "Broken pipe", "刷新进度", "封面", "get_mp4_duration",
)


def _is_net_noise(msg):
    """一条 ERROR 是不是网络抖动/次要操作失败。

    手机网络下读超时、502、补封面失败都很常见，它们不该让整轮刷课被判成"失败"。
    真正的失败数由 run_speed_course 的统计给出。
    """
    m = str(msg or "")
    return any(k in m for k in _NET_NOISE)


def api_speed_start(idx, mode, scope, star=5, content="好", randomize=False, auto_exam=True):
    _need_login()
    # scope 5 不是刷课，而是课后「课堂评价 + 自我总结」，共用同一套任务卡片
    evaluate_run = (scope == 5)
    # 先把 client 拿到手再置"运行中"：否则这一步抛异常，界面会永远停在"任务执行中"
    client = _client()
    with _LOCK:
        if _STATE["task"] and _STATE["task"].get("running"):
            raise RuntimeError("已有任务正在执行")
        course = _course_by_index(idx)
        _SPEED_STOP.clear()
        speed_course.clear_stop()
        _STATE["task"] = {
            "running": True,
            "label": ("评价：%s" if evaluate_run else "刷课：%s") % course.get("courseName", ""),
            "started": time.strftime("%H:%M:%S"),
            "startedAt": time.time(),
            "done": False,
            "error": "",
        }
    simulate = (mode == 2)
    speed_map = {1: "all", 2: "progress", 3: "discussion", 4: "exam"}
    speed_type = speed_map.get(scope, "all")
    task_label = ("评价：%s" if evaluate_run else "刷课：%s") % course.get("courseName", "")

    def _run():
        err = ""
        seq0 = _SEQ[0]
        try:
            if evaluate_run:
                res = evaluate_mod.run_evaluate(client, course, int(star),
                                                content or "好", bool(randomize))
                if res and res.get("failed"):
                    err = "%d 条提交失败，可重试" % res["failed"]
            else:
                _stats = speed_course.run_speed_course(client, course, speed_type, simulate,
                                                       auto_exam=bool(auto_exam)) or {}
                _bad = int(_stats.get("progress_fail") or 0)
                if _bad:
                    err = "%d 个课件没提交成功（网络波动或限流），再刷一次会自动只补这些" % _bad
        except Exception as e:
            err = str(e)
            _log("任务异常: %s" % e, "ERROR")
        # run_speed_course 内部把异常吞成日志了，这里回看本轮日志里有没有 ERROR。
        # 但网络抖动的 ERROR（超时/5xx/补封面/刷新进度）不该把整轮判成失败，
        # 真正的失败数已经由上面的统计给出，这里只兜底"业务级"错误。
        if not err:
            with _LOG_LOCK:
                bad = [x["m"] for x in _LOGS if x["n"] > seq0 and x["l"] == "ERROR"
                       and not _is_net_noise(x["m"])]
            if bad:
                err = bad[-1]
        # 回读服务端真实进度：列表接口的 studySpeed 是旧快照，不看这一条
        # 很容易误以为"刷完了但进度还是 0"
        if not evaluate_run:
            try:
                if course.get("_courseType") == "SPOC":
                    d = (client.api_get("spoc/courseInfo/stuCourseInfo", {
                        "courseInfoId": course.get("courseInfoId", ""),
                        "classId": course.get("classId", ""),
                    }) or {}).get("data") or {}
                    sp = d.get("studySpeed")
                    if sp not in (None, ""):
                        _log("服务端课程进度：%s%%" % sp,
                             "SUCCESS" if float(sp) >= 100 else "INFO")
            except Exception:
                pass
        label = ("评价：%s" if evaluate_run else "刷课：%s") % course.get("courseName", "")
        with _LOCK:
            _STATE["task"] = {
                "running": False,
                "label": label,
                "started": _STATE["task"].get("started", ""),
                "startedAt": _STATE["task"].get("startedAt", 0),
                "done": True,
                "error": err,
                "stopped": _SPEED_STOP.is_set(),
            }
        _log("任务结束", "SUCCESS" if not err else "ERROR")

    def _notice_ticker():
        """后台时把最新一条进度写进通知栏，不必切回应用看。"""
        while True:
            time.sleep(6)
            with _LOCK:
                alive = bool((_STATE.get("task") or {}).get("running"))
            if not alive:
                return
            with _LOG_LOCK:
                last = _LOGS[-1]["m"] if _LOGS else ""
            txt = last.split("] ", 1)[-1]
            _keep_alive(True, txt[:48] or "正在执行任务…")

    def _run_guarded():
        threading.Thread(target=_notice_ticker, name="notice", daemon=True).start()
        try:
            _run()
        finally:
            # 任务收尾：有值守在挂着就继续用它保活，只刷新文案；否则撤掉前台服务
            if _aw_enabled():
                _keep_alive(True, _aw_notify_text())
            else:
                _keep_alive(False)

    # 必须在主线程、应用仍在前台时启动（Android 12+ 禁止后台启动前台服务）
    _keep_alive(True, task_label + " · 进行中")
    threading.Thread(target=_run_guarded, name="speed", daemon=True).start()
    return {"ok": True, "task": _STATE["task"]}


def api_speed_stop():
    """打断刷课：只在每个条目之间检查，当前正在提交的心跳会正常收尾。"""
    with _LOCK:
        running = bool(_STATE["task"] and _STATE["task"].get("running"))
    if not running:
        return {"ok": False, "msg": "当前没有正在执行的任务"}
    _SPEED_STOP.set()
    speed_course.request_stop()
    _log("已请求停止刷课，等待当前条目收尾…", "WARNING")
    return {"ok": True}



def notif_stop():
    """通知栏「停止」按钮的入口（被 Java 侧直接调用）。

    返回 1 = 已经给在跑的任务发了停止请求；0 = 本来就没有在跑的任务（通知是残留的）；
    -1 = 调用出错。三者要分开：只有 0 才该把前台服务收掉，出错时收掉等于让还在跑的
    任务失去保活。
    """
    try:
        return 1 if api_speed_stop().get("ok") else 0
    except Exception as e:
        _log("通知栏停止失败: %r" % (e,), "WARNING")
        return -1


def api_task():
    with _LOCK:
        return {"ok": True, "task": _STATE["task"]}


def api_login_start():
    with _LOCK:
        if _STATE["login"]["pending"]:
            return {"ok": False, "msg": "登录流程已在进行，请在弹出的页面完成登录"}
        _LOGIN_GEN[0] += 1
        gen = _LOGIN_GEN[0]
        _STATE["login"] = {"pending": True, "url": "", "error": ""}
    sso_url = "%s/h5/?mode=simple&source=15&redirect=%s#/login" % (SSO_BASE, CALLBACK_URL)
    with _LOCK:
        _STATE["login"]["url"] = sso_url
    _log("请在弹出的登录页完成账号密码与验证码", "INFO")
    threading.Thread(target=_wait_callback, args=(gen,), name="login", daemon=True).start()
    return {"ok": True, "url": sso_url}


def api_login_cancel():
    """取消登录：让还在等回调的线程作废退出，避免用户取消后又被偷偷登录。"""
    with _LOCK:
        _LOGIN_GEN[0] += 1
        _STATE["login"] = {"pending": False, "url": "", "error": ""}
    _log("已取消登录", "INFO")
    return {"ok": True}


def _query_token(query):
    """从回调 query 里取出 token。

    SSO 页面是 `location.href = redirect + "?token=" + token` 直接拼的，没有
    encodeURIComponent（见 sso 的 login chunk）。token 里若出现 '+'，parse_qs
    会按表单规则把它变成空格，票就废了，服务端只会回一句「参数异常！」。
    这里只解 %XX，'+' 原样保留。
    """
    for part in query.split("&"):
        k, _, v = part.partition("=")
        if k == "token":
            return unquote(v)
    return ""


class _CbHandler(BaseHTTPRequestHandler):
    """SSO 回调：捕获 redirect 里的 token，并让 WebView 跳回主界面。"""

    def do_GET(self):
        tok = _query_token(urlparse(self.path).query)
        if tok:
            _CB_TOKEN[0] = tok
            body = _success_html().encode("utf-8")
        else:
            body = _waiting_html().encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass


def _success_html():
    back = "http://127.0.0.1:%d/?logged=1" % PORT
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<meta http-equiv='refresh' content='0;url=%s'>"
        "<style>body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;"
        "font-family:-apple-system,sans-serif;background:#f7f8fa}"
        ".c{text-align:center;color:#16a34a;font-size:16px}</style></head>"
        "<body><div class='c'><h2>登录成功</h2><p>正在返回应用…</p></div></body></html>" % back
    )


def _waiting_html():
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<style>body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;"
        "font-family:-apple-system,sans-serif;background:#f7f8fa}"
        ".c{text-align:center;color:#2563eb;font-size:16px}</style></head>"
        "<body><div class='c'><h2>等待登录</h2><p>请完成登录操作</p></div></body></html>"
    )


def _wait_callback(gen):
    from http.server import HTTPServer
    srv = None
    try:
        srv = HTTPServer((CALLBACK_HOST, CALLBACK_PORT), _CbHandler)
    except OSError as e:
        _log("回调端口 %d 启动失败: %s" % (CALLBACK_PORT, e), "ERROR")
        with _LOCK:
            _STATE["login"] = {"pending": False, "url": "", "error": "端口被占用"}
        return

    srv.timeout = 1
    deadline = time.time() + LOGIN_TIMEOUT
    try:
        while time.time() < deadline and not _CB_TOKEN[0] and _LOGIN_GEN[0] == gen:
            srv.handle_request()
    finally:
        srv.server_close()

    if _LOGIN_GEN[0] != gen:
        # 这一轮已被取消或被新一次登录取代，回调里的 token 交回池子，不做登录
        _CB_TOKEN[0] = None
        return

    tok = _CB_TOKEN[0]
    _CB_TOKEN[0] = None
    if not tok:
        _log("登录超时，请重新发起登录", "WARNING")
        with _LOCK:
            _STATE["login"] = {"pending": False, "url": "", "error": "登录超时"}
        return

    _log("已捕获登录回调，正在换取 Token…", "INFO")
    try:
        c = auth._exchange_token(tok)
        if c:
            nick = (c.user_info or {}).get("nickName", "")
            _maybe_clear_user_cache(nick)
            with _LOCK:
                _STATE["client"] = c
                _STATE["login"] = {"pending": False, "url": "", "error": ""}
                _STATE["auto"] = "ok"
            _save_auto(nick)
            _aw_on_login()
        else:
            with _LOCK:
                _STATE["login"] = {"pending": False, "url": "", "error":
                    "Token 换取失败" + ("（%s）" % auth.LAST_TOKEN_ERR if getattr(auth, "LAST_TOKEN_ERR", "") else "")}
    except Exception:
        _log(traceback.format_exc(), "ERROR")
        with _LOCK:
            _STATE["login"] = {"pending": False, "url": "", "error": "登录异常"}


def _save_auto(name):
    """记住"下次启动自动登录哪个账号"；传 None 表示用户主动退出，不再自动恢复。"""
    try:
        with open(os.path.join(APP_DIR or "", "session.json"), "w", encoding="utf-8") as f:
            json.dump({"auto": name or None}, f, ensure_ascii=False)
    except Exception:
        pass


def _load_auto():
    try:
        with open(os.path.join(APP_DIR or "", "session.json"), "r", encoding="utf-8") as f:
            return (json.load(f) or {}).get("auto")
    except Exception:
        return None


def _auto_login(name):
    """后台静默恢复上次账号。失败就停在未登录，不打扰用户。"""
    try:
        res = api_login_saved(name)
        ok = bool(res.get("ok"))
        with _LOCK:
            _STATE["auto"] = "ok" if ok else "fail"
        if not ok:
            _save_auto(None)   # 清掉，免得每次启动都白等一次失败的恢复
            _log("上次登录已失效，请重新登录", "WARNING")
    except Exception as e:
        with _LOCK:
            _STATE["auto"] = "fail"
        _log("自动登录异常: %s" % e, "WARNING")


def _aw_on_login():
    """任何形式的登录成功后调用：清上个账号现场，按配置拉起值守线程。"""
    try:
        auto_sign.notify_login()
        auto_sign.start(_client)
        if _aw_enabled():
            _keep_alive(True, _aw_notify_text())
            _aw_keepalive_start()
    except Exception as e:
        _log("值守线程启动失败: %s" % e, "WARNING")


def api_login_saved(name):
    info = accounts.get_account(name)
    if not info:
        return {"ok": False, "msg": "账号不存在"}
    token = info.get("token", "")
    sso = info.get("ssoToken", "")
    c = ZjyClient(sso_token=sso or None)
    if token and c.apply_token(token):
        _maybe_clear_user_cache((c.user_info or {}).get("nickName") or name)
        with _LOCK:
            _STATE["client"] = c
        _save_auto(name)
        _aw_on_login()
        _log("已用保存的 Token 登录：%s" % (c.user_info or {}).get("nickName", ""), "SUCCESS")
        return {"ok": True}
    if sso and c.refresh_token_from_sso():
        accounts.save_account(c, sso)
        _maybe_clear_user_cache((c.user_info or {}).get("nickName") or name)
        with _LOCK:
            _STATE["client"] = c
        _save_auto(name)
        _aw_on_login()
        _log("Token 已刷新并登录成功", "SUCCESS")
        return {"ok": True}
    return {"ok": False, "msg": "登录已过期，请重新登录"}


def api_logout():
    auto_sign.stop(clear_enabled=False)   # 停值守；开关状态保留，登录回来接着用
    _aw_keepalive_stop()
    with _LOCK:
        _STATE["client"] = None
        _STATE["auto"] = "none"
        _STATE["autoName"] = ""
        task_running = bool((_STATE.get("task") or {}).get("running"))
    if not task_running:
        _keep_alive(False)   # 值守没了且没有任务在跑，前台服务一并撤掉
    _save_auto(None)   # 用户主动退出，下次启动不再自动登录
    _clear_user_cache()
    return {"ok": True}


def api_autowatch_get():
    return {"ok": True, **auto_sign.state()}


def api_autowatch_set(enabled=None, threshold=None):
    """改值守开关/阈值。enabled/threshold 传 None 表示不修改这一项。"""
    try:
        if enabled is not None:
            enabled = bool(enabled)
        if threshold is not None:
            threshold = max(0, min(50, int(threshold)))
        auto_sign.configure(enabled, threshold, client_getter=_client)
        # 值守开着 = 前台服务挂着（息屏保活）；关了且没有任务在跑就撤掉
        if enabled is True:
            _keep_alive(True, _aw_notify_text())
            _aw_keepalive_start()
        elif enabled is False:
            _aw_keepalive_stop()
            with _LOCK:
                task_running = bool((_STATE.get("task") or {}).get("running"))
            if not task_running:
                _keep_alive(False)
        return {"ok": True, **auto_sign.state()}
    except Exception as e:
        _log("自动签到设置失败: %r" % (e,), "WARNING")
        return {"ok": False, "msg": "设置失败，请稍后重试"}


def api_delete_account(name):
    ok = accounts.delete_account(name)
    with _LOCK:
        if _STATE["client"] and (_STATE["client"].user_info or {}).get("nickName") == name:
            _STATE["client"] = None
    return {"ok": bool(ok)}


def api_logs(since):
    with _LOG_LOCK:
        items = [x for x in _LOGS if x["n"] > since]
        last = _SEQ[0]
    return {"ok": True, "logs": items, "last": last}


# ==================== HTTP 服务 ====================

_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}


class _Handler(BaseHTTPRequestHandler):
    server_version = "ICVE/1.0"

    # ---------- 基础输出 ----------
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def _static(self, rel):
        base = os.path.abspath(os.path.join(APP_DIR or "", "www"))
        path = os.path.normpath(os.path.join(base, rel.lstrip("/")))
        if path != base and not path.startswith(base + os.sep):
            self._send(403, "forbidden", "text/plain; charset=utf-8")
            return
        try:
            with open(path, "rb") as f:
                data = f.read()
        except Exception:
            self._send(404, "not found", "text/plain; charset=utf-8")
            return
        ext = os.path.splitext(path)[1].lower()
        self._send(200, data, _MIME.get(ext, "application/octet-stream"))

    # ---------- 封面图代理 ----------
    def _img(self, u):
        """代理远程封面并把结果缓存到磁盘。

        直接让 WebView 去连 icve 的图床有两个问题：每张图都要重新建连握手、
        列表滚动时几十张图同时下载，弱网下就是一片空白。这里由本地服务统一拉取、
        落盘缓存，第二次起是纯本地读盘（几毫秒），且离线也能显示。
        """
        if not u:
            self._send(404, b"", "image/png")
            return
        host = (urlparse(u).hostname or "").lower()
        if not u.startswith("http") or not host.endswith("icve.com.cn"):
            self._send(403, b"forbidden", "text/plain; charset=utf-8")
            return
        if not _IMG_DIR:
            self._send(404, b"", "image/png")
            return

        ext = os.path.splitext(urlparse(u).path)[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"):
            ext = ".img"
        name = hashlib.md5(u.encode("utf-8")).hexdigest() + ext
        path = os.path.join(_IMG_DIR, name)

        if not os.path.exists(path):
            # 同一张图可能被多个请求同时触发，用 per-url 锁去重
            with _IMG_LOCK:
                lk = _IMG_LOCKS.setdefault(name, threading.Lock())
            with lk:
                if not os.path.exists(path):
                    try:
                        r = requests.get(u, timeout=8, headers={
                            "User-Agent": "Mozilla/5.0 (Linux; Android 15; Pixel 8)",
                            "Referer": "https://zjy2.icve.com.cn/",
                        })
                        if r.status_code == 200 and r.content:
                            tmp = path + ".part"
                            with open(tmp, "wb") as f:
                                f.write(r.content)
                            os.replace(tmp, path)
                    except Exception as e:
                        _log("封面下载失败: %s" % e, "WARNING")

        try:
            with open(path, "rb") as f:
                data = f.read()
        except Exception:
            self._send(404, b"", "image/png")
            return

        ctype = _MIME.get(ext)
        if not ctype:
            ctype = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=2592000")
        self.end_headers()
        try:
            self.wfile.write(data)
        except Exception:
            pass

    def log_message(self, fmt, *args):
        pass

    # ---------- GET ----------
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        try:
            if path == "/api/state":
                self._json(api_state())
            elif path == "/api/logs":
                since = int((qs.get("since") or ["0"])[0] or 0)
                self._json(api_logs(since))
            elif path == "/api/courses":
                force = (qs.get("force") or ["0"])[0] in ("1", "true")
                self._json(api_courses(force))
            elif path == "/img":
                self._img((qs.get("u") or [""])[0])
            elif path == "/api/task":
                self._json(api_task())
            elif path == "/api/battery":
                self._json(api_battery_status())
            elif path == "/api/autowatch":
                self._json(api_autowatch_get())
            elif path == "/api/exam/list":
                idx = int((qs.get("idx") or ["0"])[0] or 0)
                self._json(api_exam_list(idx))
            elif path == "/api/test/list":
                idx = int((qs.get("idx") or ["0"])[0] or 0)
                self._json(api_test_list(idx))
            elif path in ("/", "/index.html"):
                self._static("index.html")
            elif path.startswith("/api/"):
                self._json({"ok": False, "msg": "未知接口"}, 404)
            else:
                self._static(path)
        except Exception as e:
            _log("接口异常 %s: %s" % (path, e), "ERROR")
            msg = str(e)
            # 业务层抛的是面向用户的中文提示，原样保留；其余异常一律转通用文案，
            # 不把技术细节（异常类名、堆栈、API 响应）暴露到界面
            if not (isinstance(e, RuntimeError) and 0 < len(msg) <= 60):
                msg = "请求失败，请稍后重试"
            self._json({"ok": False, "msg": msg}, 500)

    # ---------- POST ----------
    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            body = {}

        try:
            if path == "/api/login/start":
                self._json(api_login_start())
            elif path == "/api/login/saved":
                self._json(api_login_saved(body.get("name", "")))
            elif path == "/api/login/cancel":
                self._json(api_login_cancel())
            elif path == "/api/logout":
                self._json(api_logout())
            elif path == "/api/autowatch/set":
                en = body.get("enabled")
                en = None if en is None else bool(en)
                th = body.get("threshold")
                th = None if th is None else int(th)
                self._json(api_autowatch_set(en, th))
            elif path == "/api/permissions/open":
                self._json(api_open_perm(body.get("kind", "")))
            elif path == "/api/account/delete":
                self._json(api_delete_account(body.get("name", "")))
            elif path == "/api/sign/list":
                self._json(api_sign_list(int(body.get("idx", 0)), bool(body.get("force")),
                                         bool(body.get("full"))))
            elif path == "/api/sign/roster":
                self._json(api_sign_roster(int(body.get("idx", 0)), int(body.get("sign", 0)),
                                           str(body.get("sid") or "")))
            elif path == "/api/sign/status":
                self._json(api_sign_set_status(int(body.get("idx", 0)), int(body.get("sign", 0)),
                                               str(body.get("sid") or ""),
                                               str(body.get("status") or "1")))
            elif path == "/api/sign/one":
                self._json(api_sign_one(int(body.get("idx", 0)), int(body.get("sign", 0)),
                                        str(body.get("sid") or "")))
            elif path == "/api/sign/ticket":
                self._json(api_sign_ticket(int(body.get("idx", 0)), int(body.get("sign", 0)),
                                           str(body.get("sid") or "")))
            elif path == "/api/exam/detail":
                self._json(api_exam_detail(int(body.get("idx", 0)), str(body.get("id") or "")))
            elif path == "/api/exam/submit":
                self._json(api_exam_submit(
                    int(body.get("idx", 0)), str(body.get("id") or ""),
                    str(body.get("categoryId") or "1"), str(body.get("title") or "")))
            elif path == "/api/test/detail":
                self._json(api_test_detail(int(body.get("idx", 0)), str(body.get("id") or "")))
            elif path == "/api/test/submit":
                self._json(api_test_submit(
                    int(body.get("idx", 0)), str(body.get("id") or ""),
                    str(body.get("title") or ""), str(body.get("teachId") or ""),
                    str(body.get("activityId") or "")))
            elif path == "/api/battery":
                self._json(api_battery_whitelist())
            elif path == "/api/keepalive/probe":
                self._json(api_keepalive_probe())
            elif path == "/api/speed/stop":
                self._json(api_speed_stop())
            elif path == "/api/speed/start":
                self._json(api_speed_start(
                    int(body.get("idx", 0)),
                    int(body.get("mode", 1)),
                    int(body.get("scope", 1)),
                    int(body.get("star", 5) or 5),
                    str(body.get("content") or "好")[:300],
                    bool(body.get("random")),
                    bool(int(body.get("autoExam", 1) or 0)),
                ))
            else:
                self._json({"ok": False, "msg": "未知接口"}, 404)
        except Exception as e:
            _log("接口异常 %s: %s" % (path, e), "ERROR")
            msg = str(e)
            if not (isinstance(e, RuntimeError) and 0 < len(msg) <= 60):
                msg = "请求失败，请稍后重试"
            self._json({"ok": False, "msg": msg}, 500)


def start(app_dir, port=8931):
    """由 Java 层调用：初始化补丁并启动本地服务。"""
    global APP_DIR, PORT, _IMG_DIR
    if APP_DIR is not None:
        return
    APP_DIR = app_dir
    PORT = int(port)

    # 日志落盘（按天切分，保留 3 天）。必须在使用 _log 之前打开
    try:
        import utils as _u
        _u.setup_file_log(os.path.join(APP_DIR, "logs"))
        _preload_logs(_u.LOG_FILE, 200)
    except Exception:
        pass

    # 账号文件必须写在 App 私有目录（源码目录在 APK 内只读）
    accounts.ACCOUNTS_FILE = os.path.join(APP_DIR, "accounts.json")
    auto_sign.CFG_FILE = os.path.join(APP_DIR, "autowatch.json")
    auto_sign._load_cfg()
    try:
        os.chdir(APP_DIR)
    except Exception:
        pass

    # 封面图磁盘缓存目录
    _IMG_DIR = os.path.join(APP_DIR, "cache", "img")
    try:
        os.makedirs(_IMG_DIR, exist_ok=True)
        _prune_img_cache(_IMG_DIR)
    except Exception:
        _IMG_DIR = None

    _log("进程启动 pid=%d" % os.getpid(), "INFO")
    _log("Python 运行时已就绪 (3.13)", "SUCCESS")

    # 冷启动先喂内存缓存，列表可就地秒出
    _load_cover_map()
    _restore_course_cache()
    _restore_sign_cache()

    # 恢复上次账号：后台线程跑，不阻塞界面；失败就停在未登录
    saved = _load_auto()
    try:
        has_saved = bool(saved and accounts.get_account(saved))
    except Exception:
        has_saved = False
    if has_saved:
        with _LOCK:
            _STATE["auto"] = "pending"
            _STATE["autoName"] = saved
        threading.Thread(target=_auto_login, args=(saved,), name="auto-login", daemon=True).start()

    srv = ThreadingHTTPServer(("127.0.0.1", PORT), _Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, name="api-server", daemon=True).start()
    _log("本地服务已启动 127.0.0.1:%d" % PORT, "SUCCESS")
