"""课后「课堂评价」与「自我总结」批量填写。

接口来自 study/v2 前端（overClass/evaluation 组件）：

    GET  spoc/courseFaceTeachEvaluation/info?teachId=&dataType=   查是否已填
    POST spoc/courseFaceTeachEvaluation                           新建一条
    PUT  spoc/courseFaceTeachEvaluation                           修改（需带 id）
    GET  spoc/courseFaceTeachInfo/student/v2/listByDates          该课程下的全部课堂

dataType：1 = 课堂评价，2 = 自我总结。
已经填过的直接跳过——不覆盖用自己话写过的内容。
"""
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from utils import log
from speed_course import stop_requested

# 单条提交的字段名（与前端组件 submit 里完全一致）
_DATA_TYPES = (("1", "课堂评价"), ("2", "自我总结"))
_PAGE_SIZE = 200
_WORKERS = 6

# 随机评语池：评价和总结语气不同，混用会很假，所以分成两套。
# 都控制在一句话以内，接近学生随手写的长度。
_EVAL_POOL = [
    "讲得很清楚，例题也讲得到位，收获很大。",
    "内容安排合理，重点突出，跟得上节奏。",
    "老师讲解细致，实操演示很有帮助。",
    "课堂氛围不错，难点讲得比较透。",
    "知识点讲得明白，课后练习也能对上。",
    "节奏适中，重点难点都覆盖到了。",
    "这堂课干货挺多，回去还要再消化一下。",
    "讲解结合实例，理解起来容易多了。",
    "组织得很有条理，听下来思路清晰。",
    "操作演示很直观，比自己看书快多了。",
    "课上互动挺多，注意力能一直集中。",
    "整体感觉不错，希望下次多讲点案例。",
]

_SUM_POOL = [
    "本节课掌握了基本操作，个别细节还不够熟，课后多练几遍。",
    "对知识点的理解更清楚了，需要再复习一遍巩固。",
    "跟着演示做了一遍，独立完成还有差距，继续练习。",
    "重点内容基本听懂，难点还要再琢磨。",
    "课上内容能跟上，课后整理一下笔记。",
    "实操环节收获比较大，课后再动手做一次。",
    "概念理解了，具体应用还不够熟练。",
    "本节内容掌握得还可以，个别步骤容易出错。",
    "整体跟得上，课后把练习题做完。",
    "把课上的操作流程记下来了，回头复盘一遍。",
    "基本能独立完成操作，速度还需要提上来。",
    "知识点记住了，实际动手时还是要想一下。",
]

_LOCK = threading.Lock()
_STATS = {"added": 0, "skipped": 0, "failed": 0, "teaches": 0}

# 洗牌后逐条取用，一轮用完再重新洗，避免连续几条评语一模一样
_POOL_LOCK = threading.Lock()
_POOL_STATE = {}


def _reset_pools():
    with _POOL_LOCK:
        _POOL_STATE.clear()


def _next_text(data_type):
    """取一条本轮没用过的评语；池子取空后重新洗牌，但避免和上一条重复。

    原来池子空后直接重填，课多的课程会连续两条一模一样（池子只有 12 条，
    45 堂课就是 4 轮），看起来很不自然。
    """
    with _POOL_LOCK:
        lst = _POOL_STATE.get(data_type)
        if not lst:
            lst = (_EVAL_POOL if data_type == "1" else _SUM_POOL)[:]
            random.shuffle(lst)
            last = _POOL_STATE.get("last_" + data_type)
            # 洗牌后若末尾恰好还是上一条，换到开头去
            if last and len(lst) > 1 and lst[-1] == last:
                lst.insert(0, lst.pop())
            _POOL_STATE[data_type] = lst
        text = lst.pop()
        _POOL_STATE["last_" + data_type] = text
        return text


def _reset_stats():
    with _LOCK:
        for k in _STATS:
            _STATS[k] = 0


def _bump(key, n=1):
    with _LOCK:
        _STATS[key] += n


def list_teaches(client, course):
    """取课程下的全部课堂（含未开始的），按日期升序。"""
    r = client.api_get(
        "spoc/courseFaceTeachInfo/student/v2/listByDates",
        {
            "courseInfoId": course.get("courseInfoId", ""),
            "classId": course.get("classId", ""),
            "pageNum": 1,
            "pageSize": _PAGE_SIZE,
        },
    ) or {}
    rows = r.get("rows") or []
    rows.sort(key=lambda x: (x.get("teachDate") or "", x.get("classSection") or ""))
    return rows


def _already(client, teach_id, data_type):
    r = client.api_get(
        "spoc/courseFaceTeachEvaluation/info",
        {"teachId": teach_id, "dataType": data_type},
    ) or {}
    d = r.get("data")
    # 服务端偶尔返回空对象，只有带 id 才算真的填过
    return d if (isinstance(d, dict) and d.get("id")) else None


def _submit(client, course, teach_id, data_type, star, content):
    body = {
        "classId": course.get("classId", ""),
        "courseId": course.get("courseId", ""),
        "courseInfoId": course.get("courseInfoId", ""),
        "content": content,
        "dataType": data_type,
        "star": int(star),
        "teachId": teach_id,
    }
    r = client.api_post("spoc/courseFaceTeachEvaluation", body) or {}
    return int(r.get("code") or 0) == 200


def _one_teach(client, course, teach, star, content, randomize=False):
    """处理一堂课：评价 + 总结 各查一次，缺哪条补哪条。"""
    teach_id = teach.get("id") or ""
    date = (teach.get("teachDate") or "")[5:]      # 只留 MM-DD，日志更短
    if not teach_id:
        return
    for data_type, label in _DATA_TYPES:
        if stop_requested():
            return
        try:
            if _already(client, teach_id, data_type):
                _bump("skipped")
                continue
            text = _next_text(data_type) if randomize else content
            if _submit(client, course, teach_id, data_type, star, text):
                _bump("added")
                log("%s ✓ %s" % (date, label), "SUCCESS")
            else:
                _bump("failed")
                log("%s ✗ %s 提交失败" % (date, label), "WARNING")
        except Exception as e:
            _bump("failed")
            log("%s ✗ %s 异常: %s" % (date, label, e), "ERROR")


def run_evaluate(client, course, star=5, content="好", randomize=False):
    """批量填写课后评价与自我总结。

    randomize=True 时忽略 content，从评语池里随机取（评价、总结各一套）。
    """
    _reset_stats()
    _reset_pools()
    name = course.get("courseName", "")
    log("[%s] 开始填写课后评价与自我总结" % name, "INFO")

    teaches = list_teaches(client, course)
    if not teaches:
        log("没有查到课堂记录，该课程可能不适用这个功能", "WARNING")
        return _STATS

    today = time.strftime("%Y-%m-%d")
    # 未来的课不填：老师都还没上，填了也容易惹眼
    todo = [t for t in teaches if (t.get("teachDate") or "") <= today]
    _bump("teaches", len(todo))
    skip_future = len(teaches) - len(todo)
    log("共 %d 堂课%s，逐条检查…"
        % (len(todo), ("（另有 %d 堂未来课程跳过）" % skip_future) if skip_future else ""),
        "INFO")

    with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
        list(pool.map(lambda t: _one_teach(client, course, t, star, content, randomize), todo))

    s = dict(_STATS)
    tip = "新增 %d 条，跳过 %d 条已填" % (s["added"], s["skipped"])
    if s["failed"]:
        tip += "，失败 %d 条" % s["failed"]
    log("评价完成：%s" % tip, "SUCCESS" if not s["failed"] else "WARNING")
    return s
