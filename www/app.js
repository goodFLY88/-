/* 智慧职教助手 - 前端交互逻辑 */

const S = {
  tab: 'sign',
  studySub: 'exam',    // 'exam' | 'test'（合并后的「作业」Tab 内双子页）
  loggedIn: false,
  user: {},
  accounts: [],
  courses: [],
  courseIdx: -1,
  task: null,
  login: { pending: false, url: '', error: '' },
  logs: [],
  lastLog: 0,
  logBusy: false,
  logOpen: false,
  logLevel: 'all',     // 'all' | 'err'
  logDirty: true,
  restoring: false,
  mode: 1,
  scope: 1,
  customMinOn: (function () {
    try { return localStorage.getItem('icveCustomMinOn') === '1'; } catch (e) { return false; }
  })(),
  customMin: (function () {
    try {
      const v = parseInt(localStorage.getItem('icveCustomMin') || '30', 10);
      return (v >= 1 && v <= 600) ? v : 30;
    } catch (e) { return 30; }
  })(),
  autoExam: (function () {
    try {
      const v = localStorage.getItem('autoExam');
      return v === null ? 1 : (v === '1' ? 1 : 0);
    } catch (e) { return 1; }
  })(),
  themePref: (function () {
    try {
      const v = localStorage.getItem('icveTheme');
      return (v === 'light' || v === 'dark' || v === 'auto') ? v : 'auto';
    } catch (e) { return 'auto'; }
  })(),
  comment: '好',
  rand: 1,
  signFilter: 'all',
  signLoading: false,
  examCache: {},       // idx -> { exams, ts }
  examFilter: 'all',
  examLoading: false,
  examBusy: 0,
  testCache: {},       // idx -> { tests, ts, note }
  testFilter: 'all',
  testLoading: false,
  courseQuery: '',
  courseFilter: 'all', // 'all' | 'doing' | 'done'
  courseLoading: false,
  version: '',
  scroll: {},
  aw: { enabled: false, threshold: 10, autoSigned: 0, pending: 0 },
  signCache: {},
};

const $view = document.getElementById('view');
const $who = document.getElementById('who');
const $whoAva = document.getElementById('whoAva');
const $whoBtn = document.getElementById('whoBtn');
const $tabs = document.getElementById('tabs');
const $toast = document.getElementById('toast');
const $sheet = document.getElementById('sheet');
const $sheetBody = document.getElementById('sheetBody');
const $speedDot = document.getElementById('speedDot');

/* ---------- 图标库（统一 2px 描边线框风） ---------- */
const IC = {
  refresh: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 11a8.1 8.1 0 0 0-15.5-2M4 4v5h5"/><path d="M4 13a8.1 8.1 0 0 0 15.5 2M20 20v-5h-5"/></svg>',
  swap: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m7 10 5 5 5-5"/></svg>',
  search: '<svg class="s-ic" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="m16 16 4 4"/></svg>',
  clear: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>',
  check: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>',
  exam: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3.8h7.4L19 8.4v11.8H7z"/><path d="M14.2 3.8V8.6H19"/><path d="M9.5 13h5M9.5 16.5h3.5"/></svg>',
  copy: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/></svg>',
  trash: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>',
  layers: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3 9 4.5-9 4.5-9-4.5z"/><path d="m3 12 9 4.5 9-4.5"/><path d="m3 16.5 9 4.5 9-4.5"/></svg>',
  play: '<svg viewBox="0 0 24 24" aria-hidden="true"><polygon points="7 4.8 19 12 7 19.2 7 4.8"/></svg>',
  chat: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 11.5a7.5 7.5 0 0 1-10.7 6.8L4 20l1.6-4.7A7.5 7.5 0 1 1 20 11.5z"/></svg>',
  star: '<svg viewBox="0 0 24 24" aria-hidden="true"><polygon points="12 3.5 14.7 9 20.8 9.8 16.4 14.1 17.4 20.2 12 17.3 6.6 20.2 7.6 14.1 3.2 9.8 9.3 9 12 3.5"/></svg>',
  lock: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="11" width="14" height="9.5" rx="2.5"/><path d="M8.5 11V7.8a3.5 3.5 0 0 1 7 0V11"/></svg>',
  inbox: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="5" width="17" height="14" rx="2.5"/><path d="M3.5 13h4.8l1.6 2.2h4.2l1.6-2.2h4.8"/></svg>',
};

/* ---------- 主题与震动反馈 ---------- */
function haptic(kind) {
  try {
    if (window.ICVEAndroid && window.ICVEAndroid.haptic) {
      window.ICVEAndroid.haptic(kind || 0);
    }
  } catch (e) { /* 非安卓环境静默 */ }
}

function isDarkTheme(pref) {
  const p = pref || S.themePref || 'auto';
  if (p === 'dark') return true;
  if (p === 'light') return false;
  if (typeof S._sysDark === 'boolean') return S._sysDark;
  return !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
}

window.onSystemThemeChange = function (dark) {
  S._sysDark = !!dark;
  if (S.themePref === 'auto') applyTheme();
};

function applyTheme(pref) {
  if (pref) {
    S.themePref = pref;
    try { localStorage.setItem('icveTheme', pref); } catch (e) { /* 忽略 */ }
  }
  const dark = isDarkTheme(S.themePref);
  document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');
  document.documentElement.setAttribute('data-theme-pref', S.themePref);
  const topHex = dark ? '#0b0e13' : '#f3f5f8';
  const navHex = dark ? '#121720' : '#ffffff';
  const meta = document.getElementById('metaTheme');
  if (meta) meta.setAttribute('content', topHex);
  try {
    if (window.ICVEAndroid && window.ICVEAndroid.setSystemTheme) {
      window.ICVEAndroid.setSystemTheme(dark, topHex, navHex);
    }
  } catch (e) { /* 忽略 */ }
}

function setTheme(pref) {
  haptic(0);
  applyTheme(pref);
  if (S.tab === 'mine') renderMine();
}

if (window.matchMedia) {
  const mq = window.matchMedia('(prefers-color-scheme: dark)');
  const onMq = () => { if (S.themePref === 'auto') applyTheme(); };
  if (mq.addEventListener) mq.addEventListener('change', onMq);
  else if (mq.addListener) mq.addListener(onMq);
}

/* ---------- 基础工具 ---------- */
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

let toastTimer = null;
function toast(msg, ms) {
  $toast.textContent = msg;
  $toast.classList.add('on');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $toast.classList.remove('on'), ms || 2400);
}

async function copyText(txt, okMsg) {
  const s = String(txt || '');
  if (!s) { toast('暂无可复制内容'); return; }
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(s);
      haptic(0);
      toast(okMsg || '已复制到剪贴板');
      return;
    }
  } catch (e) { /* 回退到 execCommand */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = s;
    ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0';
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
    haptic(0);
    toast(okMsg || '已复制到剪贴板');
  } catch (e) {
    toast('复制失败，请手动长按选取');
  }
}

