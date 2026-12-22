# -*- coding: utf-8 -*-
"""ICVE 智慧职教助手（KivyMD）—— Emerald Clarity 界面

仿照 Ne0x-ai/icve-toolkit-android 的界面结构重做：
- 顶部栏：绿色 Logo + 「智慧职教助手」+ 右上角用户胶囊（未登录/当前账号）
- 底部胶囊导航：签到 / 作业 / 刷课 / 我的
- 签到页：课程卡 + 筛选 chips（全部/已签/迟到/请假/未签/可改签）+ 票据列表
  （点击一条 → 补签 / 改签六状态 / 查看同班名单）
- 作业页：课程卡 + 状态筛选 + 作业/考试列表（点击 → 自动作答）
- 刷课页：课程卡 + 任务范围 + 实时日志终端 + 开始/停止
- 我的页：账号卡、切换已保存账号、自动签到值守开关、退出登录
"""

import re
import sys
import threading
import time
from datetime import datetime

from kivy.clock import Clock
from kivy.graphics import Color, Ellipse, Rectangle, RoundedRectangle
from kivy.metrics import dp
from kivy.properties import BooleanProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.scrollview import ScrollView
from kivy.uix.screenmanager import NoTransition
from kivy.uix.widget import Widget
from kivymd.app import MDApp
from kivymd.uix.boxlayout import MDBoxLayout
from kivymd.uix.button import MDFlatButton, MDRaisedButton
from kivymd.uix.dialog import MDDialog
from kivymd.uix.label import MDIcon, MDLabel
from kivymd.uix.screen import MDScreen
from kivymd.uix.screenmanager import MDScreenManager
from kivymd.uix.textfield import MDTextField

from zjy_client import ZjyClient, SSO_BASE
from auth import _exchange_token
from speed_course import run_speed_course
from answer import (get_course_exams_list, do_auto_answer_single_exam,
                    run_auto_answer_all_task)
from sign import (get_signs, batch_sign, do_sign_action, one_click_sign,
                  SIGN_TYPE_MAP, SIGN_STATUS_MAP)
from accounts import list_accounts, save_account, delete_account

from kivy.core.text import LabelBase
LabelBase.register(name="Roboto",
                   fn_regular="NotoSansSC.ttf",
                   fn_bold="NotoSansSC.ttf",
                   fn_italic="NotoSansSC.ttf",
                   fn_bolditalic="NotoSansSC.ttf")


def _patch_pil_rectangle():
    """兼容 kivymd 1.0.2 阴影绘制的负坐标 bug（治本）。"""
    try:
        from PIL import ImageDraw
    except ImportError:
        return
    _orig = ImageDraw.ImageDraw.rectangle

    def _norm(xy):
        if not isinstance(xy, (list, tuple)):
            return None
        try:
            if len(xy) == 4 and not isinstance(xy[0], (list, tuple)):
                x0, y0, x1, y1 = xy
            elif len(xy) >= 2 and isinstance(xy[0], (list, tuple)):
                (x0, y0), (x1, y1) = xy[0], xy[1]
            else:
                return None
            x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
            return [(x0, y0), (max(x1, x0), max(y1, y0))]
        except Exception:
            return None

    def _safe_rectangle(self, xy, *args, **kwargs):
        try:
            return _orig(self, xy, *args, **kwargs)
        except ValueError:
            pass
        except Exception:
            return None
        fixed = _norm(xy)
        try:
            return _orig(self, fixed if fixed else [(0, 0), (0, 0)],
                         *args, **kwargs)
        except Exception:
            return None

    ImageDraw.ImageDraw.rectangle = _safe_rectangle


_patch_pil_rectangle()

APP_VERSION = "v1.4.0"


def _append_diag(text):
    for p in ("/sdcard/icve_crash.log", "icve_crash.log"):
        try:
            with open(p, "a", encoding="utf-8") as f:
                f.write(text + "\n")
            return
        except Exception:
            continue


# ==================== Emerald Clarity 设计令牌 ====================
BRAND = [0.043, 0.478, 0.271, 1]        # #0b7a45
BRAND_DEEP = [0.024, 0.373, 0.208, 1]   # #065f35
BRAND_BRIGHT = [0.063, 0.725, 0.506, 1]  # #10b981
BRAND_SOFT = [0.902, 0.965, 0.933, 1]   # #e6f6ee
BRAND_SOFT2 = [0.827, 0.937, 0.875, 1]  # #d3efdf
BG = [0.953, 0.961, 0.973, 1]           # #f3f5f8
CARD = [1, 1, 1, 1]
CARD2 = [0.973, 0.976, 0.988, 1]        # #f8f9fc
SOFT = [0.925, 0.937, 0.957, 1]         # #eceff4
HAIR = [0.94, 0.945, 0.955, 1]
TEXT = [0.059, 0.090, 0.165, 1]         # #0f172a
SUB = [0.278, 0.333, 0.408, 1]          # #475569
MUTED = [0.482, 0.525, 0.596, 1]        # #7b8698
OK = BRAND
WARN = [0.706, 0.325, 0.035, 1]         # #b45309
WARN_SOFT = [0.996, 0.953, 0.886, 1]    # #fef3e2
ERR = [0.788, 0.212, 0.212, 1]          # #c93636
ERR_SOFT = [0.992, 0.925, 0.925, 1]     # #fdecec
INFO = [0.114, 0.388, 0.847, 1]         # #1d63d8
INFO_SOFT = [0.922, 0.953, 1, 1]
LOG_BG = [0.051, 0.067, 0.090, 1]       # #0d1117
LOG_TEXT = [0.788, 0.820, 0.851, 1]     # #c9d1d9
WHITE = [1, 1, 1, 1]

R_CARD = [dp(18), dp(18), dp(18), dp(18)]
R_MD = [dp(14), dp(14), dp(14), dp(14)]
R_SM = [dp(10), dp(10), dp(10), dp(10)]
R_PILL = [dp(999), dp(999), dp(999), dp(999)]


# ==================== 基础工具 ====================
def _round_bg(w, color=None, radius=None):
    """给任意容器加圆角底，返回 (Color, RoundedRectangle) 以便改颜色。"""
    color = color or CARD
    radius = radius or R_CARD
    with w.canvas.before:
        c = Color(*color)
        rect = RoundedRectangle(pos=w.pos, size=w.size, radius=radius)

    def _sync(*_):
        rect.pos = w.pos
        rect.size = w.size

    w.bind(pos=_sync, size=_sync)
    return c, rect


def label(text, size=14, color=None, bold=False, wrap=True, height=None,
          halign="left", markup=False):
    """统一样式文本标签：自动按宽度换行并撑开高度。"""
    l = MDLabel(text=text, theme_text_color="Custom", text_color=color or TEXT,
                font_size=dp(size), bold=bold, halign=halign, valign="center",
                markup=markup, size_hint_y=None)
    if wrap:
        l.bind(width=lambda w, x: setattr(w, "text_size", (max(0, x), None)))
        l.height = height or dp(size * 1.6)
        if height is None:
            l.bind(texture_size=lambda w, ts: setattr(
                w, "height", max(dp(size * 1.45), ts[1])))
    else:
        l.height = height or dp(size * 1.7)
        l.shorten = True
        l.shorten_from = "right"
    return l


def icon_box(icon, box_size=36, icon_size=None, color=None, bg=None,
             radius=None, on_tap=None):
    """固定尺寸图标按钮（BoxLayout 里居中放 MDIcon）。"""
    icon_size = icon_size or box_size * 0.56
    pad = max(0.0, (box_size - icon_size) / 2.0)
    if on_tap is not None:
        box = TouchBox(on_tap=on_tap, bg=bg if bg is not None else [0, 0, 0, 0],
                       radius=radius or [dp(box_size / 2.0)] * 2,
                       size_hint=(None, None),
                       size=(dp(box_size), dp(box_size)),
                       padding=(dp(pad),) * 4)
    else:
        box = MDBoxLayout(size_hint=(None, None),
                          size=(dp(box_size), dp(box_size)),
                          padding=(dp(pad),) * 4)
        if bg is not None:
            _round_bg(box, color=bg, radius=radius or [dp(box_size / 2.0)] * 2)
    ic = MDIcon(icon=icon, font_size=dp(icon_size), theme_text_color="Custom",
                text_color=color or SUB, size_hint=(None, None))
    ic.size = (dp(icon_size), dp(icon_size))
    box.add_widget(ic)
    return box


def pill_tag(text, fg=SUB, bg=SOFT, size=11, pad_x=8):
    """小胶囊标签（固定宽度，按字数估算）。"""
    w = dp(pad_x * 2 + len(str(text)) * (size * 1.05))
    t = MDBoxLayout(size_hint=(None, None), size=(w, dp(size + 11)),
                    md_bg_color=[0, 0, 0, 0])
    _round_bg(t, color=bg, radius=R_PILL)
    l = MDLabel(text=str(text), theme_text_color="Custom", text_color=fg,
                font_size=dp(size), halign="center", valign="center",
                bold=True, size_hint=(1, 1))
    t.add_widget(l)
    return t


class TouchBox(MDBoxLayout):
    """可点击的容器（不抢滚动手势：按下→抬起未移动才算点击）。"""

    def __init__(self, on_tap=None, bg=None, radius=None, **kw):
        super().__init__(**kw)
        self.md_bg_color = [0, 0, 0, 0]
        self.on_tap = on_tap
        if bg is not None:
            self._bgc, _ = _round_bg(self, color=bg, radius=radius or R_CARD)
            self._bg_normal = bg
        self._down = None

    def on_touch_down(self, touch):
        # 先让子控件（如行内删除图标）处理，子控件没消费才算点在本行上
        if self.collide_point(*touch.pos) and self.on_tap:
            if super().on_touch_down(touch):
                return True
            self._down = touch.pos
            return True
        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        if self._down:
            x, y = self._down
            if abs(touch.x - x) > dp(18) or abs(touch.y - y) > dp(18):
                self._down = None
        return super().on_touch_move(touch)

    def on_touch_up(self, touch):
        d = self._down
        self._down = None
        if d and self.on_tap and self.collide_point(*touch.pos):
            try:
                self.on_tap()
            except Exception as e:
                print(f"[TouchBox] on_tap 异常: {e}", flush=True)
            return True
        return super().on_touch_up(touch)


class PillButton(TouchBox):
    """自绘圆角按钮（不依赖 MDRaisedButton 材质样式，保证与卡片一致的 Emerald 视觉）。"""

    disabled = BooleanProperty(False)

    def __init__(self, text, height=48, bg=None, fg=WHITE, **kw):
        self.register_event_type("on_release")
        bg = bg or BRAND
        super().__init__(on_tap=self._fire, bg=bg, radius=R_MD,
                         size_hint=(1, None), height=dp(height),
                         padding=(dp(10), 0, dp(10), 0), **kw)
        self._lbl = MDLabel(text=str(text), theme_text_color="Custom",
                            text_color=fg, font_size=dp(14), bold=True,
                            halign="center", valign="middle",
                            shorten=True, shorten_from="right",
                            size_hint=(1, 1))
        self.add_widget(self._lbl)

    def _fire(self):
        if self.disabled:
            return
        self.dispatch("on_release")

    def on_release(self, *args):
        pass

    def on_disabled(self, inst, val):
        self.opacity = 0.45 if val else 1.0


def primary_button(text, height=48, bg=None, fg=WHITE, **kw):
    return PillButton(text, height=height, bg=bg or BRAND, fg=fg, **kw)


def ghost_button(text, height=40, bg=None, fg=None, **kw):
    return PillButton(text, height=height, bg=bg or SOFT, fg=fg or SUB, **kw)


class TapRow(MDBoxLayout):
    """滚动列表里的可点击行（点击判定统一交给 TapScrollView）。"""

    def __init__(self, on_tap=None, orientation="horizontal",
                 padding=(dp(12), dp(10), dp(12), dp(10)), spacing=dp(10),
                 bg=None, radius=None, **kw):
        super().__init__(orientation=orientation, size_hint_y=None,
                         padding=padding, spacing=spacing, **kw)
        self.md_bg_color = [0, 0, 0, 0]
        self.on_tap = on_tap
        self._bgc, _ = _round_bg(self, color=bg or CARD, radius=radius or R_CARD)
        self.bind(minimum_height=self.setter("height"))
        self.height = dp(60)


