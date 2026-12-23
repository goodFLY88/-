"""SPOC 课前测验（课堂教学 → 课前 → 测验，activityTypeId=7）。

链路（全部走 Web 头，见 ZjyClient.api_get_web / api_post_web）：
    spoc/courseFaceTeachInfo/v2/student/list   课次列表
    spoc/courseFaceTeachInfo/v2/student/info   课次活动（requireType=1 课前）
    spoc/test/info / spoc/test/list            测验信息 / 作答记录
    spoc/test/paper / spoc/test/viewNew        标准答案 / 我的作答与得分
    spoc/test/paperNew / studentSubmitPaperNew 开始作答 / 交卷
    spoc/courseFaceTeachExam/updateTime        教师端活动卡片「开始/结束」，用于临时放开/关闭时间窗

测验和作业是两套接口：作业走 answeredExamList + examRecordPaperList，
课前测验走上面这条 spoc/test 链路，不能混用。
"""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

from zjy_client import log


# ==================== 小工具 ====================

def _parse_json_arr(raw):
    """把 dataJson 解析成 list（服务端可能给 JSON 字符串、list 或 None）。"""
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, str) and raw.strip():
        try:
            v = json.loads(raw)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
        except Exception:
            pass
    return []


def _sorted_opts(raw):
    opts = _parse_json_arr(raw)
    try:
        opts = sorted(opts, key=lambda x: int(x.get("SortOrder") or 0))
    except Exception:
        pass
    return opts


def _norm_text(s):
    """选项内容归一化：去标签、去空白，用于跨试卷匹配同一个选项。"""
    s = re.sub(r"<[^>]+>", "", str(s or ""))
    s = s.replace("&nbsp;", " ").replace("\u3000", " ")
    return re.sub(r"\s+", "", s).strip()


def _now_str():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _in_window(start, end):
    now = _now_str()
    if start and now < str(start):
        return False
    if end and now > str(end):
        return False
    return True


def _quiz_state(recs):
    """0 未作答 / 1 已作答待批阅 / 2 已批阅出分。"""
    if not recs:
        return 0
    r0 = recs[0] or {}
    sc = r0.get("score")
    has_score = sc is not None and str(sc).strip() not in ("", "-", "None")
    if str(r0.get("status") or "") == "2" or has_score:
        return 2
    return 1


# ==================== 列表 ====================

def _quizzes_of_teach(client, class_id, course_id, teach):
    """某个课次里「课前」的测验活动（activityTypeId=7）。"""
    tid = str(teach.get("id") or "")
    if not tid:
        return []
    r = client.api_get_web("spoc/courseFaceTeachInfo/v2/student/info", {
        "classId": class_id, "courseId": course_id, "id": tid, "requireType": 1,
    }, timeout=15) or {}
    data = r.get("data")
    acts = data if isinstance(data, list) else []
    out = []
    for a in acts:
        if not isinstance(a, dict):
            continue
        if str(a.get("activityTypeId") or "") != "7":
            continue
        eid = str(a.get("examId") or "")
        if not eid:
            continue
        out.append({
            "examId": eid,
            "activityId": str(a.get("activityId") or ""),
            "teachId": tid,
            "teachTitle": str(teach.get("title") or ""),
            "teachDate": str(teach.get("teachDate") or ""),
            "actTitle": str(a.get("title") or ""),
            "startTime": str(a.get("startTime") or ""),
            "endTime": str(a.get("endTime") or ""),
        })
    return out


