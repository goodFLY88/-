"""通用工具模块:日志、格式化、输入校验。"""

import os
import sys
import time
from datetime import datetime
from typing import Optional

# 日志级别颜色(CLI 终端 ANSI 转义)
_LEVEL_COLORS = {
    "INFO": "\033[36m",      # 青色
    "SUCCESS": "\033[32m",   # 绿色
    "WARNING": "\033[33m",   # 黄色
    "ERROR": "\033[31m",     # 红色
    "DEBUG": "\033[90m",     # 灰色
}
_RESET = "\033[0m"

# 落盘日志文件；CLI 下不设置，只在 App 里由 setup_file_log() 打开。
# 息屏后进程被系统杀掉时，内存里的日志会一起消失，必须留一份在磁盘上。
LOG_FILE: Optional[str] = None
LOG_KEEP_DAYS = 3


def setup_file_log(log_dir: str, keep_days: int = LOG_KEEP_DAYS) -> Optional[str]:
    """打开按天切分的日志文件，并清掉超过 keep_days 的旧文件。

    返回当前日志路径；目录不可写时返回 None（日志退回只打印，不影响业务）。
    """
    global LOG_FILE
    try:
        os.makedirs(log_dir, exist_ok=True)
        cutoff = time.time() - keep_days * 86400
        for name in os.listdir(log_dir):
            if not (name.startswith("app-") and name.endswith(".log")):
                continue
            p = os.path.join(log_dir, name)
            try:
                if os.path.getmtime(p) < cutoff:
                    os.remove(p)
            except Exception:
                pass
        LOG_FILE = os.path.join(log_dir, "app-%s.log" % time.strftime("%Y-%m-%d"))
        return LOG_FILE
    except Exception:
        LOG_FILE = None
        return None


def _write_file(level: str, msg: str) -> None:
    if not LOG_FILE:
        return
    try:
        line = "%s [%s] %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                 level, msg)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def log(msg: str, level: str = "INFO") -> None:
    """统一日志输出,带时间戳和级别颜色。

    :param msg: 日志内容
    :param level: INFO / SUCCESS / WARNING / ERROR / DEBUG
    """
    # 先落盘：Chaquopy 的后台线程里 stdout 可能不可用，print 会抛异常。
    # 如果先 print 再写文件，文件日志会一起丢掉——而这正是排查息屏失效
    # 唯一靠得住的东西。
    _write_file(level, msg)
    try:
        color = _LEVEL_COLORS.get(level, "")
        ts = datetime.now().strftime("%H:%M:%S")
        # Windows 终端可能不支持 ANSI,检测后降级
        if sys.platform == "win32" and not _supports_ansi():
            print(f"[{ts}] [{level}] {msg}", flush=True)
        else:
            print(f"{color}[{ts}] [{level}]{_RESET} {msg}", flush=True)
    except Exception:
        pass


def _supports_ansi() -> bool:
    """检测当前终端是否支持 ANSI 转义码。"""
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        # ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
        return bool(kernel32.GetConsoleMode(kernel32.GetStdHandle(-11)) & 0x0004)
    except Exception:
        return False


def print_banner() -> None:
    """打印程序启动横幅。"""
    banner = (
        "\n" + "=" * 52 + "\n"
        "        ICVE_Toolkit\n"
        "        SPOC / MOOC / 资源库刷课 + 签到改签\n"
        "        协议: CC BY-NC-SA 4.0 (禁止商用)\n"
        + "=" * 52
    )
    print(banner, flush=True)


def print_menu(items: list) -> None:
    """打印数字菜单。

    :param items: [(编号, 文本), ...] 或 [文本, ...]
    """
    print("\n" + "-" * 40, flush=True)
    for i, item in enumerate(items, 1):
        if isinstance(item, tuple):
            num, text = item
            print(f"  [{num}] {text}", flush=True)
        else:
            print(f"  [{i}] {item}", flush=True)
    print("-" * 40, flush=True)


def input_choice(prompt: str, valid: Optional[list] = None) -> str:
    """读取用户输入并可选校验。

    :param prompt: 提示文本
    :param valid: 合法值列表,为 None 则不校验
    :return: 用户输入(已 strip)
    """
    while True:
        choice = input(f"  {prompt}: ").strip()
        if valid is None or choice in valid:
            return choice
        print("  无效选择,请重试", flush=True)


def input_int(prompt: str, min_val: int = 0, max_val: Optional[int] = None) -> Optional[int]:
    """读取整数输入,返回 None 表示用户放弃。

    :param prompt: 提示文本
    :param min_val: 最小值(含)
    :param max_val: 最大值(含),None 不限
    :return: 整数或 None
    """
    while True:
        raw = input(f"  {prompt}: ").strip()
        if raw == "":
            return None
        if raw.isdigit():
            val = int(raw)
            if val >= min_val and (max_val is None or val <= max_val):
                return val
        print(f"  请输入 {min_val}~{max_val or '∞'} 之间的数字", flush=True)


def truncate(text: str, max_len: int = 40) -> str:
    """截断文本,超长加省略号。"""
    if not text:
        return ""
    return text[:max_len] + "..." if len(text) > max_len else text
