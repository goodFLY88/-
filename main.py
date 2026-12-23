# -*- coding: utf-8 -*-
"""智慧职教助手 —— Kivy 启动壳（WebView 版）

界面整体复用 Ne0x-ai/icve-toolkit-android 的前端（www/index.html + style.css + app.js），
由本地 Python 服务 android_server.py 提供静态文件与 /api 接口；
Android 上在 Activity 顶层铺一个系统 WebView 加载 http://127.0.0.1:8931/。
"""

import os
import socket
import sys
import threading
import time
import traceback

os.environ.setdefault("KIVY_NO_ARGS", "1")

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.app import App

APP_VERSION = "v2.14.1"
WEB_PORT = 8931
HOME_URL = "http://127.0.0.1:%d/" % WEB_PORT


def _pick_app_dir():
    cands = []
    try:
        cands.append(os.path.dirname(os.path.abspath(__file__)))
    except Exception:
        pass
    try:
        cands.append(os.getcwd())
    except Exception:
        pass
    try:
        ap = os.environ.get("ANDROID_APP_PATH") or ""
        if ap:
            cands.append(os.path.dirname(ap))
            cands.append(ap)
    except Exception:
        pass
    for k in ("ANDROID_PRIVATE", "ANDROID_ARGUMENT"):
        try:
            v = os.environ.get(k) or ""
            if v:
                cands.append(v)
        except Exception:
            pass
    uniq = []
    for c in cands:
        if c and c not in uniq:
            uniq.append(c)
    for c in uniq:
        try:
            if os.path.isdir(os.path.join(c, "www")):
                return c
        except Exception:
            continue
    for c in uniq:
        return c
    return "."


APP_DIR = _pick_app_dir()
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

# Kivy 自带 Roboto 不含中文：把中文字体注册成 Roboto（旧版验证过的做法），
# 这样启动/出错提示不会变成豆腐块
try:
    from kivy.core.text import LabelBase
    _font = os.path.join(APP_DIR, "NotoSansSC.ttf")
    if os.path.isfile(_font):
        LabelBase.register(name="Roboto", fn_regular=_font, fn_bold=_font,
                           fn_italic=_font, fn_bolditalic=_font)
except Exception:
    pass

# 安卓上 socket.getfqdn 反向解析 127.0.0.1 可能走 netd 卡住；
# HTTPServer.server_bind 会调它，直接返回原值避免服务起不来
try:
    socket.getfqdn = lambda name="": name or "localhost"
except Exception:
    pass


def _crash_log(text):
    paths = [os.path.join(APP_DIR, "crash.log")]
    try:
        from android import mActivity
        d = mActivity.getExternalFilesDir(None)
        if d is not None:
            paths.append(os.path.join(str(d.getAbsolutePath()), "crash.log"))
    except Exception:
        pass
    for p in paths:
        try:
            with open(p, "a", encoding="utf-8") as f:
                f.write(text)
        except Exception:
            pass


def _install_crash_logger():
    def _hook(exc_type, exc_value, exc_tb):
        text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        _crash_log(text + "\n")
        sys.stderr.write(text)

    sys.excepthook = _hook
    try:
        from kivy.base import ExceptionManager, ExceptionHandler

        class CrashLogger(ExceptionHandler):
            def handle_exception(self, inst):
                text = "".join(traceback.format_exception(
                    type(inst), inst, inst.__traceback__))
                _crash_log(text + "\n")
                sys.stderr.write(text)
                return ExceptionManager.PASS

        ExceptionManager.add_handler(CrashLogger())
    except Exception:
        pass


_webview_ref = [None]
_activity_ref = [None]
_theme_value_cb = [None]
_last_dark = [None]
_last_ext = [None]


def _is_android():
    return ("ANDROID_ARGUMENT" in os.environ
            or "ANDROID_PRIVATE" in os.environ
            or hasattr(sys, "getandroidapilevel"))


def _android_context():
    """尽量拿到 Application Context（api_battery_status 等用）。"""
    try:
        from android import mActivity
        return mActivity.getApplicationContext()
    except Exception:
        return None