class TapScrollView(ScrollView):
    """可滚动 + 可点击行的 ScrollView（逻辑沿用已验证版本）。"""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.tap_rows = []
        self._down = None
        self._moved = False

    def _row_at(self, x, y):
        if not self.tap_rows:
            return None
        shift = self.g_translate.xy[1]
        best, best_d = None, None
        for row in self.tap_rows:
            lo = shift + row.y
            hi = lo + row.height
            if lo - dp(4) <= y <= hi + dp(4):
                d = abs(y - (lo + hi) * 0.5)
                if best_d is None or d < best_d:
                    best, best_d = row, d
        return best

    def on_touch_down(self, touch):
        if self.collide_point(touch.x, touch.y):
            self._down = (touch.x, touch.y, time.time())
            self._moved = False
        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        if self._down and not self._moved:
            x, y, _ = self._down
            if abs(touch.x - x) > dp(24) or abs(touch.y - y) > dp(24):
                self._moved = True
        return super().on_touch_move(touch)

    def on_touch_up(self, touch):
        res = super().on_touch_up(touch)
        d = self._down
        moved = self._moved
        self._down = None
        if d and not moved and time.time() - d[2] < 1.5:
            row = self._row_at(d[0], d[1])
            if row is not None and getattr(row, "on_tap", None):
                try:
                    row.on_tap()
                except Exception as e:
                    print(f"[TapScrollView] on_tap 异常: {e}", flush=True)
        return res