def _quiz_brief(client, class_id, q):
    """补全一个测验的 info + 作答记录。info 读不到（测验已删除/不可用）返回 None。"""
    eid = q["examId"]
    ir = client.api_get_web("spoc/test/info", {
        "id": eid, "classId": class_id}, timeout=15) or {}
    info = ir.get("data") or {}
    if ir.get("code") != 200 or not isinstance(info, dict) or not info.get("id"):
        return None
    lr = client.api_get_web("spoc/test/list", {
        "examId": eid, "classId": class_id, "pageNum": 1, "pageSize": 20}, timeout=15) or {}
    recs = lr.get("data") if isinstance(lr.get("data"), list) else []
    recs = [x for x in recs if isinstance(x, dict)]
    start = str(info.get("startTime") or q.get("startTime") or "")
    end = str(info.get("endTime") or q.get("endTime") or "")
    state = _quiz_state(recs)
    rec0 = recs[0] if recs else {}
    try:
        freq = int(info.get("frequency") or 0)
        answered = int(info.get("answerCount") or 0)
    except Exception:
        freq, answered = 0, 0
    window_open = _in_window(start, end)
    return {
        "id": eid,
        "activityId": q.get("activityId", ""),
        "title": str(info.get("name") or q.get("actTitle") or "测验"),
        "teachId": q.get("teachId", ""),
        "teachTitle": q.get("teachTitle", ""),
        "teachDate": q.get("teachDate", ""),
        "startTime": start,
        "endTime": end,
        "totalScore": str(info.get("totalScore") or ""),
        "frequency": freq,
        "answerCount": answered,
        "state": state,
        "score": str(rec0.get("score")) if rec0.get("score") is not None else "-",
        "submitTime": str(rec0.get("submitTime") or rec0.get("createTime") or ""),
        "examTime": rec0.get("examTime"),
        "windowOpen": window_open,
        # 平台允许在时间窗打开时再次作答（会新增一条记录，显示最新成绩），
        # 已作答的也可以重做，提交时自动重开/关闭时间窗
        "canSubmit": True,
    }


def get_course_tests(client, class_id, course_id, course_info_id=""):
    """课程的课前测验列表（按开始时间倒序，最新的在前）。"""
    lr = client.api_get_web("spoc/courseFaceTeachInfo/v2/student/list", {
        "courseId": course_id, "classId": class_id, "pageNum": 1, "pageSize": 100,
    }, timeout=15) or {}
    teaches = lr.get("rows") if isinstance(lr.get("rows"), list) else []
    teaches = [t for t in teaches if isinstance(t, dict) and t.get("id")]
    if not teaches:
        log("[测验] 没有拿到课次列表（%s）" % str(lr.get("msg") or "")[:40], "INFO")
        return []

    quizzes = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_quizzes_of_teach, client, class_id, course_id, t)
                for t in teaches]
        for f in futs:
            try:
                quizzes.extend(f.result() or [])
            except Exception:
                pass
    if not quizzes:
        return []

    # 去重（同一 examId 只留一次）
    uniq, seen = [], set()
    for q in quizzes:
        if q["examId"] in seen:
            continue
        seen.add(q["examId"])
        uniq.append(q)

    result = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_quiz_brief, client, class_id, q) for q in uniq]
        for f in futs:
            try:
                one = f.result()
                if one:
                    result.append(one)
            except Exception:
                pass
    result.sort(key=lambda x: x.get("startTime") or "", reverse=True)
    log("[测验] 共 %d 次课前测验" % len(result), "INFO")
    return result


# ==================== 详情 ====================

def _judge_flag(v):
    s = str(v if v is not None else "").strip()
    if s == "1":
        return True
    if s == "0":
        return False
    return None


def _match_options(raw_answer):
    """解析匹配题（typeId=7）的候选答案列表。"""
    candidates = raw_answer
    if isinstance(candidates, str):
        try:
            candidates = json.loads(candidates)
        except Exception:
            candidates = []
    if isinstance(candidates, dict):
        candidates = candidates.get("right") or []
    if not isinstance(candidates, list):
        return []
    items = [item for item in candidates if isinstance(item, dict)]
    try:
        items.sort(key=lambda item: int(item.get("SortOrder") or 0))
    except Exception:
        pass
    return [{
        "label": chr(65 + idx) if idx < 26 else str(idx),
        "text": str(item.get("optionAnswerContent") or ""),
        "sort": str(item.get("SortOrder")),
    } for idx, item in enumerate(items)]