async function api(path, body, ms) {
  const ctl = (typeof AbortController === 'function') ? new AbortController() : null;
  const timer = setTimeout(() => { if (ctl) ctl.abort(); }, ms || 30000);
  const opt = body === undefined
    ? { method: 'GET' }
    : {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body || {}),
      };
  if (ctl) opt.signal = ctl.signal;
  try {
    const r = await fetch(path, opt);
    const j = await r.json().catch(() => null);
    if (!j) throw new Error('响应解析失败');
    if (j.ok === false && j.msg) {
      const err = new Error(j.msg);
      err.data = j;
      throw err;
    }
    return j;
  } catch (e) {
    if (e && e.name === 'AbortError') throw new Error('请求超时，请稍后重试');
    if (e && /fetch|network|load failed/i.test(e.message || '')) {
      throw new Error('本地服务未就绪，请稍后重试');
    }
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

function loading(text) {
  $view.innerHTML = `<div class="empty">
    <div class="spin"></div>
    <div class="empty-t">${esc(text || '加载中…')}</div>
  </div>`;
}

function fmtDur(sec) {
  sec = Math.max(0, Math.floor(sec));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  const mm = String(m).padStart(2, '0');
  const ss = String(s).padStart(2, '0');
  return h ? `${h}:${mm}:${ss}` : `${m}:${ss}`;
}

function emptyBox(title, sub, btnHtml) {
  return `<div class="empty">
    <div class="empty-ic">${IC.inbox}</div>
    <div class="empty-t">${esc(title)}</div>
    ${sub ? `<div class="sub">${esc(sub)}</div>` : ''}
    ${btnHtml || ''}
  </div>`;
}

/* ---------- 底部弹层引擎（支持手势下拉关闭 + 平滑退出） ---------- */
let sheetCloseTimer = null;
let rosterData = null;
let rosterFilter = 'all';
let rosterQuery = '';
let rosterSeq = 0;
let rosterSign = -1;
let examCur = null;
let examSeq = 0;
let examDetailData = null;
let examOnlyWrong = false;
let sheetBusyLock = false;

function openSheet(innerHtml) {
  clearTimeout(sheetCloseTimer);
  $sheet.classList.remove('closing');
  $sheet.hidden = false;
  $sheetBody.classList.remove('dragging');
  $sheetBody.style.transform = '';
  const mask = $sheet.querySelector('.sheet-mask');
  if (mask) mask.style.opacity = '';
  $sheetBody.innerHTML = `<div class="sheet-grip-zone" aria-hidden="true"><div class="sheet-grip"></div></div>` + innerHtml;
  $sheetBody.scrollTop = 0;
}

function onMaskClick() {
  if (sheetBusyLock) {
    toast('操作正在执行中，请稍候…');
    return;
  }
  closeSheet();
}

function closeSheet(immediate) {
  if ($sheet.hidden) return;
  sheetBusyLock = false;
  pickerOpen = false;
  rosterSeq++;
  examSeq++;
  examCur = null;
  examDetailData = null;
  rosterData = null;
  clearTimeout(sheetCloseTimer);
  const finish = () => {
    $sheet.hidden = true;
    $sheet.classList.remove('closing');
    $sheetBody.style.transform = '';
    const mask = $sheet.querySelector('.sheet-mask');
    if (mask) mask.style.opacity = '';
    $sheetBody.innerHTML = '';
  };
  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (immediate || reduced) { finish(); return; }
  $sheet.classList.add('closing');
  sheetCloseTimer = setTimeout(finish, 200);
}

/* 手势下拉关闭弹层：抓手区任意下拉，内容区滚到顶部后再下拉触发 */
(function initSheetDrag() {
  let startY = 0, startX = 0, dy = 0, startT = 0, active = false, fromGrip = false;
  const mask = $sheet.querySelector('.sheet-mask');

  $sheetBody.addEventListener('touchstart', e => {
    if (e.touches.length !== 1 || sheetBusyLock) return;
    const t = e.touches[0];
    startY = t.clientY;
    startX = t.clientX;
    startT = Date.now();
    dy = 0;
    fromGrip = !!e.target.closest('.sheet-grip-zone');
    active = fromGrip || $sheetBody.scrollTop <= 1;
  }, { passive: true });

  $sheetBody.addEventListener('touchmove', e => {
    if (!active || e.touches.length !== 1) return;
    const t = e.touches[0];
    const diffY = t.clientY - startY;
    const diffX = Math.abs(t.clientX - startX);
    if (!fromGrip && (diffY <= 0 || diffX > diffY)) {
      if (dy === 0) active = false;
      return;
    }
    if (diffY > 6) {
      dy = diffY;
      $sheetBody.classList.add('dragging');
      $sheetBody.style.transform = `translateY(${dy}px)`;
      if (mask) mask.style.opacity = String(Math.max(0.15, 1 - dy / 340));
      if (e.cancelable) e.preventDefault();
    }
  }, { passive: false });

  const endDrag = () => {
    if (!active) return;
    active = false;
    $sheetBody.classList.remove('dragging');
    const dt = Math.max(1, Date.now() - startT);
    const vy = dy / dt;
    if (dy > 95 || (dy > 36 && vy > 0.5)) {
      closeSheet();
    } else {
      $sheetBody.style.transform = '';
      if (mask) mask.style.opacity = '';
    }
    dy = 0;
  };
  $sheetBody.addEventListener('touchend', endDrag, { passive: true });
  $sheetBody.addEventListener('touchcancel', endDrag, { passive: true });
})();

function showBusySheet(title, desc) {
  sheetBusyLock = true;
  openSheet(`<div class="busy-box">
    <div class="spin"></div>
    <div class="busy-t">${esc(title)}</div>
    <div class="busy-d">${esc(desc || '正在与智慧职教平台通信，请稍候…')}</div>
  </div>`);
}

function confirmBox(title, lines, okText, onOk, danger) {
  rosterSeq++;
  rosterData = null;
  const body = (lines || []).filter(Boolean)
    .map(t => `<div class="sub" style="margin-top:6px">${esc(t)}</div>`).join('');
  openSheet(`<div class="sheet-hd">
      <div class="title" style="margin:0">${esc(title)}</div>
    </div>
    ${body}
    <div style="display:flex;gap:8px;margin-top:18px">
      <button class="btn line" style="flex:1;margin:0" onclick="closeSheet()">取消</button>
      <button class="btn${danger ? ' danger' : ''}" style="flex:1;margin:0" id="cfOk">${esc(okText || '确认')}</button>
    </div>`);
  const btn = document.getElementById('cfOk');
  if (btn) {
    btn.onclick = function () {
      haptic(1);
      closeSheet(true);
      onOk();
    };
  }
}

window.icveBack = function () {
  if ($sheet && !$sheet.hidden) {
    if (sheetBusyLock) {
      toast('操作正在执行中，请稍候…');
      return true;
    }
    closeSheet();
    return true;
  }
  return false;
};

/* ---------- 顶栏用户快捷入口 ---------- */
function paintTopUser() {
  if (!$who || !$whoAva || !$whoBtn) return;
  if (S.loggedIn) {
    const nick = S.user.nick || '当前账号';
    $whoBtn.classList.remove('off');
    $whoAva.textContent = String(nick).trim().slice(0, 1) || '我';
    $who.textContent = nick;
  } else {
    $whoBtn.classList.add('off');
    $whoAva.textContent = '?';
    $who.textContent = S.restoring ? '恢复中' : '未登录';
  }
}

function onTopUserClick() {
  if (!S.loggedIn) { goTab('mine'); return; }
  const u = S.user || {};
  const accs = S.accounts || [];
  const others = accs.filter(a => a.name !== u.nick);
  let html = `<div class="sheet-hd">
      <div style="min-width:0">
        <div class="title" style="margin:0">${esc(u.nick || '当前账号')}</div>
        <div class="sub">${esc(u.no || '已登录')}</div>
      </div>
      <button class="btn sm line" onclick="closeSheet()">关闭</button>
    </div>`;
  if (others.length) {
    html += `<div class="flabel" style="margin-top:6px">快捷切换账号</div><div class="list">`;
    others.forEach(a => {
      html += `<div class="item" data-switch-acc="${esc(a.name)}">
        <div style="min-width:0"><div class="n">${esc(a.name)}</div><div class="d">${esc(a.no || '')}</div></div>
        <div class="right">切换 ›</div>
      </div>`;
    });
    html += `</div>`;
  }
  html += `<div style="display:flex;gap:8px;margin-top:14px">
      <button class="btn sm line" style="flex:1" onclick="closeSheet(true);goTab('mine')">前往「我的」</button>
      <button class="btn sm ghost" style="flex:1" onclick="closeSheet(true);startLogin()">添加账号</button>
    </div>`;
  openSheet(html);
}

/* ---------- 未登录引导 / 路由 ---------- */
function needLogin(text) {
  $view.innerHTML = `<div class="empty">
    <div class="empty-ic">${IC.lock}</div>
    <div class="empty-t">${esc(text)}</div>
    <div class="sub">登录后自动同步你的课程、签到与作业</div>
    <button class="btn" style="max-width:200px;margin:18px auto 0" onclick="goTab('mine')">去登录</button>
  </div>`;
}

function restoringView() {
  $view.innerHTML = `<div class="empty">
    <div class="spin"></div>
    <div class="empty-t">正在恢复上次登录…</div>
    <div class="sub">凭据有效时将自动恢复，无需重新登录</div>
  </div>`;
}

function goTab(t, sub) {
  // 兼容旧路由名：courses 打开「全部课程」弹层；exam / test 映射到 study 双子页
  if (t === 'courses') {
    if (S.tab === 'mine') S.tab = 'sign';
    if (S.loggedIn) openCoursePicker();
    else render(true);
    return;
  }
  if (t === 'exam') { t = 'study'; sub = 'exam'; }
  else if (t === 'test') { t = 'study'; sub = 'test'; }

  const subChanged = (t === 'study' && sub && S.studySub !== sub);
  if (sub && t === 'study') S.studySub = sub;

  if (S.tab === t && !subChanged) {
    $view.scrollTo({ top: 0, behavior: 'smooth' });
    return;
  }
  haptic(0);
  S.scroll[S.tab] = $view.scrollTop;
  S.tab = t;
  if ($sheet && !$sheet.hidden) closeSheet(true);
  render(true);
  const y = subChanged ? 0 : (S.scroll[t] || 0);
  requestAnimationFrame(() => { $view.scrollTop = y; });
  if (t === 'mine') { pullLogs(true); loadAutowatch(); }
  else if (t === 'speed' && S.task && S.task.running) pullLogs(true);
}

/* ---------- 课程覆盖 / 共享上下文头 ---------- */
function coverUrl(u) {
  return u ? '/img?u=' + encodeURIComponent(u) : '';
}

function phClass(name) {
  let h = 0;
  const s = String(name || '');
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 997;
  return 'p' + (h % 6);
}

function coverThumbHtml(c) {
  const hasCover = !!(c && c.cover);
  const ph = esc(((c && c.name) || '?').trim().slice(0, 1));
  return `<div class="cv ${hasCover ? '' : 'bad'} ${phClass(c && c.name)}">
    <div class="ph">${ph}</div>
    ${hasCover ? `<img loading="lazy" src="${esc(coverUrl(c.cover))}"
        onload="this.classList.add('ok')"
        onerror="this.parentNode.classList.add('bad');this.remove()">` : ''}
  </div>`;
}

function courseContextCard(opts) {
  const c = S.courses.find(x => x.i === S.courseIdx) || {};
  const locked = !!opts.locked;
  return `<div class="card tight${opts.extraClass ? ' ' + opts.extraClass : ''}">
    <div class="ctx-head">
      ${coverThumbHtml(c)}
      <div class="ctx-info"${locked ? '' : ' onclick="openCoursePicker()"'}>
        <div class="ctx-title">${esc(opts.title || courseTitle())}</div>
        <div class="ctx-sub">${opts.subHtml || ''}</div>
      </div>
      <div class="ctx-acts">
        ${opts.onRefresh ? `<button class="btn sm line icon-btn${opts.loading ? ' spinning' : ''}" onclick="${opts.onRefresh}" aria-label="刷新" ${opts.loading ? 'disabled' : ''}>${IC.refresh}</button>` : ''}
        ${locked
          ? (opts.lockedBadge || '<span class="tag warn">进行中</span>')
          : `<button class="switch-btn" onclick="openCoursePicker()" aria-label="切换课程"><span>切换</span>${IC.swap}</button>`}
      </div>
    </div>
    ${opts.bodyHtml || ''}
  </div>`;
}

/* ---------- 全部课程总览与就地切课弹层 ---------- */
let pickerOpen = false;
let coursesBooting = false;

function _courseDone(c) {
  return typeof c.progress === 'number' && c.progress >= 100;
}

function _courseMatches(c) {
  const q = (S.courseQuery || '').trim().toLowerCase();
  if (q) {
    const hay = [c.name, c.teacher, c.type].filter(Boolean).join(' ').toLowerCase();
    if (hay.indexOf(q) < 0) return false;
  }
  if (S.courseFilter === 'done') return _courseDone(c);
  if (S.courseFilter === 'doing') return !_courseDone(c);
  return true;
}

function courseKey(course) {
  if (!course) return '';
  const compositeKey = [course.courseInfoId || '', course.classId || '', course.courseId || ''].join('|');
  return compositeKey === '||' ? (course.name || '') : compositeKey;
}

function syncSelectedCourse(courses) {
  if (!courses || !courses.length) { S.courseIdx = -1; return; }
  if (S.courseIdx >= courses.length) S.courseIdx = -1;
  const savedKey = lastCourseKey();
  const savedName = lastCourseName();
  const matchesSaved = course => (savedKey && courseKey(course) === savedKey)
    || (!savedKey && savedName && course.name === savedName);
  const findSaved = () => (savedKey ? courses.find(c => courseKey(c) === savedKey) : null)
    || (savedName ? courses.find(c => c.name === savedName) : null);

  const current = S.courseIdx >= 0 ? courses.find(c => c.i === S.courseIdx) : null;
  if (!current) {
    const matched = findSaved();
    S.courseIdx = matched ? matched.i : courses[0].i;
  } else if ((savedKey || savedName) && !matchesSaved(current)) {
    const matched = findSaved();
    if (matched) S.courseIdx = matched.i;
  }
}

function _coursePickerListHtml() {
  const list = S.courses.filter(_courseMatches);
  if (!list.length) {
    return emptyBox('没有匹配的课程', '换个关键词或清空筛选条件试试',
      `<button class="btn ghost" style="max-width:170px;margin:14px auto 0" onclick="clearCourseFilter()">清空筛选</button>`);
  }
  return list.map(c => {
    const on = c.i === S.courseIdx;
    const prog = typeof c.progress === 'number' && c.progress >= 0 ? c.progress : -1;
    const full = prog >= 100;
    const meta = [c.type, c.teacher].filter(Boolean).join(' · ');
    return `<button class="cpick-item${on ? ' on' : ''}" onclick="pickCourseFromSheet(${c.i})">
      ${coverThumbHtml(c)}
      <div style="min-width:0;flex:1">
        <div class="cn" style="font-size:14px;font-weight:650;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(c.name)}${c._dupNo ? ' <span class="dupno">#' + c._dupNo + '</span>' : ''}</div>
        <div class="muted" style="margin-top:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(meta || '智慧职教课程')}</div>
        ${prog >= 0 ? `<div class="cpick-prow">
          <div class="cpick-pbar">${prog > 0 ? `<i style="width:${Math.min(100, prog)}%"></i>` : ''}</div>
          <span class="cpick-pv${full ? ' full' : ''}">${full ? '✓ 100%' : prog + '%'}</span>
        </div>` : ''}
      </div>
      ${on ? `<span class="cpick-chk">${IC.check}</span>` : ''}
    </button>`;
  }).join('');
}

function paintCoursePicker() {
  if (!pickerOpen) return;
  dupCourseNames();
  const activeSearch = document.activeElement && document.activeElement.id === 'pq';
  if (activeSearch && document.getElementById('cpickList')) {
    document.getElementById('cpickList').innerHTML = _coursePickerListHtml();
    return;
  }

  const total = S.courses.length;
  const done = S.courses.filter(_courseDone).length;
  const doing = total - done;
  const withProg = S.courses.filter(c => typeof c.progress === 'number' && c.progress >= 0);
  const avg = withProg.length
    ? Math.round(withProg.reduce((a, b) => a + Math.min(100, b.progress), 0) / withProg.length)
    : null;
  const fl = [
    ['all', '全部', total],
    ['doing', '进行中', doing],
    ['done', '已完成', done],
  ];

  openSheet(`<div class="sheet-hd">
      <div>
        <div class="title" style="margin:0">全部课程</div>
        <div class="sub">选中立即切换当前页课程</div>
      </div>
      <div style="display:flex;gap:6px;flex:0 0 auto">
        <button class="btn sm line icon-btn${S.courseLoading ? ' spinning' : ''}" style="min-height:32px;height:32px;width:32px" onclick="reloadCoursesFromSheet()" aria-label="刷新课程列表" ${S.courseLoading ? 'disabled' : ''}>${IC.refresh}</button>
        <button class="btn sm line" onclick="closeSheet()">关闭</button>
      </div>
    </div>
    <div class="sheet-stats">
      <div class="sheet-stat"><div class="sv">${total}</div><div class="sk-lbl">全部课程</div></div>
      <div class="sheet-stat"><div class="sv brand">${avg !== null ? avg + '%' : '—'}</div><div class="sk-lbl">平均进度</div></div>
      <div class="sheet-stat"><div class="sv">${done}</div><div class="sk-lbl">已学完</div></div>
    </div>
    <div class="sbox">
      ${IC.search}
      <input id="pq" type="search" autocomplete="off" placeholder="搜索课程名或老师"
        value="${esc(S.courseQuery)}" oninput="filterCoursePicker(this.value)">
      <button id="pqClr" class="s-clr" aria-label="清空搜索" ${S.courseQuery ? '' : 'hidden'} onclick="clearPickerSearch()">${IC.clear}</button>
    </div>
    <div class="chips" style="margin-top:10px">${fl.map(f => `<button class="chip ${S.courseFilter === f[0] ? 'on' : ''}"
      onclick="setCourseFilter('${f[0]}')">${f[1]} ${f[2]}</button>`).join('')}</div>
    <div class="cpick-list" id="cpickList">${_coursePickerListHtml()}</div>`);
}

function openCoursePicker() {
  if (!S.courses.length) { ensureCourses(true); return; }
  pickerOpen = true;
  paintCoursePicker();
}

function filterCoursePicker(v) {
  S.courseQuery = v || '';
  const clr = document.getElementById('pqClr');
  if (clr) clr.hidden = !S.courseQuery;
  const el = document.getElementById('cpickList');
  if (el) el.innerHTML = _coursePickerListHtml();
}

function clearPickerSearch() {
  S.courseQuery = '';
  const inp = document.getElementById('pq');
  if (inp) { inp.value = ''; inp.focus(); }
  filterCoursePicker('');
}

function setCourseFilter(f) {
  haptic(0);
  S.courseFilter = f;
  paintCoursePicker();
}

function clearCourseFilter() {
  S.courseQuery = '';
  S.courseFilter = 'all';
  paintCoursePicker();
}

function pickCourseFromSheet(i) {
  haptic(0);
  closeSheet(true);
  pickCourse(i);
}

async function reloadCoursesFromSheet() {
  if (S.courseLoading) return;
  haptic(0);
  S.courseLoading = true;
  if (pickerOpen) paintCoursePicker();
  try {
    const r = await api('/api/courses?force=1', undefined, 25000);
    S.courseLoading = false;
    S.courses = r.courses || [];
    S.signCache = {};
    S.examCache = {};
    S.testCache = {};
    syncSelectedCourse(S.courses);
    if (pickerOpen) paintCoursePicker();
    if (S.tab === 'speed') renderSpeed();
    toast('课程列表已刷新');
  } catch (e) {
    S.courseLoading = false;
    if (pickerOpen) paintCoursePicker();
    toast(e.message);
  }
}

/* 自动拉取课程并定位到上次/第一门课程，进入 App 一步直达业务页 */
async function ensureCourses(force) {
  if (coursesBooting) return;
  coursesBooting = true;
  loading(force ? '正在刷新课程…' : '正在加载课程…');
  try {
    const r = await api('/api/courses' + (force ? '?force=1' : ''), undefined, 25000);
    coursesBooting = false;
    const list = r.courses || [];
    S.courses = list;
    if (!list.length) {
      $view.innerHTML = emptyBox('暂无课程', '当前账号下还没有已加入的课程',
        `<button class="btn ghost" style="max-width:180px;margin:16px auto 0" onclick="ensureCourses(true)">重新加载</button>`);
      return;
    }
    syncSelectedCourse(list);
    render();

    if (r.preview) return;
    if (!force && r.cached) {
      api('/api/courses?force=1', undefined, 25000).then(r2 => {
        if (!r2.courses || !r2.courses.length) return;
        S.courses = r2.courses;
        syncSelectedCourse(S.courses);
        if (pickerOpen) paintCoursePicker();
        if (S.tab === 'speed') renderSpeed();
      }).catch(() => {});
    } else if (r.coversPending) {
      setTimeout(async () => {
        try {
          const r2 = await api('/api/courses');
          if (!r2.courses || !r2.courses.length) return;
          S.courses = r2.courses;
          if (pickerOpen) paintCoursePicker();
        } catch (e) { /* 静默 */ }
      }, 2500);
    }
  } catch (e) {
    coursesBooting = false;
    if (S.tab === 'mine') return;
    $view.innerHTML = emptyBox('课程加载失败', e.message,
      `<button class="btn ghost" style="max-width:180px;margin:16px auto 0" onclick="ensureCourses(true)">重试</button>`);
  }
}

function rememberCourse(c) {
  const name = typeof c === 'string' ? c : ((c && c.name) || '');
  const key = typeof c === 'object' && c ? courseKey(c) : '';
  try {
    localStorage.setItem('lastCourse', name);
    if (key) localStorage.setItem('lastCourseKey', key);
    else localStorage.removeItem('lastCourseKey');
  } catch (e) { /* 忽略 */ }
}
function lastCourseName() {
  try { return localStorage.getItem('lastCourse') || ''; } catch (e) { return ''; }
}
function lastCourseKey() {
  try { return localStorage.getItem('lastCourseKey') || ''; } catch (e) { return ''; }
}

function pickCourse(i) {
  haptic(0);
  const c = S.courses.find(x => x.i === i) || {};
  if (S.courseIdx !== i) {
    S.signFilter = 'all';
    S.examFilter = 'all';
    S.testFilter = 'all';
  }
  S.courseIdx = i;
  rememberCourse(c);
  S.scroll[S.tab] = 0;
  render();
}

function dupCourseNames() {
  const groups = {};
  S.courses.forEach(c => { (groups[c.name] = groups[c.name] || []).push(c); });
  Object.keys(groups).forEach(k => {
    const g = groups[k];
    if (g.length > 1) g.forEach((c, i) => { c._dupNo = i + 1; });
    else g[0]._dupNo = 0;
  });
}

function courseTitle() {
  const c = S.courses.find(x => x.i === S.courseIdx) || {};
  if (!c.name) return '';
  const same = S.courses.filter(x => x.name === c.name);
  const no = same.length > 1 ? same.indexOf(c) + 1 : 0;
  return c.name + (no ? ' #' + no : '');
}

function paintPick() {
  ensureCourses(false);
}

/* ---------- 签到模块 ---------- */
async function loadSigns(force, full) {
  const idx = S.courseIdx;
  const hit = S.signCache[idx];
  const hasCache = !!(hit && hit.signs.length);
  if (!force && hasCache && Date.now() - hit.ts < 30000) {
    paintSigns(hit.signs, true);
    return;
  }
  if (!hasCache) {
    loading(force ? '正在刷新签到记录…' : '正在读取签到记录…');
  } else if (force) {
    S.signLoading = true;
    paintSigns(S.signCache[idx].signs, true);
  }
  try {
    const r = await api('/api/sign/list', { idx, force: !!force, full: !!full }, 40000);
    S.signLoading = false;
    if (S.courseIdx !== idx || S.tab !== 'sign') return;
    S.signCache[idx] = { signs: r.signs || [], ts: Date.now(), cached: !!r.cached };
    paintSigns(r.signs || [], !!r.cached);
    if (!force && r.stale) {
      api('/api/sign/list', { idx, force: true }, 40000).then(r2 => {
        if (S.courseIdx !== idx || S.tab !== 'sign' || !r2.signs) return;
        S.signCache[idx] = { signs: r2.signs, ts: Date.now(), cached: false };
        paintSigns(r2.signs, false);
      }).catch(() => {});
    }
  } catch (e) {
    S.signLoading = false;
    if (S.courseIdx !== idx || S.tab !== 'sign') return;
    if (hasCache) {
      paintSigns(S.signCache[idx].signs, true);
      toast(e.message);
      return;
    }
    $view.innerHTML = courseContextCard({
      subHtml: '签到记录',
      onRefresh: 'loadSigns(true, true)',
    }) + emptyBox('读取签到失败', e.message,
      `<button class="btn ghost" style="max-width:180px;margin:16px auto 0" onclick="loadSigns(true)">重试</button>`);
  }
}

function signId(i) {
  const arr = (S.signCache[S.courseIdx] || {}).signs || [];
  return (arr[i] || {}).sid || '';
}
function findSignInCache(courseIdx, sid, fallbackIdx) {
  const arr = (S.signCache[courseIdx] || {}).signs || [];
  if (sid) {
    const hit = arr.find(x => x && x.sid === sid);
    if (hit) return hit;
  }
  return arr[fallbackIdx] || null;
}
function parseDateTime(raw) {
  const match = /^(\d{4})-(\d{1,2})-(\d{1,2})[ T](\d{1,2}):(\d{2})(?::(\d{2}))?/.exec(String(raw || '').trim());
  return match ? new Date(+match[1], +match[2] - 1, +match[3], +match[4], +match[5], +(match[6] || 0)) : null;
}
function localTimestamp(date) {
  const now = date || new Date();
  const pad = n => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
}
function signPhase(sign) {
  if (!sign) return 'ended';
  const state = sign.state == null ? '' : String(sign.state).trim();
  const nowMs = Date.now();
  const startDt = parseDateTime(sign.start || sign.startTime);
  const endDt = parseDateTime(sign.end || sign.endTime);
  const isPastEnd = !!(endDt && nowMs > endDt.getTime());

  if (state === '2' || isPastEnd) return 'ended';
  if (state === '0') return 'upcoming';
  if (state === '1') return 'live';
  if (sign.notStarted) return 'upcoming';
  if (sign.live) return 'live';
  if (sign.isEnded) return 'ended';
  if (startDt && nowMs < startDt.getTime()) return 'upcoming';
  return (startDt || endDt) ? 'live' : 'ended';
}
function isAbsent(sign) { return sign.status === '0'; }
function fixable(sign) { return ['2', '3', '4', '5'].indexOf(String(sign.status)) >= 0; }
function signMetaText(sign, phase, absent) {
  if (!absent) return hhmm(sign.time) ? '打卡 ' + hhmm(sign.time) : '';
  if (phase === 'upcoming') return hhmm(sign.start) ? '开始 ' + hhmm(sign.start) : '尚未开始';
  if (phase === 'live') return hhmm(sign.end) ? '进行中 · 截止 ' + hhmm(sign.end) : '进行中';
  return hhmm(sign.end) ? '截止 ' + hhmm(sign.end) : '';
}

const WEEK = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

function dateParts(v) {
  const m = /^(\d{4})-(\d{1,2})-(\d{1,2})/.exec(String(v || ''));
  if (!m) return { md: String(v || '').slice(5, 10), wd: '', tag: '' };
  const dt = new Date(+m[1], +m[2] - 1, +m[3]);
  const now = new Date();
  const t0 = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diff = Math.round((t0 - dt) / 86400000);
  return {
    md: m[2].padStart(2, '0') + '-' + m[3].padStart(2, '0'),
    wd: WEEK[dt.getDay()] || '',
    tag: diff === 0 ? '今天' : (diff === 1 ? '昨天' : ''),
  };
}

function shortTitle(t) {
  return String(t || '')
    .replace(/\d{4}-\d{1,2}-\d{1,2}(\s+\d{1,2}:\d{2})?\s*(星期|周)?[一二三四五六日天]?的?/g, '')
    .replace(/[（(]\s*教务同步\s*[）)]/g, '')
    .replace(/\s*\|\s*/g, ' · ')
    .replace(/\s{2,}/g, ' ')
    .replace(/^[·\s]+|[·\s]+$/g, '')
    .trim();
}

function hhmm(v) {
  const s = String(v || '');
  if (s.length >= 16) return s.slice(11, 16);
  const m = /(\d{1,2}):(\d{2})/.exec(s);
  return m ? m[1].padStart(2, '0') + ':' + m[2] : '';
}

function ticketLabel(s) {
  const st = s.signType || (s.type === '手势' || s.type === '手势签到' ? '2'
    : (s.type === '二维码' || s.type === '二维码签到' ? '3' : ''));
  if (st === '2') return '手势';
  if (st === '3') return '二维码';
  return '';
}

function setSignFilter(f) {
  haptic(0);
  S.signFilter = f;
  const c = S.signCache[S.courseIdx];
  if (c) paintSigns(c.signs, !!c.cached);
}

function paintSigns(signs, cached) {
  if (S.tab !== 'sign') return;
  const un = signs.filter(isAbsent).length;
  const fix = signs.filter(fixable).length;
  if (un === 0 && S.signFilter === 'absent') S.signFilter = 'all';
  if (fix === 0 && S.signFilter === 'fixable') S.signFilter = 'all';
  const keep = $view.scrollTop;

  const n = { signed: 0, late: 0, leave: 0 };
  signs.forEach(s => {
    if (s.status === '1') n.signed++;
    else if (s.status === '2') n.late++;
    else if (s.status === '3' || s.status === '4' || s.status === '5') n.leave++;
  });
  const rate = signs.length ? Math.round((n.signed / signs.length) * 100) : null;

  const pick = f => S.signFilter === f ? ' on' : '';
  const chips = [
    `<button class="chip${pick('all')}" onclick="setSignFilter('all')">全部 ${signs.length}</button>`,
    `<button class="chip ok${pick('signed')}" onclick="setSignFilter('signed')">已签 ${n.signed}</button>`,
  ];
  if (n.late) chips.push(`<button class="chip warn${pick('late')}" onclick="setSignFilter('late')">迟到 ${n.late}</button>`);
  if (n.leave) chips.push(`<button class="chip warn${pick('leave')}" onclick="setSignFilter('leave')">请假 ${n.leave}</button>`);
  chips.push(`<button class="chip ${un ? 'err' : ''}${pick('absent')}" onclick="setSignFilter('absent')">未签 ${un}</button>`);
  if (fix) chips.push(`<button class="chip${pick('fixable')}" onclick="setSignFilter('fixable')">可改签 ${fix}</button>`);

  const signHit = {
    all: () => true,
    signed: s => s.status === '1',
    late: s => s.status === '2',
    leave: s => s.status === '3' || s.status === '4' || s.status === '5',
    absent: isAbsent,
    fixable,
  };
  let list = signs.filter(signHit[S.signFilter] || signHit.all);
  if (!list.length && S.signFilter !== 'all') {
    S.signFilter = 'all';
    list = signs;
  }

  const subParts = [`共 ${signs.length} 次`];
  if (rate !== null) subParts.push(`出勤 ${rate}%`);
  if (S.signLoading) subParts.push('<span style="color:var(--brand-deep);font-weight:600">刷新中…</span>');
  else if (cached) subParts.push('缓存');

  let html = courseContextCard({
    subHtml: subParts.join(' · '),
    loading: S.signLoading,
    onRefresh: 'loadSigns(true, true)',
    bodyHtml: `<div class="chips">${chips.join('')}</div>`,
  });

  if (!signs.length) {
    html += emptyBox('暂无签到记录', '老师发起课堂签到后会显示在这里');
  } else {
    html += `<div class="hintline"><span>共显示 ${list.length} 条记录</span><span>点击行查看名单${signs.some(s => ticketLabel(s)) ? '与凭证' : ''} ›</span></div>`;
    html += `<div class="slist">`;
    list.forEach(sign => {
      const statusCls = sign.status === '1' ? 'ok'
        : (sign.status === '0' ? 'err' : (sign.status === '?' ? 'grey' : 'warn'));
      const dateInfo = dateParts(sign.date);
      const canFix = fixable(sign);
      const absent = isAbsent(sign);
      const phase = signPhase(sign);
      const isLiveAbsent = absent && phase === 'live';
      const isEndedAbsent = absent && phase === 'ended';
      const isUpcomingAbsent = absent && phase === 'upcoming';
      const meta = [sign.type, signMetaText(sign, phase, absent)].filter(Boolean).join(' · ');
      const rowCls = isLiveAbsent ? 'signlive' : (isEndedAbsent ? 'todo' : '');
      const dateCls = isLiveAbsent ? ' signlive' : (isEndedAbsent ? ' hot' : '');
      const tagCls = isUpcomingAbsent ? 'grey' : (isLiveAbsent ? 'warn' : statusCls);
      const tagTxt = isUpcomingAbsent ? '未开始' : (sign.statusText || '未知');
      const badgeHtml = isLiveAbsent
        ? '<span class="today yes">进行中</span>'
        : (dateInfo.tag ? `<span class="today${dateInfo.tag === '今天' ? ' yes' : ''}">${dateInfo.tag}</span>` : '');
      html += `<div class="sitem ${rowCls}" data-sign="${sign.i}">
        <div class="shead">
          <div class="sdate${dateCls}"><b>${esc(dateInfo.md)}</b><span>${esc(dateInfo.wd || (sign.date || '').slice(0, 4))}</span></div>
          <div class="sbody">
            <div class="n">${esc(shortTitle(sign.title) || '课堂签到')}${badgeHtml}</div>
            <div class="d">${esc(meta || '课堂签到')}</div>
          </div>
          <div class="send">
            <button class="btn sm sfix" onclick="event.stopPropagation();openChangeStatus(${sign.i})">改签</button>
            ${isLiveAbsent ? `<button class="btn sm sgo" onclick="event.stopPropagation();doSignNow(${sign.i})">签到</button>` : ''}
            ${isEndedAbsent ? `<button class="btn sm sfix" onclick="event.stopPropagation();doMakeupSign(${sign.i})">补签</button>` : ''}
            <span class="tag ${tagCls}">${esc(tagTxt)}</span>
            <i class="chev" aria-hidden="true">›</i>
          </div>
        </div>
      </div>`;
    });
    html += `</div>`;
  }
  $view.innerHTML = html;
  if (keep) $view.scrollTop = keep;
}

function renderSign() {
  if (S.courseIdx < 0) return paintPick();
  const cache = S.signCache[S.courseIdx];
  if (cache) {
    paintSigns(cache.signs, true);
    loadSigns(false);
  } else {
    loadSigns(false);
  }
}

/* ---------- 签到凭证（手势 / 二维码） ---------- */
function openTicket(i) {
  const seq = ++rosterSeq;
  openSheet(`<div class="sheet-hd">
      <div class="title" style="margin:0">签到凭证</div>
      <button class="btn sm line" onclick="closeSheet()">关闭</button>
    </div>
    <div class="empty" style="padding:36px 0"><div class="spin"></div>
      <div class="empty-t" style="font-size:14px">正在读取凭证…</div></div>`);
  api('/api/sign/ticket', { idx: S.courseIdx, sign: i, sid: signId(i) }, 40000)
    .then(r => { if (seq !== rosterSeq) return; paintTicket(r, i); })
    .catch(e => {
      if (seq !== rosterSeq) return;
      openSheet(`<div class="sheet-hd">
          <div class="title" style="margin:0">签到凭证</div>
          <button class="btn sm line" onclick="closeSheet()">关闭</button>
        </div>
        ${emptyBox('读取失败', e.message, `<button class="btn ghost" style="max-width:180px;margin:16px auto 0" onclick="openTicket(${i})">重试</button>`)}`);
    });
}

function paintTicket(r, i) {
  const span = r.start ? `${hhmm(r.start)}–${hhmm(r.end)}` : '';
  let html = `<div class="sheet-hd">
      <div style="min-width:0">
        <div class="title" style="margin:0">${esc(r.type || '')}凭证</div>
        <div class="sub" style="margin-top:3px">${esc(shortTitle(r.title) || '课堂签到')}${span ? ' · ' + esc(span) : ''}</div>
      </div>
      <button class="btn sm line" onclick="closeSheet()">关闭</button>
    </div>`;

  if (r.signType === '2') {
    if (r.gesture) {
      html += `<div class="gs-wrap">${gestureSvg(r.gesture)}</div>
        <div class="gs-seq">${esc(r.gestureText || '')}</div>
        <div class="hintbar good">按编号顺序连线：绿色实心为起点，红色实心为终点。</div>`;
    } else {
      html += emptyBox('暂无手势数据', r.note || '这次签到没有返回手势轨迹');
    }
  } else if (r.signType === '3') {
    if (r.qrMatrix) {
      html += `<div class="qr-wrap"><canvas id="qrCv"></canvas></div>
        <div class="qr-meta">
          <div><span>编号</span><b>${esc(r.qrNumber || '-')}</b></div>
          ${r.live ? `<div><span>生成于</span><b>${esc((r.qrStamp || '').slice(11) || '-')}</b></div>` : ''}
        </div>`;
      if (r.state === '0') {
        html += `<div class="hintbar">签到尚未开始，此为老师预置二维码。</div>`;
      } else if (!r.live) {
        html += `<div class="hintbar grey">签到已结束，此码仅作历史留存，扫码无效。</div>`;
      } else if (r.autoRefresh) {
        html += `<div class="hintbar">当前有效码，每 ${r.refreshSec || 20} 秒自动刷新，请尽快扫码。</div>`;
      }
      if (r.qrPayload) {
        html += `<details class="fold">
          <summary>扫码内容（原始字符串）</summary>
          <div class="qr-payload" id="qrRawTxt">${esc(r.qrPayload)}</div>
          <div style="padding:0 13px 12px">
            <button class="btn sm line" onclick="copyText(document.getElementById('qrRawTxt').textContent,'已复制扫码内容')">${IC.copy}<span>复制原始内容</span></button>
          </div>
        </details>`;
      }
    } else {
      html += emptyBox('暂无二维码', r.note || '这次签到没有二维码内容');
    }
  } else {
    html += emptyBox('普通签到', '无需出示手势或二维码凭证');
  }

  html += `<div class="row" style="margin-top:16px;gap:8px">
      <button class="btn sm line" style="flex:1" onclick="openRoster(${i})">查看名单</button>
      <button class="btn sm ghost" style="flex:1" onclick="openTicket(${i})">${r.live ? '刷新二维码' : '重新读取'}</button>
    </div>`;
  openSheet(html);

  if (r.signType === '3' && r.qrMatrix) {
    const cv = document.getElementById('qrCv');
    if (cv) drawQr(cv, r.qrMatrix, r.qrSize || r.qrMatrix.length);
  }
}

function gestureSvg(seq) {
  const pts = seq.split('').map(ch => {
    const n = parseInt(ch, 10) - 1;
    return { n, x: 45 + (n % 3) * 75, y: 45 + Math.floor(n / 3) * 75 };
  }).filter(p => p.n >= 0 && p.n < 9);

  let dots = '';
  for (let n = 0; n < 9; n++) {
    const x = 45 + (n % 3) * 75, y = 45 + Math.floor(n / 3) * 75;
    const idx = pts.findIndex(p => p.n === n);
    const walked = idx >= 0;
    const cls = idx === 0 ? 'gs-s' : (idx === pts.length - 1 ? 'gs-e' : (walked ? 'gs-m' : ''));
    dots += `<circle class="gs-dot ${cls}" cx="${x}" cy="${y}" r="${walked ? 16 : 12}"/>`;
    dots += `<text class="gs-t${walked ? '' : ' gs-tw'}" x="${x}" y="${y + 4.5}">${n + 1}</text>`;
  }
  const line = pts.length > 1
    ? `<polyline class="gs-line" points="${pts.map(p => p.x + ',' + p.y).join(' ')}"/>` : '';
  let arrows = '';
  for (let k = 0; k < pts.length - 1; k++) {
    const a = pts[k], b = pts[k + 1];
    const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy);
    if (len < 1) continue;
    const ux = dx / len, uy = dy / len;
    const mx = a.x + dx * 0.66, my = a.y + dy * 0.66, s = 6.5;
    arrows += `<polygon class="gs-ar" points="${
      (mx + ux * s).toFixed(1)},${(my + uy * s).toFixed(1)} ${
      (mx - ux * s - uy * s * 0.8).toFixed(1)},${(my - uy * s + ux * s * 0.8).toFixed(1)} ${
      (mx - ux * s + uy * s * 0.8).toFixed(1)},${(my - uy * s - ux * s * 0.8).toFixed(1)}"/>`;
  }
  return `<svg viewBox="20 20 200 200" width="228" height="228">${line}${arrows}${dots}</svg>`;
}