# ==================== 文本工具 ====================
_WEEK = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def short_title(t):
    s = str(t or "")
    s = re.sub(r"\d{4}-\d{1,2}-\d{1,2}(\s+\d{1,2}:\d{2})?\s*(星期|周)?[一二三四五六日天]?的?", "", s)
    s = re.sub(r"[（(]\s*教务同步\s*[）)]", "", s)
    s = re.sub(r"\s*\|\s*", " · ", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip(" ·") or "课堂签到"


def date_parts(v):
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", str(v or ""))
    if not m:
        return str(v or "")[5:10], "", ""
    try:
        dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except Exception:
        return str(v or "")[5:10], "", ""
    now = datetime.now()
    t0 = datetime(now.year, now.month, now.day)
    diff = (t0 - datetime(dt.year, dt.month, dt.day)).days
    tag = "今天" if diff == 0 else ("昨天" if diff == 1 else "")
    return f"{dt.month:02d}-{dt.day:02d}", _WEEK[dt.weekday()], tag


def hhmm(v):
    s = str(v or "")
    if len(s) >= 16:
        return s[11:16]
    m = re.search(r"(\d{1,2}):(\d{2})", s)
    if m:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    return ""


# ==================== 通用界面组件 ====================
def empty_state(icon, title, sub, btn_text=None, on_tap=None):
    """空态/未登录态（参考仓库：圆角图标块 + 粗标题 + 副标题 + 按钮）。"""
    box = MDBoxLayout(orientation="vertical", spacing=dp(10), size_hint_y=None,
                      padding=(dp(24), dp(44), dp(24), dp(20)))
    box.bind(minimum_height=box.setter("height"))
    ic = icon_box(icon, 72, 30, MUTED, SOFT,
                  radius=[dp(22), dp(22), dp(22), dp(22)])
    wrap_ic = MDBoxLayout(size_hint_y=None, height=dp(72),
                          padding=(0, 0, 0, 0))
    # BoxLayout 里居中放置：左右留白按钮式包裹
    row_ic = MDBoxLayout(orientation="horizontal", size_hint_y=None,
                         height=dp(72))
    row_ic.add_widget(Widget())
    row_ic.add_widget(ic)
    row_ic.add_widget(Widget())
    box.add_widget(row_ic)
    box.add_widget(label(title, 17, TEXT, bold=True, halign="center",
                         wrap=False, height=dp(30)))
    if sub:
        box.add_widget(label(sub, 13, MUTED, halign="center",
                             wrap=True, height=dp(40)))
    if btn_text and on_tap:
        btn_wrap = MDBoxLayout(size_hint_y=None, height=dp(52),
                               padding=(dp(24), dp(2), dp(24), 0))
        btn_wrap.add_widget(primary_button(btn_text, height=48,
                                           on_release=lambda *_: on_tap()))
        box.add_widget(btn_wrap)
    return box


def course_card(app, course, sub="", on_change=None, on_refresh=None,
                extra_widgets=None):
    """课程上下文卡片：课程名 + 类型胶囊 + 副标题 + 右侧刷新按钮。"""
    card = MDBoxLayout(orientation="vertical", size_hint_y=None,
                       padding=(dp(14), dp(12), dp(14), dp(10)),
                       spacing=dp(8), md_bg_color=[0, 0, 0, 0])
    _round_bg(card, CARD, R_CARD)
    card.bind(minimum_height=card.setter("height"))
    row = MDBoxLayout(orientation="horizontal", spacing=dp(8),
                      size_hint_y=None)
    row.bind(minimum_height=row.setter("height"))
    left = TouchBox(on_tap=on_change, size_hint=(1, None),
                    orientation="vertical", spacing=dp(2))
    left.padding = 0
    left.bind(minimum_height=left.setter("height"))
    trow = MDBoxLayout(orientation="horizontal", spacing=dp(6),
                       size_hint_y=None)
    trow.bind(minimum_height=trow.setter("height"))
    trow.add_widget(label((course or {}).get("courseName", "选择课程"),
                          15, TEXT, bold=True, wrap=False, height=dp(26)))
    if course:
        trow.add_widget(pill_tag(course.get("_courseType") or "SPOC",
                                 BRAND_DEEP, BRAND_SOFT, size=10))
    left.add_widget(trow)
    if sub:
        left.add_widget(label(sub, 12, SUB, height=dp(22)))
    row.add_widget(left)
    if on_refresh is not None:
        row.add_widget(icon_box("refresh", 34, 18, SUB, SOFT,
                                on_tap=on_refresh))
    card.add_widget(row)
    for w in (extra_widgets or []):
        card.add_widget(w)
    return card


_CHIP_STYLE = {
    "ok": (BRAND_DEEP, BRAND_SOFT),
    "warn": (WARN, WARN_SOFT),
    "err": (ERR, ERR_SOFT),
    "plain": (SUB, CARD2),
}


def chips_grid(items, current, on_pick):
    """筛选 chips（三列网格）。items=[(key, text, count, kind)]"""
    grid = GridLayout(cols=(2 if len(items) == 4 else 3), spacing=dp(8),
                      size_hint_y=None)
    grid.bind(minimum_height=grid.setter("height"))
    for key, text, cnt, kind in items:
        active = (key == current)
        if active:
            bg, fg = BRAND, WHITE
        else:
            fg, bg = _CHIP_STYLE.get(kind, _CHIP_STYLE["plain"])
        chip = TouchBox(on_tap=lambda k=key: on_pick(k), bg=bg, radius=R_SM,
                        size_hint_y=None, height=dp(34),
                        orientation="vertical",
                        padding=(0, dp(6), 0, dp(6)))
        chip.add_widget(MDLabel(text=f"{text} {cnt}", theme_text_color="Custom",
                                text_color=fg, font_size=dp(12), bold=active,
                                halign="center", valign="center"))
        grid.add_widget(chip)
    return grid


class TopBar(MDBoxLayout):
    """顶部栏：绿色方形 Logo + 标题 + 右上角用户胶囊。"""

    def __init__(self, app, **kw):
        super().__init__(orientation="horizontal", size_hint_y=None,
                         height=dp(54), padding=(dp(16), 0, dp(14), 0),
                         spacing=dp(8), md_bg_color=BG, **kw)
        self.app = app
        logo = MDBoxLayout(size_hint=(None, None), size=(dp(34), dp(34)),
                           padding=(dp(7),) * 4)
        _round_bg(logo, color=BRAND, radius=[dp(10)] * 4)
        ic = MDIcon(icon="school", font_size=dp(20), theme_text_color="Custom",
                    text_color=WHITE, size_hint=(None, None))
        ic.size = (dp(20), dp(20))
        logo.add_widget(ic)
        self.add_widget(logo)
        self.title = label("智慧职教助手", 17, TEXT, bold=True, wrap=False,
                           height=dp(30))
        self.title.size_hint_x = None
        self.title.width = dp(150)
        self.add_widget(self.title)
        self.add_widget(Widget())
        self.userpill = TouchBox(on_tap=self._on_user, bg=CARD, radius=R_PILL,
                                 size_hint=(None, None), height=dp(36),
                                 padding=(dp(4), dp(4), dp(12), dp(4)),
                                 spacing=dp(6))
        self.userpill.width = dp(104)
        self.av = MDBoxLayout(size_hint=(None, None), size=(dp(28), dp(28)),
                              padding=(dp(7),) * 4)
        self._av_c, _ = _round_bg(self.av, color=SOFT, radius=[dp(14)] * 2)
        self.av_lbl = MDLabel(text="?", halign="center", valign="center",
                              theme_text_color="Custom", text_color=SUB,
                              font_size=dp(13), bold=True, size_hint=(1, 1))
        self.av.add_widget(self.av_lbl)
        self.userpill.add_widget(self.av)
        self.name_lbl = label("未登录", 13, TEXT, bold=True, wrap=False,
                              height=dp(24))
        self.name_lbl.size_hint_x = None
        self.name_lbl.width = dp(52)
        self.userpill.add_widget(self.name_lbl)
        self.add_widget(self.userpill)
        self.refresh()

    def _on_user(self):
        if self.app.logged_in:
            self.app.goto("mine")
        else:
            self.app.goto("login")

    def refresh(self):
        if self.app.logged_in:
            u = self.app.client.user_info or {}
            name = str(u.get("nickName") or "同学")
            shown = name[:4]
            self.name_lbl.text = shown
            self.name_lbl.width = dp(len(shown) * 16 + 8)
            self.userpill.width = dp(52) + self.name_lbl.width + dp(14)
            self.av_lbl.text = name[:1]
            self._av_c.rgba = BRAND_SOFT
            self.av_lbl.text_color = BRAND_DEEP
        else:
            self.name_lbl.text = "未登录"
            self.name_lbl.width = dp(46)
            self.userpill.width = dp(88)
            self.av_lbl.text = "?"
            self._av_c.rgba = SOFT
            self.av_lbl.text_color = SUB


class NavItem(TouchBox):
    def __init__(self, app, key, icon, text, **kw):
        super().__init__(on_tap=lambda: app.switch_tab(key), size_hint=(1, 1),
                         **kw)
        self.app = app
        self.key = key
        self.orientation = "vertical"
        self.padding = (0, dp(6), 0, dp(4))
        self.spacing = 0
        self.pill = MDBoxLayout(size_hint=(None, None), size=(dp(56), dp(30)),
                                padding=(dp(17), dp(4), dp(17), dp(4)))
        self._pill_c, _ = _round_bg(self.pill, color=[0, 0, 0, 0], radius=R_PILL)
        self.icon = MDIcon(icon=icon, font_size=dp(22),
                           theme_text_color="Custom", text_color=MUTED,
                           size_hint=(None, None))
        self.icon.size = (dp(22), dp(22))
        self.pill.add_widget(self.icon)
        pill_row = MDBoxLayout(orientation="horizontal", size_hint_y=None,
                               height=dp(30))
        pill_row.add_widget(Widget())
        pill_row.add_widget(self.pill)
        pill_row.add_widget(Widget())
        self.add_widget(pill_row)
        self.lbl = MDLabel(text=text, halign="center", valign="center",
                           theme_text_color="Custom", text_color=MUTED,
                           font_size=dp(11), size_hint_y=None, height=dp(18))
        self.add_widget(self.lbl)

    def set_active(self, on):
        self._pill_c.rgba = BRAND_SOFT if on else [0, 0, 0, 0]
        c = BRAND_DEEP if on else MUTED
        self.icon.text_color = c
        self.lbl.text_color = c
        try:
            self.lbl.bold = on
        except Exception:
            pass


class BottomNav(MDBoxLayout):
    def __init__(self, app, **kw):
        super().__init__(orientation="horizontal", size_hint_y=None,
                         height=dp(60), md_bg_color=CARD, **kw)
        self.app = app
        with self.canvas.before:
            Color(*HAIR)
            self._line = Rectangle(pos=self.pos, size=(self.width, dp(1)))
            Color(*CARD)
            self._bg = Rectangle(pos=self.pos, size=self.size)

        def _sync(*_):
            self._line.pos = (self.x, self.top - dp(1))
            self._line.size = (self.width, dp(1))
            self._bg.pos = self.pos
            self._bg.size = self.size

        self.bind(pos=_sync, size=_sync)
        self.items = {}
        for key, icon, text in [("sign", "calendar-check", "签到"),
                                ("study", "file-document-outline", "作业"),
                                ("speed", "flash", "刷课"),
                                ("mine", "account-outline", "我的")]:
            it = NavItem(app, key, icon, text)
            self.items[key] = it
            self.add_widget(it)
        self.set_active("sign")

    def set_active(self, key):
        for k, it in self.items.items():
            it.set_active(k == key)


class TabScreen(MDScreen):
    """底部 Tab 页面基类：一个可滚动页面。"""

    tab_key = ""

    def __init__(self, app, name, **kw):
        super().__init__(name=name, **kw)
        self.app = app
        root = MDBoxLayout(orientation="vertical", md_bg_color=BG)
        self.scroll = TapScrollView(do_scroll_x=False, bar_width=dp(2),
                                    scroll_type=["bars", "content"])
        self.box = MDBoxLayout(orientation="vertical", size_hint_y=None,
                               spacing=dp(10),
                               padding=(dp(14), dp(10), dp(14), dp(24)))
        self.box.bind(minimum_height=self.box.setter("height"))
        self.scroll.add_widget(self.box)
        root.add_widget(self.scroll)
        self.add_widget(root)

    def on_pre_enter(self):
        self.refresh()

    def refresh(self, force=False):
        self.render()

    def _after_courses(self):
        try:
            self.refresh()
        except Exception:
            self.render()

    def _clear(self):
        self.box.clear_widgets()
        self.scroll.tap_rows = []

    def render(self):
        pass

    def make_date_box(self, md, wd, hot=False):
        bg = ERR_SOFT if hot else BRAND_SOFT
        fg = ERR if hot else BRAND_DEEP
        b = MDBoxLayout(orientation="vertical", size_hint=(None, None),
                        size=(dp(50), dp(46)), padding=(0, dp(5), 0, dp(5)),
                        spacing=0, md_bg_color=[0, 0, 0, 0])
        _round_bg(b, bg, R_SM)
        b.add_widget(MDLabel(text=md, theme_text_color="Custom", text_color=fg,
                             bold=True, font_size=dp(13), halign="center",
                             size_hint_y=None, height=dp(20)))
        b.add_widget(MDLabel(text=wd, theme_text_color="Custom", text_color=fg,
                             font_size=dp(10), halign="center",
                             size_hint_y=None, height=dp(16)))
        return b


# ==================== 签到页 ====================
class SignScreen(TabScreen):
    tab_key = "sign"

    def __init__(self, app, **kw):
        super().__init__(app, "sign", **kw)
        self.signs = []
        self.loading = False
        self.error = ""
        self.filter = "all"
        self._for = None
        self._ts = 0.0

    def on_pre_enter(self):
        self.refresh()

    def refresh(self, force=False):
        if not self.app.logged_in:
            self.render()
            return
        c = self.app.current_course
        if c is None:
            self.app.ensure_courses(force=force, cb=self._after_courses)
            self.render()
            return
        key = (id(self.app.client), c.get("classId"), c.get("courseInfoId"),
               c.get("courseId"))
        if not force and self._for == key and time.time() - self._ts < 30:
            self.render()
            return
        if self.loading:
            return
        self.loading = True
        self.error = ""
        self.render()
        client = self.app.client
        cid = c.get("classId", "")
        ciid = c.get("courseInfoId", "")
        coid = c.get("courseId", "")

        def work():
            try:
                data = get_signs(client, cid, ciid, coid)
                err = None
            except Exception as e:
                data, err = [], str(e)

            def _ui(dt):
                self.loading = False
                if self.app.client is not client:
                    return
                if err is not None:
                    self.error = err
                else:
                    self.signs = data or []
                    self._for = key
                    self._ts = time.time()
                    self.filter = "all"
                self.render()

            Clock.schedule_once(_ui, 0)

        threading.Thread(target=work, daemon=True).start()

    def _counts(self):
        n = {"signed": 0, "late": 0, "leave": 0, "absent": 0, "fixable": 0}
        for s in self.signs:
            st = str(s.get("myStatus", "0"))
            if st == "1":
                n["signed"] += 1
            elif st == "2":
                n["late"] += 1
                n["fixable"] += 1
            elif st in ("3", "4", "5"):
                n["leave"] += 1
                n["fixable"] += 1
            elif st == "0":
                n["absent"] += 1
        return n

    def _match_filter(self, s):
        st = str(s.get("myStatus", "0"))
        f = self.filter
        if f == "signed":
            return st == "1"
        if f == "late":
            return st == "2"
        if f == "leave":
            return st in ("3", "4", "5")
        if f == "absent":
            return st == "0"
        if f == "fixable":
            return st in ("2", "3", "4", "5")
        return True

    def render(self):
        self._clear()
        app = self.app
        if not app.logged_in:
            self.box.add_widget(empty_state(
                "lock-outline", "登录后查看签到记录",
                "登录后自动同步你的课程、签到与作业",
                "去登录", lambda: app.goto("login")))
            return
        c = app.current_course
        if c is None:
            self.box.add_widget(empty_state(
                "book-open-variant", "请选择课程",
                "选择一门课程后查看签到记录",
                "选择课程", lambda: app.open_course_picker("sign")))
            return

        n = self._counts()
        total = len(self.signs)
        rate = round(n["signed"] * 100 / total) if total else None
        parts = [f"共 {total} 次"]
        if rate is not None:
            parts.append(f"出勤 {rate}%")
        if self.loading:
            parts.append("刷新中…")
        elif self._for is not None:
            parts.append("缓存")

        chips_items = [("all", "全部", total, "plain"),
                       ("signed", "已签", n["signed"], "ok")]
        if n["late"]:
            chips_items.append(("late", "迟到", n["late"], "warn"))
        if n["leave"]:
            chips_items.append(("leave", "请假", n["leave"], "warn"))
        chips_items.append(("absent", "未签", n["absent"],
                            "err" if n["absent"] else "plain"))
        if n["fixable"]:
            chips_items.append(("fixable", "可改签", n["fixable"], "plain"))
        self.box.add_widget(course_card(
            app, c, " · ".join(parts),
            on_change=lambda: app.open_course_picker("sign"),
            on_refresh=lambda: self.refresh(force=True),
            extra_widgets=[chips_grid(
                chips_items, self.filter, lambda k: self._set_filter(k))]))

        if self.loading and not self.signs:
            self.box.add_widget(self._loading_box("正在读取签到记录…"))
            return
        if self.error and not self.signs:
            self.box.add_widget(empty_state(
                "alert-circle-outline", "读取签到失败", self.error,
                "重试", lambda: self.refresh(force=True)))
            return

        shown = [s for s in self.signs if self._match_filter(s)]
        if not self.signs:
            self.box.add_widget(empty_state(
                "calendar-blank-outline", "暂无签到记录",
                "老师发起课堂签到后会显示在这里"))
            return
        if not shown:
            self.filter = "all"
            shown = list(self.signs)

        hint = MDBoxLayout(orientation="horizontal", size_hint_y=None,
                           height=dp(22), padding=(dp(4), 0, dp(4), 0))
        hint.add_widget(label(f"共显示 {len(shown)} 条记录", 11, MUTED,
                              wrap=False, height=dp(20)))
        hint.add_widget(Widget())
        hint.add_widget(label("点击查看详情 / 改签 / 补签 ›", 11, MUTED,
                              wrap=False, height=dp(20)))
        self.box.add_widget(hint)

        for s in shown:
            row = self._sign_row(s)
            self.box.add_widget(row)
            self.scroll.tap_rows.append(row)
        Clock.schedule_once(lambda dt: setattr(self.scroll, "scroll_y", 1), 0)

    def _loading_box(self, text):
        box = MDBoxLayout(orientation="vertical", size_hint_y=None,
                          height=dp(140), spacing=dp(8),
                          padding=(0, dp(28), 0, 0))
        try:
            from kivymd.uix.spinner import MDSpinner
            row = MDBoxLayout(orientation="horizontal", size_hint_y=None,
                              height=dp(40))
            row.add_widget(Widget())
            row.add_widget(MDSpinner(size_hint=(None, None),
                                     size=(dp(32), dp(32)), active=True,
                                     color=BRAND))
            row.add_widget(Widget())
            box.add_widget(row)
        except Exception:
            pass
        box.add_widget(label(text, 13, MUTED, halign="center", wrap=False,
                             height=dp(24)))
        return box

    def _set_filter(self, key):
        self.filter = key
        self.render()

    def _status_style(self, st):
        st = str(st)
        if st == "1":
            return BRAND_DEEP, BRAND_SOFT, "已签"
        if st == "0":
            return ERR, ERR_SOFT, "未签"
        if st == "?":
            return SUB, SOFT, "未知"
        return WARN, WARN_SOFT, SIGN_STATUS_MAP.get(st, st)

    def _sign_row(self, s):
        st = str(s.get("myStatus", "0"))
        hot = (st == "0")
        row = TapRow(on_tap=lambda sig=s: self.open_actions(sig),
                     padding=(dp(12), dp(10), dp(10), dp(10)), spacing=dp(10))
        md, wd, tag = date_parts(s.get("teachDate", ""))
        row.add_widget(self.make_date_box(md, wd or str(s.get("teachDate", ""))[:4],
                                          hot=hot))
        mid = MDBoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(2))
        mid.padding = 0
        mid.bind(minimum_height=mid.setter("height"))
        title = short_title(s.get("teachTitle", ""))
        if tag:
            title = f"{title}  [{tag}]"
        mid.add_widget(label(title, 14, TEXT, bold=True, wrap=False,
                             height=dp(24)))
        stype = SIGN_TYPE_MAP.get(str(s.get("signType", "")), "签到")
        t = hhmm(s.get("startTime", ""))
        if st == "0":
            end = hhmm(s.get("endTime", ""))
            meta = f"{stype}签到" + (f" · 截止 {end}" if end else "")
        else:
            meta = f"{stype}签到" + (f" · 打卡 {t}" if t else "")
        mid.add_widget(label(meta, 12, SUB, wrap=False, height=dp(20)))
        row.add_widget(mid)
        fg, bg, txt = self._status_style(st)
        tagbox = MDBoxLayout(orientation="vertical", size_hint=(None, None),
                             size=(dp(52), dp(24)), padding=(0, dp(2), 0, dp(2)))
        tagbox.md_bg_color = [0, 0, 0, 0]
        _round_bg(tagbox, bg, R_PILL)
        tagbox.add_widget(MDLabel(text=txt, theme_text_color="Custom",
                                  text_color=fg, font_size=dp(11), bold=True,
                                  halign="center", valign="center"))
        row.add_widget(tagbox)
        chev = MDLabel(text="›", theme_text_color="Custom", text_color=MUTED,
                       font_size=dp(18), halign="center", valign="center",
                       size_hint=(None, 1), width=dp(14))
        row.add_widget(chev)
        return row

    # -------- 行点击：操作弹窗 --------
    def _close_dialog(self):
        d = getattr(self.app, "_dialog", None)
        self.app._dialog = None
        if d is not None:
            try:
                d.dismiss()
            except Exception:
                pass

    def open_actions(self, sign):
        self._close_dialog()
        layout = BoxLayout(orientation="vertical", spacing=dp(8),
                           size_hint_y=None, padding=(dp(2), 0, dp(2), 0))
        layout.bind(minimum_height=layout.setter("height"))
        layout.add_widget(label(short_title(sign.get("teachTitle", "")), 15,
                                TEXT, bold=True, height=dp(26)))
        st = str(sign.get("myStatus", "0"))
        md, wd, _ = date_parts(sign.get("teachDate", ""))
        layout.add_widget(label(
            f"{md} {wd} · 当前状态：{SIGN_STATUS_MAP.get(st, st)}", 12, SUB,
            height=dp(22)))
        repair = primary_button("补签（走真实签到通道）", height=46)
        repair.bind(on_release=lambda *_: self.do_repair(sign))
        layout.add_widget(repair)
        layout.add_widget(label("或改签为：", 12, MUTED, height=dp(20)))
        grid = GridLayout(cols=3, spacing=dp(6), size_hint_y=None)
        grid.bind(minimum_height=grid.setter("height"))
        for code, name in SIGN_STATUS_MAP.items():
            if code == st:
                btn = ghost_button(f"{name}（当前）", height=40, bg=SOFT,
                                   fg=MUTED)
                btn.disabled = True
            else:
                btn = primary_button(name, height=40, bg=BRAND_SOFT,
                                     fg=BRAND_DEEP)
                btn.bind(on_release=lambda x, c=code: self.do_custom(sign, c))
            grid.add_widget(btn)
        layout.add_widget(grid)
        btns = MDBoxLayout(orientation="horizontal", spacing=dp(8),
                           size_hint_y=None, height=dp(40))
        roster = ghost_button("查看同班名单", height=40)
        roster.bind(on_release=lambda *_: self.open_roster(sign))
        btns.add_widget(roster)
        close = ghost_button("关闭", height=40)
        close.bind(on_release=lambda *_: self._close_dialog())
        btns.add_widget(close)
        layout.add_widget(btns)
        dlg = MDDialog(title="签到详情", type="custom", content_cls=layout)
        self.app._dialog = dlg
        dlg.open()

    def _update_sign(self, sign, status):
        sign["myStatus"] = str(status)
        self._ts = 0.0      # 下次进入强制刷新

        def _ui(dt):
            self.render()
        Clock.schedule_once(_ui, 0)

    def do_repair(self, sign):
        self._close_dialog()
        app = self.app
        c = app.current_course
        if not c or not app.logged_in:
            return
        s = dict(sign)
        s["classId"] = c.get("classId", "")
        s["courseId"] = c.get("courseId", "")
        s["courseInfoId"] = c.get("courseInfoId", "")
        end_time = s.get("endTime", "")
        s["isEnded"] = True
        if end_time:
            try:
                s["isEnded"] = datetime.strptime(
                    str(end_time)[:19], "%Y-%m-%d %H:%M:%S") < datetime.now()
            except Exception:
                s["isEnded"] = True
        app.toast(f"正在补签：{short_title(sign.get('teachTitle', ''))}")

        def work():
            try:
                r = one_click_sign(app.client, s)
                ok = r.get("code") == 200
                msg = r.get("msg", "")
            except Exception as e:
                ok, msg = False, f"补签出错: {e}"

            def _ui(dt):
                app.toast(("√ " if ok else "× ") + msg)
                if ok:
                    self._update_sign(sign, "1")
                else:
                    self.render()

            Clock.schedule_once(_ui, 0)

        threading.Thread(target=work, daemon=True).start()

    def do_custom(self, sign, status_type):
        self._close_dialog()
        app = self.app
        c = app.current_course
        if not c or not app.logged_in:
            return
        cid = c.get("classId", "")
        ciid = c.get("courseInfoId", "")
        coid = c.get("courseId", "")
        client = app.client
        payload = {
            "classId": cid, "courseId": coid, "courseInfoId": ciid,
            "signId": sign["signId"], "signResultType": status_type,
            "teachId": sign.get("teachId", ""),
            "studentId": client.stu_id or "",
            "studentName": client.user_info.get("nickName", ""),
            "studentNo": client.user_info.get("userName", ""),
            "id": sign.get("recordId", ""),
            "gesture": sign.get("gesture", ""),
        }
        label_txt = SIGN_STATUS_MAP.get(status_type, status_type)
        app.toast(f"正在改签为 {label_txt}…")

        def work():
            try:
                rec = None
                try:
                    rec = client._find_my_record(sign["signId"], cid)
                except Exception:
                    rec = None
                if rec and not rec.get("id"):
                    try:
                        rec2 = client._refetch_record_with_id(sign["signId"])
                        if rec2:
                            rec = rec2
                    except Exception:
                        pass
                if rec:
                    if rec.get("id"):
                        payload["id"] = rec["id"]
                    if rec.get("studentId"):
                        payload["studentId"] = rec["studentId"]
                    if rec.get("studentName"):
                        payload["studentName"] = rec["studentName"]
                    if rec.get("studentNo"):
                        payload["studentNo"] = rec["studentNo"]
                elif status_type == "1":
                    # 没有本人记录又要改成"已签"：走真实签到通道
                    s = dict(sign)
                    s["classId"], s["courseId"], s["courseInfoId"] = cid, coid, ciid
                    s["isEnded"] = True
                    end_time = s.get("endTime", "")
                    if end_time:
                        try:
                            s["isEnded"] = datetime.strptime(
                                str(end_time)[:19], "%Y-%m-%d %H:%M:%S") < datetime.now()
                        except Exception:
                            s["isEnded"] = True
                    r = one_click_sign(client, s)
                    ok = r.get("code") == 200
                    msg = r.get("msg", "")
                else:
                    r = do_sign_action(client, payload)
                    ok = r.get("code") == 200
                    msg = r.get("msg", "")
            except Exception as e:
                ok, msg = False, f"改签出错: {e}"

            def _ui(dt):
                app.toast(("√ " if ok else "× ") + msg)
                if ok:
                    self._update_sign(sign, status_type)
                else:
                    self.render()

            Clock.schedule_once(_ui, 0)

        threading.Thread(target=work, daemon=True).start()

    def open_roster(self, sign):
        self._close_dialog()
        self.app.show_roster(sign)