def get_test_detail(client, class_id, course_id, course_info_id, exam_id):
    """单次课前测验详情：题目、标准答案、本人作答（只读）。"""
    exam_id = str(exam_id or "").strip()
    info = (client.api_get_web("spoc/test/info", {
        "id": exam_id, "classId": class_id}, timeout=15) or {}).get("data") or {}
    if not info:
        raise RuntimeError("测验不存在或已删除")

    list_resp = client.api_get_web("spoc/test/list", {
        "examId": exam_id, "classId": class_id, "pageNum": 1, "pageSize": 20}, timeout=15) or {}
    records = [x for x in (list_resp.get("data") or []) if isinstance(x, dict)] if isinstance(list_resp.get("data"), list) else []
    latest_record = records[0] if records else {}

    paper_resp = client.api_get_web("spoc/test/paper", {
        "id": exam_id, "classId": class_id}, timeout=20) or {}
    questions = (paper_resp.get("data") or {}).get("questions") or []

    views = {}
    if latest_record:
        view_resp = client.api_get_web("spoc/test/viewNew", {
            "examId": exam_id, "classId": class_id,
            "taskId": str(latest_record.get("id") or ""),
            "groupId": str(latest_record.get("groupId") or ""),
        }, timeout=20) or {}
        for item in (view_resp.get("data") or []):
            if isinstance(item, dict) and item.get("questionId"):
                views[str(item["questionId"])] = item

    out_questions = []
    for idx, question in enumerate(questions):
        if not isinstance(question, dict):
            continue
        type_id = str(question.get("typeId") or "")
        if type_id == "7":
            options = _match_options(question.get("answer"))
            answer_text = _match_answer(question)
        else:
            options = [{
                "label": chr(65 + opt_idx) if opt_idx < 26 else str(opt_idx),
                "text": str(opt.get("Content") or ""),
            } for opt_idx, opt in enumerate(_sorted_opts(question.get("dataJson")))]
            answer_text = "" if question.get("answer") is None else str(question.get("answer"))

        view = views.get(str(question.get("questionId") or "")) or {}
        out_questions.append({
            "no": idx + 1,
            "typeId": type_id,
            "title": str(question.get("title") or ""),
            "options": options,
            "answer": answer_text,
            "recordAnswer": "" if view.get("stuAnswer") is None else str(view.get("stuAnswer")),
            "isRight": _judge_flag(view.get("isRight")) if view else None,
            "score": view.get("score") if view else None,
        })

    start_time = str(info.get("startTime") or "")
    end_time = str(info.get("endTime") or "")
    try:
        frequency = int(info.get("frequency") or 0)
    except Exception:
        frequency = 0
    return {
        "exam": {
            "id": exam_id,
            "title": str(info.get("name") or ""),
            "totalScore": str(info.get("totalScore") or ""),
            "startTime": start_time,
            "endTime": end_time,
            "state": _quiz_state(records),
            "score": str(latest_record.get("score")) if latest_record.get("score") is not None else "",
            "submitTime": str(latest_record.get("submitTime") or ""),
            "examTime": latest_record.get("examTime"),
            "submitCnt": info.get("answerCount"),
            "frequency": frequency,
            "hasAnswer": any(bool(q["answer"]) for q in out_questions),
            "windowOpen": _in_window(start_time, end_time),
            "canSubmit": True,
        },
        "questions": out_questions,
    }


# ==================== 自动作答并提交 ====================