function drawQr(cv, m, size) {
  const quiet = 4;
  const n = size + quiet * 2;
  const scale = Math.max(2, Math.min(6, Math.floor(244 / n)));
  const px = n * scale;
  cv.width = px; cv.height = px;
  cv.style.width = px + 'px'; cv.style.height = px + 'px';
  const ctx = cv.getContext('2d');
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, px, px);
  ctx.fillStyle = '#000';
  for (let y = 0; y < size; y++) {
    const row = m[y] || [];
    for (let x = 0; x < size; x++) {
      if (row[x]) ctx.fillRect((x + quiet) * scale, (y + quiet) * scale, scale, scale);
    }
  }
}

/* ---------- 签到花名册（支持全部状态筛选 + 搜姓名/学号） ---------- */
function openRoster(i) {
  const seq = ++rosterSeq;
  rosterData = null;
  rosterSign = i;
  rosterFilter = 'all';
  rosterQuery = '';
  openSheet(`<div class="sheet-hd">
      <div class="title" style="margin:0">签到名单</div>
      <button class="btn sm line" onclick="closeSheet()">关闭</button>
    </div>
    <div class="empty" style="padding:36px 0"><div class="spin"></div>
      <div class="empty-t" style="font-size:14px">正在读取花名册…</div></div>`);
  api('/api/sign/roster', { idx: S.courseIdx, sign: i, sid: signId(i) }, 40000)
    .then(r => {
      if (seq !== rosterSeq) return;
      rosterData = r;
      paintRoster();
    })
    .catch(e => {
      if (seq !== rosterSeq) return;
      openSheet(`<div class="sheet-hd">
          <div class="title" style="margin:0">签到名单</div>
          <button class="btn sm line" onclick="closeSheet()">关闭</button>
        </div>
        ${emptyBox('读取名单失败', e.message, `<button class="btn ghost" style="max-width:180px;margin:16px auto 0" onclick="openRoster(${i})">重试</button>`)}`);
    });
}