# ==================== 同班名单页 ====================
class RosterScreen(MDScreen):
    def __init__(self, app, **kw):
        super().__init__(name="roster", **kw)
        self.app = app
        root = MDBoxLayout(orientation="vertical", md_bg_color=BG)
        head = MDBoxLayout(orientation="horizontal", size_hint_y=None,
                           height=dp(50), padding=(dp(10), 0, dp(14), 0),
                           spacing=dp(6))
        head.add_widget(icon_box("arrow-left", 38, 22, TEXT,
                                 on_tap=lambda: app.goto(app._roster_return or "sign")))
        self.title_lbl = label("同班签到名单", 16, TEXT, bold=True, wrap=False,
                               height=dp(28))
        head.add_widget(self.title_lbl)
        root.add_widget(head)
        self.sub_lbl = label("", 12, MUTED, height=dp(22))
        self.sub_lbl.padding = (dp(16), 0)
        root.add_widget(self.sub_lbl)
        self.scroll = TapScrollView(do_scroll_x=False, bar_width=dp(2),
                                    scroll_type=["bars", "content"])
        self.box = MDBoxLayout(orientation="vertical", size_hint_y=None,
                               spacing=dp(6),
                               padding=(dp(14), dp(6), dp(14), dp(24)))
        self.box.bind(minimum_height=self.box.setter("height"))
        self.scroll.add_widget(self.box)
        root.add_widget(self.scroll)
        self.add_widget(root)

    def load(self, sign, course):
        self.sign = sign
        self.course = course
        self.title_lbl.text = short_title(sign.get("teachTitle", "同班签到名单"))
        self.sub_lbl.text = f"{sign.get('teachDate', '')} · 正在读取名单…"
        self.box.clear_widgets()
        self.scroll.tap_rows = []
        app = self.app
        client = app.client
        cid = course.get("classId", "")
        sid = sign.get("signId", "")

        def work():
            try:
                rows = client._fetch_sign_records(sid, cid) or []
                err = None
            except Exception as e:
                rows, err = [], str(e)

            def _ui(dt):
                self._render_rows(rows, err)

            Clock.schedule_once(_ui, 0)

        threading.Thread(target=work, daemon=True).start()

    def _render_rows(self, rows, err):
        self.box.clear_widgets()
        if err:
            self.sub_lbl.text = f"读取名单失败：{err}"
            return
        self.sub_lbl.text = f"{self.sign.get('teachDate', '')} · 共 {len(rows)} 人"
        if not rows:
            self.box.add_widget(empty_state(
                "account-group-outline", "暂无名单",
                "这次签到没有拉取到同学记录"))
            return
        order = {"1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "0": 5}
        rows = sorted(rows, key=lambda r: order.get(str(r.get("signResultType", "0")), 6))
        for r in rows:
            st = str(r.get("signResultType", "0"))
            if st == "1":
                fg, bg, txt = BRAND_DEEP, BRAND_SOFT, "已签"
            elif st == "0":
                fg, bg, txt = ERR, ERR_SOFT, "未签"
            else:
                fg, bg, txt = WARN, WARN_SOFT, SIGN_STATUS_MAP.get(st, st)
            row = TapRow(on_tap=None, padding=(dp(12), dp(8), dp(12), dp(8)),
                         spacing=dp(8))
            mid = MDBoxLayout(orientation="vertical", size_hint_y=None,
                              spacing=0)
            mid.padding = 0
            mid.bind(minimum_height=mid.setter("height"))
            mid.add_widget(label(str(r.get("studentName") or "?"), 13, TEXT,
                                 bold=True, wrap=False, height=dp(22)))
            mid.add_widget(label(str(r.get("studentNo") or ""), 11, MUTED,
                                 wrap=False, height=dp(18)))
            row.add_widget(mid)
            tagbox = MDBoxLayout(orientation="vertical", size_hint=(None, None),
                                 size=(dp(46), dp(22)),
                                 padding=(0, dp(1), 0, dp(1)))
            tagbox.md_bg_color = [0, 0, 0, 0]
            _round_bg(tagbox, bg, R_PILL)
            tagbox.add_widget(MDLabel(text=txt, theme_text_color="Custom",
                                      text_color=fg, font_size=dp(11), bold=True,
                                      halign="center", valign="center"))
            row.add_widget(tagbox)
            self.box.add_widget(row)
            self.scroll.tap_rows.append(row)


# ==================== 选择课程页 ====================
class CoursePickerScreen(MDScreen):
    def __init__(self, app, **kw):
        super().__init__(name="picker", **kw)
        self.app = app
        self.query = ""
        root = MDBoxLayout(orientation="vertical", md_bg_color=BG)
        head = MDBoxLayout(orientation="horizontal", size_hint_y=None,
                           height=dp(50), padding=(dp(10), 0, dp(14), 0),
                           spacing=dp(6))
        head.add_widget(icon_box("arrow-left", 38, 22, TEXT,
                                 on_tap=lambda: app.goto(app._picker_return or app.tab)))
        head.add_widget(label("选择课程", 16, TEXT, bold=True, wrap=False,
                              height=dp(28)))
        head.add_widget(Widget())
        head.add_widget(icon_box("refresh", 34, 18, SUB, SOFT,
                                 on_tap=lambda: app.ensure_courses(force=True, cb=self.render)))
        root.add_widget(head)
        # 搜索框
        self.search_wrap = MDBoxLayout(size_hint_y=None, height=dp(46),
                                       padding=(dp(14), dp(4), dp(14), dp(2)))
        self.search = MDTextField(hint_text="搜索课程名称", size_hint_y=None,
                                  height=dp(40), mode="rectangle",
                                  radius=R_SM, font_size=dp(13),
                                  line_color_normal=HAIR, line_color_focus=BRAND,
                                  fill_color_normal=CARD, fill_color_focus=CARD,
                                  hint_text_color_normal=MUTED)
        self.search.bind(text=self._on_search)
        self.search_wrap.add_widget(self.search)
        root.add_widget(self.search_wrap)
        self.scroll = TapScrollView(do_scroll_x=False, bar_width=dp(2),
                                    scroll_type=["bars", "content"])
        self.box = MDBoxLayout(orientation="vertical", size_hint_y=None,
                               spacing=dp(8),
                               padding=(dp(14), dp(4), dp(14), dp(24)))
        self.box.bind(minimum_height=self.box.setter("height"))
        self.scroll.add_widget(self.box)
        root.add_widget(self.scroll)
        self.add_widget(root)

    def _on_search(self, inst, value):
        self.query = (value or "").strip()
        self.render()

    def on_pre_enter(self):
        if self.app.logged_in:
            self.app.ensure_courses(force=False, cb=self.render)
        self.render()

    def render(self, *_):
        self.box.clear_widgets()
        self.scroll.tap_rows = []
        app = self.app
        if not app.logged_in:
            self.box.add_widget(empty_state(
                "lock-outline", "尚未登录", "登录后查看你的课程",
                "去登录", lambda: app.goto("login")))
            return
        if app._courses_loading and not app.courses:
            b = MDBoxLayout(orientation="vertical", size_hint_y=None,
                            height=dp(120), padding=(0, dp(30), 0, 0))
            b.add_widget(label("正在加载课程…", 13, MUTED, halign="center",
                               wrap=False, height=dp(24)))
            self.box.add_widget(b)
            return
        if app._courses_err and not app.courses:
            self.box.add_widget(empty_state(
                "alert-circle-outline", "课程加载失败", app._courses_err,
                "重试", lambda: app.ensure_courses(force=True, cb=self.render)))
            return
        q = self.query.lower()
        items = [(i, c) for i, c in enumerate(app.courses)
                 if not q or q in str(c.get("courseName", "")).lower()]
        if not items:
            self.box.add_widget(empty_state(
                "book-open-variant", "没有找到课程",
                "换个关键词试试" if app.courses else "该账号下没有课程"))
            return
        cur = app.course_idx
        for i, c in items:
            selected = (i == cur)
            row = TapRow(on_tap=lambda idx=i: self._pick(idx),
                         padding=(dp(12), dp(10), dp(12), dp(10)),
                         spacing=dp(8))
            if selected:
                row._bgc.rgba = BRAND_SOFT
            mid = MDBoxLayout(orientation="vertical", size_hint_y=None,
                              spacing=dp(2))
            mid.padding = 0
            mid.bind(minimum_height=mid.setter("height"))
            mid.add_widget(label(str(c.get("courseName") or "?"), 14, TEXT,
                                 bold=True, wrap=False, height=dp(24)))
            mid.add_widget(label(str(c.get("_courseType") or "SPOC") + " 课程",
                                 12, MUTED, wrap=False, height=dp(18)))
            row.add_widget(mid)
            if selected:
                row.add_widget(pill_tag("当前", BRAND_DEEP, CARD,
                                        size=10))
            self.box.add_widget(row)
            self.scroll.tap_rows.append(row)

    def _pick(self, idx):
        self.app.select_course(idx)


# ==================== 作业页 ====================
class StudyScreen(TabScreen):
    tab_key = "study"

    def __init__(self, app, **kw):
        super().__init__(app, "study", **kw)
        self.exams = []
        self.loading = False
        self.error = ""
        self.filter = "all"
        self._for = None
        self._ts = 0.0

    @staticmethod
    def exam_state(e):
        submit = e.get("submit")
        score = str(e.get("score", "-")).strip()
        if not submit:
            return 0
        if score not in ("", "-", "None"):
            return 2
        return 1

    def refresh(self, force=False):
        if not self.app.logged_in:
            self.render()
            return
        c = self.app.current_course
        if c is None:
            self.app.ensure_courses(force=force, cb=self._after_courses)
            self.render()
            return
        key = (id(self.app.client), c.get("classId"), c.get("courseInfoId"),
               c.get("courseId"))
        if not force and self._for == key and time.time() - self._ts < 30:
            self.render()
            return
        if self.loading:
            return
        self.loading = True
        self.error = ""
        self.render()
        client = self.app.client
        cid = c.get("classId", "")
        ciid = c.get("courseInfoId", "")
        coid = c.get("courseId", "")
        ctype = c.get("_courseType", "SPOC") or "SPOC"

        def work():
            try:
                data = get_course_exams_list(client, cid, ciid, coid, ctype)
                err = None
            except Exception as e:
                data, err = [], str(e)

            def _ui(dt):
                self.loading = False
                if self.app.client is not client:
                    return
                if err is not None:
                    self.error = err
                else:
                    self.exams = data or []
                    self._for = key
                    self._ts = time.time()
                    self.filter = "all"
                self.render()

            Clock.schedule_once(_ui, 0)

        threading.Thread(target=work, daemon=True).start()

    def _counts(self):
        n = {0: 0, 1: 0, 2: 0}
        for e in self.exams:
            st = self.exam_state(e)
            n[st] = n.get(st, 0) + 1
        return n

    def _match_filter(self, e):
        if self.filter == "all":
            return True
        return str(self.exam_state(e)) == self.filter

    def render(self):
        self._clear()
        app = self.app
        if not app.logged_in:
            self.box.add_widget(empty_state(
                "lock-outline", "登录后查看作业",
                "登录后自动同步你的课程、签到与作业",
                "去登录", lambda: app.goto("login")))
            return
        c = app.current_course
        if c is None:
            self.box.add_widget(empty_state(
                "book-open-variant", "请选择课程",
                "选择一门课程后查看作业与考试",
                "选择课程", lambda: app.open_course_picker("study")))
            return
        cnt = self._counts()
        sub = f"共 {len(self.exams)} 份作业与考试" + (
            " · 刷新中…" if self.loading else "")
        items = [("all", "全部", len(self.exams), "plain"),
                 ("2", "已批改", cnt.get(2, 0), "ok"),
                 ("1", "待批改", cnt.get(1, 0), "warn"),
                 ("0", "未提交", cnt.get(0, 0),
                  "err" if cnt.get(0, 0) else "plain")]
        self.box.add_widget(course_card(
            app, c, sub,
            on_change=lambda: app.open_course_picker("study"),
            on_refresh=lambda: self.refresh(force=True),
            extra_widgets=[chips_grid(
                items, self.filter,
                lambda k: self._set_filter(k))]))

        if self.loading and not self.exams:
            self.box.add_widget(self._loading_box("正在读取作业与考试…"))
            return
        if self.error and not self.exams:
            self.box.add_widget(empty_state(
                "alert-circle-outline", "读取作业失败", self.error,
                "重试", lambda: self.refresh(force=True)))
            return
        if not self.exams:
            self.box.add_widget(empty_state(
                "file-document-outline", "暂无作业或考试",
                "这门课目前还没有发布的作业与考试"))
            return
        shown = [e for e in self.exams if self._match_filter(e)]
        if not shown:
            self.filter = "all"
            shown = list(self.exams)
        shown.sort(key=lambda e: (self.exam_state(e),
                                  str(e.get("id", ""))))
        hint = MDBoxLayout(orientation="horizontal", size_hint_y=None,
                           height=dp(22), padding=(dp(4), 0, dp(4), 0))
        hint.add_widget(label(f"共显示 {len(shown)} 份", 11, MUTED, wrap=False,
                              height=dp(20)))
        hint.add_widget(Widget())
        hint.add_widget(label("点击查看 / 自动作答 ›", 11, MUTED, wrap=False,
                              height=dp(20)))
        self.box.add_widget(hint)
        for e in shown:
            row = self._exam_row(e)
            self.box.add_widget(row)
            self.scroll.tap_rows.append(row)
        Clock.schedule_once(lambda dt: setattr(self.scroll, "scroll_y", 1), 0)

    def _loading_box(self, text):
        box = MDBoxLayout(orientation="vertical", size_hint_y=None,
                          height=dp(140), padding=(0, dp(28), 0, 0))
        try:
            from kivymd.uix.spinner import MDSpinner
            row = MDBoxLayout(orientation="horizontal", size_hint_y=None,
                              height=dp(40))
            row.add_widget(Widget())
            row.add_widget(MDSpinner(size_hint=(None, None),
                                     size=(dp(32), dp(32)), active=True,
                                     color=BRAND))
            row.add_widget(Widget())
            box.add_widget(row)
        except Exception:
            pass
        box.add_widget(label(text, 13, MUTED, halign="center", wrap=False,
                             height=dp(24)))
        return box

    def _set_filter(self, key):
        self.filter = key
        self.render()

    def _exam_row(self, e):
        st = self.exam_state(e)
        state_map = {0: (ERR, ERR_SOFT, "未提交"),
                     1: (WARN, WARN_SOFT, "待批改"),
                     2: (BRAND_DEEP, BRAND_SOFT, "已批改")}
        fg, bg, txt = state_map.get(st, state_map[0])
        row = TapRow(on_tap=lambda ex=e: self.open_exam(ex),
                     padding=(dp(12), dp(10), dp(10), dp(10)), spacing=dp(10))
        mid = MDBoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(2))
        mid.padding = 0
        mid.bind(minimum_height=mid.setter("height"))
        mid.add_widget(label(str(e.get("title") or "未命名任务"), 14, TEXT,
                             bold=True, wrap=False, height=dp(24)))
        meta = str(e.get("type") or "作业")
        score = str(e.get("score", "-")).strip()
        if st == 2 and score not in ("", "-", "None"):
            meta += f" · 成绩 {score} 分"
        mid.add_widget(label(meta, 12, SUB, wrap=False, height=dp(20)))
        row.add_widget(mid)
        tagbox = MDBoxLayout(orientation="vertical", size_hint=(None, None),
                             size=(dp(54), dp(24)), padding=(0, dp(2), 0, dp(2)))
        tagbox.md_bg_color = [0, 0, 0, 0]
        _round_bg(tagbox, bg, R_PILL)
        tagbox.add_widget(MDLabel(text=txt, theme_text_color="Custom",
                                  text_color=fg, font_size=dp(11), bold=True,
                                  halign="center", valign="center"))
        row.add_widget(tagbox)
        row.add_widget(MDLabel(text="›", theme_text_color="Custom",
                               text_color=MUTED, font_size=dp(18),
                               halign="center", valign="center",
                               size_hint=(None, 1), width=dp(14)))
        return row

    def _close_dialog(self):
        d = getattr(self.app, "_dialog", None)
        self.app._dialog = None
        if d is not None:
            try:
                d.dismiss()
            except Exception:
                pass

    def open_exam(self, exam):
        self._close_dialog()
        st = self.exam_state(exam)
        state_txt = {0: "未提交", 1: "待批改", 2: "已批改"}.get(st, "")
        layout = BoxLayout(orientation="vertical", spacing=dp(8),
                           size_hint_y=None, padding=(dp(2), 0, dp(2), 0))
        layout.bind(minimum_height=layout.setter("height"))
        layout.add_widget(label(str(exam.get("title") or "未命名任务"), 15,
                                TEXT, bold=True, height=dp(26)))
        layout.add_widget(label(
            f"{exam.get('type', '作业')} · {state_txt} · 成绩 {exam.get('score', '-')}",
            12, SUB, height=dp(22)))
        go = primary_button("自动作答", height=46)
        go.bind(on_release=lambda *_: self.run_exam(exam))
        layout.add_widget(go)
        close = ghost_button("关闭", height=40)
        close.bind(on_release=lambda *_: self._close_dialog())
        layout.add_widget(close)
        dlg = MDDialog(title="作业 / 考试", type="custom", content_cls=layout)
        self.app._dialog = dlg
        dlg.open()

    def run_exam(self, exam):
        self._close_dialog()
        app = self.app
        c = app.current_course
        if not c or not app.logged_in:
            return
        client = app.client
        cid = c.get("classId", "")
        ciid = c.get("courseInfoId", "")
        coid = c.get("courseId", "")
        ctype = c.get("_courseType", "SPOC") or "SPOC"
        nick = (client.user_info or {}).get("nickName", "")
        exam_id = exam.get("id") or exam.get("examId") or ""
        title = str(exam.get("title") or "未命名任务")
        cat = str(exam.get("categoryId") or "1")
        app.toast(f"开始自动作答：{title}")

        def work():
            try:
                ok, msg = do_auto_answer_single_exam(
                    client, nick, exam_id, cid, ciid, coid, ctype, title, cat)
            except Exception as e:
                ok, msg = False, f"答题异常: {e}"

            def _ui(dt):
                app.toast(("√ " if ok else "× ") + str(msg))
                self.refresh(force=True)

            Clock.schedule_once(_ui, 0)

        threading.Thread(target=work, daemon=True).start()