def _choice_answer(std, new_opts, tid):
    """选择题：按选项内容把标准答案的下标映射到 paperNew 返回的选项顺序上。

    titleDisorder / optionDisorder 开启时 paperNew 的选项顺序可能与
    spoc/test/paper 不同，不能直接照抄下标；优先按内容匹配，匹配不上再退回下标。
    """
    std_ans = "" if std.get("answer") is None else str(std.get("answer"))
    std_opts = _sorted_opts(std.get("dataJson"))
    idxs = []
    for p in re.split(r"[,;，；\s]+", std_ans):
        p = p.strip()
        if p.isdigit():
            idxs.append(int(p))
    if not idxs:
        return std_ans
    if not new_opts:
        return std_ans
    # 标准答案对应的选项内容
    wants = []
    for i in idxs:
        if 0 <= i < len(std_opts):
            wants.append(_norm_text(std_opts[i].get("Content")))
        else:
            wants.append("")
    picked = []
    for w in wants:
        hit = -1
        if w:
            for ni, o in enumerate(new_opts):
                if _norm_text(o.get("Content")) == w:
                    hit = ni
                    break
        if hit < 0:
            # 内容对不上（图片选项等）：长度一致时退回下标
            if len(new_opts) == len(std_opts) and len(idxs) == len(wants):
                picked = [i for i in idxs if 0 <= i < len(new_opts)]
                return ",".join(str(x) for x in sorted(picked))
            return std_ans
        picked.append(hit)
    picked = sorted(set(picked))
    if tid == "1" and len(picked) > 1:
        picked = picked[:1]
    return ",".join(str(x) for x in picked)


def _match_answer(std):
    picks = []
    for it in _parse_json_arr(std.get("dataJson")):
        v = it.get("optionSelectContent")
        picks.append("" if v in (None, "") else str(v))
    return ",".join(picks) if any(picks) else ""


def _text_answer(std, tid):
    raw = std.get("answer")
    if raw is None:
        return ""
    if tid == "4":
        # 填空(客观)：dataJson 每空的 Content 组成 JSON 数组
        arr = _sorted_opts(std.get("dataJson"))
        vals = [str(x.get("Content") or "") for x in arr]
        if vals:
            return json.dumps(vals, ensure_ascii=False)
    return str(raw)


def _test_find_activity_id(client, class_id, course_id, exam_id, teach_id="", activity_id=""):
    """找到测验对应的课堂活动 activityId（updateTime 接口要传它）。"""
    aid = str(activity_id or "").strip()
    if aid:
        return aid
    exam_id = str(exam_id or "")

    def _scan(tid):
        r = client.api_get_web("spoc/courseFaceTeachInfo/v2/student/info", {
            "classId": class_id, "courseId": course_id, "id": tid, "requireType": 1,
        }, timeout=15) or {}
        data = r.get("data")
        acts = data if isinstance(data, list) else []
        for a in acts:
            if not isinstance(a, dict):
                continue
            if str(a.get("activityTypeId") or "") != "7":
                continue
            if str(a.get("examId") or "") == exam_id and a.get("activityId"):
                return str(a.get("activityId"))
        return ""

    tid = str(teach_id or "").strip()
    if tid:
        aid = _scan(tid)
        if aid:
            return aid
    # 没传 teachId 或该课次没找到：遍历全部课次找
    lr = client.api_get_web("spoc/courseFaceTeachInfo/v2/student/list", {
        "courseId": course_id, "classId": class_id, "pageNum": 1, "pageSize": 100,
    }, timeout=15) or {}
    teaches = lr.get("rows") if isinstance(lr.get("rows"), list) else []
    for t in teaches:
        if not isinstance(t, dict) or not t.get("id"):
            continue
        if str(t.get("id")) == tid:
            continue
        aid = _scan(str(t.get("id")))
        if aid:
            return aid
    return ""