function paintRoster() {
  const r = rosterData;
  if (!r) return;
  const st = r.stats || {};
  const sg = r.sign || {};
  const me = r.me;
  const on = f => rosterFilter === f ? ' on' : '';
  const chips = [
    `<button class="chip${on('all')}" onclick="setRosterFilter('all')">应到 ${st.total || 0}</button>`,
    `<button class="chip ok${on('signed')}" onclick="setRosterFilter('signed')">已签 ${st.signed || 0}</button>`,
  ];
  if (st.late) chips.push(`<button class="chip warn${on('late')}" onclick="setRosterFilter('late')">迟到 ${st.late}</button>`);
  if (st.leave) chips.push(`<button class="chip warn${on('leave')}" onclick="setRosterFilter('leave')">请假 ${st.leave}</button>`);
  chips.push(`<button class="chip err${on('absent')}" onclick="setRosterFilter('absent')">未签 ${st.absent || 0}</button>`);

  const cachedSigns = (S.signCache[S.courseIdx] || {}).signs || [];
  const cachedSign = rosterSign >= 0 ? (cachedSigns[rosterSign] || null) : null;
  const phase = signPhase(Object.assign({}, cachedSign || {}, sg));
  const span = sg.start ? `${hhmm(sg.start)}–${hhmm(sg.end)}` : '';
  const meCls = !me ? 'bad'
    : (me.status === '0' ? (phase === 'upcoming' ? 'warn' : 'bad') : (me.status === '1' ? 'good' : 'warn'));
  let meAction = '';
  if (me) {
    meAction = `<button class="btn sm line" style="margin-left:auto" onclick="openChangeStatus(rosterSign,'roster')">改签</button>`;
    if (isAbsent(me)) {
      if (phase === 'live') {
        meAction += `<button class="btn sm" onclick="doSignNow(rosterSign,'roster')">签到</button>`;
      } else if (phase === 'ended') {
        meAction += `<button class="btn sm line" onclick="doMakeupSign(rosterSign,'roster')">补签</button>`;
      } else {
        meAction += `<span class="tag grey">未开始</span>`;
      }
    }
  }
  const meLine = me
    ? `<div class="me-line ${meCls}">
         <span>我的状态</span><b>${esc(isAbsent(me) && phase === 'upcoming' ? '未开始' : (me.statusText || ''))}</b>
         ${me.time && !meAction ? `<span class="t">${esc(hhmm(me.time))}</span>` : ''}
         ${meAction}
       </div>`
    : `<div class="me-line bad"><span>我不在这份名单里</span></div>`;

  const tk = cachedSign ? ticketLabel(cachedSign) : '';

  openSheet(`<div class="sheet-hd">
      <div style="min-width:0">
        <div class="title" style="margin:0">签到名单</div>
        <div class="sub">${esc(sg.date || '')} · ${esc(sg.type || '')}${span ? ' · ' + esc(span) : ''}</div>
      </div>
      <div style="display:flex;gap:6px;flex:0 0 auto">
        ${tk ? `<button class="btn sm ghost" onclick="openTicket(${rosterSign})">${tk}凭证</button>` : ''}
        <button class="btn sm line" onclick="closeSheet()">关闭</button>
      </div>
    </div>
    <div class="chips" style="margin-top:4px">${chips.join('')}</div>
    ${meLine}
    <div class="sbox" style="margin-top:12px">
      ${IC.search}
      <input id="rq" type="search" autocomplete="off" placeholder="搜索同学姓名或学号"
        value="${esc(rosterQuery)}" oninput="setRosterQuery(this.value)">
      <button id="rqClr" class="s-clr" aria-label="清空搜索" ${rosterQuery ? '' : 'hidden'} onclick="clearRosterQuery()">${IC.clear}</button>
    </div>
    <div class="rlist" id="rlist"></div>`);
  paintRosterList();
}

function setRosterFilter(f) {
  haptic(0);
  rosterFilter = f;
  paintRoster();
}

function setRosterQuery(v) {
  rosterQuery = v || '';
  const clr = document.getElementById('rqClr');
  if (clr) clr.hidden = !rosterQuery;
  paintRosterList();
}

function clearRosterQuery() {
  rosterQuery = '';
  const inp = document.getElementById('rq');
  if (inp) { inp.value = ''; inp.focus(); }
  setRosterQuery('');
}

function paintRosterList() {
  const box = document.getElementById('rlist');
  if (!box || !rosterData) return;
  const all = rosterData.students || [];
  const hitMap = {
    all: () => true,
    signed: x => x.status === '1',
    late: x => x.status === '2',
    leave: x => ['3', '4', '5'].indexOf(String(x.status)) >= 0,
    absent: x => x.status === '0',
  };
  const kw = rosterQuery.trim().toLowerCase();
  const arr = all.filter(x => {
    if (!(hitMap[rosterFilter] || hitMap.all)(x)) return false;
    if (!kw) return true;
    return (String(x.name || '') + ' ' + String(x.no || '')).toLowerCase().indexOf(kw) >= 0;
  });
  if (!arr.length) {
    box.innerHTML = `<div class="empty" style="padding:30px 16px">${
      kw ? '没有匹配的同学' : (rosterFilter === 'absent' ? '全班都已签到' : '该分类下暂无记录')}</div>`;
    return;
  }
  box.innerHTML = arr.map(x => {
    const cls = x.status === '1' ? 'ok' : (x.status === '0' ? 'err' : 'warn');
    const t = hhmm(x.time);
    return `<div class="ritem${x.me ? ' me' : ''}">
      <div class="ravatar">${esc((x.name || '?').slice(-2))}</div>
      <div style="min-width:0;flex:1">
        <div class="rn">${esc(x.name || '未知')}${x.me ? ' <span class="metag">我</span>' : ''}</div>
        <div class="rd">${esc(x.no || '')}${t ? ' · ' + esc(t) : ''}</div>
      </div>
      <span class="tag ${cls}">${esc(x.statusText || '未知')}</span>
    </div>`;
  }).join('');
}

/* ---------- 改签 & 补签（带长耗时加载态反馈） ---------- */
const SIGN_STATUS_OPTS = [['1', '已签到'], ['2', '迟到'], ['3', '请假'], ['4', '病假'], ['5', '事假']];
const SIGN_STATUS_NAME = { '0': '未签到', '1': '已签到', '2': '迟到', '3': '请假', '4': '病假', '5': '事假' };
let changeFrom = 'list';

function signAt(i) {
  const arr = (S.signCache[S.courseIdx] || {}).signs || [];
  return arr[i] || {};
}

function openChangeStatus(i, from) {
  const s = signAt(i);
  if (!s.sid && s.status === undefined) { toast('这条签到已不在列表里，请刷新'); return; }
  changeFrom = from || 'list';
  const d = dateParts(s.date);
  const head = [d.md + (d.wd ? ' ' + d.wd : ''), shortTitle(s.title) || '课堂签到']
    .filter(Boolean).join(' · ');
  const cur = String(s.status || '');
  openSheet(`<div class="sheet-hd">
      <div style="min-width:0">
        <div class="title" style="margin:0">修改签到状态</div>
        <div class="sub">${esc(head)}</div>
      </div>
      <button class="btn sm line" onclick="backFromChange()">关闭</button>
    </div>
    <div class="me-line ${cur === '1' ? 'good' : 'warn'}" style="margin-top:4px">
      <span>当前状态</span><b>${esc(s.statusText || SIGN_STATUS_NAME[cur] || '未知')}</b>
      ${s.time ? `<span class="t">${esc(hhmm(s.time))}</span>` : ''}
    </div>
    <div class="statopts">
      ${SIGN_STATUS_OPTS.map(([v, t]) => v === cur
        ? `<button class="statopt on" disabled><span>${t}</span><i>当前</i></button>`
        : `<button class="statopt" onclick="doChangeStatus(${i},'${v}')"><span>${t}</span><i>›</i></button>`
      ).join('')}
      <button class="statopt" onclick="toggleCustomStat()"><span>自定义状态…</span><i>›</i></button>
    </div>
    <div id="customStatRow" style="display:none;margin-top:10px;align-items:center;gap:8px">
      <input id="customStatInput" class="ninput" type="number" inputmode="numeric" min="0" max="99" placeholder="状态码" style="width:96px" aria-label="自定义签到状态码">
      <button class="btn sm" onclick="doCustomStatus(${i})">提交自定义</button>
    </div>
    <div class="muted" style="margin-top:10px">自定义可填平台状态码：0 未签到、1 已签到、2 迟到、3 请假、4 病假、5 事假；其它 0~99 数字原样提交。</div>
    <div class="muted" style="margin-top:12px">仅修改本人这条考勤记录，提交后立即生效。</div>`);
}

function toggleCustomStat() {
  const row = document.getElementById('customStatRow');
  if (!row) return;
  const open = row.style.display !== 'flex';
  row.style.display = open ? 'flex' : 'none';
  if (open) {
    const inp = document.getElementById('customStatInput');
    if (inp) inp.focus();
  }
}

function doCustomStatus(i) {
  const inp = document.getElementById('customStatInput');
  const v = ((inp && inp.value) || '').trim();
  if (!/^\d{1,2}$/.test(v)) { toast('请输入 0~99 的数字状态码'); return; }
  doChangeStatus(i, v);
}

function backFromChange() {
  if (changeFrom === 'roster' && rosterSign >= 0 && rosterData) paintRoster();
  else closeSheet();
}

async function doChangeStatus(i, st) {
  if (S.statusBusy) return;
  S.statusBusy = 1;
  const reqIdx = S.courseIdx;
  const reqSid = signId(i);
  const label = SIGN_STATUS_NAME[st] || ('状态 ' + st);
  showBusySheet('正在提交改签…', `正在将状态修改为「${label}」，请勿关闭页面`);
  try {
    const r = await api('/api/sign/status', {
      idx: reqIdx, sign: i, sid: reqSid, status: st,
    }, 40000);
    const arr = (S.signCache[reqIdx] || {}).signs || [];
    const hit = findSignInCache(reqIdx, reqSid, i);
    if (r.ok && hit) {
      hit.status = st;
      hit.statusText = label;
      if (S.tab === 'sign' && S.courseIdx === reqIdx) paintSigns(arr, true);
    }
    sheetBusyLock = false;
    toast(r.ok ? '已修改为「' + label + '」' : (r.msg || '改签失败'));
    if (changeFrom === 'roster' && rosterSign === i && S.courseIdx === reqIdx) openRoster(i);
    else closeSheet();
  } catch (e) {
    sheetBusyLock = false;
    toast(e.message);
    closeSheet();
  } finally {
    S.statusBusy = 0;
  }
}

async function submitSignOne(courseIdx, signIdx, targetSid, signName, allowMakeup, from) {
  if (S.statusBusy) return;
  S.statusBusy = 1;
  showBusySheet(
    allowMakeup ? '正在执行补签…' : '正在提交签到…',
    allowMakeup
      ? `正在为「${signName}」创建签到记录并恢复时间窗，最多可能需要 1 分钟`
      : `正在为「${signName}」提交签到，请稍候…`
  );
  try {
    const resp = await api('/api/sign/one', {
      idx: courseIdx, sign: signIdx, sid: targetSid, allowMakeup: !!allowMakeup,
    }, allowMakeup ? 90000 : 45000);
    const cachedSigns = (S.signCache[courseIdx] || {}).signs || [];
    const targetSign = findSignInCache(courseIdx, targetSid, signIdx);
    if (resp.ok && targetSign) {
      targetSign.status = '1';
      targetSign.statusText = '已签到';
      targetSign.time = targetSign.time || localTimestamp();
      if (S.tab === 'sign' && S.courseIdx === courseIdx) paintSigns(cachedSigns, true);
    }
    sheetBusyLock = false;
    const actionLabel = allowMakeup ? '补签' : '签到';
    toast(resp.msg || (resp.ok ? actionLabel + '成功' : actionLabel + '失败'));
    if (resp.ok && from === 'roster' && S.courseIdx === courseIdx) openRoster(signIdx);
    else closeSheet();
  } catch (err) {
    sheetBusyLock = false;
    if (!allowMakeup && err && err.data && err.data.needMakeup) {
      const cachedSigns = (S.signCache[courseIdx] || {}).signs || [];
      const targetSign = findSignInCache(courseIdx, targetSid, signIdx);
      if (targetSign) {
        Object.assign(targetSign, { state: '2', live: false, isEnded: true, phase: 'ended' });
        if (S.tab === 'sign' && S.courseIdx === courseIdx) paintSigns(cachedSigns, true);
      }
      S.statusBusy = 0;
      doMakeupSign(signIdx, from, '这次签到刚刚已截止，是否改为补签？');
      return;
    }
    closeSheet();
    toast(err.message);
  } finally {
    S.statusBusy = 0;
  }
}