# ==================== 刷课页 ====================
SPEED_SCOPES = [("all", "全部", "课件 + 讨论 + 答题"),
                ("progress", "仅进度", "只刷视频课件进度"),
                ("discussion", "仅讨论", "只处理讨论区"),
                ("exam", "仅答题", "只做作业与考试")]


class SpeedScreen(TabScreen):
    tab_key = "speed"

    def __init__(self, app, **kw):
        super().__init__(app, "speed", **kw)
        self.running = False
        self.scope = "all"
        self.logs = []
        self.done = None
        self.console_lbl = None
        self._t0 = 0.0
        self.elapsed_lbl = None
        self._tick_ev = None

    def on_pre_enter(self):
        if self.app.logged_in:
            self.app.ensure_courses(cb=self._render_if_current)
        self.render()

    def _render_if_current(self):
        if self.app and self.app.tab == "speed":
            self.render()

    def refresh(self, force=False):
        self.render()

    def render(self):
        self._clear()
        self.console_lbl = None
        self.elapsed_lbl = None
        app = self.app
        if not app.logged_in:
            self.box.add_widget(empty_state(
                "lock-outline", "登录后一键刷课",
                "登录后自动同步你的课程、签到与作业",
                "去登录", lambda: app.goto("login")))
            return
        c = app.current_course
        if c is None:
            self.box.add_widget(empty_state(
                "book-open-variant", "请选择课程",
                "选择一门课程后开始刷课",
                "选择课程", lambda: app.open_course_picker("speed")))
            return
        sub = (f"{c.get('_courseType') or 'SPOC'} 课程 · "
               + ("后台任务运行中" if self.running else "选择任务范围后开始"))
        self.box.add_widget(course_card(
            app, c, sub,
            on_change=lambda: app.open_course_picker("speed"),
            on_refresh=lambda: self.render()))

        if self.running:
            # 实时终端卡片
            card = MDBoxLayout(orientation="vertical", size_hint_y=None,
                               padding=(dp(14), dp(12), dp(14), dp(12)),
                               spacing=dp(8), md_bg_color=[0, 0, 0, 0])
            _round_bg(card, CARD, R_CARD)
            card.bind(minimum_height=card.setter("height"))
            head = MDBoxLayout(orientation="horizontal", size_hint_y=None,
                               height=dp(26), spacing=dp(8))
            head.add_widget(label("实时进度", 14, TEXT, bold=True, wrap=False,
                                  height=dp(24)))
            head.add_widget(Widget())
            self.elapsed_lbl = label("运行中", 12, BRAND_DEEP, wrap=False,
                                     height=dp(22))
            head.add_widget(self.elapsed_lbl)
            card.add_widget(head)
            console = MDBoxLayout(orientation="vertical", size_hint_y=None,
                                  padding=(dp(12), dp(10), dp(12), dp(10)),
                                  md_bg_color=[0, 0, 0, 0])
            _round_bg(console, LOG_BG, R_SM)
            console.bind(minimum_height=console.setter("height"))
            text = "\n".join(self.logs[-10:]) or "等待日志输出…"
            self.console_lbl = label(text, 11, LOG_TEXT, height=dp(24))
            console.add_widget(self.console_lbl)
            card.add_widget(console)
            self.box.add_widget(card)
            return

        # 任务范围选择
        card = MDBoxLayout(orientation="vertical", size_hint_y=None,
                           padding=(dp(14), dp(12), dp(14), dp(12)),
                           spacing=dp(8), md_bg_color=[0, 0, 0, 0])
        _round_bg(card, CARD, R_CARD)
        card.bind(minimum_height=card.setter("height"))
        card.add_widget(label("任务范围", 13, SUB, bold=True, wrap=False,
                              height=dp(22)))
        grid = GridLayout(cols=2, spacing=dp(8), size_hint_y=None)
        grid.bind(minimum_height=grid.setter("height"))
        for key, name, desc in SPEED_SCOPES:
            on = (key == self.scope)
            opt = TouchBox(on_tap=lambda k=key: self._pick_scope(k),
                           bg=(BRAND_SOFT if on else CARD2),
                           radius=R_MD, size_hint_y=None, height=dp(62),
                           orientation="vertical",
                           padding=(dp(12), dp(8), dp(10), dp(8)),
                           spacing=dp(2))
            opt.add_widget(label(name, 13, (BRAND_DEEP if on else TEXT),
                                 bold=True, wrap=False, height=dp(22)))
            opt.add_widget(label(desc, 11, (BRAND_DEEP if on else MUTED),
                                 wrap=False, height=dp(18)))
            grid.add_widget(opt)
        card.add_widget(grid)
        self.box.add_widget(card)

        start = primary_button("开始刷课任务", height=50)
        start.bind(on_release=lambda *_: self.start_speed())
        self.box.add_widget(start)
        if self.scope != "all":
            note = MDLabel(
                text="提示：只选「仅进度」时跳过讨论与答题；全部完成后可再切换范围补齐。",
                theme_text_color="Custom", text_color=MUTED,
                font_size=dp(11), size_hint_y=None, height=dp(34),
                halign="center")
            note.bind(width=lambda w, x: setattr(w, "text_size", (x, None)))
            self.box.add_widget(note)

        if self.done:
            ok = self.done.get("ok")
            res = MDBoxLayout(orientation="vertical", size_hint_y=None,
                              padding=(dp(14), dp(12), dp(14), dp(12)),
                              spacing=dp(6), md_bg_color=[0, 0, 0, 0])
            _round_bg(res, CARD, R_CARD)
            res.bind(minimum_height=res.setter("height"))
            row = MDBoxLayout(orientation="horizontal", size_hint_y=None,
                              height=dp(26), spacing=dp(8))
            row.add_widget(label("上次任务结果", 14, TEXT, bold=True,
                                 wrap=False, height=dp(24)))
            row.add_widget(Widget())
            row.add_widget(pill_tag("✓ 已完成" if ok else "异常结束",
                                    BRAND_DEEP if ok else ERR,
                                    BRAND_SOFT if ok else ERR_SOFT, size=10))
            res.add_widget(row)
            if not ok and self.done.get("err"):
                res.add_widget(label(str(self.done["err"]), 12, ERR,
                                     height=dp(22)))
            self.box.add_widget(res)

    def _pick_scope(self, key):
        self.scope = key
        self.render()

    def _append_log(self, line):
        self.logs.append(time.strftime("%H:%M:%S ") + line)
        if len(self.logs) > 120:
            self.logs = self.logs[-120:]
        if self.console_lbl is not None:
            try:
                self.console_lbl.text = "\n".join(self.logs[-10:])
            except Exception:
                pass

    def start_speed(self):
        app = self.app
        c = app.current_course
        if not c:
            app.toast("请先选择课程")
            return
        if self.running:
            return
        self.running = True
        self.logs = []
        self.done = None
        self._t0 = time.time()
        self.render()
        client = app.client
        scope = self.scope

        def progress(stage, pct):
            Clock.schedule_once(
                lambda dt: self._append_log(f"{stage} ({pct}%)"), 0)

        def work():
            err = None
            try:
                run_speed_course(client, c, scope, progress_cb=progress)
            except Exception as e:
                err = str(e)

            def _ui(dt):
                self.running = False
                self.done = {"ok": err is None, "err": err or ""}
                self.render()
                app.toast("刷课完成" if err is None else f"刷课异常: {err}")

            Clock.schedule_once(_ui, 0)

        threading.Thread(target=work, daemon=True).start()