def _make_insets_listener():
    """Android 15+（targetSdk 35+）强制 edge-to-edge：给 WebView 加系统栏内边距，
    让页面内容排在状态栏/导航栏之下，避免顶栏被状态栏压住。"""
    from jnius import PythonJavaClass, java_method

    class _InsetsListener(PythonJavaClass):
        __javacontext__ = "app"
        __javainterfaces__ = ["android/view/View$OnApplyWindowInsetsListener"]

        @java_method("(Landroid/view/View;Landroid/view/WindowInsets;)Landroid/view/WindowInsets;")
        def onApplyWindowInsets(self, view, insets):
            try:
                from jnius import autoclass
                top = bottom = left = right = 0
                try:
                    WIT = autoclass("android.view.WindowInsets$Type")
                    bars = insets.getInsets(WIT.systemBars())
                    top = int(bars.top)
                    bottom = int(bars.bottom)
                    left = int(bars.left)
                    right = int(bars.right)
                    try:
                        ime = insets.getInsets(WIT.ime())
                        bottom = max(bottom, int(ime.bottom))
                    except Exception:
                        pass
                except Exception:
                    top = int(insets.getSystemWindowInsetTop())
                    bottom = int(insets.getSystemWindowInsetBottom())
                    left = int(insets.getSystemWindowInsetLeft())
                    right = int(insets.getSystemWindowInsetRight())
                view.setPadding(left, top, right, bottom)
            except Exception:
                pass
            return insets

    return _InsetsListener()


def _show_webview(url):
    """在 Activity 内容区顶层叠一个全屏 WebView 加载本地页面。"""
    from android import mActivity
    from android.runnable import run_on_ui_thread
    from jnius import autoclass

    @run_on_ui_thread
    def _go():
        try:
            activity = mActivity
            WebView = autoclass("android.webkit.WebView")
            WebViewClient = autoclass("android.webkit.WebViewClient")
            LayoutParams = autoclass("android.view.ViewGroup$LayoutParams")
            ColorCls = autoclass("android.graphics.Color")

            web = WebView(activity)
            settings = web.getSettings()
            settings.setJavaScriptEnabled(True)
            settings.setDomStorageEnabled(True)
            settings.setDatabaseEnabled(True)
            settings.setUseWideViewPort(True)
            settings.setLoadWithOverviewMode(True)
            try:
                settings.setMixedContentMode(0)  # MIXED_CONTENT_ALWAYS_ALLOW
            except Exception:
                pass
            try:
                settings.setCacheMode(-1)        # LOAD_DEFAULT
            except Exception:
                pass
            web.setVerticalScrollBarEnabled(False)
            web.setHorizontalScrollBarEnabled(False)
            try:
                web.setOverScrollMode(2)         # OVER_SCROLL_NEVER
            except Exception:
                pass
            web.setWebViewClient(WebViewClient())
            try:
                web.setBackgroundColor(ColorCls.parseColor("#F3F5F8"))
            except Exception:
                pass
            _webview_ref[0] = web
            try:
                # 软键盘弹出时压缩页面高度，登录页输入框不被键盘遮挡
                activity.getWindow().setSoftInputMode(0x10)  # ADJUST_RESIZE
            except Exception:
                pass
            try:
                listener = _make_insets_listener()
                _webview_ref.append(listener)
                web.setOnApplyWindowInsetsListener(listener)
            except Exception as e:
                print("[insets] listener 设置失败:", e, flush=True)

            # 叠在 Kivy SurfaceView 之上，不破坏 Kivy 生命周期
            activity.addContentView(web, LayoutParams(-1, -1))
            try:
                web.requestApplyInsets()
            except Exception:
                pass
            web.loadUrl(url)
            _activity_ref[0] = activity
            _apply_system_bars(activity, _system_dark(activity))
            try:
                _theme_value_cb[0] = _make_theme_callback()
            except Exception as e:
                print("[theme] callback 创建失败:", e, flush=True)
            try:
                Clock.schedule_interval(_poll_web_tick, 0.8)
            except Exception:
                pass
            print("[webview] loaded", url, flush=True)
        except Exception:
            traceback.print_exc()
            _crash_log(traceback.format_exc())

    _go()