function doSignNow(signIdx, from) {
  if (S.statusBusy) return;
  const courseIdx = S.courseIdx;
  const targetSid = signId(signIdx);
  const sign = findSignInCache(courseIdx, targetSid, signIdx) || {};
  const phase = signPhase(sign);
  if (phase === 'upcoming') {
    toast('这次签到尚未开始，到点直接签到即可');
    return;
  }
  if (phase === 'ended') {
    doMakeupSign(signIdx, from);
    return;
  }
  haptic(1);
  submitSignOne(courseIdx, signIdx, targetSid, shortTitle(sign.title) || '课堂签到', false, from);
}

function doMakeupSign(signIdx, from, leadLine) {
  if (S.statusBusy) return;
  const courseIdx = S.courseIdx;
  const targetSid = signId(signIdx);
  const sign = findSignInCache(courseIdx, targetSid, signIdx) || {};
  const signName = shortTitle(sign.title) || '课堂签到';
  confirmBox('补签确认', [
    leadLine || `将为「${signName}」补一条签到记录。`,
    '后台会临时延后这次签到的截止时间，补签完成后立即恢复原时间。',
    '这一分钟内同班同学也可签到，确认后继续。',
  ], '确认补签', () => submitSignOne(courseIdx, signIdx, targetSid, signName, true, from));
}

/* ---------- 作业与测验统一模块（study Tab） ---------- */
const EXAM_STATE = {
  0: ['未提交', 'err'],
  1: ['待批改', 'warn'],
  2: ['已批改', 'ok'],
};
const TEST_STATE = {
  0: ['未作答', 'err'],
  1: ['待批阅', 'warn'],
  2: ['已作答', 'ok'],
};

function examCatLabel(cat) {
  cat = String(cat || '1');
  return cat === '2' ? '考试' : (cat === '3' ? '测验' : '作业');
}
function examTypeLabel(t) {
  t = String(t || '');
  if (t === '1') return '单选题';
  if (t === '2') return '多选题';
  if (t === '3') return '判断题';
  if (t === '4' || t === '5') return '填空题';
  if (t === '6') return '计算题';
  if (t === '7') return '匹配题';
  return '题目';
}
function examById(id) {
  const c = S.examCache[S.courseIdx] || {};
  return (c.exams || []).find(x => x.id === id) || null;
}
function testById(id) {
  const c = S.testCache[S.courseIdx] || {};
  return (c.tests || []).find(x => x.id === id) || null;
}

function setStudySub(sub) {
  if (S.studySub === sub) return;
  haptic(0);
  S.studySub = sub;
  renderStudy();
}

function renderStudy() {
  if (S.tab !== 'study') return;
  if (S.courseIdx < 0) return paintPick();
  if (S.studySub === 'test') {
    const hit = S.testCache[S.courseIdx];
    if (hit) paintTests(hit.tests, true);
    loadTests(false);
  } else {
    const hit = S.examCache[S.courseIdx];
    if (hit) paintExams(hit.exams, true);
    loadExams(false);
  }
}

function studySwitcherHtml() {
  const exHit = S.examCache[S.courseIdx];
  const tsHit = S.testCache[S.courseIdx];
  const exCnt = exHit && exHit.exams ? `<span class="seg-cnt">${exHit.exams.length}</span>` : '';
  const tsCnt = tsHit && tsHit.tests ? `<span class="seg-cnt">${tsHit.tests.length}</span>` : '';
  return `<div class="seg" style="margin:12px 0 0">
    <button class="${S.studySub === 'exam' ? 'on' : ''}" onclick="setStudySub('exam')">作业与考试${exCnt}</button>
    <button class="${S.studySub === 'test' ? 'on' : ''}" onclick="setStudySub('test')">课前测验${tsCnt}</button>
  </div>`;
}

async function loadExams(force) {
  const idx = S.courseIdx;
  if (idx < 0) return;
  const hit = S.examCache[idx];
  const hasCache = !!(hit && hit.exams);
  if (!force && hasCache && Date.now() - hit.ts < 30000) {
    paintExams(hit.exams, true);
    return;
  }
  if (!hasCache) loading(force ? '正在刷新作业…' : '正在读取作业与考试…');
  else if (force) { S.examLoading = true; paintExams(hit.exams, true); }
  try {
    const r = await api('/api/exam/list?idx=' + idx, undefined, 40000);
    S.examLoading = false;
    if (S.courseIdx !== idx || S.tab !== 'study' || S.studySub !== 'exam') return;
    S.examCache[idx] = { exams: r.exams || [], ts: Date.now() };
    paintExams(r.exams || [], false);
  } catch (e) {
    S.examLoading = false;
    if (S.courseIdx !== idx || S.tab !== 'study' || S.studySub !== 'exam') return;
    if (hasCache) { paintExams(hit.exams, true); toast(e.message); return; }
    $view.innerHTML = courseContextCard({
      subHtml: '作业与考试',
      onRefresh: 'loadExams(true)',
      bodyHtml: studySwitcherHtml(),
    }) + emptyBox('读取作业失败', e.message,
      `<button class="btn ghost" style="max-width:180px;margin:16px auto 0" onclick="loadExams(true)">重试</button>`);
  }
}

function paintExams(exams) {
  if (S.tab !== 'study' || S.studySub !== 'exam') return;
  const keep = $view.scrollTop;
  const cnt = { 0: 0, 1: 0, 2: 0 };
  exams.forEach(e => { cnt[e.state] = (cnt[e.state] || 0) + 1; });

  const filterHtml = `<div class="chips">
    <button class="chip${S.examFilter === 'all' ? ' on' : ''}" onclick="setExamFilter('all')">全部 ${exams.length}</button>
    <button class="chip ok${S.examFilter === '2' ? ' on' : ''}" onclick="setExamFilter('2')">已批改 ${cnt[2]}</button>
    <button class="chip warn${S.examFilter === '1' ? ' on' : ''}" onclick="setExamFilter('1')">待批改 ${cnt[1]}</button>
    <button class="chip ${cnt[0] ? 'err' : ''}${S.examFilter === '0' ? ' on' : ''}" onclick="setExamFilter('0')">未提交 ${cnt[0]}</button>
  </div>`;

  let html = courseContextCard({
    subHtml: `共 ${exams.length} 份作业与考试${S.examLoading ? ' · <span style="color:var(--brand-deep);font-weight:600">刷新中…</span>' : ''}`,
    loading: S.examLoading,
    onRefresh: 'loadExams(true)',
    bodyHtml: studySwitcherHtml() + filterHtml,
  });

  let list = exams.filter(e => S.examFilter === 'all' || String(e.state) === S.examFilter);
  if (!list.length && S.examFilter !== 'all' && exams.length) {
    S.examFilter = 'all';
    list = exams.slice();
  }
  list.sort((a, b) => (a.state - b.state) || String(a.endTime).localeCompare(String(b.endTime)));

  if (!exams.length) {
    html += emptyBox('暂无作业或考试', '这门课目前还没有发布的作业与考试');
  } else {
    html += `<div class="hintline"><span>共显示 ${list.length} 份</span><span>点击查看题目与答案 ›</span></div><div class="slist">`;
    list.forEach(e => {
      const st = EXAM_STATE[e.state] || EXAM_STATE[0];
      const meta = [e.type, e.endTime ? '截止 ' + String(e.endTime).slice(5, 16) : ''].filter(Boolean).join(' · ');
      const sc = (e.state === 2 && e.score && e.score !== '-')
        ? (String(parseFloat(e.score)) + (e.totalScore ? ' / ' + e.totalScore : '') + ' 分') : '';
      html += `<div class="sitem${e.state === 0 ? ' todo' : ''}" onclick="openExamRow('${esc(e.id)}')">
        <div class="shead">
          <div class="sbody">
            <div class="n">${esc(e.title)}</div>
            <div class="d">${esc(meta)}${sc ? ` · <span class="score-inline">${esc(sc)}</span>` : ''}</div>
          </div>
          <div class="send">
            <span class="tag ${st[1]}">${st[0]}</span>
            <i class="chev" aria-hidden="true">›</i>
          </div>
        </div>
      </div>`;
    });
    html += `</div>`;
  }
  $view.innerHTML = html;
  if (keep) $view.scrollTop = keep;
}

function setExamFilter(f) {
  haptic(0);
  S.examFilter = f;
  const hit = S.examCache[S.courseIdx];
  if (hit && hit.exams) paintExams(hit.exams);
}

function openExamRow(id) {
  const e = examById(id);
  if (!e) { toast('这条作业已不在列表里，请刷新'); return; }
  openExamDetail(e, 'exam');
}

async function loadTests(force) {
  const idx = S.courseIdx;
  if (idx < 0) return;
  const hit = S.testCache[idx];
  const hasCache = !!(hit && hit.tests);
  if (!force && hasCache && Date.now() - hit.ts < 30000) {
    paintTests(hit.tests, true);
    return;
  }
  if (!hasCache) loading(force ? '正在刷新课前测验…' : '正在读取课前测验…');
  else if (force) { S.testLoading = true; paintTests(hit.tests, true); }
  try {
    const r = await api('/api/test/list?idx=' + idx, undefined, 60000);
    S.testLoading = false;
    if (S.courseIdx !== idx || S.tab !== 'study' || S.studySub !== 'test') return;
    S.testCache[idx] = { tests: r.tests || [], ts: Date.now(), note: r.note || '' };
    paintTests(r.tests || [], false, r.note || '');
  } catch (e) {
    S.testLoading = false;
    if (S.courseIdx !== idx || S.tab !== 'study' || S.studySub !== 'test') return;
    if (hasCache) { paintTests(hit.tests, true); toast(e.message); return; }
    $view.innerHTML = courseContextCard({
      subHtml: '课前测验',
      onRefresh: 'loadTests(true)',
      bodyHtml: studySwitcherHtml(),
    }) + emptyBox('读取测验失败', e.message,
      `<button class="btn ghost" style="max-width:180px;margin:16px auto 0" onclick="loadTests(true)">重试</button>`);
  }
}

function paintTests(tests, cached, note) {
  if (S.tab !== 'study' || S.studySub !== 'test') return;
  const keep = $view.scrollTop;
  const cnt = { 0: 0, 1: 0, 2: 0 };
  tests.forEach(e => { cnt[e.state] = (cnt[e.state] || 0) + 1; });
  const hitNote = note || ((S.testCache[S.courseIdx] || {}).note || '');

  const filterHtml = `<div class="chips">
    <button class="chip${S.testFilter === 'all' ? ' on' : ''}" onclick="setTestFilter('all')">全部 ${tests.length}</button>
    <button class="chip ok${S.testFilter === 'done' ? ' on' : ''}" onclick="setTestFilter('done')">已作答 ${cnt[1] + cnt[2]}</button>
    <button class="chip ${cnt[0] ? 'err' : ''}${S.testFilter === 'todo' ? ' on' : ''}" onclick="setTestFilter('todo')">未作答 ${cnt[0]}</button>
  </div>`;

  let html = courseContextCard({
    subHtml: `共 ${tests.length} 次课前测验${S.testLoading ? ' · <span style="color:var(--brand-deep);font-weight:600">刷新中…</span>' : ''}`,
    loading: S.testLoading,
    onRefresh: 'loadTests(true)',
    bodyHtml: studySwitcherHtml() + filterHtml,
  });

  let list = tests.filter(e => S.testFilter === 'all'
    || (S.testFilter === 'todo' ? e.state === 0 : e.state !== 0));
  if (!list.length && S.testFilter !== 'all' && tests.length) {
    S.testFilter = 'all';
    list = tests.slice();
  }

  if (!tests.length) {
    html += emptyBox('暂无课前测验', hitNote || '这门课目前还没有发布课前测验');
  } else {
    html += `<div class="hintline"><span>共显示 ${list.length} 次</span><span>点击查看题目与答案 ›</span></div><div class="slist">`;
    list.forEach(e => {
      const st = (e.state === 0 && e.windowOpen) ? ['作答中', 'warn'] : (TEST_STATE[e.state] || TEST_STATE[0]);
      const meta = [
        e.startTime ? '测验 ' + String(e.startTime).slice(5, 16) : '',
        e.totalScore ? '满分 ' + e.totalScore : '',
      ].filter(Boolean).join(' · ');
      const sc = (e.state !== 0 && e.score && e.score !== '-')
        ? (String(parseFloat(e.score)) + ' 分') : '';
      html += `<div class="sitem${e.state === 0 ? ' todo' : ''}" onclick="openTestRow('${esc(e.id)}')">
        <div class="shead">
          <div class="sbody">
            <div class="n">${esc(e.title)}</div>
            <div class="d">${esc(meta)}${sc ? ` · <span class="score-inline">${esc(sc)}</span>` : ''}</div>
          </div>
          <div class="send">
            <span class="tag ${st[1]}">${st[0]}</span>
            <i class="chev" aria-hidden="true">›</i>
          </div>
        </div>
      </div>`;
    });
    html += `</div>`;
  }
  $view.innerHTML = html;
  if (keep) $view.scrollTop = keep;
}

function setTestFilter(f) {
  haptic(0);
  S.testFilter = f;
  const hit = S.testCache[S.courseIdx];
  if (hit && hit.tests) paintTests(hit.tests);
}

function openTestRow(id) {
  const t = testById(id);
  if (!t) { toast('这次测验已不在列表里，请刷新'); return; }
  openExamDetail(t, 'test');
}

/* ---------- 作业/测验详情弹层 ---------- */
function examSanitize(html) {
  return String(html == null ? '' : html)
    .replace(/<\s*script[^>]*>[\s\S]*?<\s*\/\s*script\s*>/gi, '')
    .replace(/\son\w+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi, '')
    .replace(/javascript:/gi, '');
}

function examLetters(raw) {
  const s = String(raw == null ? '' : raw).trim();
  if (!s) return [];
  return s.split(/[,;，；\s]+/).filter(Boolean).map(p => {
    if (/^\d+$/.test(p)) {
      const n = parseInt(p, 10);
      return n >= 0 && n < 26 ? String.fromCharCode(65 + n) : p;
    }
    return p.toUpperCase();
  });
}

function examJudgeTxt(raw) {
  const s = String(raw == null ? '' : raw).trim();
  if (s === '1') return '正确';
  if (s === '0') return '错误';
  return s;
}

function examHtmlBlock(raw) {
  const s = String(raw == null ? '' : raw).trim();
  if (!s) return '';
  if (s.charAt(0) === '[') {
    try {
      const arr = JSON.parse(s);
      if (Array.isArray(arr)) return arr.map(x => examHtmlBlock(String(x == null ? '' : x))).join('');
    } catch (e) { /* 非 JSON */ }
  }
  if (/<[a-z!/]/i.test(s)) return `<div class="qhtml">${examSanitize(s)}</div>`;
  return `<div class="qhtml pre">${esc(s)}</div>`;
}

function openExamDetail(e, kind) {
  if (!e || !e.id) return;
  kind = kind === 'test' ? 'test' : 'exam';
  examCur = {
    id: e.id, title: e.title || '',
    categoryId: kind === 'test' ? '3' : (e.categoryId || '1'), kind,
    teachId: kind === 'test' ? (e.teachId || '') : '',
    activityId: kind === 'test' ? (e.activityId || '') : '',
  };
  examDetailData = null;
  examOnlyWrong = false;
  const seq = ++examSeq;
  const word = kind === 'test' ? '测验' : '作业';
  openSheet(`<div class="sheet-hd">
      <div style="min-width:0">
        <div class="title" style="margin:0">${esc(e.title || word)}</div>
        <div class="sub">${esc(kind === 'test' ? '课前测验' : examCatLabel(e.categoryId))}${e.endTime ? ' · 截止 ' + esc(e.endTime) : ''}</div>
      </div>
      <button class="btn sm line" onclick="closeSheet()">关闭</button>
    </div>
    <div class="empty" style="padding:36px 0"><div class="spin"></div>
      <div class="empty-t" style="font-size:14px">正在读取题目…</div></div>`);
  api(kind === 'test' ? '/api/test/detail' : '/api/exam/detail', { idx: S.courseIdx, id: e.id }, 40000)
    .then(r => { if (seq !== examSeq) return; examDetailData = r; paintExamDetail(r); })
    .catch(err => {
      if (seq !== examSeq) return;
      const retry = kind === 'test'
        ? `openExamDetail(testById('${esc(e.id)}'), 'test')`
        : `openExamDetail(examById('${esc(e.id)}'), 'exam')`;
      openSheet(`<div class="sheet-hd">
          <div class="title" style="margin:0">${esc(e.title || word)}</div>
          <button class="btn sm line" onclick="closeSheet()">关闭</button>
        </div>
        ${emptyBox('读取题目失败', err.message, `<button class="btn ghost" style="max-width:180px;margin:16px auto 0" onclick="${retry}">重试</button>`)}`);
    });
}