# ==================== 我的页 ====================
class SwitchView(Widget):
    """开关视觉（44x26 胶囊 + 白色圆点）。"""

    def __init__(self, on=False, **kw):
        super().__init__(size_hint=(None, None), size=(dp(44), dp(26)), **kw)
        self._on = on
        with self.canvas:
            self._bg = Color(*(BRAND if on else SOFT))
            self._rr = RoundedRectangle(pos=self.pos, size=self.size, radius=R_PILL)
            self._knob = Color(1, 1, 1, 1)
            self._ell = Ellipse(pos=self._knob_pos(), size=(dp(22), dp(22)))

        def _sync(*_):
            self._rr.pos = self.pos
            self._rr.size = self.size
            self._ell.pos = self._knob_pos()
            self._ell.size = (dp(22), dp(22))
            self._bg.rgba = BRAND if self._on else SOFT

        self.bind(pos=_sync, size=_sync)
        self._sync = _sync

    def _knob_pos(self):
        pad = dp(2)
        if self._on:
            return (self.x + self.width - dp(22) - pad, self.y + pad)
        return (self.x + pad, self.y + pad)

    def set_on(self, on):
        self._on = bool(on)
        self._bg.rgba = BRAND if self._on else SOFT
        self._ell.pos = self._knob_pos()


class MineScreen(TabScreen):
    tab_key = "mine"

    def __init__(self, app, **kw):
        super().__init__(app, "mine", **kw)

    def on_pre_enter(self):
        self.render()

    def refresh(self, force=False):
        self.render()

    def _close_dialog(self):
        d = getattr(self.app, "_dialog", None)
        self.app._dialog = None
        if d is not None:
            try:
                d.dismiss()
            except Exception:
                pass

    def render(self):
        self._clear()
        app = self.app
        if not app.logged_in:
            card = MDBoxLayout(orientation="vertical", size_hint_y=None,
                               padding=(dp(16), dp(16), dp(16), dp(16)),
                               spacing=dp(10), md_bg_color=[0, 0, 0, 0])
            _round_bg(card, CARD, R_CARD)
            card.bind(minimum_height=card.setter("height"))
            row = MDBoxLayout(orientation="horizontal", spacing=dp(12),
                              size_hint_y=None, height=dp(48))
            ava = MDBoxLayout(size_hint=(None, None), size=(dp(46), dp(46)),
                              padding=(dp(13),) * 4)
            _round_bg(ava, SOFT, [dp(23)] * 2)
            ava.add_widget(MDLabel(text="?", theme_text_color="Custom",
                                   text_color=SUB, font_size=dp(18), bold=True,
                                   halign="center", valign="center",
                                   size_hint=(1, 1)))
            row.add_widget(ava)
            info = MDBoxLayout(orientation="vertical", size_hint_y=None,
                               spacing=0)
            info.padding = 0
            info.bind(minimum_height=info.setter("height"))
            info.add_widget(label("尚未登录", 16, TEXT, bold=True,
                                  wrap=False, height=dp(26)))
            info.add_widget(label("登录后即可管理课程、签到与作业", 12,
                                  MUTED, height=dp(22)))
            row.add_widget(info)
            card.add_widget(row)
            btn = primary_button("立即登录智慧职教", height=48)
            btn.bind(on_release=lambda *_: app.goto("login"))
            card.add_widget(btn)
            self.box.add_widget(card)
            self._footer()
            return

        u = app.client.user_info or {}
        nick = str(u.get("nickName") or "当前账号")
        no = str(u.get("userName") or "")
        # —— 用户卡 ——
        card = MDBoxLayout(orientation="vertical", size_hint_y=None,
                           padding=(dp(16), dp(16), dp(16), dp(14)),
                           spacing=dp(12), md_bg_color=[0, 0, 0, 0])
        _round_bg(card, CARD, R_CARD)
        card.bind(minimum_height=card.setter("height"))
        row = MDBoxLayout(orientation="horizontal", spacing=dp(12),
                          size_hint_y=None, height=dp(48))
        ava = MDBoxLayout(size_hint=(None, None), size=(dp(46), dp(46)),
                          padding=(dp(13),) * 4)
        _round_bg(ava, BRAND_SOFT, [dp(23)] * 2)
        ava.add_widget(MDLabel(text=nick[:1] or "?", theme_text_color="Custom",
                               text_color=BRAND_DEEP, font_size=dp(18),
                               bold=True, halign="center", valign="center",
                               size_hint=(1, 1)))
        row.add_widget(ava)
        info = MDBoxLayout(orientation="vertical", size_hint_y=None, spacing=0)
        info.padding = 0
        info.bind(minimum_height=info.setter("height"))
        info.add_widget(label(nick, 16, TEXT, bold=True, wrap=False,
                              height=dp(26)))
        info.add_widget(label(no or "智慧职教已登录", 12, SUB, wrap=False,
                              height=dp(20)))
        row.add_widget(info)
        card.add_widget(row)
        btns = MDBoxLayout(orientation="horizontal", spacing=dp(8),
                           size_hint_y=None, height=dp(44))
        add = ghost_button("添加账号", height=44)
        add.bind(on_release=lambda *_: app.goto("login"))
        btns.add_widget(add)
        out = primary_button("退出登录", height=44, bg=ERR_SOFT, fg=ERR)
        out.bind(on_release=lambda *_: self.ask_logout())
        btns.add_widget(out)
        card.add_widget(btns)
        self.box.add_widget(card)

        # —— 切换已保存账号 ——
        accounts = list_accounts()
        others = [(n, i) for n, i in accounts if n != nick]
        if others:
            self.box.add_widget(label("切换已保存账号", 12, MUTED, bold=True,
                                      height=dp(24)))
            for name, info_acc in others:
                rowbox = TouchBox(on_tap=lambda n=name, i=info_acc: app.switch_account(n, i),
                                  bg=CARD, radius=R_CARD, size_hint_y=None,
                                  height=dp(58),
                                  orientation="horizontal",
                                  padding=(dp(14), dp(8), dp(10), dp(8)),
                                  spacing=dp(8))
                mid = MDBoxLayout(orientation="vertical", size_hint_y=None,
                                  spacing=0)
                mid.padding = 0
                mid.bind(minimum_height=mid.setter("height"))
                mid.add_widget(label(name, 14, TEXT, bold=True, wrap=False,
                                     height=dp(22)))
                mid.add_widget(label(str(info_acc.get("userName") or ""), 11,
                                     MUTED, wrap=False, height=dp(18)))
                rowbox.add_widget(mid)
                rowbox.add_widget(label("切换 ›", 12, MUTED, wrap=False,
                                        height=dp(20)))
                rowbox.add_widget(icon_box(
                    "trash-can-outline", 34, 18, ERR, ERR_SOFT,
                    on_tap=lambda n=name: self.ask_delete(n)))
                self.box.add_widget(rowbox)

        # —— 自动签到值守 ——
        self.box.add_widget(label("自动签到与保活", 12, MUTED, bold=True,
                                  height=dp(24)))
        aw = MDBoxLayout(orientation="vertical", size_hint_y=None,
                         padding=(dp(14), dp(12), dp(14), dp(12)),
                         spacing=dp(8), md_bg_color=[0, 0, 0, 0])
        _round_bg(aw, CARD, R_CARD)
        aw.bind(minimum_height=aw.setter("height"))
        srow = TouchBox(on_tap=lambda: app.toggle_monitor(), size_hint_y=None,
                        height=dp(46), orientation="horizontal", spacing=dp(8))
        mid = MDBoxLayout(orientation="vertical", size_hint_y=None, spacing=0)
        mid.padding = 0
        mid.bind(minimum_height=mid.setter("height"))
        mid.add_widget(label("自动签到值守", 14, TEXT, bold=True,
                             wrap=False, height=dp(22)))
        mid.add_widget(label("上课时自动巡检并提交课堂签到", 11, MUTED,
                             height=dp(18)))
        srow.add_widget(mid)
        srow.add_widget(SwitchView(on=app.monitor_on))
        aw.add_widget(srow)
        if app.monitor_on:
            st = app.monitor_stats
            last = st.get("last", 0)
            ts = time.strftime("%H:%M", time.localtime(last)) if last else "刚刚"
            aw.add_widget(label(
                f"值守运行中 · 最近扫描 {ts} · 今日已签 {st.get('signed', 0)} 条",
                12, BRAND_DEEP, height=dp(22)))
        else:
            aw.add_widget(label("已关闭：开启后保持 App 在后台运行", 12,
                                MUTED, height=dp(22)))
        self.box.add_widget(aw)
        self._footer()

    def _footer(self):
        f = MDLabel(text=f"{APP_VERSION} · 仅供学习辅助",
                    theme_text_color="Custom", text_color=MUTED,
                    font_size=dp(11), halign="center", size_hint_y=None,
                    height=dp(40))
        self.box.add_widget(f)

    def ask_logout(self):
        self._close_dialog()
        dlg = MDDialog(
            title="退出登录",
            text="确定退出当前账号？\n已保存的账号不会被删除。",
            buttons=[
                MDFlatButton(text="取消", on_release=lambda *_: dlg.dismiss()),
                MDFlatButton(text="退出", text_color=ERR,
                             on_release=lambda *_: (dlg.dismiss(),
                                                    self.app.logout())),
            ],
        )
        self.app._dialog = dlg
        dlg.open()

    def ask_delete(self, name):
        self._close_dialog()
        dlg = MDDialog(
            title="删除账号",
            text=f"确定删除已保存的账号「{name}」？",
            buttons=[
                MDFlatButton(text="取消", on_release=lambda *_: dlg.dismiss()),
                MDFlatButton(text="删除", text_color=ERR,
                             on_release=lambda *_: (dlg.dismiss(),
                                                    delete_account(name),
                                                    self.render())),
            ],
        )
        self.app._dialog = dlg
        dlg.open()


