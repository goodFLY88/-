"""签到模块:签到列表查询、提交签到、改签。

功能:
- get_signs:获取课程下的签到活动列表及当前学生签到状态
- one_click_sign:提交一次签到(自动签到值守调用)
- do_sign_action:改签(修改已有考勤记录的状态)
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Optional

from zjy_client import ZjyClient
from utils import log


def convert_gesture(raw) -> str:
    """将 API 返回的 0-based 手势数组转为 1-based 字符串。

    如 [3,4,2,5] -> '4536'
    """
    if isinstance(raw, list):
        return ''.join(str(int(x) + 1) for x in raw if isinstance(x, (int, float)))
    if isinstance(raw, str) and raw.startswith('['):
        try:
            arr = json.loads(raw)
            if isinstance(arr, list):
                return ''.join(str(int(x) + 1) for x in arr if isinstance(x, (int, float)))
        except Exception:
            pass
    return str(raw) if raw else ""


def gesture_for_api(raw) -> str:
    """把展示用的手势还原成写接口要的 0-based 数组字符串。

    列表里存的是 convert_gesture 转过的人读串（如 "2459"，1-based），
    而签到接口要的是服务端下发时的原样（如 "[1,3,4,8]"，0-based）。
    两种输入都接：以 "[" 开头的当原始值规整，纯数字串按 1-based 反推。
    空值返回空串，调用方据此决定不带这个字段。
    """
    s = str(raw or "").strip()
    if not s:
        return ""
    if s.startswith("["):
        try:
            arr = json.loads(s)
            return json.dumps([int(x) for x in arr], separators=(",", ":"))
        except Exception:
            return ""
    digits = [c for c in s if c.isdigit()]
    if not digits:
        return ""
    return json.dumps([int(c) - 1 for c in digits], separators=(",", ":"))


_SIGN_TYPE_NAME = {"1": "普通", "2": "手势", "3": "二维码"}


def sign_type_name(raw) -> str:
    """签到类型的中文名，只用于日志。"""
    return _SIGN_TYPE_NAME.get(str(raw or ""), "签到")


# ==================== 签到列表查询 ====================

def get_signs(client: ZjyClient, class_id: str, course_info_id: str, course_id: str,
              prev: Optional[list] = None) -> list:
    """获取课程下的签到活动列表及当前学生的签到状态。

    :param prev: 上一次的结果（缓存），用于增量刷新。老的课堂不可能再冒出新签到，
                 已签到且结束超过一天的状态也不会再变，这两类直接沿用缓存，
                 全量 80 多个请求能降到十几个。
    :return: list[dict],每个含:
        teachId/teachDate/teachTitle/signId/signType/gesture/
        startTime/endTime/myStatus/mySignTime
    """
    prev = prev or []
    prev_by_id = {}
    prev_by_teach = {}
    for p in prev:
        sid = p.get("signId")
        if sid:
            prev_by_id[sid] = p
        tid = p.get("teachId")
        if tid:
            prev_by_teach.setdefault(tid, []).append(p)

    # 多少天以内的课堂需要重新拉活动列表（更老的课堂不会再有新签到）
    RECHECK_DAYS = 14
    # 已签到/请假/迟到 这类终态，签到结束多久之后就不再复查
    RECHECK_END_HOURS = 24
    today = time.strftime("%Y-%m-%d")

    def days_ago(date_str):
        try:
            d = datetime.strptime(str(date_str)[:10], "%Y-%m-%d").date()
            return (datetime.strptime(today, "%Y-%m-%d").date() - d).days
        except Exception:
            return 0

    def ended_long_ago(sign_act):
        end = str(sign_act.get("endTime") or "")
        if len(end) < 16:
            return False
        try:
            t = datetime.strptime(end[:19], "%Y-%m-%d %H:%M:%S")
        except Exception:
            try:
                t = datetime.strptime(end[:16], "%Y-%m-%d %H:%M")
            except Exception:
                return False
        return (datetime.now() - t).total_seconds() > RECHECK_END_HOURS * 3600

    # 步骤一:获取课堂会话列表
    face_data = client.api_get("spoc/courseFaceTeachInfo/list", {
        "classId": class_id, "courseInfoId": course_info_id,
        "pageNum": "1", "pageSize": "200", "orderSort": "1",
    })
    sessions = client.extract_rows(face_data)
    if not sessions:
        # 以前这里直接 return []，界面上就是"共 0 个签到活动"，却查不出原因：
        # 到底是没排课、token 失效、还是接口返回了非 200（非 200 是静默的）。
        if face_data is None:
            log("签到会话查询失败：无响应（网络异常或接口非 200）", "WARNING")
        elif isinstance(face_data, dict):
            log("签到会话为空：code=%s msg=%s total=%s"
                % (face_data.get("code"), str(face_data.get("msg"))[:60], face_data.get("total")),
                "WARNING")
        else:
            log("签到会话为空：响应类型异常 %s" % type(face_data).__name__, "WARNING")
        return []

    sessions.sort(key=lambda s: s.get("teachDate", s.get("date", "")), reverse=True)
    sessions = sessions[:40]  # 最近40个课堂会话

    # 步骤二/三:发现签到活动的同时立刻查询其签到状态(流水线并发)
    # 原实现是"等全部课堂查完 → 再统一查状态",两段串行;
    # 现在每发现一个签到就马上丢给状态线程池,两段重叠,40 个课堂时约省一半时间。
    my_name = client.user_info.get("nickName", "") if client.user_info else ""
    my_stu_id = str(client.stu_id or "")

    def fetch_student_status(sign_act):
        """查询当前学生在这条签到里的出勤状态。"""
        sid = sign_act["signId"]

        # 时间字段优先用 attendClass 带回的，缺失才补详情请求。
        # 手势签到另算：attendClass 通常不带 gesture，而手势是写接口的必填项。
        # 以前"手势"只挂在"时间缺失"这个分支里，时间齐全时永远拿不到手势，
        # 提交签到就会发一条没有 gesture 的请求，服务端直接判失败。
        need_gesture = (str(sign_act.get("signType") or "") == "2"
                        and not sign_act.get("gesture"))
        if not (sign_act.get("startTime") and sign_act.get("endTime")) or need_gesture:
            detail = client.api_get(f"spoc/courseFaceTeachSign/{sid}")
            if detail and detail.get("data"):
                d = detail["data"]
                sign_act["startTime"] = (sign_act.get("startTime") or d.get("startTime")
                                         or d.get("signStartTime") or d.get("beginTime") or "")
                sign_act["endTime"] = (sign_act.get("endTime") or d.get("endTime")
                                       or d.get("signEndTime") or "")
                if d.get("gesture") and not sign_act.get("gesture"):
                    sign_act["gesture"] = convert_gesture(d.get("gesture"))

        # 出勤记录:带 studentId 过滤,服务端只返回我这一条
        # (实测整班返回 11.9KB / 16 行 → 过滤后 0.8KB / 1 行,移动网络下差别很大)
        rows = []
        data3 = client.api_get("spoc/courseFaceTeachSignStudent/page/listAll", {
            "signId": sid, "classId": class_id,
            "studentId": my_stu_id,
            "pageNum": "1", "pageSize": "100",
        })
        if data3:
            rows = client.extract_rows(data3)
            # 防御:若服务端忽略了 studentId 过滤(返回整班),本地再筛一遍
            if len(rows) > 1:
                rows = [r for r in rows
                        if (my_stu_id and str(r.get("studentId", "")) == my_stu_id)
                        or (my_name and r.get("studentName") == my_name)]

        my_record = rows[0] if rows else None
        if my_record:
            sign_act["myStatus"] = str(my_record.get("signResultType", "0"))
            sign_act["mySignTime"] = (my_record.get("signTime") or
                                      my_record.get("createTime") or
                                      my_record.get("attendTime") or "")
        else:
            sign_act["myStatus"] = "0"
            sign_act["mySignTime"] = ""
        return sign_act

    sign_activities = []
    final_signs = []
    pool_sign = ThreadPoolExecutor(max_workers=20)

    def collect_status(fut):
        try:
            res = fut.result()
            if res:
                final_signs.append(res)
        except Exception as e:
            log(f"获取签到状态异常: {e}", "ERROR")

    def safe_status(sign_act):
        """单个签到查状态失败不应该让这条签到从列表里消失。

        以前异常只会写一行日志，那条签到就凭空不见了，界面统计也跟着少；
        现在保留条目、状态标记为未知，用户至少能看到"有一次签到但状态没查到"。
        """
        try:
            return fetch_student_status(sign_act)
        except Exception as e:
            log(f"获取签到状态异常: {e}", "ERROR")
            sign_act["myStatus"] = "?"
            sign_act["mySignTime"] = ""
            return sign_act

    def reusable(sign_act):
        """这条签到的状态能不能直接用缓存，不再打一次接口。

        条件是"结束了很久 + 已有终态（已签/迟到/请假/病假）"。未签到永远复查，
        因为用户可能刚签到、老师也可能补录，这类结果必须是最新的。
        """
        old = prev_by_id.get(sign_act.get("signId"))
        if not old:
            return None
        if str(old.get("myStatus", "")) in ("", "0", "?"):
            return None
        if not ended_long_ago(old):
            return None
        return old

    def cached_session(sess):
        """老课堂直接复用缓存里的签到，连活动列表都不再拉一次。

        前提是这一天已经过去 14 天以上，且这一堂里没有"未签到"需要复查。
        课堂一旦过去就不会再挂出新的签到活动，重拉只是白花一个请求。
        """
        if days_ago(sess.get("teachDate", "")) < RECHECK_DAYS:
            return None
        olds = prev_by_teach.get(sess.get("id", ""))
        if not olds:
            return None
        if any(str(o.get("myStatus", "")) in ("", "0", "?") for o in olds):
            return None
        return [dict(o) for o in olds]

    def fetch_session_activities(sess):
        teach_id = sess.get("id", "")
        title = sess.get("title", "未命名课堂")
        date_str = sess.get("teachDate", "")
        section = sess.get("classSection", "")

        act_data = client.api_get("spoc/courseFaceTeachInfo/attendClass", {
            "id": teach_id, "classId": class_id, "courseId": course_id,
            "courseInfoId": course_info_id, "requireType": "2",
        })
        acts_found = []
        if act_data is None:
            log("  课堂 %s 活动查询无响应（网络或非 200）" % date_str, "WARNING")
        elif str(act_data.get("code")) not in ("200", "None"):
            log("  课堂 %s 活动查询返回 code=%s msg=%s"
                % (date_str, act_data.get("code"), str(act_data.get("msg"))[:50]), "WARNING")

        if act_data and act_data.get("code") == 200 and act_data.get("data"):
            acts = act_data["data"] if isinstance(act_data["data"], list) else [act_data["data"]]
            for a in acts:
                if str(a.get("activityTypeId")) == "2":
                    acts_found.append({
                        "teachId": teach_id,
                        "teachDate": date_str,
                        "teachTitle": f"{section} | {title}" if section else title,
                        "signId": a.get("activityId", ""),
                        "signType": a.get("signType", ""),
                        "gesture": convert_gesture(a.get("gesture", "")),
                        # attendClass 已返回时间范围，带上可省掉后续每个签到的详情请求
                        "startTime": a.get("startTime", ""),
                        "endTime": a.get("endTime", ""),
                    })
        return acts_found

    status_futs = []
    try:
        with ThreadPoolExecutor(max_workers=20) as executor:
            pending_sessions = []
            for s in sessions:
                olds = cached_session(s)
                if olds is not None:
                    # 复用的整堂签到既算"已发现"，也要进最终结果
                    sign_activities.extend(olds)
                    final_signs.extend(olds)
                else:
                    pending_sessions.append(s)
            futures = {executor.submit(fetch_session_activities, s): s for s in pending_sessions}
            for fut in as_completed(futures):
                try:
                    acts = fut.result()
                except Exception as e:
                    log(f"获取签到活动异常: {e}", "ERROR")
                    continue
                for a in acts:
                    sign_activities.append(a)
                    old = reusable(a)
                    if old:
                        # 状态、手势、时间范围都沿用上次的，attendClass 这几项常是空的
                        a["myStatus"] = old.get("myStatus", "")
                        a["mySignTime"] = old.get("mySignTime", "")
                        if not a.get("gesture") and old.get("gesture"):
                            a["gesture"] = old["gesture"]
                        if not a.get("startTime") and old.get("startTime"):
                            a["startTime"] = old["startTime"]
                        if not a.get("endTime") and old.get("endTime"):
                            a["endTime"] = old["endTime"]
                        final_signs.append(a)
                    else:
                        status_futs.append(pool_sign.submit(safe_status, a))

        # 收集仍在跑的状态查询
        for f in as_completed(status_futs):
            collect_status(f)
    finally:
        pool_sign.shutdown(wait=False)

    if not sign_activities:
        return []

    # 同一天可能有好几条签到，排序必须用固定字段：否则并发查询的完成顺序
    # 会让列表每次刷新都换位置，前端按序号点「改签」就可能写到隔壁那条上
    final_signs.sort(key=lambda x: (x.get("teachDate", ""),
                                    x.get("startTime", "") or x.get("endTime", ""),
                                    x.get("signId", "")), reverse=True)
    return final_signs


# ==================== 提交签到 ====================

def one_click_sign(client: ZjyClient, sign: dict) -> dict:
    """提交一次签到(封装进行中/已结束两种情况)。

    :param sign: dict,需含 signId/signType/teachId,以及
                 classId/courseId/courseInfoId(可选,从课程上下文补充),
                 isEnded(bool,可选),gesture(可选)
    :return: {"code": 200/500, "msg": "..."}
    """
    nickname = (client.user_info or {}).get("nickName", "未知")
    sign_id = sign["signId"]
    class_id = sign.get("classId", "")
    course_id = sign.get("courseId", "")
    course_info_id = sign.get("courseInfoId", "")
    sign_type = sign.get("signType", "")
    teach_id = sign.get("teachId", "")
    is_ended = sign.get("isEnded", False)
    gesture = gesture_for_api(sign.get("gesture"))
    # 每一步的 (code, msg) 都记进来，失败时打一行：
    # [签到] 记录=无 → POST=500(签到时间已结束！)
    # 否则界面上只剩一句服务端提示，分不清是哪个接口、哪种失败
    steps = []

    if is_ended:
        ok, msg = client.do_sign_ended(sign_id, class_id, course_id, course_info_id,
                                       sign_type, teach_id, gesture, steps=steps)
    else:
        ok, msg = client.do_sign(sign_id, class_id, course_id, course_info_id,
                                 sign_type, teach_id, gesture, steps=steps)

    log("[签到] %s %s" % (sign_type_name(sign_type), " → ".join(steps) or "未发出请求"),
        "INFO" if ok else "WARNING")

    if ok:
        log(f"[{nickname}] 签到成功: {msg}", "SUCCESS")
        return {"code": 200, "msg": msg}
    else:
        log(f"[{nickname}] 签到失败: {msg}", "WARNING")
        return {"code": 500, "msg": f"签到失败: {msg}"}


# ==================== 代改考勤 ====================

def do_sign_action(client: ZjyClient, payload: dict) -> dict:
    """代改考勤:修改某学生在某签到活动中的签到状态。

    :param payload: dict,需含:
        id(可选,已有记录id;为空则POST新建),
        classId, courseId, courseInfoId,
        signId, signResultType, teachId,
        studentId, studentName, studentNo
    :return: {"code": 200/500, "msg": "..."}
    """
    nickname = (client.user_info or {}).get("nickName", "未知")
    sign_id = payload["signId"]
    sign_result_type = payload["signResultType"]

    if not payload.get("id"):
        # 无ID=未签到记录,POST创建(必须包含学生信息字段)
        body = {
            "classId": payload["classId"],
            "courseId": payload["courseId"],
            "courseInfoId": payload["courseInfoId"],
            "signId": sign_id,
            "signResultType": sign_result_type,
            "teachId": payload["teachId"],
            "studentId": payload["studentId"],
            "studentName": payload["studentName"],
            "studentNo": payload["studentNo"],
        }
        res = client.api_post("spoc/courseFaceTeachSignStudent", body)
        log(f"[{nickname}] [改签] POST创建: code={res.get('code') if res else 'None'}, msg={res.get('msg','') if res else '无响应'}", "DEBUG")
    else:
        # 有ID=已存在记录
        record_id = payload["id"]

        # 第1次PUT:最少参数(进行中的签到)
        res = client.api_put("spoc/courseFaceTeachSignStudent", {
            "id": record_id,
            "signId": sign_id,
            "signResultType": sign_result_type,
        })
        log(f"[{nickname}] [改签] PUT(minimal): code={res.get('code') if res else 'None'}, msg={res.get('msg','') if res else '无响应'}", "DEBUG")

        if not res or res.get("code") != 200:
            # 第2次PUT:完整参数。不看服务端措辞——平台对「已结束」的说法换过，
            # 只有最小参数被拒就把完整参数再发一次。
            full_body = {
                "id": record_id,
                "signId": sign_id,
                "signResultType": sign_result_type,
                "classId": payload["classId"],
                "courseId": payload["courseId"],
                "courseInfoId": payload["courseInfoId"],
                "teachId": payload["teachId"],
                "studentId": payload["studentId"],
                "studentName": payload["studentName"],
                "studentNo": payload["studentNo"],
            }
            if payload.get("gesture"):
                full_body["gesture"] = payload["gesture"]
            res = client.api_put("spoc/courseFaceTeachSignStudent", full_body)
            log(f"[{nickname}] [改签] PUT(full): code={res.get('code') if res else 'None'}, msg={res.get('msg','') if res else '无响应'}", "DEBUG")

            # 这里原本还会回退 POST"新建一条记录"。改签不能这么干：记录已经存在，
            # POST 只会在同一场签到里再插一行，学生名下就出现两条互相矛盾的考勤
            # （比如一条已签到、一条迟到）。PUT 都失败就如实报错。

    if res and res.get("code") == 200:
        # 检查是否"重复签到"(视为成功)
        if "重复签到" in str(res.get("msg", "")):
            log(f"[{nickname}] 签到状态已修改(已存在)", "INFO")
            return {"code": 200, "msg": "修改成功(已存在)"}
        log(f"[{nickname}] 签到状态已修改", "INFO")
        return {"code": 200, "msg": "修改成功"}

    err_msg = res.get("msg", "操作失败") if res else "请求接口失败"
    log(f"[{nickname}] 签到状态修改失败: {err_msg}", "WARNING")
    return {"code": 500, "msg": err_msg}