function toggleExamWrongOnly(v) {
  haptic(0);
  examOnlyWrong = !!v;
  if (examDetailData) paintExamDetail(examDetailData);
}

function paintExamDetail(r) {
  const e = r.exam || {};
  const kind = (examCur || {}).kind === 'test' ? 'test' : 'exam';
  const word = kind === 'test' ? '测验' : '作业';
  const qs = r.questions || [];
  const st = typeof e.state === 'number' ? e.state : 0;
  const sc = String(e.score || '');
  const hasScore = sc && sc !== '-';
  const stTxt = kind === 'test'
    ? (st === 2 ? '已作答' : (st === 1 ? '待批阅' : '未作答'))
    : (st === 2 ? '已批改' : (st === 1 ? '待批改' : '未提交'));
  const stCls = st === 2 ? 'ok' : (st === 1 ? 'warn' : 'err');

  let html = `<div class="sheet-hd">
      <div style="min-width:0">
        <div class="title" style="margin:0">${esc(e.title || (examCur || {}).title || word)}</div>
        <div class="sub" style="margin-top:4px;display:flex;align-items:center;gap:6px;flex-wrap:wrap">
          <span class="tag ${stCls}">${stTxt}</span>
          <span>${esc(kind === 'test' ? '课前测验' : examCatLabel((examCur || {}).categoryId))}</span>
          ${hasScore ? `<span class="score-inline">${esc(sc)}${e.totalScore ? ' / ' + esc(e.totalScore) : ''} 分</span>` : ''}
        </div>
      </div>
      <button class="btn sm line" onclick="closeSheet()">关闭</button>
    </div>`;

  const meta = [];
  if (kind === 'test' && e.startTime) meta.push('开始 ' + e.startTime);
  if (e.endTime) meta.push('截止 ' + e.endTime);
  if (e.submitTime) meta.push('提交于 ' + e.submitTime);
  if (e.examTime) meta.push('用时 ' + e.examTime + ' 秒');
  if (kind === 'test' && e.frequency) meta.push('可答 ' + e.frequency + ' 次 · 已答 ' + (Number(e.submitCnt) || 0) + ' 次');
  if (meta.length) html += `<div class="muted" style="margin-top:2px">${esc(meta.join(' · '))}</div>`;

  if (r.warn) html += `<div class="warnbox">${esc(r.warn)}</div>`;
  if (kind === 'test' && st === 0) {
    if (!e.canSubmit) {
      html += `<div class="warnbox">这次测验已无剩余作答次数，无法继续提交。</div>`;
    } else if (!e.windowOpen) {
      html += `<div class="notebox">已过作答时间。提交时会先临时重新开放时间窗再作答，提交完自动关闭；若平台拒绝则无法作答。</div>`;
    }
  } else if (kind === 'test' && st !== 0 && e.canSubmit) {
    html += `<div class="notebox">${e.windowOpen
      ? '已作答过。重新提交会新增一条记录并展示最新成绩，旧记录保留在历史中。'
      : '已作答过。重新提交会临时开放时间窗再答一次，平台新增一条记录并展示最新成绩，旧记录保留在历史中。'}</div>`;
  }

  let foot = '';
  if (kind === 'test') {
    if (e.canSubmit && qs.length) {
      foot = `<div class="sheet-foot">
        <button class="btn" onclick="doExamSubmit()">${st === 0 ? '自动作答并提交' : '重新作答并提交'}</button>
      </div>`;
    }
  } else if ((st === 0 || st === 1) && qs.length) {
    foot = `<div class="sheet-foot">
      <button class="btn" onclick="doExamSubmit()">${st === 1 ? '重新作答并提交' : '自动作答并提交'}</button>
    </div>`;
  }

  if (!qs.length) {
    html += emptyBox('暂无题目内容', r.warn ? '平台没有返回这次' + word + '的题目' : (kind === 'test' ? '平台没有返回这次测验的题目' : '可能是附件或材料提交类作业'));
  } else {
    const okCnt = qs.filter(q => q.isRight === true).length;
    const errCnt = qs.filter(q => q.isRight === false).length;
    const showQs = examOnlyWrong && errCnt ? qs.filter(q => q.isRight === false) : qs;
    html += `<div class="qbar">
      <div class="sub">共 <b>${qs.length}</b> 题${okCnt || errCnt ? ` · 答对 <b style="color:var(--ok)">${okCnt}</b> · 答错 <b style="color:var(--err)">${errCnt}</b>` : ''}</div>
      ${errCnt ? `<div style="display:flex;gap:6px">
        <button class="chip${!examOnlyWrong ? ' on' : ''}" onclick="toggleExamWrongOnly(false)">全部</button>
        <button class="chip err${examOnlyWrong ? ' on' : ''}" onclick="toggleExamWrongOnly(true)">仅看错题 ${errCnt}</button>
      </div>` : ''}
    </div>`;

    showQs.forEach(q => {
      const t = String(q.typeId || '');
      const isChoice = t === '1' || t === '2';
      const isJudge = t === '3';
      const rightSet = isChoice ? examLetters(q.answer) : [];
      const mineSet = isChoice ? examLetters(q.recordAnswer) : [];
      html += `<div class="qcard">
        <div class="qhd"><span class="qno">第 ${q.no} 题</span><span class="qtype">${examTypeLabel(t)}</span>`;
      if (q.isRight === true) html += `<span class="qright ok">✓ 答对</span>`;
      else if (q.isRight === false) html += `<span class="qright err">✕ 答错</span>`;
      html += `</div><div class="qhtml">${examSanitize(q.title)}</div>`;

      if (q.options && q.options.length) {
        q.options.forEach(o => {
          const isR = rightSet.indexOf(o.label) >= 0;
          const isW = mineSet.indexOf(o.label) >= 0 && !isR;
          let cls = 'qopt';
          if (isR) cls += ' right';
          if (isW) cls += ' wrong';
          html += `<div class="${cls}">
            <b>${esc(o.label)}</b>
            <div class="qhtml" style="flex:1;min-width:0">${examSanitize(o.text)}</div>
            ${isR ? '<span class="qopt-mark" aria-label="正确答案">✓</span>' : (isW ? '<span class="qopt-mark" aria-label="错选">✕</span>' : '')}
          </div>`;
        });
      }

      if (isJudge) {
        if (q.recordAnswer) html += `<div class="qrow ${q.isRight === false ? 'wrong' : ''}"><span class="qlbl">我的作答</span><div class="qhtml">${esc(examJudgeTxt(q.recordAnswer))}</div></div>`;
        if (q.answer) html += `<div class="qrow ans"><span class="qlbl">正确答案</span><div class="qhtml">${esc(examJudgeTxt(q.answer))}</div></div>`;
      } else if (isChoice) {
        if (mineSet.length) html += `<div class="qrow ${q.isRight === false ? 'wrong' : ''}"><span class="qlbl">我的作答</span><div class="qhtml">${esc(mineSet.join(' '))}</div></div>`;
        if (rightSet.length) html += `<div class="qrow ans"><span class="qlbl">正确答案</span><div class="qhtml">${esc(rightSet.join(' '))}</div></div>`;
      } else if (t === '7') {
        const pickTxt = raw => {
          const parts = String(raw == null ? '' : raw).split(',').filter(x => x !== '');
          return parts.map(p => {
            const o = (q.options || []).find(x => x.sort === p) || (q.options || [])[parseInt(p, 10)];
            if (!o) return p;
            const tx = String(o.text || '').replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim();
            return tx ? `${o.label}. ${tx}` : o.label;
          }).join('；');
        };
        const mine = pickTxt(q.recordAnswer);
        const right = pickTxt(q.answer);
        if (mine) html += `<div class="qrow ${q.isRight === false ? 'wrong' : ''}"><span class="qlbl">我的作答</span><div class="qhtml">${esc(mine)}</div></div>`;
        if (right) html += `<div class="qrow ans"><span class="qlbl">正确答案</span><div class="qhtml">${esc(right)}</div></div>`;
      } else {
        if (q.recordAnswer) html += `<div class="qrow"><span class="qlbl">我的作答</span>${examHtmlBlock(q.recordAnswer)}</div>`;
        if (q.answer) html += `<div class="qrow ans"><span class="qlbl">正确答案</span>${examHtmlBlock(q.answer)}</div>`;
      }
      html += `</div>`;
    });
  }
  openSheet(html + foot);
}

function doExamSubmit() {
  if (!examCur || S.examBusy) return;
  const cur = examCur;
  const kind = cur.kind === 'test' ? 'test' : 'exam';
  const isRedo = kind === 'exam' && (examById(cur.id) || {}).state === 1;
  const tRow = kind === 'test' ? (testById(cur.id) || {}) : {};
  const isRedoTest = kind === 'test' && Number(tRow.state) !== 0;
  const needOpen = kind === 'test' && tRow.windowOpen === false;
  const lines = kind === 'test'
    ? [`将${isRedoTest ? '重新作答并提交' : '自动作答并提交'}「${cur.title}」。`,
       ...(needOpen ? ['已过作答时间：会先临时重新开放时间窗，提交完自动关闭。'] : []),
       isRedoTest
         ? '已作答过：平台会新增一条作答记录并显示最新成绩，旧记录保留在历史里。'
         : '提交后无法撤回，成绩以平台判分为准。']
    : [
      isRedo ? `将重新作答并提交「${cur.title}」，之前的作答记录会被覆盖。` : `将自动作答并提交「${cur.title}」。`,
      '提交后无法撤回，成绩以平台判分为准。',
    ];
  confirmBox(kind === 'test' ? (isRedoTest ? '重新提交测验' : '提交测验确认') : (isRedo ? '重新提交确认' : '提交作业确认'), lines, '确认提交', async () => {
    S.examBusy = 1;
    showBusySheet('正在自动作答并提交…', `正在处理「${cur.title}」，题量较多时可能需要几十秒，请保持页面开启`);
    try {
      const r = kind === 'test'
        ? await api('/api/test/submit', {
            idx: S.courseIdx, id: cur.id, title: cur.title,
            teachId: cur.teachId || tRow.teachId || '',
            activityId: cur.activityId || tRow.activityId || '',
          }, 180000)
        : await api('/api/exam/submit', {
            idx: S.courseIdx, id: cur.id, categoryId: cur.categoryId, title: cur.title,
          }, 240000);
      sheetBusyLock = false;
      toast(r.msg || '提交成功');
      if (kind === 'test') {
        delete S.testCache[S.courseIdx];
        if (S.tab === 'study' && S.studySub === 'test') loadTests(true);
      } else {
        delete S.examCache[S.courseIdx];
        if (S.tab === 'study' && S.studySub === 'exam') loadExams(true);
      }
      openExamDetail(cur, kind);
    } catch (e) {
      sheetBusyLock = false;
      closeSheet();
      toast(e.message);
    } finally {
      S.examBusy = 0;
    }
  });
}

/* ---------- 刷课模块 ---------- */
const SCOPE_OPTS = [
  { v: 1, name: '全部任务', desc: '进度 + 讨论 + 可选答题', ic: IC.layers },
  { v: 2, name: '仅进度', desc: '视频与文档课件', ic: IC.play },
  { v: 3, name: '仅讨论', desc: '主题讨论自动回复', ic: IC.chat },
  { v: 4, name: '仅答题', desc: '小测 / 作业 / 考试', ic: IC.exam },
  { v: 5, name: '课后评价 + 自我总结', desc: '批量补填五星好评与课堂总结', ic: IC.star },
];
const SCOPE_NAME = { 1: '全部', 2: '仅进度', 3: '仅讨论', 4: '仅答题', 5: '评价 + 总结' };

function toggleAutoExam() {
  haptic(0);
  S.autoExam = S.autoExam ? 0 : 1;
  try { localStorage.setItem('autoExam', String(S.autoExam)); } catch (e) { /* 忽略 */ }
  renderSpeed();
}

function toggleCustomMin() {
  haptic(0);
  S.customMinOn = !S.customMinOn;
  try { localStorage.setItem('icveCustomMinOn', S.customMinOn ? '1' : '0'); } catch (e) { /* 忽略 */ }
  renderSpeed();
}

function onCustomMinInput(v) {
  const n = parseInt(String(v || '').replace(/[^0-9]/g, ''), 10);
  if (!isNaN(n)) {
    S.customMin = n;
    try { localStorage.setItem('icveCustomMin', String(n)); } catch (e) { /* 忽略 */ }
  }
}

function customMinutesForStart() {
  if (!S.customMinOn || (S.scope !== 1 && S.scope !== 2)) return 0;
  const n = parseInt(String(S.customMin), 10);
  if (!(n >= 1 && n <= 600)) return -1;
  return n;
}