# ==================== 登录页 ====================
LOGIN_URL = f"{SSO_BASE}/h5/?mode=simple&source=15&redirect=http://127.0.0.1:9527#/login"


class LoginScreen(MDScreen):
    def __init__(self, app, **kw):
        super().__init__(name="login", **kw)
        self.app = app
        root = MDBoxLayout(orientation="vertical", md_bg_color=BG)
        scroll = ScrollView(bar_width=dp(2))
        box = MDBoxLayout(orientation="vertical", size_hint_y=None,
                          padding=(dp(14), dp(8), dp(14), dp(24)),
                          spacing=dp(12))
        box.bind(minimum_height=box.setter("height"))

        backrow = MDBoxLayout(orientation="horizontal", size_hint_y=None,
                              height=dp(40), spacing=dp(4))
        backrow.add_widget(icon_box(
            "arrow-left", 38, 22, TEXT,
            on_tap=lambda: app.switch_tab(app.tab if app.tab in
                                          ("sign", "study", "speed", "mine")
                                          else "sign")))
        backrow.add_widget(label("登录账号", 15, TEXT, bold=True, wrap=False,
                                 height=dp(26)))
        box.add_widget(backrow)

        head = MDBoxLayout(orientation="vertical", size_hint_y=None,
                           padding=(dp(16), dp(16), dp(16), dp(16)),
                           spacing=dp(2), md_bg_color=[0, 0, 0, 0])
        _round_bg(head, BRAND, R_CARD)
        head.bind(minimum_height=head.setter("height"))
        head.add_widget(label("智慧职教助手", 19, WHITE, bold=True, wrap=False,
                              height=dp(30)))
        head.add_widget(label("登录 · 刷课 · 答题 · 签到", 12,
                              [0.88, 0.96, 0.92, 1], height=dp(22)))
        box.add_widget(head)

        box.add_widget(label("已保存账号 · 点一下即登录", 12, MUTED, bold=True,
                             height=dp(24)))
        self.acc_box = MDBoxLayout(orientation="vertical", size_hint_y=None,
                                   spacing=dp(6))
        self.acc_box.bind(minimum_height=self.acc_box.setter("height"))
        box.add_widget(self.acc_box)
        box.add_widget(label("—— 或 新账号登录 ——", 12, MUTED,
                             halign="center", height=dp(24)))

        link_card = MDBoxLayout(orientation="vertical", size_hint_y=None,
                                padding=(dp(14), dp(12), dp(14), dp(12)),
                                spacing=dp(8), md_bg_color=[0, 0, 0, 0])
        _round_bg(link_card, CARD, R_CARD)
        link_card.bind(minimum_height=link_card.setter("height"))
        link_card.add_widget(label("① 复制下方链接，到浏览器打开登录", 13,
                                   TEXT, height=dp(22)))
        self.link_label = MDLabel(text=LOGIN_URL, theme_text_color="Custom",
                                  text_color=BRAND_DEEP, font_size=dp(12),
                                  size_hint_y=None, height=dp(30))
        self.link_label.bind(
            width=lambda w, x: setattr(w, "text_size", (max(0, x), None)))
        self.link_label.bind(
            texture_size=lambda w, ts: setattr(w, "height", max(dp(22), ts[1])))
        link_card.add_widget(self.link_label)
        copy_btn = primary_button("复制登录链接", height=44)
        copy_btn.bind(on_release=lambda *_: self.copy_link())
        link_card.add_widget(copy_btn)
        box.add_widget(link_card)

        paste_card = MDBoxLayout(orientation="vertical", size_hint_y=None,
                                 padding=(dp(14), dp(12), dp(14), dp(12)),
                                 spacing=dp(8), md_bg_color=[0, 0, 0, 0])
        _round_bg(paste_card, CARD, R_CARD)
        paste_card.bind(minimum_height=paste_card.setter("height"))
        paste_card.add_widget(label("② 浏览器登录后，复制地址栏网址粘贴到下面",
                                    13, TEXT, height=dp(22)))
        self.input = MDTextField(
            hint_text="粘贴 token 网址", size_hint_y=None, height=dp(48),
            mode="rectangle", radius=R_SM,
            line_color_normal=HAIR, line_color_focus=BRAND,
            fill_color_normal=CARD, fill_color_focus=CARD,
            hint_text_color_normal=MUTED)
        paste_card.add_widget(self.input)
        row = MDBoxLayout(orientation="horizontal", spacing=dp(8),
                          size_hint_y=None, height=dp(46))
        paste_btn = ghost_button("粘贴", height=46)
        paste_btn.bind(on_release=lambda *_: self.do_paste())
        row.add_widget(paste_btn)
        login_btn = primary_button("登 录", height=46)
        login_btn.bind(on_release=lambda *_: self.do_login())
        row.add_widget(login_btn)
        paste_card.add_widget(row)
        box.add_widget(paste_card)

        self.status = MDLabel(text="尚未登录", theme_text_color="Custom",
                              text_color=SUB, halign="center",
                              font_size=dp(12), size_hint_y=None,
                              height=dp(28))
        box.add_widget(self.status)

        feat = MDBoxLayout(orientation="horizontal", spacing=dp(8),
                           size_hint_y=None, height=dp(40))
        for name in ["一键刷课", "自动答题", "签到改签"]:
            pill = MDBoxLayout(md_bg_color=[0, 0, 0, 0], size_hint=(1, 1),
                               padding=(0, dp(9), 0, dp(9)))
            _round_bg(pill, color=BRAND_SOFT, radius=R_SM)
            pill.add_widget(MDLabel(text=name, theme_text_color="Custom",
                                    text_color=BRAND_DEEP, font_size=dp(12),
                                    halign="center", valign="center",
                                    size_hint=(1, 1)))
            feat.add_widget(pill)
        box.add_widget(feat)

        scroll.add_widget(box)
        root.add_widget(scroll)
        self.add_widget(root)

    def on_pre_enter(self):
        self.acc_box.clear_widgets()
        accounts = list_accounts()
        if not accounts:
            card = MDBoxLayout(size_hint_y=None, height=dp(46),
                               padding=(dp(12), dp(10), dp(10), dp(10)))
            card.md_bg_color = [0, 0, 0, 0]
            _round_bg(card, CARD2, R_MD)
            card.add_widget(label("暂无保存账号，请用下方链接登录", 12,
                                  MUTED, wrap=False, height=dp(22)))
            self.acc_box.add_widget(card)
            return
        for name, info in accounts:
            row = TouchBox(on_tap=lambda n=name, i=info: self.login_saved(n, i),
                           bg=CARD, radius=R_MD, size_hint_y=None,
                           height=dp(56), orientation="horizontal",
                           padding=(dp(14), dp(8), dp(12), dp(8)),
                           spacing=dp(8))
            mid = MDBoxLayout(orientation="vertical", size_hint_y=None,
                              spacing=0)
            mid.padding = 0
            mid.bind(minimum_height=mid.setter("height"))
            mid.add_widget(label(name, 14, TEXT, bold=True, wrap=False,
                                 height=dp(22)))
            mid.add_widget(label(f"学号 {info.get('userName', '?')}", 11,
                                 MUTED, wrap=False, height=dp(18)))
            row.add_widget(mid)
            row.add_widget(label("登录 ›", 12, BRAND_DEEP, wrap=False,
                                 height=dp(20)))
            self.acc_box.add_widget(row)

    def copy_link(self):
        from kivy.core.clipboard import Clipboard
        Clipboard.copy(LOGIN_URL)
        self.status.text = "链接已复制，去浏览器粘贴打开"
        self.status.text_color = BRAND_DEEP

    def do_paste(self):
        from kivy.core.clipboard import Clipboard
        self.input.text = Clipboard.paste().strip()
        self.status.text = "已粘贴，点「登 录」"
        self.status.text_color = SUB

    def do_login(self):
        raw = self.input.text.strip()
        m = re.search(r"token=([^&#\s]+)", raw)
        if not m:
            self.status.text = "没找到 token，请确认粘贴的是完整网址"
            self.status.text_color = ERR
            return
        self.status.text = "登录中..."
        self.status.text_color = WARN
        sso = m.group(1)

        def work():
            client = None
            try:
                client = _exchange_token(sso)
            except Exception as e:
                err = f"登录异常: {e}"

                def _err(dt):
                    self.status.text = err
                    self.status.text_color = ERR
                Clock.schedule_once(_err, 0)
            Clock.schedule_once(lambda dt: self._on_login(client, sso), 0)

        threading.Thread(target=work, daemon=True).start()

    def login_saved(self, name, info):
        tok = info.get("token", "")
        sso = info.get("ssoToken", "")
        if not tok:
            self.status.text = "Token 为空"
            self.status.text_color = ERR
            return
        self.status.text = f"验证 {name}..."
        self.status.text_color = WARN

        def work():
            try:
                c = ZjyClient(sso_token=sso or None)
                ok = c.apply_token(tok)
                if not ok and sso:
                    c = ZjyClient(sso_token=sso)
                    ok = c.refresh_token_from_sso()
                    if ok:
                        save_account(c, sso)
                if ok:
                    Clock.schedule_once(lambda dt: self._on_login(c, sso), 0)
                else:
                    delete_account(name)

                    def _bad(dt):
                        self.status.text = "Token 已失效，请重新登录"
                        self.status.text_color = ERR
                        self.on_pre_enter()
                    Clock.schedule_once(_bad, 0)
            except Exception as e:
                err = f"失败: {e}"

                def _err(dt):
                    self.status.text = err
                    self.status.text_color = ERR
                Clock.schedule_once(_err, 0)

        threading.Thread(target=work, daemon=True).start()

    def _on_login(self, client, sso=""):
        if client:
            self.input.text = ""
            self.status.text = "登录成功"
            self.status.text_color = BRAND_DEEP
            self.app.on_login_success(client, sso)
        else:
            self.status.text = "登录失败"
            self.status.text_color = ERR


