"""签到模块：列表查询、提交签到、改签。"""

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Optional

from zjy_client import ZjyClient
from utils import log

SIGN_STATE_UPCOMING = "0"
SIGN_STATE_LIVE = "1"
SIGN_STATE_ENDED = "2"
SIGN_TYPE_GESTURE = "2"
_SIGN_TYPE_NAME = {"1": "普通", "2": "手势", "3": "二维码"}
_UNSETTLED_STATUSES = ("", "0", "?")


def convert_gesture(raw) -> str:
    """将服务端 0-based 手势数组转为 1-based 展示串，如 [3,4,2,5] -> '4536'。"""
    items = raw
    if isinstance(raw, str) and raw.startswith("["):
        try:
            items = json.loads(raw)
        except Exception:
            items = raw
    if isinstance(items, list):
        return "".join(str(int(x) + 1) for x in items if isinstance(x, (int, float)))
    return str(raw) if raw else ""


def gesture_for_api(raw) -> str:
    """将手势统一为接口要求的 0-based JSON 数组串，如 '2459' -> '[1,3,4,8]'。"""
    text = str(raw or "").strip()
    if not text:
        return ""
    if text.startswith("["):
        try:
            return json.dumps([int(x) for x in json.loads(text)], separators=(",", ":"))
        except Exception:
            return ""
    digits = [int(ch) - 1 for ch in text if ch.isdigit()]
    return json.dumps(digits, separators=(",", ":")) if digits else ""


def sign_type_name(raw) -> str:
    return _SIGN_TYPE_NAME.get(str(raw or ""), "签到")


def parse_sign_time(raw) -> Optional[datetime]:
    """解析签到时间字符串（支持秒或分钟精度）。"""
    text = str(raw or "").strip()
    for fmt, length in (("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%d %H:%M", 16)):
        if len(text) >= length:
            try:
                return datetime.strptime(text[:length], fmt)
            except Exception:
                continue
    return None


def sign_phase(sign_activity: dict, now: Optional[datetime] = None) -> str:
    """判定签到阶段：'upcoming' / 'live' / 'ended'（优先服务端 state，再按时间窗兜底）。"""
    now = now or datetime.now()
    raw_state = sign_activity.get("state")
    state = str(raw_state).strip() if raw_state is not None else ""
    start_dt = parse_sign_time(sign_activity.get("startTime") or sign_activity.get("start"))
    end_dt = parse_sign_time(sign_activity.get("endTime") or sign_activity.get("end"))
    is_past_end = bool(end_dt and now > end_dt)

    if state == SIGN_STATE_ENDED or is_past_end:
        return "ended"
    if state == SIGN_STATE_UPCOMING:
        return "upcoming"
    if state == SIGN_STATE_LIVE:
        return "live"
    if start_dt and now < start_dt:
        return "upcoming"
    return "live" if (start_dt or end_dt) else "ended"