function renderSpeed() {
  if (S.tab !== 'speed') return;
  if (S.courseIdx < 0) return paintPick();
  const course = S.courses.find(c => c.i === S.courseIdx) || {};
  const t = S.task;
  const running = !!(t && t.running);
  const runCourse = running ? String(t.label || '').replace(/^[^：]*：/, '') : '';
  const lockCls = running ? ' locked' : '';
  const prog = typeof course.progress === 'number' && course.progress >= 0 ? course.progress : -1;

  let html = courseContextCard({
    title: runCourse || courseTitle(),
    subHtml: running
      ? '<span style="color:var(--warn);font-weight:600">后台任务运行中</span>'
      : `${esc(course.type || 'SPOC')} 课程${prog >= 0 ? ` · 当前进度 <b>${prog}%</b>` : ''}`,
    locked: running,
    lockedBadge: '<span class="tag warn">运行中</span>',
    bodyHtml: (!running && prog >= 0) ? `<div class="prow"><div class="pbar"><i style="width:${Math.min(100, prog)}%"></i></div>
      <span class="pv${prog >= 100 ? ' full' : ''}">${prog >= 100 ? '✓ 100%' : prog + '%'}</span></div>` : '',
  });

  if (running) {
    html += `<div class="card task-console">
      <div class="row">
        <div class="title" style="margin:0">实时进度</div>
        <span class="tag ok">已运行 <b id="elapsed">0:00</b></span>
      </div>
      <div class="live" id="live">
        <div class="live-head">
          <div class="live-head-l"><span class="livedot"></span><span>实时终端</span></div>
          <button class="linkbtn brand" style="padding:2px 4px;min-height:24px;font-size:11.5px" onclick="S.logOpen=true;goTab('mine')">全部日志 ›</button>
        </div>
        <div class="live-lines" id="livetxt"><div class="lv">等待日志输出…</div></div>
      </div>
      <button class="btn danger" style="margin-top:12px" onclick="stopSpeed()">停止任务</button>
    </div>`;
  } else if (t && t.done) {
    const okEnd = !t.error;
    html += `<div class="card">
      <div class="row">
        <div class="title" style="margin:0">上次任务结果</div>
        <span class="tag ${t.stopped ? 'grey' : (okEnd ? 'ok' : 'err')}">${t.stopped ? '已手动停止' : (okEnd ? '✓ 已完成' : '异常结束')}</span>
      </div>
      <div class="sub" style="margin-top:6px">${esc(t.label || '')}${t.started ? ' · ' + esc(t.started) : ''}</div>
      ${t.error ? `<div class="warnbox">${esc(t.error)}</div>` : ''}
    </div>`;
  }

  html += `<div class="card${lockCls}">
    ${S.scope !== 5 ? `<div class="flabel">执行模式</div>
    <div class="seg" style="margin:0">
      <button class="${S.mode === 1 ? 'on' : ''}" onclick="haptic(0);S.mode=1;renderSpeed()">快速模式</button>
      <button class="${S.mode === 2 ? 'on' : ''}" onclick="haptic(0);S.mode=2;renderSpeed()">模拟真实</button>
    </div>
    <div class="mode-desc">${S.mode === 1
      ? '高速提交进度与课件状态，耗时最短，适合快速补齐进度。'
      : '模拟正常听课节奏间隔上报，耗时稍长但更贴近真实学习行为。'}</div>` : ''}
    <div class="flabel"${S.scope !== 5 ? ' style="margin-top:16px"' : ''}>任务范围</div>
    <div class="scope">
      ${SCOPE_OPTS.map(o => `<button class="${S.scope === o.v ? 'on' : ''}" onclick="haptic(0);S.scope=${o.v};renderSpeed()">
        <span class="sc-t">${o.ic}<span>${o.name}</span></span>
        <span class="sc-d">${o.desc}</span>
      </button>`).join('')}
    </div>
    ${S.scope === 1 ? `
    <div class="examrow" onclick="toggleAutoExam()" role="switch" aria-checked="${S.autoExam ? 'true' : 'false'}">
      <div style="min-width:0;flex:1">
        <div class="extitle">顺带自动答题</div>
        <div class="exsub${S.autoExam ? ' warn' : ''}">${S.autoExam ? '开启后会自动交卷且无法撤回，请按需开关' : '已关闭，仅处理视频课件进度与讨论'}</div>
      </div>
      <span class="sw${S.autoExam ? ' on' : ''}"><i></i></span>
    </div>` : ''}
    ${(S.scope === 1 || S.scope === 2) ? `
    <div class="examrow" onclick="toggleCustomMin()" role="switch" aria-checked="${S.customMinOn ? 'true' : 'false'}">
      <div style="min-width:0;flex:1">
        <div class="extitle">自定义学习时长</div>
        <div class="exsub${S.customMinOn ? ' warn' : ''}">${S.customMinOn ? `开启：每个课件按 ${esc(S.customMin)} 分钟提交学习记录（含已完成课件）` : '默认按课件真实时长提交；开启后统一按填写的分钟数提交'}</div>
      </div>
      <span class="sw${S.customMinOn ? ' on' : ''}"><i></i></span>
    </div>
    ${S.customMinOn ? `<div class="examrow" style="cursor:default" onclick="event.stopPropagation()">
      <div class="extitle" style="flex:1">学习时长（分钟 / 课件）</div>
      <input class="ninput" type="number" inputmode="numeric" min="1" max="600" value="${esc(S.customMin)}"
             aria-label="自定义学习时长分钟数" oninput="onCustomMinInput(this.value)">
      <span class="exsub" style="margin:0">分钟</span>
    </div>` : ''}` : ''}
  </div>`;

  if (S.scope === 5) {
    html += `<div class="card${lockCls}">
      <div class="row">
        <div class="title" style="margin:0">评语设置</div>
        <span class="tag ok">默认五星好评</span>
      </div>
      <div class="seg" style="margin-top:10px">
        <button class="${S.rand ? 'on' : ''}" onclick="haptic(0);S.rand=1;renderSpeed()">随机正向评语</button>
        <button class="${S.rand ? '' : 'on'}" onclick="haptic(0);S.rand=0;renderSpeed()">自定义固定内容</button>
      </div>
      ${S.rand ? '' : `<textarea class="cmt" rows="3" maxlength="300" placeholder="输入想要批量提交的课堂评语"
             oninput="S.comment=this.value">${esc(S.comment)}</textarea>`}
    </div>`;
  }

  if (!running) {
    const actName = S.scope === 5 ? '开始批量评价' : '开始刷课任务';
    html += `<button class="btn" onclick="startSpeed()">${actName}</button>
      ${S.scope === 5 ? '' : `<div class="note">${(S.customMinOn && (S.scope === 1 || S.scope === 2)) ? '自定义学习时长已开启：全部课件（含已完成）都会按填写的分钟数重新提交；' : '已完成的小节会自动跳过；'}启动后任务在前台服务中持续执行，可切后台或锁屏。</div>`}`;
  }

  $view.innerHTML = html;
  if (running) { paintLive(); tickElapsed(); }
}

function paintLive() {
  const el = document.getElementById('livetxt');
  if (!el) return;
  const tail = S.logs.slice(-4);
  if (!tail.length) {
    el.innerHTML = `<div class="lv">等待日志输出…</div>`;
    return;
  }
  el.innerHTML = tail.map(l => `<div class="lv ${esc(l.l)}"><span style="color:var(--log-time);margin-right:6px">${esc(l.t)}</span>${esc(l.m)}</div>`).join('');
}

function tickElapsed() {
  const el = document.getElementById('elapsed');
  if (!el) return;
  const t = S.task;
  if (!t || !t.running) { el.textContent = ''; return; }
  const t0 = t.startedAt || 0;
  el.textContent = t0 ? fmtDur(Date.now() / 1000 - t0) : '';
}

function paintChip() {
  const el = document.getElementById('taskchip');
  const t = S.task;
  const running = !!(t && t.running);
  document.body.classList.toggle('task-running', running);
  if ($speedDot) $speedDot.hidden = !running;
  if (!el) return;
  if (!running) { el.hidden = true; return; }
  el.hidden = false;
  const txt = document.getElementById('chiptxt');
  if (!txt) return;
  const t0 = t.startedAt || 0;
  const name = /评价/.test(t.label || '') ? '评价中' : '刷课中';
  txt.textContent = name + (t0 ? ' ' + fmtDur(Date.now() / 1000 - t0) : '');
}

function startSpeed() {
  const scope = S.scope;
  const autoExam = scope === 4 ? 1 : S.autoExam;
  const cm = customMinutesForStart();
  if (S.customMinOn && (scope === 1 || scope === 2) && cm < 0) {
    toast('自定义学习时长需为 1~600 分钟');
    return;
  }
  let warn = {
    1: '会提交学习进度和讨论内容，已完成的自动跳过。',
    2: '会把视频/课件进度推进到完成。',
    3: '会在讨论区发帖，内容显示在老师和同学那一侧。',
    4: '只处理作业和考试，不动学习进度和讨论。',
    5: '会为每堂课补填课堂评价与自我总结，内容会显示在老师那一侧。',
  }[scope] || '结果会真实写入平台。';
  if (cm > 0) warn = '会重新提交所有课件（含已完成），学习时长统一按自定义分钟数写入平台。';
  const lines = [
    '课程：' + (courseTitle() || '未选择'),
    '范围：' + (SCOPE_NAME[scope] || '') + (scope !== 5 ? '（' + (S.mode === 1 ? '快速模式' : '模拟真实') + '）' : ''),
  ];
  if (cm > 0) lines.push('学习时长：自定义 ' + cm + ' 分钟 / 课件');
  if (scope === 1 || scope === 4) {
    lines.push(autoExam
      ? '答题：包含课后小测 / 作业 / 考试自动提交，成绩以平台判分为准。'
      : '答题：已关闭，只处理进度和讨论。');
  }
  lines.push(warn);
  lines.push('以上操作会真实写入智慧职教平台，无法撤销。');
  confirmBox('确认开始' + (scope === 5 ? '评价' : '刷课'), lines,
    scope === 5 ? '开始评价' : '开始刷课', doStartSpeed);
}

async function doStartSpeed() {
  const cm = customMinutesForStart();
  if (S.customMinOn && (S.scope === 1 || S.scope === 2) && cm < 0) {
    toast('自定义学习时长需为 1~600 分钟');
    return;
  }
  try {
    const r = await api('/api/speed/start', {
      idx: S.courseIdx, mode: S.mode, scope: S.scope,
      autoExam: S.scope === 4 ? 1 : (S.autoExam ? 1 : 0),
      star: 5, random: S.rand ? 1 : 0,
      content: (S.comment || '好').trim() || '好',
      customMinutes: cm > 0 ? cm : 0,
    }, 20000);
    S.task = r.task;
    if (S.tab === 'speed') renderSpeed();
    paintChip();
    toast('任务已启动');
  } catch (e) {
    toast(e.message);
  }
}

async function stopSpeed() {
  try {
    haptic(1);
    await api('/api/speed/stop', {}, 15000);
    toast('正在停止任务…');
  } catch (e) {
    toast(e.message);
  }
}

/* ---------- 我的模块（账号 / 外观 / 自动签到 / 保活 / 日志） ---------- */
async function loadAutowatch(silent) {
  if (!S.loggedIn) return;
  try {
    const r = await api('/api/autowatch');
    if (!r || !r.ok) return;
    const prev = S.aw || {};
    const changed = prev.enabled !== r.enabled || prev.alive !== r.alive
      || prev.autoSigned !== r.autoSigned
      || (prev.stallGap || 0) !== (r.stallGap || 0)
      || Math.floor((prev.lastScan || 0) / 60) !== Math.floor((r.lastScan || 0) / 60);
    S.aw = r;
    if (!silent || changed) renderMine();
  } catch (e) { /* 静默 */ }
}

function clockOf(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
}

function gapText(sec) {
  const s = Math.max(0, Number(sec) || 0);
  if (s >= 3600) return Math.round(s / 3600) + ' 小时';
  if (s >= 60) return Math.round(s / 60) + ' 分钟';
  return Math.round(s) + ' 秒';
}

async function toggleAutoWatch() {
  haptic(0);
  if (S.aw.enabled) { await setAutoWatch(false); return; }
  if (!localStorage.getItem('awPermOk')) { showPermGuide(); return; }
  await setAutoWatch(true);
}

async function setAutoWatch(on) {
  try {
    const r = await api('/api/autowatch/set', { enabled: on }, 15000);
    if (r && r.ok) { S.aw = r; renderMine(); toast(on ? '自动签到值守已开启' : '自动签到值守已关闭'); }
    else toast((r && r.msg) || '设置失败');
  } catch (e) {
    toast(e.message);
  }
}

async function openPerm(kind) {
  haptic(0);
  try {
    if (kind === 'battery') {
      const r = await api('/api/battery', {}, 15000);
      toast(r && r.ok ? (r.already ? '已在电池优化白名单中' : '已唤起电池优化白名单') : ((r && r.msg) || '操作失败'));
      return;
    }
    const r = await api('/api/permissions/open', { kind }, 15000);
    if (!r || !r.ok) { toast((r && r.msg) || '打不开系统设置'); return; }
    if (!r.target) toast('已打开应用详情，请在这里允许后台权限');
  } catch (e) {
    toast(e.message);
  }
}

function showPermGuide() {
  openSheet(`<div class="sheet-hd">
      <div class="title" style="margin:0">息屏保活权限引导</div>
      <button class="btn sm line" onclick="closeSheet()">关闭</button>
    </div>
    <div class="sub">锁屏后安卓系统默认会冻结后台进程导致自动签到停摆。建议依次允许下面三项，再开启值守：</div>
    <button class="btn line" style="margin-top:14px" onclick="openPerm('autostart')">1. 允许应用自启动</button>
    <button class="btn line" style="margin-top:8px" onclick="openPerm('highpower')">2. 允许后台高耗电</button>
    <button class="btn line" style="margin-top:8px" onclick="openPerm('battery')">3. 忽略电池优化</button>
    <button class="btn" style="margin-top:16px" onclick="confirmPerm()">已设置完成，开启值守</button>`);
}

async function confirmPerm() {
  localStorage.setItem('awPermOk', '1');
  closeSheet();
  await setAutoWatch(true);
}

let awThTimer = null;
async function commitAwThreshold(n) {
  try {
    const r = await api('/api/autowatch/set', { threshold: n }, 15000);
    if (r && r.ok) {
      S.aw = r;
      const inp = document.getElementById('awThInput');
      if (inp && document.activeElement !== inp) inp.value = String(r.threshold || 0);
    } else {
      toast((r && r.msg) || '设置失败');
    }
  } catch (e) {
    toast(e.message);
  }
}

function setAwThreshold(v, debounce) {
  let n = Math.round(Number(v));
  if (!isFinite(n)) n = 0;
  n = Math.max(0, Math.min(50, n));
  S.aw = Object.assign({}, S.aw, { threshold: n });
  const inp = document.getElementById('awThInput');
  if (inp) inp.value = String(n);
  clearTimeout(awThTimer);
  if (debounce) awThTimer = setTimeout(() => commitAwThreshold(n), 300);
  else commitAwThreshold(n);
}

function bumpTh(d) {
  haptic(0);
  setAwThreshold(Number((S.aw && S.aw.threshold) || 0) + d, true);
}

function askLogout() {
  confirmBox('退出登录', [
    `确定退出当前账号「${(S.user && S.user.nick) || '当前账号'}」吗？`,
    '已保存的账号仍可一键切回，未完成的后台任务不受影响。',
  ], '确认退出', logout, true);
}

function askDeleteAccount(name) {
  confirmBox('移除已保存账号', [
    `确定从本机删除账号「${name}」的登录凭据吗？`,
    '删除后如需再使用该账号，重新登录即可。',
  ], '删除账号', async () => {
    try {
      await api('/api/account/delete', { name }, 15000);
      await refreshState();
      toast('已移除账号');
    } catch (e) {
      toast(e.message);
    }
  }, true);
}