# ==================== App ====================
class ICVEApp(MDApp):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.client = None
        self.courses = []
        self.course_idx = -1
        self._courses_for = None
        self._courses_loading = False
        self._courses_err = ""
        self._courses_cbs = []
        self._courses_ts = 0.0
        self.tab = "sign"
        self._login_return = "sign"
        self._picker_return = "sign"
        self._roster_return = "sign"
        self._dialog = None
        self.monitor_on = False
        self.monitor_stats = {"last": 0, "signed": 0}
        self._monitor_thread = None

    # —— 会话状态 ——
    @property
    def logged_in(self):
        return bool(self.client is not None and
                    getattr(self.client, "user_info", None))

    @property
    def current_course(self):
        if 0 <= self.course_idx < len(self.courses):
            return self.courses[self.course_idx]
        return None

    def build(self):
        self.theme_cls.theme_style = "Light"
        self.theme_cls.primary_palette = "Green"
        try:
            from kivy.core.window import Window
            Window.fullscreen = False
        except Exception:
            pass
        self._fix_android_density()
        for k in list(self.theme_cls.font_styles.keys()):
            if k == "Icon":
                continue
            self.theme_cls.font_styles[k][0] = "NotoSansSC.ttf"

        self.sm = MDScreenManager(transition=NoTransition())
        self.screens = {}
        for scr in (SignScreen(self), StudyScreen(self), SpeedScreen(self),
                    MineScreen(self), LoginScreen(self),
                    CoursePickerScreen(self), RosterScreen(self)):
            self.sm.add_widget(scr)
            self.screens[scr.name] = scr
        self.topbar = TopBar(self)
        self.nav = BottomNav(self)
        root = MDBoxLayout(orientation="vertical", md_bg_color=BG)
        root.add_widget(self.topbar)
        root.add_widget(self.sm)
        root.add_widget(self.nav)
        self.sm.current = "sign"
        self.tab = "sign"
        self.nav.set_active("sign")
        return root

    # —— 导航 ——
    def _nav_visible(self, vis):
        try:
            self.nav.height = dp(60) if vis else 0
            self.nav.opacity = 1 if vis else 0
            self.nav.disabled = not vis
        except Exception:
            pass

    def switch_tab(self, key):
        if key not in ("sign", "study", "speed", "mine"):
            key = "sign"
        self.tab = key
        self._nav_visible(True)
        self.nav.set_active(key)
        self.topbar.refresh()
        if self.sm.current == key:
            scr = self.screens.get(key)
            if scr is not None:
                scr.on_pre_enter()
        else:
            self.sm.current = key

    def goto(self, name):
        if name in ("sign", "study", "speed", "mine"):
            self.switch_tab(name)
            return
        if name == "login":
            if self.tab in ("sign", "study", "speed", "mine"):
                self._login_return = self.tab
            self._nav_visible(False)
            self.sm.current = "login"
            return
        if name == "picker":
            self._nav_visible(False)
            self.sm.current = "picker"
            return
        if name == "roster":
            self._nav_visible(False)
            self.sm.current = "roster"
            return
        self.switch_tab("sign")

    def open_course_picker(self, return_tab="sign"):
        self._picker_return = return_tab
        self.goto("picker")

    def select_course(self, idx):
        if not (0 <= idx < len(self.courses)):
            return
        self.course_idx = idx
        target = self._picker_return or self.tab
        if target not in ("sign", "study", "speed"):
            target = self.tab if self.tab in ("sign", "study", "speed") else "sign"
        self.switch_tab(target)

    def show_roster(self, sign):
        c = self.current_course
        if not c:
            return
        self._roster_return = self.tab if self.tab in ("sign",) else "sign"
        self.screens["roster"].load(sign, c)
        self.goto("roster")

    # —— 课程 ——
    def ensure_courses(self, force=False, cb=None):
        if cb:
            self._courses_cbs.append(cb)
        if not self.logged_in:
            self._flush_course_cbs()
            return
        client = self.client
        if (not force and self._courses_for is client and self.courses
                and time.time() - self._courses_ts < 300):
            self._flush_course_cbs()
            return
        if self._courses_loading:
            return
        self._courses_loading = True
        self._courses_err = ""

        def work():
            err = None
            try:
                data = client.get_my_courses() or []
            except Exception as e:
                data, err = [], str(e)

            def _ui(dt):
                self._courses_loading = False
                if self.client is not client:
                    self._flush_course_cbs()
                    return
                if err:
                    self._courses_err = err
                else:
                    self.courses = data
                    self._courses_for = client
                    self._courses_ts = time.time()
                    if not (0 <= self.course_idx < len(self.courses)):
                        self.course_idx = 0 if self.courses else -1
                self._flush_course_cbs()

            Clock.schedule_once(_ui, 0)

        threading.Thread(target=work, daemon=True).start()

    def _flush_course_cbs(self):
        cbs = self._courses_cbs
        self._courses_cbs = []
        for cb in cbs:
            try:
                cb()
            except Exception as e:
                print(f"[courses] callback 异常: {e}", flush=True)

    # —— 登录/切换/退出 ——
    def set_client(self, client):
        self.client = client
        try:
            client.clear_cache()
        except Exception:
            pass
        self.courses = []
        self.course_idx = -1
        self._courses_for = None
        self._courses_err = ""
        self._courses_ts = 0.0
        for key in ("sign", "study", "speed"):
            scr = self.screens.get(key)
            if scr is None:
                continue
            if hasattr(scr, "signs"):
                scr.signs = []
            if hasattr(scr, "exams"):
                scr.exams = []
            if hasattr(scr, "_for"):
                scr._for = None
            if hasattr(scr, "_ts"):
                scr._ts = 0.0
            if hasattr(scr, "error"):
                scr.error = ""
        try:
            self.topbar.refresh()
        except Exception:
            pass

    def on_login_success(self, client, sso=""):
        self.set_client(client)
        if sso:
            try:
                save_account(client, sso)
            except Exception:
                pass
        name = (client.user_info or {}).get("nickName", "")
        self.toast(f"登录成功：{name}")
        back = self._login_return if self._login_return in (
            "sign", "study", "speed", "mine") else "sign"
        self.switch_tab(back)

    def switch_account(self, name, info):
        if not info:
            return
        tok = info.get("token", "")
        sso = info.get("ssoToken", "")
        self.toast(f"正在切换 {name}…")

        def work():
            ok = False
            c = None
            try:
                c = ZjyClient(sso_token=sso or None)
                ok = c.apply_token(tok)
                if not ok and sso:
                    c = ZjyClient(sso_token=sso)
                    ok = c.refresh_token_from_sso()
                    if ok:
                        save_account(c, sso)
            except Exception:
                ok = False

            def _ui(dt):
                if ok:
                    self.set_client(c)
                    self.toast(f"已切换到 {name}")
                    self.switch_tab(self.tab)
                else:
                    delete_account(name)
                    self.toast(f"{name} 的 Token 已失效，请重新登录")
                    self.screens["mine"].render()

            Clock.schedule_once(_ui, 0)

        threading.Thread(target=work, daemon=True).start()

    def logout(self):
        self.monitor_on = False
        if self.client:
            try:
                self.client.clear_cache()
            except Exception:
                pass
        self.client = None
        self.courses = []
        self.course_idx = -1
        self._courses_for = None
        for key in ("sign", "study", "speed"):
            scr = self.screens.get(key)
            if scr is None:
                continue
            if hasattr(scr, "signs"):
                scr.signs = []
            if hasattr(scr, "exams"):
                scr.exams = []
            if hasattr(scr, "_for"):
                scr._for = None
        try:
            self.topbar.refresh()
        except Exception:
            pass
        self.switch_tab("mine")
        self.toast("已退出登录")

    # —— 自动签到值守 ——
    def toggle_monitor(self):
        if self.monitor_on:
            self.monitor_on = False
            self.toast("已关闭自动签到值守")
            self.screens["mine"].render()
            return
        if not self.logged_in:
            self.toast("请先登录")
            return
        self.monitor_on = True
        self.monitor_stats = {"last": 0, "signed": 0}
        self._monitor_thread = threading.Thread(target=self._monitor_loop,
                                                daemon=True)
        self._monitor_thread.start()
        self.toast("已开启自动签到值守（每 40 秒巡检一次）")
        self.screens["mine"].render()

    def _monitor_loop(self):
        seen = set()
        first = True
        while self.monitor_on:
            client = self.client
            if not client or not client.user_info:
                break
            try:
                courses = client.get_my_courses() or []
                for c in courses:
                    if not self.monitor_on or self.client is not client:
                        break
                    cid = c.get("classId", "")
                    ciid = c.get("courseInfoId", "")
                    coid = c.get("courseId", "")
                    signs = get_signs(client, cid, ciid, coid,
                                      max_sessions=3, recent_days=1)
                    for s in signs:
                        key = (cid, s.get("signId"))
                        not_signed = str(s.get("myStatus", "0")) == "0"
                        if not_signed and key not in seen:
                            seen.add(key)
                            if first:
                                continue
                            res = batch_sign(client, [s], cid, ciid, coid)
                            if res.get("success"):
                                self.monitor_stats["signed"] += 1
                                Clock.schedule_once(
                                    lambda dt: self.toast(
                                        f"已自动签到：{s.get('teachTitle', '')}"),
                                    0)
                first = False
                self.monitor_stats["last"] = time.time()

                def _ui(dt):
                    if self.sm.current == "mine":
                        self.screens["mine"].render()

                Clock.schedule_once(_ui, 0)
            except Exception as e:
                print(f"[monitor] 出错: {e}", flush=True)
            for _ in range(40):
                if not self.monitor_on:
                    break
                time.sleep(1)

    # —— toast ——
    def toast(self, text):
        try:
            try:
                from kivymd.uix.snackbar import MDSnackbar as _Snack
            except Exception:
                from kivymd.uix.snackbar import Snackbar as _Snack
            _Snack(text=str(text), duration=2.0).open()
        except Exception:
            print("TOAST:", text, flush=True)

    # —— 屏幕密度/状态栏（沿用已验证实现） ——
    def _fix_android_density(self):
        DESIGN_DP_WIDTH = 411.0
        diag = [f"[boot] version={APP_VERSION}"]
        try:
            from kivy.core.window import Window
            from kivy.metrics import Metrics
            bounds = 1.0 <= Window.width / DESIGN_DP_WIDTH <= 5.0
            derived = round(Window.width / DESIGN_DP_WIDTH, 2) if bounds else None
            diag.append(f"[boot] kivy density={Metrics.density:.2f} "
                        f"window={tuple(Window.size)} derived={derived}")
            real = None
            try:
                from android import mActivity
                dm = mActivity.getResources().getDisplayMetrics()
                real = float(dm.density)
                diag.append(f"[boot] android density={real:.2f} "
                            f"dpi={dm.densityDpi} "
                            f"px={dm.widthPixels}x{dm.heightPixels}")
            except Exception as e:
                diag.append(f"[boot] android metrics unavailable: {e}")
            target = real if real else derived
            if target and abs(target - Metrics.density) > 0.05:
                Metrics.density = target
                diag.append(f"[boot] density corrected -> {Metrics.density:.2f}")
        except Exception as e:
            diag.append(f"[boot] density probe failed: {e}")
        for line in diag:
            print(line)
        _append_diag("\n".join(diag))

    def on_start(self):
        for delay in (1.0, 3.0, 6.0):
            Clock.schedule_once(lambda dt: self._set_status_bar_color(), delay)
        Clock.schedule_once(lambda dt: self._apply_status_bar_inset(), 1.6)

    def _apply_status_bar_inset(self):
        if getattr(self, "_inset_applied", False):
            return
        try:
            from android import mActivity
            dv = mActivity.getWindow().getDecorView()
            ins = dv.getRootWindowInsets()
            if ins is None:
                return
            top_px = ins.getSystemWindowInsetTop()
            if not top_px or top_px <= 0:
                self._inset_applied = True
                return
            from kivy.metrics import Metrics
            pad_dp = top_px / Metrics.density
            p = list(self.topbar.padding)
            self.topbar.height = dp(54) + pad_dp
            self.topbar.padding = [p[0], p[1] + top_px, p[2], p[3]]
            self._inset_applied = True
            _append_diag(f"[inset] 顶部补偿 {pad_dp:.1f}dp")
        except Exception as e:
            _append_diag(f"[inset] 读取失败: {e}")

    def on_resume(self):
        Clock.schedule_once(lambda dt: self._set_status_bar_color(), 0.3)

    def on_stop(self):
        self.monitor_on = False

    def _set_status_bar_color(self):
        """浅色状态栏（与页面底 #f3f5f8 一致）+ 深色图标。"""
        try:
            from android import mActivity
            from jnius import autoclass
            FLAG_FULLSCREEN = 1024
            FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS = -2147483648
            FLAG_LAYOUT_NO_LIMITS = 512
            FLAG_LAYOUT_IN_SCREEN = 256
            SYSTEM_UI_FLAG_LIGHT_STATUS_BAR = 8192

            def _apply():
                try:
                    window = mActivity.getWindow()
                    window.clearFlags(FLAG_FULLSCREEN)
                    window.clearFlags(FLAG_LAYOUT_NO_LIMITS)
                    window.clearFlags(FLAG_LAYOUT_IN_SCREEN)
                    window.addFlags(FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS)
                    view = window.getDecorView()
                    try:
                        view.setFitsSystemWindows(True)
                    except Exception:
                        pass
                    view.setSystemUiVisibility(SYSTEM_UI_FLAG_LIGHT_STATUS_BAR)
                    ColorCls = autoclass("android.graphics.Color")
                    window.setStatusBarColor(ColorCls.parseColor("#F3F5F8"))
                    try:
                        InsetsType = autoclass("android.view.WindowInsets$Type")
                        ctrl = window.getInsetsController()
                        if ctrl is not None:
                            ctrl.show(InsetsType.statusBars())
                    except Exception:
                        pass
                except Exception as e:
                    _append_diag(f"[statusbar] failed: {e}")
                    print("statusbar setup failed:", e)

            mActivity.runOnUiThread(_apply)
        except Exception as e:
            print("statusbar setup failed(outer):", e)


def _install_crash_logger():
    import traceback
    paths = []
    try:
        paths.append("/sdcard/icve_crash.log")
    except Exception:
        pass
    try:
        from android.storage import app_storage_path  # noqa: F401
        paths.append(app_storage_path() + "/icve_crash.log")
    except Exception:
        pass
    paths.append("icve_crash.log")

    def _write(text):
        for p in paths:
            try:
                with open(p, "a", encoding="utf-8") as f:
                    f.write(text)
            except Exception:
                pass

    def _hook(exc_type, exc_value, exc_tb):
        text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        _write(text + "\n")
        sys.stderr.write(text)

    sys.excepthook = _hook
    try:
        from kivy.base import ExceptionManager, ExceptionHandler

        class CrashLogger(ExceptionHandler):
            def handle_exception(self, inst):
                text = "".join(
                    traceback.format_exception(type(inst), inst,
                                               inst.__traceback__))
                _write(text + "\n")
                sys.stderr.write(text)
                return ExceptionManager.PASS

        ExceptionManager.add_handler(CrashLogger())
    except Exception:
        pass


if __name__ == "__main__":
    _install_crash_logger()
    ICVEApp().run()