def _system_dark(activity):
    """系统是否处于深色模式（uiMode & UI_MODE_NIGHT_MASK(0x30) == NIGHT_YES(0x20)）。"""
    try:
        cfg = activity.getResources().getConfiguration()
        return (int(cfg.uiMode) & 0x30) == 0x20
    except Exception:
        return False


def _apply_system_bars(activity, dark, top_hex=None, nav_hex=None):
    """同步状态栏/导航栏颜色与图标明暗（与参考 MainActivity 的配色一致）。"""
    try:
        from jnius import autoclass
        window = activity.getWindow()
        top_hex = top_hex or ("#0B0E13" if dark else "#F3F5F8")
        nav_hex = nav_hex or ("#121720" if dark else "#FFFFFF")
        ColorCls = autoclass("android.graphics.Color")
        window.clearFlags(1024)
        window.addFlags(-2147483648)
        window.setStatusBarColor(ColorCls.parseColor(top_hex))
        try:
            window.setNavigationBarColor(ColorCls.parseColor(nav_hex))
        except Exception:
            pass
        view = window.getDecorView()
        try:
            view.setFitsSystemWindows(True)
        except Exception:
            pass
        # 浅色底用深色图标 LIGHT_STATUS_BAR(0x2000) | LIGHT_NAVIGATION_BAR(0x10)；深色底用浅色图标
        view.setSystemUiVisibility(0 if dark else 0x2010)
        web = _webview_ref[0]
        if web is not None:
            try:
                web.setBackgroundColor(ColorCls.parseColor(top_hex))
            except Exception:
                pass
    except Exception as e:
        print("[statusbar] 设置失败:", e, flush=True)


def _make_theme_callback():
    """接收 evaluateJavascript 的返回值，前端 data-theme 变化时同步系统栏。"""
    from jnius import PythonJavaClass, java_method

    class _ThemeCB(PythonJavaClass):
        __javacontext__ = "app"
        __javainterfaces__ = ["android/webkit/ValueCallback"]

        def __init__(self):
            super().__init__()

        @java_method("(Ljava/lang/Object;)V")
        def onReceiveValue(self, value):
            try:
                s = str(value) if value is not None else ""
                dark = "dark" in s
                if _last_dark[0] == dark:
                    return
                _last_dark[0] = dark
                act = _activity_ref[0]
                if act is not None:
                    _apply_system_bars(act, dark)
            except Exception:
                pass

    return _ThemeCB()


def _url_allowed(u):
    """本地页面、登录链路（icve.com.cn 域 + 本地 9527 回调）留在 WebView 内。"""
    if u.startswith(HOME_URL) or u.startswith("http://127.0.0.1:9527"):
        return True
    if u in ("about:blank", "") or u.startswith("data:") or u.startswith("javascript:"):
        return True
    try:
        from urllib.parse import urlparse
        host = (urlparse(u).hostname or "").lower()
        return host == "icve.com.cn" or host.endswith(".icve.com.cn")
    except Exception:
        return False


def _open_external(url):
    try:
        from android import mActivity
        from jnius import autoclass
        Intent = autoclass("android.content.Intent")
        Uri = autoclass("android.net.Uri")
        mActivity.startActivity(Intent("android.intent.action.VIEW", Uri.parse(url)))
    except Exception as e:
        print("[external] 打开失败:", e, flush=True)


def _poll_web_tick(_dt):
    """定时：读取前端 data-theme 同步系统栏（及深色模式），外部链接交给系统浏览器。"""
    web = _webview_ref[0]
    cb = _theme_value_cb[0]
    if web is None:
        return True
    try:
        from android.runnable import run_on_ui_thread

        @run_on_ui_thread
        def _tick():
            try:
                cur = str(web.getUrl() or "")
                if cur and not _url_allowed(cur):
                    if _last_ext[0] != cur:
                        _last_ext[0] = cur
                        _open_external(cur)
                    try:
                        if web.canGoBack():
                            web.goBack()
                        else:
                            web.loadUrl(HOME_URL)
                    except Exception:
                        pass
                    return
                _last_ext[0] = None
                if cb is not None:
                    web.evaluateJavascript(
                        "(document.documentElement.getAttribute('data-theme')||'')", cb)
            except Exception:
                pass

        _tick()
    except Exception:
        pass
    return True