def get_signs(client: ZjyClient, class_id: str, course_info_id: str, course_id: str,
              prev: Optional[list] = None) -> list:
    """获取课程下的签到列表及本人出勤状态，传入 prev 时跳过已稳定的旧记录。"""
    prev = prev or []
    prev_by_id = {p["signId"]: p for p in prev if p.get("signId")}
    prev_by_teach = {}
    for item in prev:
        if item.get("teachId"):
            prev_by_teach.setdefault(item["teachId"], []).append(item)

    recheck_days = 14
    recheck_end_hours = 24
    today_str = time.strftime("%Y-%m-%d")
    today_date = datetime.strptime(today_str, "%Y-%m-%d").date()

    def days_ago(date_str):
        try:
            return (today_date - datetime.strptime(str(date_str)[:10], "%Y-%m-%d").date()).days
        except Exception:
            return 0

    def ended_long_ago(sign_activity):
        end_dt = parse_sign_time(sign_activity.get("endTime"))
        return bool(end_dt and (datetime.now() - end_dt).total_seconds() > recheck_end_hours * 3600)

    face_resp = client.api_get("spoc/courseFaceTeachInfo/list", {
        "classId": class_id, "courseInfoId": course_info_id,
        "pageNum": "1", "pageSize": "200", "orderSort": "1",
    })
    if not isinstance(face_resp, dict):
        log("签到会话查询失败：无响应或格式异常", "WARNING")
        raise RuntimeError("读取签到失败，请检查网络或重新登录")
    if face_resp.get("code") != 200:
        err_msg = str(face_resp.get("msg") or "")[:60]
        log("签到会话查询失败：code=%s msg=%s" % (face_resp.get("code"), err_msg), "WARNING")
        raise RuntimeError(err_msg or "读取签到失败，请稍后重试")

    all_sessions = client.extract_rows(face_resp)
    if not all_sessions:
        return []

    # 优先取今天及过去 40 堂课，避免教务同步的未来排课挤掉历史签到
    session_date = lambda item: str(item.get("teachDate", item.get("date", "")) or "")
    past_sessions = sorted([x for x in all_sessions if session_date(x)[:10] <= today_str], key=session_date, reverse=True)
    future_sessions = sorted([x for x in all_sessions if session_date(x)[:10] > today_str], key=session_date)
    sessions = (past_sessions[:40] + future_sessions)[:40]

    my_name = (client.user_info or {}).get("nickName", "")
    my_student_id = str(client.stu_id or "")

    def fetch_student_status(sign_activity):
        sign_id = sign_activity["signId"]
        missing_time = not (sign_activity.get("startTime") and sign_activity.get("endTime"))
        missing_gesture = str(sign_activity.get("signType") or "") == SIGN_TYPE_GESTURE and not sign_activity.get("gesture")
        missing_state = not str(sign_activity.get("state") or "").strip()
        if missing_time or missing_gesture or missing_state:
            detail_data = (client.api_get(f"spoc/courseFaceTeachSign/{sign_id}") or {}).get("data") or {}
            if detail_data:
                sign_activity["startTime"] = (sign_activity.get("startTime") or detail_data.get("startTime")
                                              or detail_data.get("signStartTime") or detail_data.get("beginTime") or "")
                sign_activity["endTime"] = (sign_activity.get("endTime") or detail_data.get("endTime")
                                            or detail_data.get("signEndTime") or "")
                if detail_data.get("state") is not None:
                    sign_activity["state"] = str(detail_data.get("state"))
                if detail_data.get("gesture") and not sign_activity.get("gesture"):
                    sign_activity["gesture"] = convert_gesture(detail_data.get("gesture"))

        status_resp = client.api_get("spoc/courseFaceTeachSignStudent/page/listAll", {
            "signId": sign_id, "classId": class_id, "studentId": my_student_id,
            "pageNum": "1", "pageSize": "300",
        })
        if not isinstance(status_resp, dict) or status_resp.get("code") != 200:
            sign_activity["myStatus"], sign_activity["mySignTime"] = "?", ""
            return sign_activity

        rows = client.extract_rows(status_resp)
        if rows and (my_student_id or my_name):
            rows = [row for row in rows
                    if (my_student_id and str(row.get("studentId", "")) == my_student_id)
                    or (my_name and row.get("studentName") == my_name)]

        my_record = rows[0] if rows else None
        sign_activity["myStatus"] = str(my_record.get("signResultType", "0")) if my_record else "0"
        sign_activity["mySignTime"] = (
            my_record.get("signTime") or my_record.get("createTime") or my_record.get("attendTime") or ""
        ) if my_record else ""
        return sign_activity

    def safe_status(sign_activity):
        try:
            return fetch_student_status(sign_activity)
        except Exception as exc:
            log(f"获取签到状态异常: {exc}", "ERROR")
            sign_activity["myStatus"], sign_activity["mySignTime"] = "?", ""
            return sign_activity

    def reusable_sign(sign_activity):
        cached = prev_by_id.get(sign_activity.get("signId"))
        if not cached or str(cached.get("myStatus", "")) in _UNSETTLED_STATUSES or not ended_long_ago(cached):
            return None
        return cached

    def reusable_session(session):
        if days_ago(session.get("teachDate", "")) < recheck_days:
            return None
        cached_list = prev_by_teach.get(session.get("id", ""))
        if not cached_list or any(str(item.get("myStatus", "")) in _UNSETTLED_STATUSES for item in cached_list):
            return None
        return [dict(item) for item in cached_list]

    def fetch_session_activities(session):
        teach_id = session.get("id", "")
        title = session.get("title", "未命名课堂")
        date_str = session.get("teachDate", "")
        section = session.get("classSection", "")

        act_resp = client.api_get("spoc/courseFaceTeachInfo/attendClass", {
            "id": teach_id, "classId": class_id, "courseId": course_id,
            "courseInfoId": course_info_id, "requireType": "2",
        })
        if act_resp is None:
            log("课堂 %s 活动查询无响应" % date_str, "WARNING")
            return []
        if act_resp.get("code") != 200 or not act_resp.get("data"):
            if act_resp.get("code") != 200:
                log("课堂 %s 活动查询失败: code=%s msg=%s"
                    % (date_str, act_resp.get("code"), str(act_resp.get("msg"))[:50]), "WARNING")
            return []

        raw_acts = act_resp["data"] if isinstance(act_resp["data"], list) else [act_resp["data"]]
        return [{
            "teachId": teach_id,
            "teachDate": date_str,
            "teachTitle": f"{section} | {title}" if section else title,
            "signId": act.get("activityId", ""),
            "signType": act.get("signType", ""),
            "state": str(act.get("state")) if act.get("state") is not None else "",
            "gesture": convert_gesture(act.get("gesture", "")),
            "startTime": act.get("startTime", ""),
            "endTime": act.get("endTime", ""),
        } for act in raw_acts if str(act.get("activityTypeId")) == "2"]

    final_signs = []
    status_futures = []
    status_pool = ThreadPoolExecutor(max_workers=20)
    try:
        with ThreadPoolExecutor(max_workers=20) as session_pool:
            pending_sessions = []
            for session in sessions:
                cached_list = reusable_session(session)
                if cached_list is not None:
                    final_signs.extend(cached_list)
                else:
                    pending_sessions.append(session)

            for fut in as_completed(session_pool.submit(fetch_session_activities, s) for s in pending_sessions):
                try:
                    activities = fut.result()
                except Exception as exc:
                    log(f"获取签到活动异常: {exc}", "ERROR")
                    continue
                for sign_activity in activities:
                    cached = reusable_sign(sign_activity)
                    if cached:
                        sign_activity["myStatus"] = cached.get("myStatus", "")
                        sign_activity["mySignTime"] = cached.get("mySignTime", "")
                        for field in ("gesture", "startTime", "endTime", "state"):
                            if not sign_activity.get(field) and cached.get(field):
                                sign_activity[field] = cached[field]
                        final_signs.append(sign_activity)
                    else:
                        status_futures.append(status_pool.submit(safe_status, sign_activity))

        for fut in as_completed(status_futures):
            try:
                result = fut.result()
                if result:
                    final_signs.append(result)
            except Exception as exc:
                log(f"获取签到状态异常: {exc}", "ERROR")
    finally:
        status_pool.shutdown(wait=False)

    final_signs.sort(
        key=lambda x: (x.get("teachDate", ""), x.get("startTime", "") or x.get("endTime", ""), x.get("signId", "")),
        reverse=True,
    )
    return final_signs