def _test_window_open(client, class_id, course_id, exam_id, teach_id="",
                      activity_id="", info=None, paper=None):
    """临时重新开放测验时间窗（已截止 / 未开始都适用）。

    走教师端活动卡片「开始」按钮的接口 spoc/courseFaceTeachExam/updateTime：
        POST {id: activityId, examId, status: "0", time: now}
    平台会把 startTime 设为当前时间、endTime 设为当天 23:59:59、examStatus=0。
    成功返回原时间窗 dict 供关闭，失败/本来就在窗内返回 None。
    """
    info = info or (client.api_get_web("spoc/test/info", {
        "id": exam_id, "classId": class_id}, timeout=15) or {}).get("data") or {}
    orig_start = str(info.get("startTime") or "")
    orig_end = str(info.get("endTime") or "")
    if _in_window(orig_start, orig_end):
        return None
    aid = _test_find_activity_id(client, class_id, course_id, exam_id, teach_id, activity_id)
    if not aid:
        log("[测验] 没找到测验对应的活动，无法开放时间窗：%s" % exam_id, "INFO")
        return None
    qids_before = [str(q.get("questionId") or "") for q in ((paper or {}).get("questions") or [])
                   if isinstance(q, dict)]
    body = {"id": aid, "examId": exam_id, "status": "0", "time": _now_str()}
    res = client.api_post_web("spoc/courseFaceTeachExam/updateTime", body, timeout=15) or {}
    if res.get("code") != 200:
        log("[测验] 开放时间窗被平台拒绝：%s" % str(res.get("msg") or "")[:40], "INFO")
        return None
    orig = {"activityId": aid, "start": orig_start, "end": orig_end}
    # 校验：时间窗确实打开了且题目没变；不对就立刻关回去
    info2 = (client.api_get_web("spoc/test/info", {
        "id": exam_id, "classId": class_id}, timeout=15) or {}).get("data") or {}
    ok_time = _in_window(str(info2.get("startTime") or ""), str(info2.get("endTime") or ""))
    ok_q = True
    if qids_before:
        paper2 = (client.api_get_web("spoc/test/paper", {
            "id": exam_id, "classId": class_id}, timeout=20) or {}).get("data") or {}
        qids_after = [str(q.get("questionId") or "") for q in (paper2.get("questions") or [])
                      if isinstance(q, dict)]
        ok_q = qids_after == qids_before
    if not ok_time or not ok_q:
        log("[测验] 开放时间窗后校验不通过，立即关闭", "WARNING")
        _test_window_restore(client, exam_id, orig)
        return None
    return orig


def _test_window_restore(client, exam_id, orig):
    """把测验时间窗关回去（教师端「结束」按钮：status="1"）。返回是否成功。

    注意：updateTime 的 time 参数会被服务端忽略，只能把 endTime 设为当前时间、
    examStatus=1，没法把时间戳精确恢复成原来的历史值。
    """
    if not orig:
        return True
    try:
        aid = str(orig.get("activityId") or "")
        if not aid:
            return False
        body = {"id": aid, "examId": exam_id, "status": "1", "time": _now_str()}
        res = client.api_post_web("spoc/courseFaceTeachExam/updateTime", body, timeout=15) or {}
        return res.get("code") == 200
    except Exception:
        return False