def _webview_go_back():
    web = _webview_ref[0]
    if web is None:
        return False
    try:
        if not web.canGoBack():
            return False

        def _back():
            try:
                web.goBack()
            except Exception:
                pass

        from android.runnable import run_on_ui_thread
        run_on_ui_thread(_back)()
        return True
    except Exception:
        return False


class BootApp(App):
    def build(self):
        Window.clearcolor = (0.953, 0.961, 0.973, 1)
        root = BoxLayout(orientation="vertical")
        with root.canvas.before:
            Color(0.953, 0.961, 0.973, 1)
            self._bg = Rectangle(pos=root.pos, size=root.size)

        def _sync(*_):
            self._bg.pos = root.pos
            self._bg.size = root.size

        root.bind(pos=_sync, size=_sync)
        self.msg = Label(text="正在启动智慧职教助手…", font_size=dp(16),
                         color=(0.278, 0.333, 0.408, 1))
        root.add_widget(self.msg)
        self._root = root
        Window.bind(on_keyboard=self._on_keyboard)
        return root

    def on_start(self):
        threading.Thread(target=self._boot, daemon=True).start()

    def on_pause(self):
        return True

    def on_resume(self):
        web = _webview_ref[0]
        if web is not None:
            try:
                web.onResume()
            except Exception:
                pass

    def _boot(self):
        ok = False
        err = ""
        detail = ""
        stage = "导入模块"
        try:
            import android_server
            # 已有本应用的本地服务在运行（旧进程缓存未退出仍占着 8931 / 页面重入）：
            # 直接复用现有服务，避免再次 bind 报 OSError [Errno 98] Address already in use
            if self._existing_server():
                stage = "复用本地服务"
                ok = True
            else:
                stage = "启动本地服务"
                try:
                    android_server.start(APP_DIR, WEB_PORT)
                except OSError as e:
                    if getattr(e, "errno", None) == 98 and self._wait_port(timeout=4.0):
                        stage = "复用本地服务"
                        ok = True
                    else:
                        raise
                if not ok:
                    stage = "等待端口"
                    ok = self._wait_port()
                if not ok:
                    err = "本地服务启动超时 (%s)" % APP_DIR
        except Exception as e:
            err = "本地服务启动失败: %s: %s" % (
                type(e).__name__, str(e)[:120])
            detail = "阶段=%s\n目录=%s\n%s" % (
                stage, APP_DIR, traceback.format_exc()[-700:])
            traceback.print_exc()
            _crash_log(detail)
        Clock.schedule_once(
            lambda dt: self._after_server(ok, err, detail), 0)

    @staticmethod
    def _existing_server():
        """端口上是否已有本应用的 /api/state 服务在跑。"""
        try:
            import urllib.request
            with urllib.request.urlopen(HOME_URL + "api/state", timeout=1.5) as r:
                data = r.read(400).decode("utf-8", "ignore")
            return '"version"' in data
        except Exception:
            return False

    @staticmethod
    def _wait_port(timeout=30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                s = socket.create_connection(("127.0.0.1", WEB_PORT), 0.3)
                s.close()
                return True
            except Exception:
                time.sleep(0.1)
        return False

    def _after_server(self, ok, err="", detail=""):
        if not ok:
            txt = err or "启动失败"
            if detail:
                txt += "\n\n" + detail
            try:
                self.msg.text = txt
                self.msg.font_size = dp(11)
                self.msg.halign = "left"
                self.msg.valign = "top"
                self.msg.text_size = (Window.width - dp(24), None)
            except Exception:
                pass
            return
        self.msg.text = "正在打开界面…"
        if _is_android():
            try:
                _show_webview(HOME_URL)
                return
            except Exception:
                traceback.print_exc()
                _crash_log(traceback.format_exc())
        # 非安卓环境（本机调试）：直接拉起系统浏览器
        try:
            import webbrowser
            webbrowser.open(HOME_URL)
        except Exception:
            pass

    def _on_keyboard(self, window, key, *args):
        if key == 27:  # Android 返回键
            if _webview_go_back():
                return True
        return False


if __name__ == "__main__":
    _install_crash_logger()
    BootApp().run()