function renderMine() {
  if (S.tab !== 'mine') return;
  const u = S.user || {};
  const accs = S.accounts || [];
  const pending = !!(S.login && S.login.pending);
  const err = (S.login && S.login.error) || '';
  let html = '';

  if (S.loggedIn) {
    const initial = String(u.nick || '?').trim().slice(0, 1) || '?';
    html += `<div class="card me">
      <div class="row">
        <div class="ava">${esc(initial)}</div>
        <div style="min-width:0;flex:1">
          <div class="n">${esc(u.nick || '当前账号')}</div>
          <div class="d">${esc(u.no || '智慧职教已登录')}</div>
        </div>
      </div>
      <div class="row" style="margin-top:14px;gap:8px">
        <button class="btn sm line" style="flex:1" onclick="startLogin()">添加账号</button>
        <button class="btn sm danger" style="flex:1" onclick="askLogout()">退出登录</button>
      </div>
    </div>`;

    const others = accs.filter(a => a.name !== u.nick);
    if (others.length) {
      html += `<div class="sec">切换已保存账号</div><div class="list">`;
      others.forEach(a => {
        html += `<div class="item" data-acc="${esc(a.name)}">
          <div style="min-width:0;flex:1"><div class="n">${esc(a.name)}</div>
            <div class="d">${esc(a.no || '')}</div></div>
          <div style="display:flex;align-items:center;gap:4px">
            <span class="right">切换 ›</span>
            <button class="acc-del" aria-label="删除账号" data-del-acc="${esc(a.name)}">${IC.trash}</button>
          </div>
        </div>`;
      });
      html += `</div>`;
    }

    const aw = S.aw || {};
    const th = Number(aw.threshold || 0);
    html += `<div class="sec">自动签到与保活</div>
    <div class="card">
      <div class="row" onclick="toggleAutoWatch()" role="switch" aria-checked="${aw.enabled ? 'true' : 'false'}" style="cursor:pointer">
        <div style="min-width:0;flex:1">
          <div class="title" style="margin:0">自动签到值守</div>
          <div class="sub" style="margin-top:2px">上课时自动巡检并提交课堂签到</div>
        </div>
        <span class="sw${aw.enabled ? ' on' : ''}"><i></i></span>
      </div>
      <div class="row" style="margin-top:14px;${aw.enabled ? '' : 'opacity:.48;pointer-events:none'}">
        <div>
          <div style="font-size:13.5px;font-weight:600;color:var(--text)">等满人数再签</div>
          <div class="muted">设为 0 表示发现即立即提交</div>
        </div>
        <div class="stepper">
          <button class="st-btn" onclick="bumpTh(-1)" aria-label="减少人数">−</button>
          <input id="awThInput" class="ninput" type="number" inputmode="numeric" min="0" max="50" value="${th}"
            aria-label="等满人数" onchange="setAwThreshold(this.value)">
          <button class="st-btn" onclick="bumpTh(1)" aria-label="增加人数">+</button>
        </div>
      </div>
      ${aw.enabled ? `<div class="aw-status ${aw.alive ? 'alive' : 'dead'}">
        <span class="sdot"></span>
        <span>${aw.alive
          ? `值守运行中 · 最近扫描 ${clockOf(aw.lastScan) || '刚刚'}${aw.autoSigned ? ` · 今日已签 ${aw.autoSigned} 条` : ''}`
          : '值守线程未运行 · 请关闭后重新开启恢复'}</span>
      </div>` : ''}
      ${aw.enabled && (aw.stallGap || 0) >= 120 ? `<div class="warnbox">
          检测到值守曾停摆 ${gapText(aw.stallGap)}${aw.stallAt ? `（${clockOf(aw.stallAt)} 恢复）` : ''}，通常是息屏后被系统冻结。请点击下方放行后台权限。
        </div>` : ''}
      <div class="perm-row">
        <button class="btn sm line" onclick="openPerm('autostart')">自启动</button>
        <button class="btn sm line" onclick="openPerm('highpower')">后台高耗电</button>
        <button class="btn sm line" onclick="openPerm('battery')">电池白名单</button>
      </div>
    </div>`;
  } else if (pending) {
    html += `<div class="card me">
      <div class="row">
        <div class="ava off">…</div>
        <div style="min-width:0;flex:1">
          <div class="n">等待完成登录</div>
          <div class="d">请在打开的智慧职教页面中完成授权</div>
        </div>
      </div>
      <button class="btn ghost" style="margin-top:14px" onclick="openSso()">重新打开登录页</button>
      <button class="btn line" style="margin-top:8px" onclick="cancelLogin()">取消登录</button>
    </div>`;
  } else {
    html += `<div class="card me">
      <div class="row">
        <div class="ava off">?</div>
        <div style="min-width:0;flex:1">
          <div class="n">尚未登录</div>
          <div class="d">登录后即可管理课程、签到与作业</div>
        </div>
      </div>
      ${err ? `<div class="warnbox">上次登录未成功：${esc(err)}</div>` : ''}
      <button class="btn" style="margin-top:14px" onclick="startLogin()">立即登录智慧职教</button>
    </div>`;

    if (accs.length) {
      html += `<div class="sec">已保存的账号</div><div class="list">`;
      accs.forEach(a => {
        html += `<div class="item" data-acc="${esc(a.name)}">
          <div style="min-width:0;flex:1"><div class="n">${esc(a.name)}</div>
            <div class="d">${esc(a.no || '')}</div></div>
          <div style="display:flex;align-items:center;gap:4px">
            <span class="right">登录 ›</span>
            <button class="acc-del" aria-label="删除账号" data-del-acc="${esc(a.name)}">${IC.trash}</button>
          </div>
        </div>`;
      });
      html += `</div>`;
    }
  }

  /* 外观主题切换卡 */
  html += `<div class="sec">外观主题</div>
  <div class="card tight">
    <div class="seg" style="margin:0">
      <button class="${S.themePref === 'auto' ? 'on' : ''}" onclick="setTheme('auto')">跟随系统</button>
      <button class="${S.themePref === 'light' ? 'on' : ''}" onclick="setTheme('light')">浅色</button>
      <button class="${S.themePref === 'dark' ? 'on' : ''}" onclick="setTheme('dark')">深色</button>
    </div>
  </div>`;

  /* 运行日志 */
  const open = !!S.logOpen;
  html += `<div class="sec row">
      <span>运行日志 <span id="logcnt" style="font-weight:500">(${S.logs.length})</span></span>
      <div style="display:flex;gap:4px">
        <button class="chip${S.logLevel === 'all' ? ' on' : ''}" style="min-height:26px;padding:2px 9px;font-size:11px" onclick="setLogLevel('all')">全部</button>
        <button class="chip err${S.logLevel === 'err' ? ' on' : ''}" style="min-height:26px;padding:2px 9px;font-size:11px" onclick="setLogLevel('err')">仅异常</button>
      </div>
    </div>
    <div class="card" style="padding:10px 10px 6px">
      <div class="log mini ${open ? 'open' : ''}" id="logbox"></div>
      <div class="row" style="margin-top:4px;padding:0 2px">
        <div style="display:flex;gap:4px">
          <button class="linkbtn" onclick="clearLogs()">清屏</button>
          <button class="linkbtn" onclick="copyLogs()">${IC.copy}<span>复制</span></button>
        </div>
        <button class="linkbtn brand" onclick="toggleLog()">${open ? '收起日志' : '展开全部'}</button>
      </div>
    </div>`;

  html += `<div class="note">登录凭据与缓存仅保存在本机应用沙盒内，不上传至任何第三方服务器。请勿在公用设备上登录。</div>
    <div class="ver">智慧职教助手${S.version ? ' · v' + esc(S.version) : ''} ·
      <a class="gh" href="https://github.com/Ne0x-ai/icve-toolkit-android">GitHub</a></div>`;

  $view.innerHTML = html;
  S.logDirty = true;
  paintLogs();
}

function setLogLevel(lv) {
  haptic(0);
  S.logLevel = lv;
  S.logDirty = true;
  renderMine();
}

function copyLogs() {
  const txt = S.logs.map(l => `[${l.t}] [${l.l}] ${l.m}`).join('\n');
  copyText(txt, '已复制全部运行日志');
}

function toggleLog() {
  haptic(0);
  S.logOpen = !S.logOpen;
  renderMine();
}

function clearLogs() {
  haptic(0);
  S.logs = [];
  S.logDirty = true;
  renderMine();
  toast('日志已清屏');
}

async function startLogin() {
  try {
    const r = await api('/api/login/start', {});
    S.login = { pending: true, url: r.url, error: '' };
    renderMine();
    if (r.url) location.href = r.url;
  } catch (e) {
    toast(e.message);
  }
}

function openSso() {
  if (S.login && S.login.url) location.href = S.login.url;
  else toast('登录链接已失效，请重新发起');
}

async function cancelLogin() {
  await api('/api/login/cancel', {}).catch(() => {});
  S.login = { pending: false, url: '', error: '' };
  renderMine();
  toast('已取消登录');
}

async function useAccount(name) {
  try {
    loading('正在切换并验证账号…');
    await api('/api/login/saved', { name }, 20000);
    S.courses = [];
    S.courseIdx = -1;
    S.signCache = {};
    S.examCache = {};
    S.testCache = {};
    S.logs = [];
    S.lastLog = 0;
    S.tab = 'sign';
    await refreshState();
    toast('账号切换成功');
  } catch (e) {
    toast(e.message);
    renderMine();
  }
}

async function logout() {
  await api('/api/logout', {}).catch(() => {});
  S.courses = [];
  S.courseIdx = -1;
  S.signCache = {};
  S.examCache = {};
  S.testCache = {};
  S.task = null;
  S.logs = [];
  S.lastLog = 0;
  S.tab = 'mine';
  await refreshState();
  toast('已退出登录');
}

/* ---------- 日志渲染与轮询 ---------- */
function logRow(l) {
  return `<div><span class="t">${esc(l.t)}</span><span class="${esc(l.l)}">${esc(l.m)}</span></div>`;
}

function paintLogs() {
  const box = document.getElementById('logbox');
  if (!box) return;
  const sourceLogs = S.logLevel === 'err'
    ? S.logs.filter(l => l.l === 'ERROR' || l.l === 'WARNING')
    : S.logs;
  const counterEl = document.getElementById('logcnt');
  if (counterEl) counterEl.textContent = `(${sourceLogs.length})`;
  const visibleLogs = S.logOpen ? sourceLogs : sourceLogs.slice(-4);
  if (!visibleLogs.length) {
    box.innerHTML = `<div class="log-empty">${S.logLevel === 'err' ? '暂无警告或异常日志' : '暂无运行日志'}</div>`;
    S.logDirty = false;
    return;
  }
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 24;
  const shownCount = box.childElementCount;
  const sameMode = box.dataset.open === String(!!S.logOpen) && box.dataset.lv === S.logLevel;
  const firstSeq = String((visibleLogs[0] && visibleLogs[0].n) || '');
  const lastSeq = String((visibleLogs[visibleLogs.length - 1] && visibleLogs[visibleLogs.length - 1].n) || '');
  const isUnchanged = !S.logDirty && sameMode && shownCount === visibleLogs.length
    && box.dataset.firstN === firstSeq && box.dataset.lastN === lastSeq;
  const canAppend = !S.logDirty && S.logOpen && sameMode && shownCount > 0
    && visibleLogs.length > shownCount && box.dataset.firstN === firstSeq && !box.querySelector('.log-empty');

  if (canAppend) {
    box.insertAdjacentHTML('beforeend', visibleLogs.slice(shownCount).map(logRow).join(''));
    while (box.childElementCount > visibleLogs.length && box.firstElementChild) {
      box.firstElementChild.remove();
    }
    box.dataset.lastN = lastSeq;
  } else if (!isUnchanged) {
    box.innerHTML = visibleLogs.map(logRow).join('');
    box.dataset.open = String(!!S.logOpen);
    box.dataset.lv = S.logLevel;
    box.dataset.firstN = firstSeq;
    box.dataset.lastN = lastSeq;
    S.logDirty = false;
  }
  if (S.logOpen && atBottom) box.scrollTop = box.scrollHeight;
}

async function pullLogs(force) {
  if (document.hidden && !force) return;
  const need = S.tab === 'mine' || (S.task && S.task.running);
  if (!need || S.logBusy) return;
  S.logBusy = true;
  try {
    const r = await api('/api/logs?since=' + S.lastLog, undefined, 10000);
    const fresh = (r.logs || []).filter(x => (x.n || 0) > S.lastLog);
    if (fresh.length) {
      S.logs = S.logs.concat(fresh);
      if (S.logs.length > 600) {
        S.logs = S.logs.slice(-600);
        S.logDirty = true;
      }
      if (S.tab === 'mine') paintLogs();
      else if (S.tab === 'speed') { paintLive(); tickElapsed(); }
    }
    if (r.last) S.lastLog = Math.max(S.lastLog, r.last);
  } catch (e) { /* 静默 */ } finally {
    S.logBusy = false;
  }
}

/* ---------- 全局状态与路由 ---------- */
async function refreshState() {
  const st = await api('/api/state');
  S.loggedIn = st.loggedIn;
  S.user = st.user || {};
  S.accounts = st.accounts || [];
  S.login = st.login || { pending: false, url: '', error: '' };
  S.task = st.task || null;
  S.restoring = !st.loggedIn && st.auto === 'pending';
  S.version = st.version || S.version;

  paintTopUser();
  paintChip();
  render();
  return st;
}

function render(animate) {
  $tabs.querySelectorAll('button').forEach(b => {
    const on = b.dataset.tab === S.tab;
    b.classList.toggle('on', on);
    if (on) b.setAttribute('aria-current', 'page');
    else b.removeAttribute('aria-current');
  });

  if (animate) {
    $view.classList.remove('view-enter');
    void $view.offsetWidth;
    $view.classList.add('view-enter');
  }

  if (S.tab === 'mine') return renderMine();
  if (!S.loggedIn) {
    if (S.restoring) return restoringView();
    return needLogin(
      S.tab === 'sign' ? '登录后查看签到记录'
        : S.tab === 'study' ? '登录后查看作业与测验'
          : '登录后才能使用刷课功能'
    );
  }
  if (S.tab === 'sign') renderSign();
  else if (S.tab === 'study') renderStudy();
  else renderSpeed();
}

$tabs.addEventListener('click', e => {
  const btn = e.target.closest('button');
  if (!btn) return;
  goTab(btn.dataset.tab);
});

$view.addEventListener('click', e => {
  const delBtn = e.target.closest('[data-del-acc]');
  if (delBtn) { askDeleteAccount(delBtn.dataset.delAcc); return; }
  if (e.target.closest('button')) return;
  const accEl = e.target.closest('[data-acc]');
  if (accEl) { useAccount(accEl.dataset.acc); return; }
  const row = e.target.closest('[data-sign]');
  if (row) openRoster(parseInt(row.dataset.sign, 10));
});

$sheetBody.addEventListener('click', e => {
  const sw = e.target.closest('[data-switch-acc]');
  if (sw) { closeSheet(true); useAccount(sw.dataset.switchAcc); }
});

/* ---------- 启动与定时心跳 ---------- */
(async function boot() {
  applyTheme();
  const hash = (location.hash || '').replace('#', '');
  if (hash === 'exam') { S.tab = 'study'; S.studySub = 'exam'; }
  else if (hash === 'test') { S.tab = 'study'; S.studySub = 'test'; }
  else if (['sign', 'study', 'speed', 'mine'].indexOf(hash) >= 0) S.tab = hash;

  try {
    await refreshState();
    await pullLogs(true);
    if (S.loggedIn) loadAutowatch(true);
  } catch (e) {
    $view.innerHTML = emptyBox('连接本地服务失败', e.message,
      `<button class="btn ghost" style="max-width:180px;margin:16px auto 0" onclick="location.reload()">重试</button>`);
  }

  setInterval(() => { if (!document.hidden) pullLogs(); }, 1500);

  setInterval(() => {
    if (document.hidden || !S.loggedIn || S.tab !== 'mine') return;
    if (!(S.aw && S.aw.enabled)) return;
    loadAutowatch(true);
  }, 20000);

  setInterval(() => {
    if (document.hidden) return;
    paintChip();
    if (S.tab === 'speed') tickElapsed();
  }, 1000);

  setInterval(async () => {
    if (document.hidden || S.loggedIn) return;
    try {
      const wasPending = !!(S.login && S.login.pending);
      const wasRestoring = !!S.restoring;
      const st = await api('/api/state');
      if (st.loggedIn) {
        S.tab = 'sign';
        await refreshState();
        toast(wasRestoring ? '已恢复上次登录' : '登录成功');
        return;
      }
      S.login = st.login || S.login;
      const nowPending = !!(S.login && S.login.pending);
      const nowRestoring = st.auto === 'pending';
      if (nowPending !== wasPending || nowRestoring !== wasRestoring) {
        S.restoring = nowRestoring;
        paintTopUser();
        if (S.tab === 'mine') renderMine(); else render();
      }
    } catch (e) { /* 静默 */ }
  }, 1200);

  let tick = 0;
  setInterval(async () => {
    if (document.hidden || !S.loggedIn) return;
    tick++;
    const running = !!(S.task && S.task.running);
    if (!running && tick % 8 !== 0) return;
    try {
      const r = await api('/api/task');
      const was = S.task && S.task.running;
      S.task = r.task;
      paintChip();
      if (was && r.task && !r.task.running) {
        toast(r.task.stopped ? '任务已停止' : (r.task.error ? '任务异常结束' : '任务已完成'));
        renderSpeed();
        api('/api/courses?force=1', undefined, 30000).then(r2 => {
          if (!r2.courses || !r2.courses.length) return;
          S.courses = r2.courses;
          syncSelectedCourse(S.courses);
          if (pickerOpen) paintCoursePicker();
          if (S.tab === 'speed') renderSpeed();
        }).catch(() => {});
      }
    } catch (e) { /* 静默 */ }
  }, 2000);

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) pullLogs(true);
  });
})();