def one_click_sign(client: ZjyClient, sign: dict) -> dict:
    """提交单次签到（根据 isEnded / allowMakeup 分流正常签到与补签）。"""
    nickname = (client.user_info or {}).get("nickName", "未知")
    sign_type = sign.get("signType", "")
    is_ended = bool(sign.get("isEnded", False))
    allow_makeup = bool(sign.get("allowMakeup", False))
    gesture_json = gesture_for_api(sign.get("gesture"))
    steps = []

    handler = client.do_sign_ended if is_ended else client.do_sign
    ok, msg = handler(
        sign["signId"], sign.get("classId", ""), sign.get("courseId", ""),
        sign.get("courseInfoId", ""), sign_type, sign.get("teachId", ""),
        gesture_json, steps=steps, allow_makeup=allow_makeup if is_ended else False,
    )
    log("[签到] %s %s" % (sign_type_name(sign_type), " → ".join(steps) or "未发出请求"),
        "INFO" if ok else "WARNING")

    if ok:
        log(f"[{nickname}] 签到成功: {msg}", "SUCCESS")
        return {"code": 200, "msg": msg}
    log(f"[{nickname}] 签到失败: {msg}", "WARNING")
    return {"code": 500, "msg": f"签到失败: {msg}"}


def do_sign_action(client: ZjyClient, payload: dict) -> dict:
    """修改单条考勤状态（无 id 时 POST 新建，有 id 时 PUT 更新）。"""
    nickname = (client.user_info or {}).get("nickName", "未知")
    record_id = payload.get("id")
    base_body = {
        "classId": payload["classId"],
        "courseId": payload["courseId"],
        "courseInfoId": payload["courseInfoId"],
        "signId": payload["signId"],
        "signResultType": payload["signResultType"],
        "teachId": payload["teachId"],
        "studentId": payload["studentId"],
        "studentName": payload["studentName"],
        "studentNo": payload["studentNo"],
    }

    if not record_id:
        res = client.api_post("spoc/courseFaceTeachSignStudent", base_body)
        log(f"[{nickname}] [改签] POST: code={res.get('code') if res else 'None'}", "DEBUG")
    else:
        res = client.api_put("spoc/courseFaceTeachSignStudent", {
            "id": record_id, "signId": payload["signId"], "signResultType": payload["signResultType"],
        })
        if not res or res.get("code") != 200:
            full_body = {"id": record_id, **base_body}
            gesture_json = gesture_for_api(payload.get("gesture"))
            if gesture_json:
                full_body["gesture"] = gesture_json
            res = client.api_put("spoc/courseFaceTeachSignStudent", full_body)
            log(f"[{nickname}] [改签] PUT(full): code={res.get('code') if res else 'None'}", "DEBUG")

    if res and res.get("code") == 200:
        msg = "修改成功(已存在)" if "重复签到" in str(res.get("msg", "")) else "修改成功"
        log(f"[{nickname}] 签到状态已修改", "INFO")
        return {"code": 200, "msg": msg}

    err_msg = res.get("msg", "操作失败") if res else "请求接口失败"
    log(f"[{nickname}] 签到状态修改失败: {err_msg}", "WARNING")
    return {"code": 500, "msg": err_msg}