def submit_test(client, class_id, course_id, course_info_id, exam_id, title="",
                teach_id="", activity_id=""):
    """自动作答并提交一次课前测验（已作答的也可重做，会新增一条记录）。

    已截止/未开始的测验：先调教师端 updateTime（status=0）临时重新开放时间窗，
    提交完（或失败）立刻用 status=1 关回去。
    返回 (ok, msg)。
    """
    exam_id = str(exam_id or "").strip()
    if not exam_id:
        return False, "缺少测验编号"
    info = (client.api_get_web("spoc/test/info", {
        "id": exam_id, "classId": class_id}, timeout=15) or {}).get("data") or {}
    if not info:
        return False, "测验不存在或已删除"

    start = str(info.get("startTime") or "")
    end = str(info.get("endTime") or "")
    win = None
    if not _in_window(start, end):
        paper0 = (client.api_get_web("spoc/test/paper", {
            "id": exam_id, "classId": class_id}, timeout=20) or {}).get("data") or {}
        win = _test_window_open(client, class_id, course_id, exam_id,
                                teach_id, activity_id, info, paper0)
        if not win:
            return False, "测验不在作答时间内，平台拒绝重新开放时间窗，无法作答"

    def _do():
        # 1) 开始作答：paperNew 创建本次记录并返回 taskId + 题面
        pn = client.api_get_web("spoc/test/paperNew", {
            "id": exam_id, "classId": class_id, "groupId": ""}, timeout=20) or {}
        pdata = pn.get("data") or {}
        task_id = str(pdata.get("id") or "")
        pq = pdata.get("questions") or []
        if pn.get("code") != 200 or not task_id or not pq:
            return False, str(pn.get("msg") or "平台没有返回测验题目")[:60]

        # 2) 标准答案（只读接口，不产生记录）
        pr = client.api_get_web("spoc/test/paper", {
            "id": exam_id, "classId": class_id}, timeout=20) or {}
        ans_by_qid = {}
        for q in ((pr.get("data") or {}).get("questions") or []):
            if isinstance(q, dict) and q.get("questionId"):
                ans_by_qid[str(q.get("questionId"))] = q

        # 3) 组装 questionRecordList（字段与 Web 端交卷一致）
        records = []
        for q in pq:
            if not isinstance(q, dict):
                continue
            tid = str(q.get("typeId") or "")
            qid = str(q.get("questionId") or "")
            std = ans_by_qid.get(qid) or {}
            opts = _sorted_opts(q.get("dataJson"))
            opt_sort = json.dumps(opts, ensure_ascii=False)
            if tid == "3":
                ans = "" if std.get("answer") is None else str(std.get("answer"))
                # 判断题交卷时 optionSort 固定为「正确/错误」两项（label 1=正确, 0=错误）
                opt_sort = json.dumps([
                    {"label": "1", "SortOrder": "A", "Content": "正确"},
                    {"label": "0", "SortOrder": "B", "Content": "错误"},
                ], ensure_ascii=False)
            elif tid in ("1", "2"):
                ans = _choice_answer(std, opts, tid)
            elif tid == "7":
                ans = _match_answer(std)
            else:
                ans = _text_answer(std, tid)
            records.append({
                "answer": ans,
                "knowledgePointsId": str(q.get("knowledgePointsId") or ""),
                "questionId": qid,
                "paperId": str(q.get("id") or ""),
                "score": q.get("score"),
                "questionNo": len(records),
                "title": str(q.get("title") or ""),
                "optionSort": opt_sort,
                "questionSubList": [],
                "typeId": q.get("typeId"),
            })
        if not records:
            return False, "测验题目为空，无法作答"

        # 4) 交卷
        body = {
            "classId": class_id,
            "categoryId": 3,
            "courseId": course_id,
            "courseInfoId": course_info_id,
            "examId": exam_id,
            "examName": str(pdata.get("name") or info.get("name") or title or ""),
            "groupId": str(pdata.get("groupId") or ""),
            "isLast": True,
            "questionRecordList": records,
            "schoolId": str((client.user_info or {}).get("schoolId") or ""),
            "studentName": str((client.user_info or {}).get("nickName") or ""),
            "taskId": task_id,
            "autoFlag": 0,
        }
        res = client.api_post_web("spoc/test/studentSubmitPaperNew", body, timeout=30) or {}
        if res.get("code") == 200:
            return True, str(res.get("msg") or "提交成功")
        return False, str(res.get("msg") or "提交失败")[:60]

    restored = True
    try:
        ok, msg = _do()
    finally:
        if win:
            restored = _test_window_restore(client, exam_id, win)
            if not restored:
                log("[测验] 时间窗未能关闭：%s" % exam_id, "WARNING")
    if ok:
        if not restored:
            msg = msg + "（注意：测验时间窗未能关闭，仍处于开放状态）"
        log("[测验] 提交成功：%s" % str(info.get("name") or title or exam_id), "SUCCESS")
    return ok, msg
