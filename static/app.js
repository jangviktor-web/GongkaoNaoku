/* 考公脑库 · 间隔重复学习系统 - 前端 SPA (vanilla) */

/* ---------- 版本自愈 ----------
   旧版页面被浏览器 / CDN 边缘节点用 max-age=86400 强缓存，导致"改了代码但打开还是旧界面"。
   这里让脚本核对页面里的版本标记：不一致就一次性跳到带版本号的新地址，
   绕过浏览器与边缘节点的两层缓存。kg_healed 防止极端情况下死循环。 */
const APP_VER = '20261213g';
let HEALING = false;
(function selfHeal() {
  try {
    const meta = document.querySelector('meta[name="kg-app-ver"]');
    if ((meta && meta.getAttribute('content')) === APP_VER) return;
    if (sessionStorage.getItem('kg_healed') === APP_VER) return;
    sessionStorage.setItem('kg_healed', APP_VER);
    HEALING = true;
    location.replace('/index.html?v=' + APP_VER + (location.hash || ''));
  } catch (e) { }
})();

/* 注册 Service Worker：让页面导航与 js/css 一律重新校验网络，
   彻底摆脱本机 HTTP 缓存里的旧版本（仅 https 下生效，失败不影响正常使用）。 */
(function regSW() {
  try {
    if (!('serviceWorker' in navigator) || location.protocol !== 'https:') return;
    navigator.serviceWorker.register('/sw.js').catch(() => { });
  } catch (e) { }
})();

/* ---------- 账号：用户名 + 密码登录，token 鉴权（服务端按账号隔离数据） ---------- */
let TOKEN = '';
let ME = null;   // 当前登录账号 {id,name,username}
try { TOKEN = localStorage.getItem('kg_token') || ''; } catch (e) { }
function tok() { return TOKEN || ''; }
function setTok(t) {
  TOKEN = t || '';
  try { if (t) localStorage.setItem('kg_token', t); else localStorage.removeItem('kg_token'); } catch (e) { }
}
/* 第 13 条：token 统一走 Authorization 头；body 不再带 token。
   重要兼容：WorkBuddy sharecode 网关会剥离自定义 Authorization 头，
   故同时在 URL 保留 token 查询参数兜底（服务端三层兜底：body>query>header）。
   本地直连/支持 header 的网关可只用 header，线上经网关靠 query 兜底。 */
function authHeaders(extra) {
  const h = Object.assign({}, extra || {});
  const t = tok();
  if (t) h['Authorization'] = 'Bearer ' + t;
  return h;
}
function withTok(url) {
  const t = tok(); if (!t) return url;
  return url + (url.indexOf('?') >= 0 ? '&' : '?') + 'token=' + encodeURIComponent(t);
}
async function authFetch(url, opts) {
  const o = Object.assign({}, opts || {});
  o.headers = authHeaders(o.headers);
  return fetch(withTok(url), o);
}

/* stats 去重：同一页面生命周期内 800ms 内的多次 /api/stats 共享同一请求。
   刷新是新生命周期，缓存自然清空——首屏只发一次。 */
let _statsCache = { t: 0, p: null };
async function API(p) {
  if (p === '/api/stats' || p.startsWith('/api/stats?')) {
    const now = Date.now();
    if (_statsCache.p && now - _statsCache.t < 800) return _statsCache.p;
    const pr = authFetch(p).then(async r => {
      if (r.status === 401) { onExpired(); return {}; }
      return r.json();
    });
    _statsCache = { t: now, p: pr };
    return pr;
  }
  const r = await authFetch(p);
  if (r.status === 401) { onExpired(); return {}; }
  return r.json();
}
async function POST(p, b) {
  const r = await authFetch(p, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(b || {}),
  });
  if (r.status === 401) { onExpired(); return {}; }
  return r.json();
}
function onExpired() { setTok(''); showLogin('登录已失效，请重新登录'); }
const esc = (s) => (s || '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const app = document.getElementById('app');
let BOOT = null;

const state = { session: null, exam: null };

/* ---------- 功能2：限时模式配置 ---------- */
const LIMIT_DEFAULT = {
  '言语理解与表达': 45, '判断推理': 40, '数量关系': 90,
  '资料分析': 60, '常识判断': 30, '政治理论': 45,
};
function loadLimits() {
  try { return Object.assign({}, LIMIT_DEFAULT, JSON.parse(localStorage.getItem('kg_limits') || '{}')); }
  catch (e) { return Object.assign({}, LIMIT_DEFAULT); }
}
function saveLimits(o) { try { localStorage.setItem('kg_limits', JSON.stringify(o)); } catch (e) { } }
let LIMIT_ON = false;
try { LIMIT_ON = localStorage.getItem('kg_limit_on') === '1'; } catch (e) { }

/* ---------- 功能4：搜索历史（最近 5 条） ---------- */
function loadSearchHist() {
  try { const a = JSON.parse(localStorage.getItem('kg_search_hist') || '[]'); return Array.isArray(a) ? a.slice(0, 5) : []; }
  catch (e) { return []; }
}
function pushSearchHist(kw) {
  try {
    const a = loadSearchHist().filter(x => x !== kw); a.unshift(kw);
    localStorage.setItem('kg_search_hist', JSON.stringify(a.slice(0, 5)));
  } catch (e) { }
}

/* ---------- 功能5：下载 Markdown ---------- */
function downloadMd(filename, text) {
  const blob = new Blob([text || ''], { type: 'text/markdown;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = filename;
  document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}

const MODE_LABEL = { new: '新题', mix: '智能复习', review: '复习', wrong: '错题重练', wrongredo: '错题重练', fav: '收藏练习', material: '材料组题' };

/* ---------- 练习 session 本地快照（继续上次刷题） ----------
   第 11 条：v2 保存当前题的完整作答态（phase/chosen/full/attempt_key），
   作答即落库后刷新页面也能恢复"已作答待自评"，对/错计数即时带回。
   旧 v1 快照仍可读取（缺字段时按 question 空态处理）。 */
const SS_KEY = 'kg_session_v2';
const SS_KEY_OLD = 'kg_session_v1';
function saveSession() {
  try {
    const S = state.session; if (!S || !S.queue || !S.queue.length) return;
    localStorage.setItem(SS_KEY, JSON.stringify({
      mode: S.mode, cfg: S.cfg, queue: S.queue, idx: S.idx,
      tally: S.tally, kind: 'study', savedAt: Date.now(),
      // 当前题作答态
      phase: S.phase || 'question', chosen: S.chosen || null,
      full: S.full || null, attemptKey: S.attemptKey || null,
      correct: S.correct, counted: !!S.counted, countedKey: S.countedKey || null,
      times: S.times || [], timeoutN: S.timeoutN || 0,
      marked: S.marked ? Array.from(S.marked) : [],
    }));
  } catch (e) { /* localStorage 不可用（隐私模式等）时静默降级 */ }
}
function loadSession() {
  try {
    let s = localStorage.getItem(SS_KEY);
    if (!s) s = localStorage.getItem(SS_KEY_OLD);   // 兼容旧版快照
    if (!s) return null;
    const o = JSON.parse(s);
    if (!o || o.kind !== 'study' || !o.queue || !o.queue.length) return null;
    if (o.idx >= o.queue.length) return null; // 已全部做完
    return o;
  } catch (e) { return null; }
}
function loadSeen() {
  try { const a = JSON.parse(localStorage.getItem('kg_seen') || '[]'); return Array.isArray(a) ? a : []; }
  catch (e) { return []; }
}
function addSeen(qids) {
  try {
    const s = new Set(loadSeen());
    qids.forEach(q => s.add(String(q)));
    localStorage.setItem('kg_seen', JSON.stringify(Array.from(s).slice(-800))); // 仅保留近期 800 个
  } catch (e) { /* 隐私模式降级 */ }
}

function clearSession() { try { localStorage.removeItem(SS_KEY); localStorage.removeItem(SS_KEY_OLD); } catch (e) { } }
function resumeSession() {
  const o = loadSession();
  if (!o) { clearSession(); return; }
  // 第 11 条：恢复 phase/chosen/full/attemptKey —— 作答后未自评直接刷新，
  // 重进仍停在"已作答待自评"态，可继续自评（记录早已落 attempts）。
  state.session = {
    mode: o.mode, cfg: o.cfg, queue: o.queue, idx: o.idx,
    phase: o.phase || 'question', chosen: o.chosen || null, full: o.full || null,
    attemptKey: o.attemptKey || null,
    correct: o.correct, counted: !!o.counted, countedKey: o.countedKey || null, recallCard: null,
    tally: o.tally || { done: 0, right: 0, wrong: 0 },
    times: o.times || [], timeoutN: o.timeoutN || 0,
    marked: new Set(o.marked || []),
    limitOn: !!(o.cfg && o.cfg.limitOn), limits: (o.cfg && o.cfg.limits) || loadLimits(),
    ids: (o.cfg && o.cfg.ids) || null, startTs: o.savedAt || Date.now(), qStart: Date.now(),
  };
  renderCard(true);   // preserve：保留恢复的作答态，不重置为 question
}
/* 第 15 条：标题展示层兜底——残缺/乱码标题不出库、只在显示时兜底文案。
   全库扫描（27506 题）：空 kadian / 空 paper / U+FFFD 乱码均为 0；HTML 实体在浏览器渲染正常。
   这里提供防御性兜底，避免未来数据异常时出现空白或乱码标题。 */
function safeTitle(s, fallback = '未命名考点') {
  let t = String(s == null ? '' : s).replace(/[\u0000-\u001f\u007f]/g, '').trim();
  if (!t || t === '…' || /^[\s?？·、,，.。]+$/.test(t)) return fallback;
  return t;
}

/* 第 15 条：笔记保存时间格式化——相对时间（今天/昨天/更早显示日期），
   避免把服务端原始时间戳直接露给用户。兼容 ISO 与常见日期字符串。 */
function fmtNoteTime(ts) {
  if (!ts) return '';
  const d = new Date(String(ts).replace(' ', 'T'));
  if (isNaN(d.getTime())) return String(ts).slice(0, 16);
  const now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  const p = n => String(n).padStart(2, '0');
  const hm = p(d.getHours()) + ':' + p(d.getMinutes());
  if (sameDay) return '今天 ' + hm;
  const yest = new Date(now); yest.setDate(now.getDate() - 1);
  if (d.toDateString() === yest.toDateString()) return '昨天 ' + hm;
  return (d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + hm;
}
function resumeAgo(ts) {
  if (!ts) return '—';
  const sec = Math.floor((Date.now() - ts) / 1000);
  if (sec < 60) return '刚刚';
  if (sec < 3600) return Math.floor(sec / 60) + ' 分钟前';
  if (sec < 86400) return Math.floor(sec / 3600) + ' 小时前';
  const d = new Date(ts);
  const p = n => String(n).padStart(2, '0');
  return `${d.getMonth() + 1}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/* ---------- 手机底部导航（第 7 条） ---------- */
const MOBILE_MAIN_ROUTES = ['#/', '#/study', '#/review', '#/wrongbook'];
function setStudyChrome(on) {
  if (on) document.documentElement.setAttribute('data-study', '1');
  else document.documentElement.removeAttribute('data-study');
}
function closeMobileMore() {
  const sheet = document.getElementById('mnav-sheet');
  if (!sheet || sheet.hidden) return;
  sheet.hidden = true;
  const btn = document.getElementById('mnav-more');
  if (btn) btn.setAttribute('aria-expanded', 'false');
}
function toggleMobileMore() {
  const sheet = document.getElementById('mnav-sheet'); if (!sheet) return;
  const open = sheet.hidden;
  sheet.hidden = !open;
  const btn = document.getElementById('mnav-more');
  if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
}
function syncMobileActive(h) {
  document.querySelectorAll('[data-route]').forEach(a => {
    a.classList.toggle('active', a.dataset.route === h);
  });
  const more = document.getElementById('mnav-more');
  if (more) more.classList.toggle('active', !MOBILE_MAIN_ROUTES.includes(h));
}
function setMobileReviewBadge(n) {
  const v = Math.max(0, Number(n) || 0);
  const b = document.getElementById('mnav-review-badge');
  if (b) { b.hidden = v === 0; b.textContent = v > 99 ? '99+' : String(v); }
  // 美化第一批：桌面侧栏"复习到期"角标同步
  const nb = document.getElementById('nav-review-badge');
  if (nb) { nb.hidden = v === 0; nb.textContent = v > 99 ? '99+' : String(v); }
}
/* 美化第一批：侧栏折叠（记住状态）+ 全局搜索（Ctrl+K） */
function initChromeExtras() {
  const root = document.documentElement;
  try { if (localStorage.getItem('kg_sidebar_collapsed') === '1') root.setAttribute('data-sidebar-collapsed', '1'); } catch (e) { }
  const tog = document.getElementById('sidebar-toggle');
  if (tog) tog.onclick = () => {
    const on = root.getAttribute('data-sidebar-collapsed') === '1';
    if (on) root.removeAttribute('data-sidebar-collapsed'); else root.setAttribute('data-sidebar-collapsed', '1');
    try { localStorage.setItem('kg_sidebar_collapsed', on ? '0' : '1'); } catch (e) { }
  };
  const bar = document.getElementById('top-search-bar'), input = document.getElementById('global-search');
  const showBar = () => { if (bar) bar.hidden = false; if (input) input.focus(); };
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); showBar(); }
    if (e.key === 'Escape' && bar && !bar.hidden && document.activeElement === input) { bar.hidden = true; input.blur(); }
  });
  const go = () => {
    const kw = (input && input.value.trim()) || '';
    if (!kw) return;
    location.hash = '#/browse?q=' + encodeURIComponent(kw);
    if (bar) bar.hidden = true;
    if (input) input.blur();
  };
  const goBtn = document.getElementById('global-search-go');
  if (goBtn) goBtn.onclick = go;
  if (input) input.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); go(); } };
}
(function initMobileNav() {
  const more = document.getElementById('mnav-more');
  if (more) more.onclick = toggleMobileMore;
  const close = document.getElementById('mnav-close');
  if (close) close.onclick = closeMobileMore;
  document.querySelectorAll('[data-close-mnav]').forEach(el => { el.onclick = closeMobileMore; });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeMobileMore(); });
})();

/* ---------- router ---------- */
/* 离开模考页确认（第 3 条）：路由从 #/exam 切到别处且考试未交卷时先问一句。
   取消 → 把 hash 还原为 #/exam，不渲染目标页；作答数据一直有草稿，不受影响。 */
let _examGuardBusy = false;
async function nav() {
  const h = (location.hash || '#/').split('?')[0];
  const E = state.exam;
  const examRunning = !!(E && !E.submitted && E.items && E.items.length);
  if (examRunning && state._inExamView && h !== '#/exam' && !_examGuardBusy) {
    _examGuardBusy = true;
    const ok = await confirmBox('离开这场模考？',
      '已作答内容会保留，可随时回到「模拟考试」页点「继续这场考试」恢复。', '离开', '继续考试');
    _examGuardBusy = false;
    if (!ok) {
      history.replaceState(null, '', '#/exam');
      return;
    }
  }
  state._inExamView = (h === '#/exam') && examRunning;
  closeMobileMore();
  // 第 12 条：切路由自动关闭所有可关闭弹窗（登录/设密码强制流程除外）。
  closeModalsOnRoute();
  setStudyChrome(false);
  document.querySelectorAll('#nav a').forEach(a => a.classList.toggle('active', a.getAttribute('href').split('?')[0] === h));
  syncMobileActive(h);
  if (h === '#/') return viewDashboard();
  // 第 11 条：做题页专用路由——刷新后恢复作答态；内存有会话则就地恢复（详情返回）。
  if (h === '#/session') {
    if (state.session && state.session.queue && state.session.idx < state.session.queue.length) {
      return renderCard(true);
    }
    if (loadSession()) return resumeSession();
    return viewStudy();
  }
  if (h === '#/study') return viewStudy();
  if (h === '#/review') return startSession({ mode: 'review' });
  if (h === '#/browse') return viewBrowse();
  if (h === '#/kadian') return viewKadian();
  if (h === '#/wrongbook') return viewWrongbook();
  if (h === '#/favorites') return viewFavorites();
  if (h === '#/exam') return viewExam();
  if (h === '#/materials') return viewMaterials();
  if (h === '#/doubts') return viewDoubts();
  if (h === '#/pending') return viewPending();
  if (h === '#/stats') return viewStats();
  if (h === '#/settings') return viewSettings();
  if (h === '#/detail') return viewDetail(+new URLSearchParams(location.hash.split('?')[1]).get('id'));
  viewDashboard();
}
window.addEventListener('hashchange', nav);
/* 关标签/刷新时提示（浏览器原生能力，只在考试进行中挂上） */
window.addEventListener('beforeunload', e => {
  const E = state.exam;
  if (E && !E.submitted && E.items && E.items.length) {
    e.preventDefault();
    e.returnValue = '模考尚未交卷，确定离开吗？（作答已本地保存，可稍后继续）';
    return e.returnValue;
  }
});

/* ---------- side stats ---------- */
async function refreshSide(sProvided, force) {
  try {
    // 收尾2：作答后强制刷新侧栏统计（清掉 stats 的 800ms 去重缓存），使"今日已练"即时 +1。
    if (force) _statsCache = { t: 0, p: null };
    const s = sProvided || await API('/api/stats');
    setMobileReviewBadge(s.due_review);
    document.getElementById('side-stats').innerHTML = `
      <div class="stat-chip"><span>待复习</span><b style="color:var(--warn)">${s.due_review}</b></div>
      <div class="stat-chip"><span>未学新题</span><b style="color:var(--brand)">${s.new}</b></div>
      <div class="stat-chip"><span>已学</span><b>${s.learned}</b></div>
      <div class="stat-chip"><span>今日已练</span><b style="color:var(--ok)">${s.studied_today}</b></div>
      <div class="stat-chip"><span>错题本</span><b style="color:var(--bad)">${s.wrong}</b></div>
      <div class="stat-chip"><span>收藏</span><b style="color:var(--purple)">${s.fav}</b></div>`;
    return s;
  } catch (e) { return null; }
}

function loading(t = '加载中…') { app.innerHTML = `<div class="loading">${t}</div>`; }

/* ---------- 第 12 条：站内 toast（替代 alert） ----------
   success / error 两种样式，约 3.6s 自动消失，点 × 手动关闭。 */
function toast(msg, type = 'success') {
  try {
    document.querySelectorAll('.toast-host').forEach(h => { if (!h.children.length) h.remove(); });
    let host = document.querySelector('.toast-host.fill');
    if (!host) {
      host = document.createElement('div');
      host.className = 'toast-host fill';
      document.body.appendChild(host);
    }
    const el = document.createElement('div');
    el.className = 'toast ' + (type === 'error' ? 'toast-err' : 'toast-ok');
    el.setAttribute('role', type === 'error' ? 'alert' : 'status');
    el.innerHTML = `<span class="toast-ico">${type === 'error' ? '⚠' : '✓'}</span><span class="toast-msg"></span><button class="toast-x" aria-label="关闭提示">×</button>`;
    el.querySelector('.toast-msg').textContent = String(msg);
    let timer = null;
    const dismiss = () => { clearTimeout(timer); el.classList.add('toast-out'); setTimeout(() => el.remove(), 220); };
    el.querySelector('.toast-x').onclick = dismiss;
    host.appendChild(el);
    timer = setTimeout(dismiss, 3600);
  } catch (e) { /* toast 失败不影响主流程 */ }
}

/* ---------- 第 12 条：统一弹窗管理 ----------
   所有 .modal-mask 走这里创建：支持 Esc / 点遮罩 / 切路由关闭。
   dismissable=false 用于登录/设密码等强制流程弹窗（不允许随手关掉导致无 UI）。 */
const _modalCleanups = [];
function openModal(html, opts = {}) {
  document.querySelectorAll('.modal-mask').forEach(m => m.remove());
  _modalCleanups.splice(0).forEach(fn => { try { fn(); } catch (e) { } });
  const box = document.createElement('div');
  box.className = 'modal-mask';
  box.innerHTML = `<div class="modal card">${html}</div>`;
  document.body.appendChild(box);
  const dismissable = opts.dismissable !== false;
  let closed = false;
  const close = (val) => {
    if (closed) return; closed = true;
    document.removeEventListener('keydown', onKey, true);
    const i = _modalCleanups.indexOf(onRoute); if (i >= 0) _modalCleanups.splice(i, 1);
    box.remove();
    if (opts.onClose) opts.onClose(val);
  };
  const onKey = e => {
    if (e.key === 'Escape' && dismissable) { e.preventDefault(); e.stopPropagation(); close(); }
  };
  const onRoute = () => { if (dismissable) close(); };
  document.addEventListener('keydown', onKey, true);
  if (dismissable) {
    box.onclick = e => { if (e.target === box) close(); };
    _modalCleanups.push(onRoute);
    box.querySelectorAll('[data-modal-close]').forEach(el => el.onclick = () => close());
  }
  if (opts.focus) { const f = box.querySelector(opts.focus); if (f) f.focus(); }
  return { box, close };
}
/* 切路由时关闭所有可关闭弹窗（由 nav 调用）。 */
function closeModalsOnRoute() { _modalCleanups.splice(0).forEach(fn => { try { fn(); } catch (e) { } }); }

/* 站内输入弹窗（替代 prompt），返回 Promise<string|null>。 */
function promptBox(title, body, placeholder = '', okText = '确定') {
  return new Promise(resolve => {
    const m = openModal(`
      <h2 style="margin-top:0">${esc(title)}</h2>
      ${body ? `<p class="sub" style="margin-bottom:12px">${esc(body)}</p>` : ''}
      <label class="fld" style="display:block;margin-bottom:14px"><input id="pb-val" size="24" placeholder="${esc(placeholder)}"></label>
      <div class="row" style="gap:8px">
        <button class="btn ghost" id="pb-cancel" style="flex:1" data-modal-close>取消</button>
        <button class="btn danger" id="pb-ok" style="flex:1">${esc(okText)}</button>
      </div>`, { focus: '#pb-val', onClose: v => resolve(v === undefined ? null : v) });
    m.box.querySelector('#pb-ok').onclick = () => m.close(m.box.querySelector('#pb-val').value);
  });
}

/* 通用确认弹窗：返回 Promise<boolean>。走 openModal 统一管理（Esc/遮罩/切路由取消）。 */
function confirmBox(title, body, okText = '确定', cancelText = '取消') {
  return new Promise(resolve => {
    const m = openModal(`
      <h2 style="margin-top:0">${esc(title)}</h2>
      <p class="sub" style="margin-bottom:14px">${esc(body)}</p>
      <div class="row" style="gap:8px">
        <button class="btn ghost" id="cb-cancel" style="flex:1" data-modal-close>${esc(cancelText)}</button>
        <button class="btn ok" id="cb-ok" style="flex:1">${esc(okText)}</button>
      </div>`, { focus: '#cb-cancel', onClose: v => resolve(v === true) });
    m.box.querySelector('#cb-ok').onclick = () => m.close(true);
  });
}
function fatal(e) { app.innerHTML = `<div class="card" style="border-color:var(--bad)">出错了：${esc(String(e))}
  <div class="row" style="margin-top:14px"><button class="btn ghost" onclick="location.reload()">重试</button></div></div>`; }

/* 第 11 条：待自评横幅——作答已落库但未自评的题，提示并可一键补自评，
   避免记录沉底导致 SRS/错题本丢失。 */
function pendingBanner(n) {
  if (!n) return '';
  return `<div class="card" style="max-width:960px;margin:0 auto 16px;border-color:var(--warn);background:var(--soft)">
    <div class="row" style="justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px">
      <div><b style="color:var(--warn)">⏳ 有 ${n} 道题已作答但尚未自评</b>
        <div class="sub" style="margin-top:4px">作答记录已保存；补完自评才会计入复习计划与错题本。</div></div>
      <a class="btn ok" href="#/pending">去补自评 →</a>
    </div></div>`;
}

/* ---------- dashboard ---------- */
async function viewDashboard() {
  loading();
  // 美化第一批：总览加今日目标进度环 + 学习热力图（近 15 周），并行拉取避免串行等待。
  const [s, streak, heat, acc] = await Promise.all([
    API('/api/stats'), API('/api/streak'), API('/api/heatmap?days=105'), API('/api/accuracy'),
  ]);
  await refreshSide(s);
  // 美化第一批：继续学习大卡（无记录显示开始练习）
  const resumeCard = (() => {
    try {
      const o = loadSession();
      if (o && o.idx < o.queue.length) {
        const left = o.queue.length - o.idx;
        const label = MODE_LABEL[o.mode] || '练习';
        const mod = (o.cfg && o.cfg.module) || '综合';
        const pct = Math.round(o.idx / o.queue.length * 100);
        return `<div class="card resume-card" style="border-color:var(--brand);background:var(--soft)">
          <div class="row" style="justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px">
            <div style="flex:1;min-width:200px">
              <b style="font-size:17px">⏯ 继续上次刷题</b>
              <div class="sub" style="margin:6px 0">${esc(mod)} · ${esc(label)}模式 · 剩 <b>${left}</b> 题 · 上次 ${resumeAgo(o.savedAt)}</div>
              <div class="bar" style="max-width:420px"><i style="width:${pct}%"></i></div>
            </div>
            <a class="btn big ok" href="#" onclick="resumeSession();return false;">继续 →</a>
          </div></div>`;
      }
    } catch (e) { }
    return `<div class="card resume-card" style="border-color:var(--brand);background:var(--soft)">
      <div class="row" style="justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px">
        <div><b style="font-size:17px">🎯 开始今天的学习</b>
          <div class="sub" style="margin:6px 0">选一个范围，按记忆曲线开启今天的练习。</div></div>
        <a class="btn big ok" href="#/study">开始练习 →</a></div></div>`;
  })();
  // 今日目标进度环
  const goal = Math.max(1, +(streak && streak.goal) || 20), todayN = Math.max(0, +(streak && streak.today) || 0);
  const goalPct = Math.min(100, Math.round(todayN / goal * 100));
  const ring = `<div class="card goal-ring-card" style="text-align:center;max-width:230px">
    <div class="goal-ring" style="--pct:${goalPct}">
      <div class="goal-ring-in"><b>${todayN}</b><small>/ ${goal} 题</small></div></div>
    <div class="sub" style="margin:10px 0 0">今日目标 · 已完成 ${goalPct}%</div></div>`;
  // 学习热力图（近 15 周，按 reviews 日期聚合）
  const hm = {}; (heat && heat.days || []).forEach(d => hm[d.d] = d.n);
  const heatCells = (() => {
    const out = []; const now = new Date();
    const start = new Date(now); start.setDate(start.getDate() - (105 - 1));
    start.setDate(start.getDate() - start.getDay()); // 对齐周日
    for (let d = new Date(start); d <= now; d.setDate(d.getDate() + 1)) {
      const key = d.toISOString().slice(0, 10), n = hm[key] || 0;
      const lv = n >= 20 ? 4 : n >= 10 ? 3 : n >= 5 ? 2 : n >= 1 ? 1 : 0;
      out.push(`<div class="heat-cell l${lv}" title="${key}: ${n} 题"></div>`);
    }
    return out.join('');
  })();
  const accAll = (acc && acc.module || []).reduce((a, r) => ({ c: a.c + (r.c || 0), w: a.w + (r.w || 0) }), { c: 0, w: 0 });
  const accPct = (accAll.c + accAll.w) ? Math.round(accAll.c / (accAll.c + accAll.w) * 100) : 0;
  const dueMod = {}; s.due_by_module.forEach(d => dueMod[d.m] = d.n);
  const mastery = s.mastery; const mkeys = ['学习中', '初记', '短期', '长期', '稳固'];
  const maxM = Math.max(1, ...mkeys.map(k => mastery[k] || 0));
  app.innerHTML = `
  <h1>总览面板</h1><p class="sub">共 ${BOOT.total.toLocaleString()} 道行测真题 · 逐题深度标注 · 按记忆曲线安排复习</p>
  ${pendingBanner(s.pending_attempts || 0)}
  <div class="dash-top" style="display:flex;gap:16px;flex-wrap:wrap;align-items:stretch">
    <div style="flex:1;min-width:280px">${resumeCard}</div>
    ${ring}
  </div>
  <div class="grid g4" style="margin-top:16px">
    <div class="card kpi warn"><div class="n">${s.due_review}</div><div class="l">🔔 待复习</div></div>
    <div class="card kpi brand"><div class="n">${s.new.toLocaleString()}</div><div class="l">✨ 未学新题</div></div>
    <div class="card kpi ok"><div class="n">${s.studied_today}</div><div class="l">✅ 今日已练</div></div>
    <div class="card kpi purple"><div class="n">${accPct}%</div><div class="l">🎯 正确率</div></div>
  </div>
  <div class="grid g4" style="margin-top:16px">
    <a class="card kpi" href="#/wrongbook" style="text-decoration:none"><div class="n" style="color:var(--bad)">${s.wrong}</div><div class="l">📕 错题本</div></a>
    <a class="card kpi" href="#/favorites" style="text-decoration:none"><div class="n" style="color:var(--purple)">${s.fav}</div><div class="l">⭐ 我的收藏</div></a>
    <a class="card kpi" href="#/exam" style="text-decoration:none"><div class="n" style="color:var(--brand)">📝</div><div class="l">模拟考试</div></a>
    <a class="card kpi" href="#/stats" style="text-decoration:none"><div class="n" style="color:var(--warn)">📊</div><div class="l">数据统计</div></a>
  </div>
  <h2>学习热力图 · 近 15 周</h2>
  <div class="card"><div class="heatmap" style="display:flex;gap:3px;flex-wrap:nowrap;overflow-x:auto;padding:4px 0">
    ${heatCells || '<span class="sub">暂无学习记录，做题后这里会亮起来。</span>'}
  </div><div class="sub" style="margin:8px 0 0;font-size:11px">每格一天，颜色越深当天做题越多。</div></div>
  <h2>各模块进度</h2>
  <div class="grid g2">
    ${s.by_module.map(m => {
      const pct = Math.round(m.learned / m.total * 100);
      return `<div class="card"><div class="row" style="justify-content:space-between">
        <b>${esc(m.m)}</b><span class="tag">已学 ${m.learned}/${m.total} (${pct}%)</span></div>
        <div class="bar"><i style="width:${pct}%"></i></div>
        <div class="sub" style="margin:8px 0 0">今日待复习：${dueMod[m.m] || 0}</div>
        <div class="row" style="margin-top:12px">
          <a class="btn ghost" href="#/study?module=${encodeURIComponent(m.m)}">练习该模块</a></div>
      </div>`;
    }).join('')}
  </div>
  <h2>掌握度分布（按复习间隔）</h2>
  <div class="card">
    ${mkeys.map(k => `<div class="row" style="justify-content:space-between;margin:6px 0">
      <span>${k}</span><span><b>${(mastery[k] || 0).toLocaleString()}</b>
      <span style="display:inline-block;vertical-align:middle;width:180px;height:8px;background:var(--panel2);border-radius:9px;margin-left:10px">
      <span style="display:block;height:100%;width:${(mastery[k] || 0) / maxM * 100}%;background:linear-gradient(90deg,var(--brand),var(--purple));border-radius:9px"></span></span></span>
    </div>`).join('')}
  </div>
  <h2>快捷入口</h2>
  <div class="chipset">
    <a class="btn sm ok" href="#/review">🔁 复习到期 (${s.due_review})</a>
    <a class="btn sm" href="#/study">✏️ 练习新题</a>
    <a class="btn sm ghost" href="#/browse">🔎 真题浏览</a>
    <a class="btn sm ghost" href="#/kadian">🧭 考点导航</a>
    <a class="btn sm ghost" href="#/materials">📄 材料组题</a>
    <a class="btn sm ghost" href="#/doubts">❓ 疑点复核</a>
  </div>
  <div class="footer">SM-2 间隔重复 · 忘记/困难/一般/熟悉 四档自评 · 图片全程离线</div>`;
}

/* ---------- study setup ---------- */
function viewStudy() {
  const q = new URLSearchParams(location.hash.split('?')[1] || '');
  const msel = q.get('module') || '';
  const csel = q.get('category') || '';
  const ksel = q.get('kadian') || '';
  const cats = BOOT.categories.filter(c => !msel || c.module === msel);
  app.innerHTML = `
  <h1>练习新题</h1><p class="sub">选择范围后开始，系统按记忆曲线自动排入复习计划</p>
  ${ksel ? `<div class="askmodel" style="margin-bottom:14px">🎯 锁定考点：<b>${esc(ksel.split('/').pop())}</b> · <a class="linkback" href="#/study">清除筛选</a></div>` : ''}
  <div class="card" style="max-width:640px">
    <div class="filters">
      <label class="fld">模块<select id="s-mod">
        <option value="">全部</option>
        ${BOOT.modules.map(m => `<option ${m.module === msel ? 'selected' : ''} value="${esc(m.module)}">${esc(m.module)} (${m.n})</option>`).join('')}
      </select></label>
      <label class="fld">大类<select id="s-cat"><option value="">全部大类</option>
        ${cats.map(c => `<option ${c.category === csel ? 'selected' : ''} value="${esc(c.category)}">${esc(c.category)} (${c.n})</option>`).join('')}
      </select></label>
      <label class="fld">考点关键字<input id="s-kd" placeholder="如 增长率 / 图形推理" size="18" value="${esc(ksel)}"></label>
    </div>
    <div class="row"><button class="btn big ok" id="s-go">开始练习 →</button></div>
    <p class="sub" style="margin:14px 0 0">提示：新题会先以「点击作答→自评」方式学习，答错/忘记的题目会更频繁地回来。作答后可收藏、写笔记。</p>
  </div>
  <div class="card" style="max-width:640px;margin-top:16px">
    <h2 style="margin-top:0">⏱ 单题限时训练（可选）</h2>
    <div class="row" style="justify-content:space-between;margin-bottom:10px">
      <span>开启后每题倒计时，超时自动记为「超时答错」并进入错题本</span>
      <label class="switch"><input type="checkbox" id="s-limit" ${LIMIT_ON ? 'checked' : ''}><span class="slider"></span></label>
    </div>
    <div id="s-limit-box" style="${LIMIT_ON ? '' : 'display:none'}">
      <div class="grid g3">
        ${Object.entries(loadLimits()).map(([m, sec]) => `<label class="fld">${esc(m)}<input type="number" min="5" max="600" value="${sec}" data-mod="${esc(m)}" class="s-lim"></label>`).join('')}
      </div>
      <p class="sub" style="margin:10px 0 0">单位：秒。建议：言语45 / 判断40 / 数量90 / 资料60 / 常识30。</p>
    </div>
  </div>`;
  const modSel = document.getElementById('s-mod');
  modSel.onchange = () => {
    const c = document.getElementById('s-cat'); const mv = modSel.value;
    c.innerHTML = '<option value="">全部大类</option>' + BOOT.categories.filter(x => !mv || x.module === mv)
      .map(x => `<option value="${esc(x.category)}">${esc(x.category)} (${x.n})</option>`).join('');
  };
  const sLimit = document.getElementById('s-limit');
  if (sLimit) sLimit.onchange = () => {
    const box = document.getElementById('s-limit-box');
    if (box) box.style.display = sLimit.checked ? '' : 'none';
  };
  document.getElementById('s-go').onclick = () => {
    const on = sLimit ? sLimit.checked : false;
    const limits = {};
    document.querySelectorAll('.s-lim').forEach(i => { limits[i.dataset.mod] = Math.max(5, +i.value || 30); });
    saveLimits(limits); LIMIT_ON = on;
    try { localStorage.setItem('kg_limit_on', on ? '1' : '0'); } catch (e) { }
    startSession({
      mode: 'mix', module: modSel.value, category: document.getElementById('s-cat').value,
      kadian: document.getElementById('s-kd').value.trim(),
      limitOn: on, limits,
    });
  };
}

/* ---------- session ---------- */
async function startSession(cfg) {
  loading('拉取题目…');
  const p = new URLSearchParams();
  p.set('mode', cfg.mode); p.set('size', cfg.size || '20');
  // exclude 只用于新题去重；复习/错题/收藏队列里的题本来就是做过的，
  // 传了会把自己全过滤掉（Issue #1 第2点：统计有题但点进去空）。
  if (cfg.mode === 'mix' || cfg.mode === 'new' || cfg.mode === 'study') {
    p.set('exclude', loadSeen().join(','));
  }
  if (cfg.module) p.set('module', cfg.module);
  if (cfg.category) p.set('category', cfg.category);
  if (cfg.kadian) p.set('kadian', cfg.kadian);
  if (cfg.ref) p.set('ref', cfg.ref);
  if (cfg.ids && cfg.ids.length) p.set('ids', cfg.ids.join(','));
  let res;
  try { res = await API('/api/next?' + p); } catch (e) { return fatal(e); }
  if (!res.cards.length) {
    const emptyMsg = {
      review: ['没有到期需要复习的题目', '去练习一些新题，或换个范围。'],
      wrong: ['错题本是空的', '先去练习，答错的题会自动收集到这里。'],
      fav: ['还没有收藏任何题目', '练习时在答案页点「⭐ 收藏」即可加入。'],
      material: ['这组材料没有更多题目了', '回到材料组题页选别的材料。'],
    }[cfg.mode] || ['这个范围的题都学过啦', '换个模块/大类试试。'];
    app.innerHTML = `<div class="empty"><div class="big">🎉</div>
      <h2>${emptyMsg[0]}</h2><p>${emptyMsg[1]}</p>
      <div class="row"><a class="btn" href="#/study">练习新题</a><a class="btn ghost" href="#/">返回总览</a></div></div>`;
    return;
  }
  state.session = {
    mode: cfg.mode, cfg, queue: res.cards, idx: 0,
    phase: 'question', chosen: null, full: null, recallCard: null,
    attemptKey: null, correct: null, counted: false, countedKey: null, answering: false,
    tally: { done: 0, right: 0, wrong: 0 },
    marked: new Set(), limitOn: !!cfg.limitOn, limits: cfg.limits || loadLimits(),
    ids: cfg.ids || null, startTs: Date.now(), times: [], timeoutN: 0, qStart: Date.now(),
  };
  addSeen(res.cards.map(c => c.qid));
  // 做题页专用 hash：刷新/返回可恢复当前题；不触发 hashchange（replaceState）。
  try { history.replaceState(null, '', '#/session'); } catch (e) { }
  renderCard();
  saveSession();
  // 提速第3批：复习模式首题也后台预取严格卡（后续题由 doAnswer 末尾预取）。
  if (cfg.mode === 'review' && res.cards.length) {
    const first = res.cards[0];
    API('/api/question?id=' + first.id + '&reveal=0')
      .then(d => { if (d && d.card && state.session) state.session.prefetch = { qid: first.id, card: d.card }; })
      .catch(() => { });
  }
}

/* 选项正文：题库里部分选项的 label/html 就是字母本身（如 'A'），
   前面已有 <span class="k">A</span>，正文再显示一次会变成「A A」重复字母。
   这里当正文恰好等于选项 key 时留空，只保留左侧字母徽标。（纯显示修正，不碰判分） */
function optBody(o) {
  const raw = String(o.html || esc(o.label || '') || '').trim();
  return raw === String(o.key || '') ? '' : raw;
}

function renderCard(preserve) {
  const S = state.session; const c = S.queue[S.idx];
  if (!c) { clearSession(); setStudyChrome(false); return finishSession(); }
  setStudyChrome(true);
  // 第 11 条：preserve=true（详情返回/刷新恢复）时保留已作答态，不重置；
  // 正常进入下一题（doGrade/startSession）才清空。计时起点总是重置，避免陈旧倒计时。
  if (!preserve) {
    S.phase = 'question'; S.chosen = null; S.full = null; S.attemptKey = null;
    // 收尾修复：每题独立的计数标志必须随新题重置，否则下一题沿用上一题 counted=true
    // 会跳过 doAnswer 的 tally 累加（表现为答对不累加、页头停在旧值）。
    S.counted = false; S.countedKey = null; S.correct = null; S.answering = false; S.recallCard = null;
  }
  S.qStart = Date.now(); S.optsReady = false;
  const hasMat = !!c.material; window.__curMatRaw = c.material;
  // 复习回忆阶段（未作答）隐藏问法提示与"已复核"标记——这些属于答案相关线索。
  const revealHints = (S.mode !== 'review') || (S.phase === 'answer');
  app.innerHTML = `
  <div class="progress"><div class="pp-main"><span id="pp-txt">${S.idx + 1} / ${S.queue.length} &nbsp;·&nbsp; ${MODE_LABEL[S.mode] || '练习'}模式
    &nbsp;·&nbsp; 本次对 <b id="pp-right" style="color:var(--ok)">${S.tally.right}</b> 错 <b id="pp-wrong" style="color:var(--bad)">${S.tally.wrong}</b>${S.timeoutN ? ` &nbsp;·&nbsp; <b id="pp-timeout" style="color:var(--warn)">超时 ${S.timeoutN}</b>` : ''}</span>
    <div class="pbar"><i style="width:${S.idx / S.queue.length * 100}%"></i></div></div>
    <div id="ctime-box"></div></div>
  <div class="qhead">
    <span class="tag">${esc(c.module)}/${esc(c.category)}</span>
    <span class="tag">${esc(c.region || '?')} ${esc(c.year || '')}</span>
    <span class="tag" title="${esc(c.kadian)}">${esc((c.kadian || '').split('/').pop().slice(0, 22))}</span>
    <button class="qtool ${S.marked.has(c.id) ? 'on' : ''}" id="t-mark" title="临时标记本题（仅本组有效，便于复盘）" aria-label="临时标记本题">⚑ ${S.marked.has(c.id) ? '已标记' : '标记'}</button>
    <a class="linkback" href="#/detail?id=${c.id}&from=session">查看完整标注</a>
    ${(c.verified && revealHints) ? `<span class="tag vbadge" title="该题答案已经过联网权威来源核实，可信">✅ 已联网复核</span>` : ''}
  </div>
  ${c.module === '资料分析' && !hasMat ? `<div class="material-wrap mat-missing">⚠️ 本题材料缺失（原始数据未收录），可到「材料组题」模式换其他材料组练习</div>` : ''}
  ${hasMat ? `<details class="material-wrap" open><summary style="cursor:pointer;color:var(--brand);margin-bottom:8px">📄 给定材料 <span class="m-hint">（疑点提示将在作答后显示）</span></summary><div class="material" id="mat-stripped">${stripCallouts(c.material)}</div></details>` : ''}
  ${(c.ask_model && revealHints) ? `<div class="askmodel">💡 问法模型：${esc(c.ask_model)}</div>` : ''}
  <div class="stem">${c.stem || '<i>（题干为图片，见下方选项）</i>'}</div>
  <div id="opts"></div>
  <div id="act"></div>`;
  renderOptions();
  // 功能3：临时标记按钮（就地切换，不重渲染以免丢失已揭示答案）
  const mb = document.getElementById('t-mark');
  if (mb) mb.onclick = (e) => {
    const on = S.marked.has(c.id);
    if (on) S.marked.delete(c.id); else S.marked.add(c.id);
    e.currentTarget.classList.toggle('on', !on);
    e.currentTarget.textContent = on ? '⚑ 标记' : '⚑ 已标记';
  };
  // 功能2：单题限时倒计时
  const answerable = S.mode !== 'review';
  if (S.limitOn && answerable && S.phase === 'question') {
    const sec = (S.limits && S.limits[c.module]) || LIMIT_DEFAULT[c.module] || 45;
    startLimitTimer(sec);
  } else {
    const cb = document.getElementById('ctime-box'); if (cb) cb.innerHTML = '';
    stopLimitTimer();
  }
}

function renderOptions() {
  const S = state.session, c = S.queue[S.idx], box = document.getElementById('opts');
  const review = S.mode === 'review';
  // 复习两步：第一步(question/recall)用严格卡的选项(无答案标记)；第二步(answer)用 full。
  const rev = S.full || S.recallCard;
  const opts = rev ? rev.options : c.options;
  if (!opts || !opts.length) { box.innerHTML = ''; }
  else if (review && S.phase === 'question') {
    // 复习第一步：回忆阶段——只给题干，不给选项，也不给问法提示/复核标记（见 renderCard）。
    box.innerHTML = `<div class="row"><button class="btn" id="btn-reveal">🧠 我已回忆好，显示选项作答</button></div>`;
    document.getElementById('btn-reveal').onclick = () => doReveal(true);
  } else {
    const inProgress = (S.phase === 'question' || S.phase === 'recall');
    box.innerHTML = `<div class="opts">` + opts.map(o => {
      let cls = 'opt';
      if (S.phase === 'answer') {
        if (o.is_answer) cls += ' show-ans';
        if (S.chosen === o.key && !o.is_answer) cls += ' wrong';
        if (S.chosen === o.key && o.is_answer) cls += ' correct';
      }
      const clickable = (inProgress && !o.is_answer);
      // 第 15 条无障碍：可作答选项给 button 语义（role/tabindex/aria-label）+ 键盘可用。
      const a11y = clickable ? ` role="button" tabindex="0" aria-label="选项 ${esc(o.key)}"` : '';
      return `<div class="${cls}" ${clickable ? `data-key="${o.key}"` : ''}${a11y}>
        <span class="k" aria-hidden="true">${o.key}</span><span class="body">${optBody(o)}</span>
        ${S.phase === 'answer' && o.is_answer ? '<span style="color:var(--ok);font-weight:800">✔ 正确</span>' : ''}
      </div>`;
    }).join('') + `</div>`;
    if (inProgress) {
      box.querySelectorAll('.opt[data-key]').forEach(el => {
        el.onclick = () => doAnswer(el.dataset.key);
        el.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); doAnswer(el.dataset.key); } };
      });
    }
  }
  renderAct();
}

function renderAct() {
  const S = state.session; const act = document.getElementById('act'); if (!act) return;
  const answerable = S.mode !== 'review';
  if (S.phase === 'question') {
    if (answerable) act.innerHTML = `<p class="sub" style="margin-top:14px">👆 点击上方选项作答</p>`;
    return;
  }
  if (S.phase === 'recall') {
    act.innerHTML = `<p class="sub" style="margin-top:14px">👆 回忆完毕，点击上方选项作答（提交后才显示解析）</p>`;
    return;
  }
  const f = S.full;
  const isRight = answerable ? (S.chosen === f.answer) : null;
  // 第 11 条：计数在 doAnswer 落库时即时更新一次（S.counted 去重），
  // 不再随渲染累加——避免刷新/重渲染重复计数。
  act.innerHTML = `
    <div class="qtools">
      <button class="qtool ${f.fav ? 'on' : ''}" id="t-fav" aria-label="收藏本题">${f.fav ? '★ 已收藏' : '☆ 收藏'}</button>
      <button class="qtool" id="t-note" aria-label="打开笔记">📝 笔记</button>
      <button class="qtool" id="t-detail" aria-label="查看完整标注">🔍 完整标注</button>
    </div>
    <div class="answer-line ${answerable ? (isRight ? 'right' : 'wrong') : ''}">
      ${!answerable ? '正确答案：<b>' + esc(f.answer) + '</b>' : (isRight ? '✓ 答对了，正确答案 ' + esc(f.answer) : '✗ 答错了，正确答案是 ' + esc(f.answer) + '，你选了 ' + esc(S.chosen || '—'))}
    </div>
    <div id="note-area"></div>
    <div class="reveal">
      ${f.mother ? `<div class="sec mother"><h4>🧩 母题抽象</h4>${inlineMd(f.mother)}</div>` : ''}
      ${f.reasoning ? `<div class="sec"><h4>🔗 推理链</h4>${inlineMd(f.reasoning)}</div>` : ''}
      ${f.fastest ? `<div class="sec fastest"><h4>⚡ 最快解法</h4>${inlineMd(f.fastest)}</div>` : ''}
      ${f.pitfalls ? `<div class="sec pitfalls"><h4>⚠ 易错点</h4>${inlineMd(f.pitfalls)}</div>` : ''}
      ${f.analysis ? `<div class="sec"><h4>📘 官方解析</h4>${f.analysis}</div>` : ''}
      ${f.doubt ? `<div class="sec doubt"><h4>❓ 疑点待复核</h4>${inlineMd(f.doubt)}</div>` : ''}
      ${f.verified ? `<div class="sec verified">
        <h4>✅ 联网复核结论${f.verified.status === 'confirmed' ? '（官方答案确认无误）' : ''}</h4>
        <p>经权威来源核实，本题正确答案为 <b>${esc(f.verified.answer || '')}</b>。</p>
        ${f.verified.supplement ? `<p><b>补全的数据链</b>：${esc(f.verified.supplement)}</p>` : ''}
        ${f.verified.reasoning ? `<p>${esc(f.verified.reasoning)}</p>` : ''}
        ${f.verified.source_url ? `<p class="vsrc">来源：<a href="${esc(f.verified.source_url)}" target="_blank" rel="noopener">${esc(f.verified.source_name || '查看来源')}</a></p>` : ''}
      </div>` : ''}
    </div>
    <div class="grade">
      <button class="g-again" data-g="1">忘记<small>again · 马上重来</small></button>
      <button class="g-hard" data-g="3">困难<small>hard</small></button>
      <button class="g-good" data-g="4">一般<small>good · 记住了</small></button>
      <button class="g-easy" data-g="5">熟悉<small>easy · 轻松</small></button>
    </div>
    <p class="sub" style="margin-top:10px">按你的真实记忆强度自评（键盘 1/2/3/4 亦可）。系统将据此计算下次复习间隔。</p>`;
  // 手机端自评区吸底：答后把正确项滚到视口内（尤其答错时正确项常在 C/D 被遮住）。
  if (window.matchMedia && window.matchMedia('(max-width:640px)').matches) {
    const right = act.parentElement.querySelector('.opt.show-ans') || act.parentElement.querySelector('.answer-line');
    if (right) {
      if (right.scrollIntoView) right.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }
  act.querySelectorAll('.grade button').forEach(b => b.onclick = () => doGrade(+b.dataset.g));
  document.getElementById('t-fav').onclick = (e) => {
    // 提速第2批：乐观 UI —— 立即改视觉，后台落库，失败回滚。
    const on = !f.fav, id = c2id(), btn = document.getElementById('t-fav');
    const prev = f.fav;
    f.fav = on ? 1 : 0;
    btn.classList.toggle('on', !!on); btn.textContent = on ? '★ 已收藏' : '☆ 收藏';
    toast(on ? '已收藏 ✓' : '已取消收藏', 'success');
    refreshSide(null, true);
    POST('/api/fav', { id, on }).catch(() => {
      f.fav = prev;   // 回滚
      const b = document.getElementById('t-fav');
      if (b) { b.classList.toggle('on', !!prev); b.textContent = prev ? '★ 已收藏' : '☆ 收藏'; }
      toast('收藏保存失败，已恢复', 'error');
    });
  };
  document.getElementById('t-note').onclick = () => toggleNote();
  document.getElementById('t-detail').onclick = () => { location.hash = '#/detail?id=' + c2id() + '&from=session'; };
}
function c2id() { return state.session.queue[state.session.idx].id; }

function toggleNote() {
  const area = document.getElementById('note-area'); if (!area) return;
  if (area.dataset.open === '1') { area.innerHTML = ''; area.dataset.open = '0'; return; }
  const f = state.session.full;
  area.dataset.open = '1';
  area.innerHTML = `<div class="note-box"><h4>📝 我的笔记</h4>
    <textarea id="note-ta" placeholder="写下你的思路、易错提醒、秒杀技巧…">${esc(f.note || '')}</textarea>
    <div class="row"><span class="note-saved" id="note-saved">${f.note_updated ? '上次保存 ' + esc(fmtNoteTime(f.note_updated)) : ''}</span>
    <button class="btn sm ok" id="note-save">保存笔记</button></div></div>`;
  document.getElementById('note-save').onclick = () => {
    // 提速第2批：乐观 UI —— 立即显示"已保存"，后台落库，失败提示可重试。
    const text = document.getElementById('note-ta').value.trim();
    const prev = f.note, id = c2id();
    f.note = text;
    const label = document.getElementById('note-saved');
    label.textContent = text ? '已保存 ' + fmtNoteTime(new Date().toISOString()) : '已清空笔记';
    toast(text ? '笔记已保存 ✓' : '笔记已清空', 'success');
    POST('/api/note', { id, text }).catch(() => {
      f.note = prev;   // 回滚
      if (label) label.textContent = '保存失败，请重试';
      toast('笔记保存失败，请重试', 'error');
    });
  };
}

/* 第 11 条：随机 UUID v4（attempt_key）。crypto.randomUUID 不可用时的降级实现。 */
function uuidv4() {
  try { if (crypto && crypto.randomUUID) return crypto.randomUUID(); } catch (e) { }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
    const r = Math.random() * 16 | 0, v = c === 'x' ? r : (r & 0x3 | 0x8);
    return v.toString(16);
  });
}

/* 提速第3批：复习模式作答后，后台预取下一题的严格卡（reveal=0，绝不含答案）。
   缓存只存 {qid, card}，切题后 doReveal 命中即用，省一次公网往返。
   严格安全：只取 reveal=0；非复习模式不预取（其切题本就零请求）。 */
function prefetchNextCard() {
  const S = state.session;
  if (!S || S.mode !== 'review') return;         // 仅复习模式需要 reveal=0 卡
  const next = S.queue[S.idx + 1];
  if (!next) return;                             // 到本组末尾，交给 moreCards 处理
  if (S.prefetch && S.prefetch.qid === next.id) return;   // 已预取过，不重复
  API('/api/question?id=' + next.id + '&reveal=0')
    .then(d => { if (d && d.card) S.prefetch = { qid: next.id, card: d.card }; })
    .catch(() => { });                            // 预取失败静默，回退到按需请求
}

/* 复习第一步：拉严格卡（reveal=0，无答案/ask_model/verified），只显示选项供回忆作答。
   这一步不落库、不显示对错。真正作答由 doAnswer 完成。 */
async function doReveal(showOptionsOnly) {
  const S = state.session, c = S.queue[S.idx];
  // 提速第3批：命中预取缓存直接用（且 qid 必须一致，防止切题后错配）。
  if (S.prefetch && S.prefetch.qid === c.id && S.prefetch.card) {
    S.recallCard = S.prefetch.card;
    S.prefetch = null;                            // 一次性消费
  } else {
    try {
      const d = await API('/api/question?id=' + c.id + '&reveal=0');
      S.recallCard = d.card;
    } catch (e) { return fatal(e); }
  }
  if (showOptionsOnly) { S.phase = 'recall'; renderOptions(); return; }
  try { const d = await API('/api/question?id=' + c.id); S.full = d.card; } catch (e) { return fatal(e); }
  S.phase = 'answer'; renderOptions();
}

/* 第 11 条：作答即落库。点击选项瞬间 POST /api/answer（服务端判分写 attempts），
   随后拉完整解析(reveal=1)显示；本次对/错计数即时更新一次（S.counted 去重）。
   重复点击/改选由服务端按 attempt_key 锁定，不重复计分。 */
async function doAnswer(key) {
  const S = state.session, c = S.queue[S.idx];
  if (S.phase === 'answer' || S.answering) return;   // 已作答/正在提交：忽略（防改选/重复）
  S.answering = true;
  stopLimitTimer();
  S.chosen = key;
  if (!S.attemptKey) S.attemptKey = uuidv4();
  // 提速第1批：判分落库与拉完整解析互不依赖，并行发出省一次公网往返。
  // answerP 失败静默降级（同原 try/catch）；cardP 失败仍走 fatal（同原逻辑）。
  let card = null, cardErr = null;
  const answerP = POST('/api/answer', { id: c.id, choice: key, attempt_key: S.attemptKey })
    .then(res => { if (typeof res.correct === 'number') S.correct = res.correct; }).catch(() => {});
  const cardP = API('/api/question?id=' + c.id)
    .then(d => { card = d; }).catch(e => { cardErr = e; });
  await answerP;   // 判分一回来就更新计数，解析在后台并行拉取（总耗时 = 两者较慢者）
  // 计数即时更新：以 attemptKey 判重（每题一个 UUID，天然幂等），
  // 不依赖 counted 布尔——避免任何路径漏重置导致答对方向漏计。
  if (S.countedKey !== S.attemptKey) {
    const right = S.correct != null ? (S.correct === 1) : (key === (S.recallCard || S.full || {}).answer);
    S.tally.done++; if (right) S.tally.right++; else S.tally.wrong++;
    S.countedKey = S.attemptKey;
    S.counted = true;
  }
  // 收尾2：页头对/错计数即时更新，不等下一题/刷新。
  const pr = document.getElementById('pp-right'), pw = document.getElementById('pp-wrong');
  if (pr) pr.textContent = S.tally.right;
  if (pw) pw.textContent = S.tally.wrong;
  await cardP;
  if (cardErr) { S.answering = false; return fatal(cardErr); }
  S.full = card ? card.card : undefined;   // 与原 `S.full = d.card` 一致（401 时 d={} 也不 fatal）
  S.phase = 'answer'; S.answering = false; S.recallCard = null;
  refreshSide(null, true);   // 收尾2：侧栏统计即时刷新（今日已练计入 attempt）
  renderOptions();
  saveSession();
  prefetchNextCard();        // 提速第3批：后台预取下一题严格卡（用户正看解析，不占等待）
}

/* 提速第2批：乐观 UI —— 点自评后立即切下一题，grade 落库转后台异步。
   服务端 api_grade 对 attempt_key 完全幂等（重复提交返回 duplicate，不重算间隔），
   故后台失败可安全重试；这是原 `await POST` 吞错语义的超集，不破坏 SRS/计数。
   refreshSide 移到落库成功后执行，保证侧栏统计读到最新状态。 */
async function doGrade(g) {
  const S = state.session, c = S.queue[S.idx];
  const dur = Date.now() - (S.qStart || Date.now());
  S.times.push(dur); stopLimitTimer();
  // 第 11 条：自评带 attempt_key（服务端校验归属/qid/档位且幂等，间隔只算一次）。
  // 旧会话（恢复的 v1 无 attemptKey）则退回原单步 grade，保证兼容。
  const body = { id: c.id, grade: g, choice: S.chosen || '' };
  if (S.attemptKey) body.attempt_key = S.attemptKey;
  // 后台落库：失败重试 1 次（幂等安全）；仍失败则提示，不阻塞做题。
  // 批3：根据服务端 srs_applied/day_dup 给真实反馈——同日重复只记轨迹时明确
  // 提示"今日已计入 SRS"，答错覆盖时提示"本次答错已重置复习"，绝不误报已推进。
  const noteGrade = (res) => {
    if (!res || res.duplicate) return;              // 连点重复自评不提示
    if (res.day_dup && res.srs_applied && res.correct === 0) {
      toast('本次答错已重置复习', 'error');
    } else if (res.day_dup && !res.srs_applied) {
      toast('今日已计入 SRS，本次仅记录作答、不重复推进', 'success');
    }
  };
  POST('/api/grade', body)
    .then(res => { noteGrade(res); refreshSide(null, true); })
    .catch(() => POST('/api/grade', body)
      .then(res => { noteGrade(res); refreshSide(null, true); })
      .catch(() => toast('自评保存失败，请检查网络', 'error')));
  S.idx++;
  if (S.idx >= S.queue.length) { await moreCards(); }
  renderCard();
  saveSession();
}

/* ---------- 功能2：限时模式倒计时 / 超时自动判错 ---------- */
function startLimitTimer(sec) {
  stopLimitTimer();
  const S = state.session; if (!S) return;
  S.limitSec = sec; S.limitDeadline = Date.now() + sec * 1000;
  const box = document.getElementById('ctime-box'); if (!box) return;
  box.innerHTML = `<div class="ctime" id="ctime"><span id="ctime-n">${sec}</span></div>`;
  tickLimit();
  S.limitInterval = setInterval(tickLimit, 200);
}
function stopLimitTimer() {
  const S = state.session;
  if (S && S.limitInterval) { clearInterval(S.limitInterval); S.limitInterval = null; }
  if (S) S.limitDeadline = 0;
}
function tickLimit() {
  const S = state.session; if (!S || !S.limitDeadline) return;
  const remain = Math.max(0, (S.limitDeadline - Date.now()) / 1000);
  const el = document.getElementById('ctime'); if (!el) return;
  const pct = Math.max(0, Math.min(100, remain / (S.limitSec || 1) * 100));
  el.style.setProperty('--v', pct.toFixed(1));
  el.classList.toggle('low', remain <= 10);
  const n = document.getElementById('ctime-n'); if (n) n.textContent = Math.ceil(remain);
  if (remain <= 0) { stopLimitTimer(); timeoutCurrent(); }
}
async function timeoutCurrent() {
  const S = state.session, c = S.queue[S.idx];
  if (!S || !c || S.phase === 'answer' || S.answering) return;
  S.answering = true;
  const dur = Date.now() - (S.qStart || Date.now());
  S.times.push(dur); stopLimitTimer();
  // 第 11 条：超时也走「作答即落库」——空选择落 attempt（服务端判错），再带 key 自评。
  if (!S.attemptKey) S.attemptKey = uuidv4();
  const akey = S.attemptKey, qid = c.id;
  // 提速第2批：先立即切题，落库转后台。grade 依赖 answer 先写入 attempt，
  // 故放在 answer 的 .then 里串行发出（服务端幂等，失败可安全重试）。
  POST('/api/answer', { id: qid, choice: '', attempt_key: akey, timeout: 1 })
    .then(() => POST('/api/grade', { id: qid, grade: 1, timeout: 1, attempt_key: akey }))
    .then(res => {
      if (res && res.day_dup && res.srs_applied && res.correct === 0) toast('本次答错已重置复习', 'error');
      else if (res && res.day_dup && !res.srs_applied) toast('今日已计入 SRS，本次仅记录作答', 'success');
      refreshSide(null, true);
    })
    .catch(() => toast('超时记录保存失败，请检查网络', 'error'));
  S.tally.done++; S.tally.wrong++; S.timeoutN = (S.timeoutN || 0) + 1;
  S.counted = true; S.countedKey = akey; S.answering = false;
  S.idx++;
  if (S.idx >= S.queue.length) { await moreCards(); }
  renderCard();
  saveSession();
}

async function moreCards() {
  const S = state.session, p = new URLSearchParams();
  p.set('mode', S.mode); p.set('size', '20');
  const cfg = S.cfg || {};
  if (cfg.module) p.set('module', cfg.module);
  if (cfg.category) p.set('category', cfg.category);
  if (cfg.kadian) p.set('kadian', cfg.kadian);
  if (cfg.ref) p.set('ref', cfg.ref);
  let res = { cards: [] }; try { res = await API('/api/next?' + p); } catch (e) { }
  if (res.cards.length) { S.queue = res.cards; S.idx = 0; }
}

async function finishSession() {
  const S = state.session;
  const total = S.tally.done, right = S.tally.right, wrong = S.tally.wrong;
  const acc = total ? Math.round(right / total * 100) : 0;
  const marked = S.marked ? Array.from(S.marked) : [];
  let timing = '';
  if (S.limitOn && S.times && S.times.length) {
    const sum = S.times.reduce((a, b) => a + b, 0);
    const avg = sum / S.times.length / 1000;
    const tm = Math.floor(sum / 1000 / 60), ts = Math.round(sum / 1000 % 60);
    // 功能2：正确率对比（本次限时 vs 平时不限时整体）
    let cmp = '';
    try {
      const accData = await API('/api/accuracy');
      let c = 0, w = 0;
      (accData.module || []).forEach(m => { c += (m.c || 0); w += (m.w || 0); });
      const baseAcc = (c + w) ? Math.round(c / (c + w) * 100) : null;
      if (baseAcc !== null) {
        const diff = acc - baseAcc;
        const cls = diff >= 0 ? 'var(--ok)' : 'var(--bad)';
        cmp = `<p style="margin-top:6px">平时不限时正确率 <b style="color:var(--muted)">${baseAcc}%</b> · 本次限时 <b style="color:${cls}">${acc}%</b>（${diff >= 0 ? '+' : ''}${diff}）</p>`;
      }
    } catch (e) { }
    timing = `<p>总用时 ${tm} 分 ${ts} 秒 · 平均单题 ${avg.toFixed(1)}s · 本组正确率 <b style="color:${acc >= 60 ? 'var(--ok)' : 'var(--warn)'}">${acc}%</b>${S.timeoutN ? ` · 超时 <b style="color:var(--bad)">${S.timeoutN}</b> 次` : ''}</p>${cmp}`;
  }
  app.innerHTML = `<div class="empty"><div class="big">🏁</div>
    <h2>本组完成！</h2>
    <p>本轮练习 ${total} 题 · 对 ${right} · 错 ${wrong}</p>
    ${timing}
    ${marked.length ? `<div class="card" style="max-width:560px;margin:10px auto 0;text-align:left">
      <h3 style="margin:0 0 6px">⚑ 本组标记的题（${marked.length}）</h3>
      <p class="sub" style="margin:0 0 12px">这些标记仅在本组有效，退出后清除。可一键进入复盘模式单独重做。</p>
      <button class="btn warn" onclick="startSession({mode:'ids',ids:[${marked.join(',')}]})">▶ 复盘标记题（${marked.length}）</button>
    </div>` : ''}
    <div class="row"><a class="btn ok" href="#/review">继续复习到期</a>
      <a class="btn" href="#/study">练习更多新题</a>
      <a class="btn ghost" href="#/wrongbook">看错题本</a>
      <a class="btn ghost" href="#/">返回总览</a></div></div>`;
}

/* keyboard */
document.addEventListener('keydown', (e) => {
  const typing = e.target && (e.target.tagName === 'TEXTAREA' || e.target.tagName === 'INPUT');
  if (typing) return;
  const S = state.session;
  if (S && document.getElementById('opts')) {
    const answerable = S.mode !== 'review';
    if (S.phase === 'question' || S.phase === 'recall') {
      // 第 11 条：作答即落库——键盘 A-D 直接 doAnswer；复习第一步(question)空格/回车先显示选项。
      const letter = e.key.length === 1 && 'ABCD'.includes(e.key.toUpperCase());
      if (letter && (answerable || S.phase === 'recall')) {
        const o = (S.recallCard || S.queue[S.idx]).options.find(x => x.key.toUpperCase() === e.key.toUpperCase());
        if (o && !o.is_answer) { e.preventDefault(); doAnswer(o.key); }
      } else if ((e.key === ' ' || e.key === 'Enter') && !answerable && S.phase === 'question') {
        e.preventDefault(); doReveal(true);
      }
    } else if (S.phase === 'answer') {
      const map = { '1': 1, '2': 3, '3': 4, '4': 5 };
      if (map[e.key]) { e.preventDefault(); doGrade(map[e.key]); }
    }
  }
  // 第 10 条：模考键盘 A-D 作答 / ←→ 切题；弹窗打开时不抢按键
  const E = state.exam;
  if (E && !E.submitted && !document.querySelector('.modal-mask')) {
    if (e.key.length === 1 && 'ABCD'.includes(e.key.toUpperCase())) {
      const it = E.items[E.cur]; const o = it && it.card.options.find(x => x.key.toUpperCase() === e.key.toUpperCase());
      if (o) {
        e.preventDefault(); it.chosen = o.key; saveExamDraft(); renderExam();
        return;
      }
    }
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault(); examGoto(E.cur + (e.key === 'ArrowRight' ? 1 : -1));
    }
  }
});

/* ---------- browse ---------- */
async function viewBrowse(extra) {
  const q = new URLSearchParams(location.hash.split('?')[1] || '');
  // 第 15 条：kadian 走精确匹配（与考点导航题数口径一致）；q 仍是题干/考点模糊关键词。
  const f = { module: q.get('module') || '', category: q.get('category') || '', region: q.get('region') || '', year: q.get('year') || '', kadian: q.get('kadian') || '', q: q.get('q') || '', only: q.get('only') || '', page: +(q.get('page') || 1) };
  app.classList.remove('show-answers');
  loading('查询中…');
  const [fac, res] = await Promise.all([API('/api/facets'), API('/api/browse?' + buildQ(f))]);
  const heading = f.only === 'wrong' ? '错题本' : f.only === 'fav' ? '我的收藏' : '真题浏览';
  const actionBtn = f.only === 'wrong' ? `<a class="btn ok" href="#" onclick="startSession({mode:'wrong'});return false;">▶ 只练错题</a>`
    : f.only === 'fav' ? `<a class="btn ok" href="#" onclick="startSession({mode:'fav'});return false;">▶ 只练收藏</a>` : '';
  app.innerHTML = `
  <h1>${heading}</h1><p class="sub">共匹配 ${res.total.toLocaleString()} 题 · 点击查看全部深度标注</p>
  ${f.kadian ? `<div class="askmodel" style="margin-bottom:12px">🎯 限定考点：<b>${esc(f.kadian.split('/').pop())}</b>（共 ${res.total.toLocaleString()} 题，与考点导航一致）<a class="linkback" href="#/browse" style="margin-left:10px">清除</a></div>` : ''}
  <div class="card" style="margin-bottom:16px">
    <h2 style="margin-top:0">🔍 统一筛选</h2>
    <div class="filters">
      <label class="fld">关键词<input id="b-q" size="22" placeholder="题干 / 考点关键字" value="${esc(f.q)}"></label>
      <label class="fld">模块<select id="b-mod"><option value="">全部</option>
        ${BOOT.modules.map(m => `<option ${f.module === m.module ? 'selected' : ''}>${esc(m.module)}</option>`).join('')}</select></label>
      <label class="fld">大类<select id="b-cat"><option value="">全部</option>
        ${BOOT.categories.map(c => `<option ${f.category === c.category ? 'selected' : ''} value="${esc(c.category)}">${esc(c.category)}</option>`).join('')}</select></label>
      <label class="fld">地区<select id="b-region"><option value="">全部</option>
        ${fac.regions.map(r => `<option ${f.region === r ? 'selected' : ''}>${esc(r)}</option>`).join('')}</select></label>
      <label class="fld">年份<select id="b-year"><option value="">全部</option>
        ${fac.years.map(y => `<option ${f.year === y ? 'selected' : ''}>${esc(y)}</option>`).join('')}</select></label>
      <label class="inline-check"><input type="checkbox" id="b-show-ans"> 显示答案</label>
      <button class="btn" id="b-go">筛选 / 搜索</button>
    </div>
    <div id="search-hist" class="chipset" style="margin:6px 0 12px"></div>
    <div id="search-results"></div>
  </div>
  ${actionBtn ? `<div class="row" style="margin-bottom:14px">${actionBtn}</div>` : ''}
  <div class="card listcard" style="padding:0;overflow:auto"><table class="rtable"><thead><tr>
    <th>考点 / 大类</th><th>地区</th><th>年份</th><th class="answer-col">答</th><th>对错</th><th>状态</th><th>下次复习</th><th>★</th><th></th></tr></thead><tbody>
    ${res.rows.map(r => `<tr class="row-link" onclick="location.hash='#/detail?id=${r.id}'">
      <td data-label="考点" class="c-main"><b>${esc((r.kadian || '').split('/').pop().slice(0, 30))}</b><br><span class="tag">${esc(r.module)}/${esc(r.category)}</span></td>
      <td data-label="地区">${esc(r.region)}</td><td data-label="年份">${esc(r.year)}</td>
      <td data-label="答案" class="c-ans answer-col"><span style="color:var(--ok);font-weight:800" class="ans-val">${esc(r.answer)}</span></td>
      <td data-label="对/错"><span style="color:var(--ok)">${r.correct || 0}</span>/<span style="color:var(--bad)">${r.wrong || 0}</span></td>
      <td data-label="状态"><span class="tag ${esc(r.status)}">${{ new: '未学', learning: '学习中', review: '复习中' }[r.status] || r.status}</span></td>
      <td data-label="下次复习">${r.status === 'new' ? '—' : esc(r.due) + (r.due <= BOOT.today ? ' ⏰' : '')} ${r.interval ? '<span class="tag">' + r.interval + 'd</span>' : ''}</td>
      <td data-label="收藏">${r.fav ? '★' : ''}</td>
      <td class="c-act"><a class="linkback" href="#/detail?id=${r.id}" onclick="event.stopPropagation()">详情</a></td></tr>`).join('')}
  </tbody></table></div>
  ${pager(res.total, f.page, f)}`;
  const applyFilters = () => {
    const nf = { module: val('b-mod'), category: val('b-cat'), region: val('b-region'), year: val('b-year'), q: val('b-q'), only: f.only, page: 1 };
    const next = '#/browse?' + buildQ(nf);
    if (location.hash === next) runSearch(); else location.hash = next;
  };
  document.getElementById('b-go').onclick = applyFilters;
  const sq = document.getElementById('b-q');
  if (sq) sq.addEventListener('keydown', e => { if (e.key === 'Enter') applyFilters(); });
  const ansToggle = document.getElementById('b-show-ans');
  if (ansToggle) ansToggle.onchange = () => { app.classList.toggle('show-answers', ansToggle.checked); };
  renderSearchHist();
  if (f.q) runSearch();
}
/* ---------- 功能4：题干关键词搜题 ---------- */
function jq(s) { return JSON.stringify(s); }
async function runSearch() {
  const kw = val('b-q');
  if (!kw || !kw.trim()) { const b = document.getElementById('search-results'); if (b) b.innerHTML = '<div class="sub">输入关键词后回车或点击筛选</div>'; return; }
  const term = kw.trim();
  pushSearchHist(term); renderSearchHist();
  const p = new URLSearchParams();
  p.set('q', term); p.set('size', '30');
  ['module:b-mod', 'category:b-cat', 'region:b-region', 'year:b-year'].forEach(pair => {
    const [key, id] = pair.split(':'); const v = val(id); if (v) p.set(key, v);
  });
  const res = await API('/api/search?' + p);
  const box = document.getElementById('search-results'); if (!box) return;
  if (!res.rows.length) { box.innerHTML = `<div class="empty" style="padding:20px">没有匹配「${esc(term)}」的题干</div>`; return; }
  box.innerHTML = `<p class="sub">匹配 ${res.total} 题（显示前 ${res.rows.length} 条）· 点击卡片看完整标注</p>` +
    res.rows.map(r => `<div class="card kd-card" style="margin-bottom:10px;cursor:pointer" onclick="location.hash='#/detail?id=${r.id}'">
      <div class="row" style="justify-content:space-between"><b>${esc((r.kadian || '').split('/').pop().slice(0, 30))}</b>
        <span class="tag">${esc(r.module)}/${esc(r.category)} · ${esc(r.region)} ${esc(r.year)}</span></div>
      <div class="sub" style="margin:6px 0">${esc(r.snippet)}…</div>
      <div class="row" style="gap:6px">
        <span class="tag ${r.status === 'new' ? 'new' : r.status}">${{ new: '未学', learning: '学习中', review: '复习中' }[r.status] || r.status}</span>
        ${r.wrong ? '<span class="tag learning">曾答错</span>' : ''}${r.fav ? '<span class="tag review">★</span>' : ''}
        <span class="sub ans-hidden" style="margin:0">正确答案 ${esc(r.answer)}</span></div>
    </div>`).join('');
}
function renderSearchHist() {
  const box = document.getElementById('search-hist'); if (!box) return;
  const h = loadSearchHist();
  box.innerHTML = h.length ? ('<span class="sub" style="margin:0 8px 0 0">最近搜索：</span>' + h.map(k => `<button class="qtool" onclick="fillSearch(${jq(k)})">${esc(k)}</button>`).join('')) : '';
}
function fillSearch(k) { const i = document.getElementById('b-q'); if (i) i.value = k; runSearch(); }

async function viewWrongbook() {
  loading();
  const st = await API('/api/wrongbook/stats');
  const list = await API('/api/browse?only=wrong&size=8').catch(() => ({ rows: [] }));
  const mkList = (rows) => rows.map(r => `<tr class="row-link" onclick="location.hash='#/detail?id=${r.id}'">
    <td data-label="考点" class="c-main"><b>${esc((r.kadian || '').split('/').pop().slice(0, 30))}</b><br><span class="tag">${esc(r.module)}/${esc(r.category)}</span></td>
    <td data-label="地区">${esc(r.region)}</td><td data-label="年份">${esc(r.year)}</td>
    <td data-label="答案" class="c-ans"><span style="color:var(--ok);font-weight:800" class="ans-val">${esc(r.answer)}</span></td>
    <td data-label="错次"><span class="tag learning">错 ${r.wrong || 0}</span></td>
    <td data-label="下次复习">${r.status === 'new' ? '—' : esc(r.due) + (r.due <= BOOT.today ? ' ⏰' : '')}</td>
    <td class="c-act"><a class="linkback" href="#/detail?id=${r.id}" onclick="event.stopPropagation()">详情</a></td></tr>`).join('');
  app.innerHTML = `
  <h1>错题本</h1><p class="sub">答错的题会自动收集到这里。在两个不同自然日连续答对后，将自动移出待重练队列。</p>
  <div class="grid g3">
    <div class="card kpi bad"><div class="n">${st.total}</div><div class="l">📕 错题总数</div></div>
    <div class="card kpi ok"><div class="n">${st.mastered}</div><div class="l">✅ 已掌握</div></div>
    <div class="card kpi warn"><div class="n">${st.pending}</div><div class="l">🔁 待重练</div></div>
  </div>
  <div class="center" style="padding:26px">
    <div class="row">
      <button class="btn big ok" id="wb-redo">▶ 开始错题重练</button>
      <a class="btn big ghost" href="#/browse?only=wrong">查看错题明细列表</a>
    </div>
  </div>
  <h2>待重练预览（最近 ${Math.min(8, (list.rows || []).length)} 题）</h2>
  ${ (list.rows && list.rows.length) ? `<div class="card listcard" style="padding:0;overflow:auto"><table class="rtable"><thead><tr>
    <th>考点 / 大类</th><th>地区</th><th>年份</th><th>答</th><th>状态</th><th>下次复习</th><th></th></tr></thead><tbody>
    ${mkList(list.rows)}</tbody></table></div>` : '<div class="empty">还没有错题，先去练习吧</div>' }
  `;
  const rb = document.getElementById('wb-redo');
  if (rb) rb.onclick = () => startSession({ mode: 'wrongredo' });
}
function viewFavorites() {
  if (!location.hash.includes('only=fav')) { location.hash = '#/browse?only=fav'; return; }
  return viewBrowse();
}
function val(id) { const e = document.getElementById(id); return e ? e.value.trim() : ''; }
function buildQ(f) { const p = new URLSearchParams(); Object.entries(f).forEach(([k, v]) => { if (v) p.set(k, v); }); return p; }
function goBrowse(f) { location.hash = '#/browse?' + buildQ(f); }
function pager(total, page, f) {
  const pages = Math.ceil(total / 25); if (pages <= 1) return '';
  const mk = (p) => { const q = Object.assign({}, f, { page: p }); return `#/browse?${buildQ(q)}`; };
  const html = `<div class="pager" id="browse-pager">
    ${page > 1 ? `<a class="btn ghost" href="${mk(page - 1)}">← 上一页</a>` : ''}
    <span>第 ${page} / ${pages.toLocaleString()} 页</span>
    <span class="jump" style="display:inline-flex;align-items:center;gap:6px">
      跳至 <input id="pg-jump" type="number" min="1" max="${pages}" value="${page}" aria-label="跳转到页码" style="width:72px"> 页
      <button class="btn sm" id="pg-go" aria-label="确认跳转">跳转</button></span>
    ${page < pages ? `<a class="btn ghost" href="${mk(page + 1)}">下一页 →</a>` : ''}</div>`;
  // 跳页：越界拦截并提示；绑定在下一个事件循环，确保 DOM 已插入
  setTimeout(() => {
    const inp = document.getElementById('pg-jump'), btn = document.getElementById('pg-go');
    if (!inp || !btn) return;
    btn.onclick = () => {
      const v = Math.floor(+inp.value);
      if (!v || v < 1 || v > pages) { toast('页码需在 1 – ' + pages.toLocaleString() + ' 之间', 'error'); inp.value = page; return; }
      if (v === page) return;
      location.hash = mk(v);
    };
    inp.onkeydown = e => { if (e.key === 'Enter') btn.click(); };
  }, 0);
  return html;
}

/* ---------- detail ---------- */
/* 第 11 条：待自评页——列出作答已落库但未自评的 attempt，逐题补自评。
   自评带 attempt_key 走幂等接口，成功后 SRS/错题本按服务端规则更新。 */
async function viewPending() {
  loading('加载待自评…');
  let d; try { d = await API('/api/attempts?pending=1'); } catch (e) { return fatal(e); }
  const items = d.items || [];
  if (!items.length) {
    app.innerHTML = `<div class="empty"><div class="big">✅</div><h2>没有待自评的题</h2>
      <p>所有作答都已完成自评，记录已计入复习计划。</p>
      <div class="row"><a class="btn ok" href="#/study">练习新题</a><a class="btn" href="#/">返回总览</a></div></div>`;
    return;
  }
  const grades = [[1, '忘记', 'g-again'], [3, '困难', 'g-hard'], [4, '一般', 'g-good'], [5, '熟悉', 'g-easy']];
  app.innerHTML = `
    <h1>待自评作答（${items.length}）</h1>
    <p class="sub">这些题你已作答、系统已判分并保存，但还没自评记忆强度。补完自评才会进入复习计划与错题本。</p>
    <div id="pending-list" style="padding-bottom:100px">
      ${items.map((it, i) => `
      <div class="card" id="pd-${i}" style="margin-bottom:14px">
        <div class="row" style="justify-content:space-between;gap:8px;flex-wrap:wrap">
          <span class="tag">${esc(it.module || '')}/${esc(it.category || '')}</span>
          <span class="tag ${it.correct === 1 ? 'ok' : 'bad'}">${it.correct === 1 ? '✓ 你答对了' : '✗ 你答错了'}</span>
        </div>
        <p style="margin:10px 0 6px">${esc(it.stem || '（题干为图片）')}</p>
        <p class="sub" style="margin:0 0 10px">你的选择：<b>${esc(it.choice || '—')}</b> · 正确答案：<b>${esc(it.answer || '—')}</b>${it.timeout ? ' · 超时' : ''}</p>
        <div class="grade">
          ${grades.map(g => `<button class="${g[2]}" data-i="${i}" data-g="${g[0]}">${g[1]}</button>`).join('')}
        </div>
      </div>`).join('')}
    </div>`;
  document.querySelectorAll('#pending-list .grade button').forEach(b => {
    b.onclick = async () => {
      const it = items[+b.dataset.i], g = +b.dataset.g;
      b.disabled = true;
      try {
        const res = await POST('/api/grade', { id: it.id, grade: g, attempt_key: it.attempt_key });
        const card = document.getElementById('pd-' + b.dataset.i);
        if (card) { card.style.opacity = '.45'; card.querySelector('.grade').innerHTML = '<span class="tag ok">✓ 已补自评</span>'; }
        // 批3：跨日补评若因同题同日已被计入而只记轨迹，明确告知，不误报已推进。
        if (res && res.day_dup && !res.duplicate) {
          toast(res.srs_applied && res.correct === 0 ? '本次答错已重置复习'
                                                    : '今日已计入 SRS，本次仅记录作答', 'success');
        }
      } catch (e) { b.disabled = false; }
    };
  });
}

/* 第 11 条：从练习页进入详情后返回——恢复原会话当前题（题号/已答/计数），
   而不是 history.back() 回到配置页重新抽题。无来源会话时退回 history.back()。 */
function backFromDetail() {
  const S = state.session;
  if (S && S.queue && S.queue.length && S.idx < S.queue.length && window.__detailFromSession) {
    window.__detailFromSession = false;
    setStudyChrome(true);
    renderCard(true);
    try { history.replaceState(null, '', '#/session'); } catch (e) { }
    return;
  }
  history.back();
}

async function viewDetail(id) {
  loading();
  window.__detailFromSession = new URLSearchParams(location.hash.split('?')[1] || '').get('from') === 'session';
  let d; try { d = await API('/api/question?id=' + id); } catch (e) { return fatal(e); }
  const c = d.card, s = d.srs;
  app.innerHTML = `
  <a class="linkback" onclick="backFromDetail()">← 返回</a>
  <div class="qhead" style="margin-top:10px">
    <span class="tag">${esc(c.module)}/${esc(c.category)}</span>
    <span class="tag">${esc(c.region)} ${esc(c.year)}</span>
    <span class="tag ${esc(s ? s.status : 'new')}">${{ new: '未学', learning: '学习中', review: '复习中' }[s ? s.status : 'new'] || ''}</span>
    <span class="tag">下次复习 ${s ? esc(s.due) : '—'}</span>
    ${c.doubt ? (c.doubt_status === 'resolved' ? '<span class="tag review" id="d-doubt-tag">✓ 疑点已复核</span>' : '<span class="tag learning" id="d-doubt-tag">❓ 疑点待复核</span>') : ''}
  </div>
  <h1>${esc(safeTitle(c.kadian))}</h1>
  <p class="sub">${esc(c.paper || '')}</p>
  <div class="qtools">
    <button class="qtool ${c.fav ? 'on' : ''}" id="d-fav">${c.fav ? '★ 已收藏' : '☆ 收藏'}</button>
    <button class="qtool ${c.doubt_status === 'resolved' ? 'on' : ''}" id="d-doubt">${c.doubt_status === 'resolved' ? '撤销复核' : '标记已复核'}</button>
  </div>
  ${c.ask_model ? `<div class="askmodel">💡 问法模型：${esc(c.ask_model)}</div>` : ''}
  ${c.material ? `<details open class="material-wrap"><summary style="cursor:pointer;color:var(--brand);margin-bottom:8px">📄 给定材料</summary><div class="material">${c.material}</div></details>` : ''}
  <div class="stem">${c.stem}</div>
  <div class="opts">${c.options.map(o => `<div class="opt ${o.is_answer ? 'show-ans' : ''}">
    <span class="k">${o.key}</span><span class="body">${optBody(o)}</span>
    ${o.is_answer ? '<span style="color:var(--ok);font-weight:800">✔</span>' : ''}</div>`).join('')}</div>
  <div class="answer-line right">正确答案：${esc(c.answer)}</div>
  <div class="note-box"><h4>📝 我的笔记</h4>
    <textarea id="d-note">${esc(c.note || '')}</textarea>
    <div class="row"><span class="note-saved" id="d-note-saved">${c.note_updated ? '上次保存 ' + esc(fmtNoteTime(c.note_updated)) : ''}</span>
    <button class="btn sm ok" id="d-note-save">保存笔记</button></div></div>
  <div class="reveal">
    ${c.mother ? `<div class="sec mother"><h4>🧩 母题抽象</h4>${inlineMd(c.mother)}</div>` : ''}
    ${c.reasoning ? `<div class="sec"><h4>🔗 推理链</h4>${inlineMd(c.reasoning)}</div>` : ''}
    ${c.fastest ? `<div class="sec fastest"><h4>⚡ 最快解法</h4>${inlineMd(c.fastest)}</div>` : ''}
    ${c.pitfalls ? `<div class="sec pitfalls"><h4>⚠ 易错点</h4>${inlineMd(c.pitfalls)}</div>` : ''}
    ${c.analysis ? `<div class="sec"><h4>📘 官方解析</h4>${c.analysis}</div>` : ''}
    ${c.doubt ? `<div class="sec doubt"><h4>❓ 疑点待复核</h4>${inlineMd(c.doubt)}</div>` : ''}
  </div>
  <div class="row" style="margin-top:20px">
    <a class="btn ok" href="#/study?module=${encodeURIComponent(c.module)}&category=${encodeURIComponent(c.category)}&kadian=${encodeURIComponent(c.kadian)}">按此考点练习同类题</a>
  </div>`;
  document.getElementById('d-fav').onclick = async (e) => {
    const on = !c.fav; await POST('/api/fav', { id: c.id, on }); c.fav = on ? 1 : 0;
    const b = document.getElementById('d-fav'); b.classList.toggle('on', !!on); b.textContent = on ? '★ 已收藏' : '☆ 收藏'; toast(on ? '已收藏 ✓' : '已取消收藏', 'success'); refreshSide(null, true);
  };
  document.getElementById('d-note-save').onclick = async () => {
    const text = document.getElementById('d-note').value.trim();
    await POST('/api/note', { id: c.id, text });
    document.getElementById('d-note-saved').textContent = text ? '已保存 ' + fmtNoteTime(new Date().toISOString()) : '已清空笔记';
    toast(text ? '笔记已保存 ✓' : '笔记已清空', 'success');
  };
  document.getElementById('d-doubt').onclick = async () => {
    const resolved = c.doubt_status !== 'resolved';
    await POST('/api/doubt', { id: c.id, status: resolved ? 'resolved' : '' });
    c.doubt_status = resolved ? 'resolved' : '';
    const b = document.getElementById('d-doubt'); b.classList.toggle('on', resolved);
    b.textContent = resolved ? '撤销复核' : '标记已复核';
    // 同步 qhead 里的独立状态标签，避免动作与状态粘连在同一按钮上
    const tag = document.getElementById('d-doubt-tag');
    if (tag) { tag.className = 'tag ' + (resolved ? 'review' : 'learning'); tag.textContent = resolved ? '✓ 疑点已复核' : '❓ 疑点待复核'; }
  };
}

/* ---------- kadian ---------- */
let _kadianSearchTimer = null;
async function viewKadian() {
  const q = new URLSearchParams(location.hash.split('?')[1] || '');
  const m = q.get('module') || '', cat = q.get('category') || '';
  const kw = q.get('q') || '', page = Math.max(1, +q.get('page') || 1);
  const size = 24;
  loading('加载考点…');
  const p = new URLSearchParams(); if (m) p.set('module', m); if (cat) p.set('category', cat);
  if (kw) p.set('q', kw); p.set('page', page); p.set('size', size);
  const res = await API('/api/kadian?' + p);
  const total = res.total || 0, pages = Math.max(1, Math.ceil(total / size));
  const mkHash = (pg, over) => {
    const nq = new URLSearchParams();
    if (m) nq.set('module', m); if (cat) nq.set('category', cat);
    const kk = over && 'q' in over ? over.q : kw; if (kk) nq.set('q', kk);
    nq.set('page', pg);
    return '#/kadian?' + nq.toString();
  };
  app.innerHTML = `
  <h1>考点导航</h1><p class="sub">按考点聚合，共 ${total.toLocaleString()} 个考点 · 横向对比不同省份的同类考法</p>
  <div class="filters card">
    <label class="fld">模块<select id="k-mod"><option value="">全部</option>
      ${BOOT.modules.map(x => `<option ${m === x.module ? 'selected' : ''} value="${esc(x.module)}">${esc(x.module)}</option>`).join('')}</select></label>
    <label class="fld">大类<select id="k-cat"><option value="">全部</option>
      ${BOOT.categories.filter(c => !m || c.module === m).map(c => `<option ${cat === c.category ? 'selected' : ''} value="${esc(c.category)}">${esc(c.category)}</option>`).join('')}</select></label>
    <label class="fld" style="flex:1;min-width:160px">考点关键词<input id="k-q" size="18" placeholder="搜索考点，如 增长率" value="${esc(kw)}"></label>
    <button class="btn" id="k-go">筛选</button>
  </div>
  ${total ? `<div class="grid g2" style="margin-top:16px">
    ${res.rows.map(r => `<div class="card kd-card" onclick="goKadianBrowse('${enc(r.kd)}')">
      <div class="row" style="justify-content:space-between"><b>${esc(safeTitle((r.kd || '').split('/').pop()).slice(0, 34))}</b><span class="tag">${r.n} 题</span></div>
      <div class="sub" style="margin:6px 0">${esc(r.module || r.m)}/${esc(r.category || r.c)}</div>
      ${r.mother ? `<div style="font-size:13px;color:var(--purple)">🧩 ${esc(String(r.mother).replace(/[#*>`]/g, '').slice(0, 120))}…</div>` : ''}
      </div>`).join('')}
  </div>
  <div class="pager" style="margin-top:16px">
    ${page > 1 ? `<a class="btn ghost" href="${mkHash(page - 1)}">← 上一页</a>` : ''}
    <span>第 ${page} / ${pages} 页 · 共 ${total.toLocaleString()} 考点</span>
    ${page < pages ? `<a class="btn ghost" href="${mkHash(page + 1)}">下一页 →</a>` : ''}
  </div>` : `<div class="empty" style="margin-top:24px"><h2>没有匹配的考点</h2><p>换个关键词或筛选条件试试。</p></div>`}`;
  // 关键词搜索防抖（300ms），分页/筛选条件保留在 hash 中
  const qi = document.getElementById('k-q');
  qi.oninput = () => {
    clearTimeout(_kadianSearchTimer);
    _kadianSearchTimer = setTimeout(() => { location.hash = mkHash(1, { q: qi.value.trim() }); }, 300);
  };
  document.getElementById('k-go').onclick = () => { clearTimeout(_kadianSearchTimer); location.hash = mkHash(1, { q: qi.value.trim() }); };
}
function enc(s) { return encodeURIComponent(s); }
// kd 由 enc() 已编码一次（onclick 里传的就是 %XX 串），这里不能再编码，否则双重编码匹配 0 题。
function goKadianBrowse(kd) { location.hash = '#/browse?kadian=' + kd; }

/* ---------- Markdown-lite 解析区（第 9 条） ----------
   题库解析字段混有 HTML、Obsidian callout、Markdown 标题/列表/加粗/引用。
   这里只做展示层轻量渲染：保留题图中的 HTML <img>，把 Markdown 标记转成结构，
   不再把 '>'、'**'、'[!warning]' 原文直接露给用户。 */
function mdInline(s) {
  return String(s || '').split(/(<[^>]*>)/g).map(part => {
    if (/^<[^>]*>$/.test(part)) return part;   // 保留题库自带 HTML（公式图等）
    let e = part.replace(/&(?!(?:#\d+|#x[0-9a-f]+|[a-z][a-z0-9]+);)/gi, '&amp;')
                .replace(/</g, '&lt;').replace(/>/g, '&gt;');
    e = e.replace(/`([^`]+)`/g, '<code>$1</code>');
    e = e.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    e = e.replace(/(^|[^*])\*([^*]+)\*/g, '$1<em>$2</em>');
    e = e.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (m, label, href) => {
      const u = href.trim(); const d = u.replace(/&amp;/g, '&');
      if (!/^(https?:|mailto:|\/|#|\.\/)/i.test(d)) return label;
      const ext = /^https?:/i.test(d);
      return `<a href="${u}"${ext ? ' target="_blank" rel="noopener"' : ''}>${label}</a>`;
    });
    return e;
  }).join('');
}
function mdIsBlockStart(line) {
  return /^\s*(?:#{1,6}\s+|>\s?|[-*]\s+|\d+\.\s+|\[![^\]]+\]|<\/?[a-z][^>]*>)/i.test(line);
}
function inlineMd(t) {
  if (!t) return '';
  const lines = String(t).replace(/\r\n?/g, '\n').split('\n');
  const out = []; let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    // Obsidian callout：支持 '> [!warning] 标题' 和裸 '[!warning] 标题'
    const cm = line.match(/^\s*(?:>\s*)?\[!([^\]]+)\]\s*(.*)$/);
    if (cm) {
      const type = cm[1].trim().toLowerCase().replace(/[^a-z0-9_-]/g, '') || 'note';
      const title = cm[2].trim() || type;
      const body = []; i++;
      while (i < lines.length) {
        const l = lines[i];
        if (/^\s*>\s?/.test(l)) { body.push(l.replace(/^\s*>\s?/, '')); i++; continue; }
        if (!l.trim() || mdIsBlockStart(l)) break;
        body.push(l); i++;
      }
      out.push(`<div class="md-callout callout-${esc(type)}"><div class="md-callout-title">${mdInline(title)}</div><div class="md-callout-body">${inlineMd(body.join('\n'))}</div></div>`);
      continue;
    }
    // 普通引用块：把 '>' 转成真正的 blockquote
    if (/^\s*>\s?/.test(line)) {
      const body = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) { body.push(lines[i].replace(/^\s*>\s?/, '')); i++; }
      out.push(`<blockquote>${inlineMd(body.join('\n'))}</blockquote>`);
      continue;
    }
    const hm = line.match(/^\s*(#{1,6})\s+(.*)$/);
    if (hm) { const n = hm[1].length; out.push(`<h${n}>${mdInline(hm[2])}</h${n}>`); i++; continue; }
    if (/^\s*[-*]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) { items.push(mdInline(lines[i].replace(/^\s*[-*]\s+/, ''))); i++; }
      out.push(`<ul>${items.map(x => `<li>${x}</li>`).join('')}</ul>`); continue;
    }
    if (/^\s*\d+\.\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) { items.push(mdInline(lines[i].replace(/^\s*\d+\.\s+/, ''))); i++; }
      out.push(`<ol>${items.map(x => `<li>${x}</li>`).join('')}</ol>`); continue;
    }
    if (!line.trim()) { i++; continue; }
    const para = [line]; i++;
    while (i < lines.length && lines[i].trim() && !mdIsBlockStart(lines[i])) { para.push(lines[i]); i++; }
    out.push(`<p>${mdInline(para.join('<br>'))}</p>`);
  }
  return out.join('');
}

/* 做题时隐去材料里的 Obsidian 疑点/解析 callout（> [!warning] …）避免剧透答案逻辑 */
function stripCallouts(t) {
  if (!t) return t;
  let s = String(t);
  // 1) 纯文本层面先剔除 '>' 引用行（Obsidian callout 形如 '> [!warning] 疑点…'）。
  //    必须先于 innerHTML 处理：innerHTML 会把 '>' 序列化成 '&gt;'，导致后续正则漏网。
  s = s.replace(/^[ \t]*>[^\n]*(?:\n[ \t]*>[^\n]*)*/gm, '');
  // 2) 兜底：整行含强解析信号的裸解析段落（不带 callout 标记也会剧透）
  s = s.split('\n').filter(line => {
    const plain = line.replace(/<[^>]+>/g, '');
    if (!plain.trim() || /<img|<p>|<\/p>/i.test(line)) return true;
    return !/(官方解析|疑点|待人工复核|不影响\s*(正确)?答案|以\s*[A-F]\s*作答为准|与答案\s*[：:]?\s*[A-F])/.test(plain);
  }).join('\n');
  // 3) HTML 引用块
  if (/<blockquote/i.test(s)) {
    const d = document.createElement('div'); d.innerHTML = s;
    d.querySelectorAll('blockquote').forEach(e => e.remove());
    s = d.innerHTML;
  }
  // 压缩多余空行
  s = s.replace(/\n{3,}/g, '\n\n').replace(/^\s+|\s+$/g, '');
  return s;
}
function toggleMatFull() {
  const el = document.getElementById('mat-toggle'), body = document.getElementById('mat-stripped');
  if (!el || !body) return;
  const raw = window.__curMatRaw || '';
  if (el.dataset.on === '1') { body.innerHTML = stripCallouts(raw); el.dataset.on = ''; el.textContent = '显示疑点提示 ▾'; }
  else { body.innerHTML = raw; el.dataset.on = '1'; el.textContent = '隐藏疑点提示 ▴'; }
}

/* ---------- materials ---------- */
let MATREFS = [];
let _matSearchTimer = null;
async function viewMaterials() {
  const q = new URLSearchParams(location.hash.split('?')[1] || '');
  // 默认仍是资料分析（材料组主力），用户可切换为"全部"看其他模块。
  const module = q.has('module') ? q.get('module') : '资料分析', kw = q.get('q') || '';
  const page = Math.max(1, +q.get('page') || 1);
  const PAGE_SIZE = 12;
  loading('加载材料组…');
  const p = new URLSearchParams(); p.set('size', '100');
  if (module) p.set('module', module); if (kw) p.set('q', kw);
  const res = await API('/api/materials?' + p);
  // 增量渲染：首屏只渲染一页（PAGE_SIZE 组），不一次性铺满 100 组 DOM。
  const rows = res.rows || [];
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const cur = Math.min(page, pages);
  const slice = rows.slice((cur - 1) * PAGE_SIZE, cur * PAGE_SIZE);
  MATREFS = slice.map(r => r.ref);   // startMat(i) 只索引当前页切片
  const mkPage = pg => {
    const nq = new URLSearchParams();
    nq.set('module', module); if (kw) nq.set('q', kw); nq.set('page', pg);
    return '#/materials?' + nq.toString();
  };
  const setHash = over => {
    const nq = new URLSearchParams();
    const mm = over && 'module' in over ? over.module : module;
    const kk = over && 'q' in over ? over.q : kw;
    nq.set('module', mm);   // 空串=全部，也要写进 hash 以覆盖默认"资料分析"
    if (kk) nq.set('q', kk);
    nq.set('page', '1');   // 筛选后页码重置
    location.hash = '#/materials?' + nq.toString();
  };
  app.innerHTML = `
  <h1>材料组题</h1><p class="sub">按同一段材料成组出题，整组一起练最贴近真实考场 · 共 ${rows.length} 组${rows.length > 100 ? '（显示前 100 组）' : ''}</p>
  <div class="filters card">
    <label class="fld">模块<select id="ma-mod"><option value="">全部</option>
      ${BOOT.modules.map(x => `<option ${module === x.module ? 'selected' : ''} value="${esc(x.module)}">${esc(x.module)}</option>`).join('')}</select></label>
    <label class="fld" style="flex:1;min-width:160px">关键词<input id="ma-q" size="18" placeholder="搜索材料/考点" value="${esc(kw)}"></label>
    <button class="btn" id="ma-go">筛选</button>
  </div>
  <div class="grid g2" style="margin-top:16px">
    ${slice.map((r, i) => `<div class="card kd-card" onclick="startMat(${i})">
      <div class="row" style="justify-content:space-between"><b>📄 材料组 ${r.image_only ? '<span class="tag">图表</span>' : ''}</b><span class="tag">${r.n} 题</span></div>
      <div class="sub" style="margin:8px 0;line-height:1.5">${esc(r.snippet)}</div>
      <div class="row"><span class="btn sm ghost">整组开练 →</span></div>
    </div>`).join('')}
  </div>
  ${!rows.length ? '<div class="empty">没有匹配的材料组，换个模块或关键词试试。</div>' : ''}
  ${pages > 1 ? `<div class="pager">
    ${cur > 1 ? `<a class="btn ghost" href="${mkPage(cur - 1)}">← 上一页</a>` : ''}
    <span>第 ${cur} / ${pages} 页 · 共 ${rows.length} 组</span>
    ${cur < pages ? `<a class="btn ghost" href="${mkPage(cur + 1)}">下一页 →</a>` : ''}</div>` : ''}`;
  const mi = document.getElementById('ma-mod'), qi = document.getElementById('ma-q');
  mi.onchange = () => setHash({ module: mi.value });
  qi.oninput = () => { clearTimeout(_matSearchTimer); _matSearchTimer = setTimeout(() => setHash({ q: qi.value.trim() }), 300); };
  document.getElementById('ma-go').onclick = () => { clearTimeout(_matSearchTimer); setHash({ module: mi.value, q: qi.value.trim() }); };
}
function startMat(i) { startSession({ mode: 'material', ref: MATREFS[i] }); }

/* ---------- doubts ---------- */
async function viewDoubts() {
  const q = new URLSearchParams(location.hash.split('?')[1] || '');
  const only = q.get('only') || '';
  const page = +(q.get('page') || 1);
  loading('加载疑点…');
  const p = new URLSearchParams(); if (only) p.set('only', only); p.set('page', page); p.set('size', '20');
  const res = await API('/api/doubts?' + p);
  const mk = (pg) => { const x = new URLSearchParams(); if (only) x.set('only', only); x.set('page', pg); return `#/doubts?${x}`; };
  app.innerHTML = `
  <h1>疑点复核</h1><p class="sub">共 ${res.total.toLocaleString()} 题标注了「官方解析可能存在疑点」，逐条复核形成自己的判断</p>
  <div class="chipset">
    <a class="btn sm ${!only ? '' : 'ghost'}" href="#/doubts">全部疑点</a>
    <a class="btn sm ${only === 'pending' ? '' : 'ghost'}" href="#/doubts?only=pending">仅看待复核</a>
  </div>
  ${res.rows.map(r => `<div class="card" style="margin-bottom:12px">
    <div class="qhead">
      <span class="tag">${esc(r.module)}/${esc(r.category)}</span>
      <span class="tag">${esc(r.region)} ${esc(r.year)}</span>
      ${r.ds_status === 'resolved' ? '<span class="tag review">✓ 已复核</span>' : '<span class="tag learning">待复核</span>'}
    </div>
    <div class="sub" style="margin:4px 0">${esc((r.kadian || '').split('/').pop().slice(0, 40))}</div>
    <div class="reveal" style="margin-top:8px"><div class="sec doubt"><h4>❓ 疑点</h4>${inlineMd(r.doubt)}</div></div>
    <div class="row" style="margin-top:10px">
      <a class="linkback" href="#/detail?id=${r.id}">查看完整题</a>
      <button class="btn sm ${r.ds_status === 'resolved' ? 'ghost' : 'ok'}" onclick="markDoubt(${r.id}, '${r.ds_status === 'resolved' ? '' : 'resolved'}', this)">
        ${r.ds_status === 'resolved' ? '撤销复核标记' : '✓ 标记已复核'}</button>
    </div>
  </div>`).join('')}
  ${res.total > 20 ? `<div class="pager">
    ${page > 1 ? `<a class="btn ghost" href="${mk(page - 1)}">← 上一页</a>` : ''}
    <span>第 ${page} 页 · 共 ${Math.ceil(res.total / 20)} 页</span>
    ${page * 20 < res.total ? `<a class="btn ghost" href="${mk(page + 1)}">下一页 →</a>` : ''}</div>` : ''}`;
}
async function markDoubt(id, status, btn) {
  await POST('/api/doubt', { id, status });
  if (btn) { btn.textContent = status === 'resolved' ? '撤销复核标记' : '✓ 标记已复核'; btn.className = 'btn sm ' + (status === 'resolved' ? 'ghost' : 'ok'); }
  const tag = btn && btn.closest('.card') && btn.closest('.card').querySelector('.qhead .tag.review, .qhead .tag.learning');
}

/* ---------- exam ---------- */
/* ---------- 模考草稿（第 3 条：刷新/重进可恢复） ---------- */
const EXAM_KEY = 'kg_exam_draft_v1';
function saveExamDraft() {
  try {
    const E = state.exam;
    if (!E || E.submitted || !E.items || !E.items.length) return;
    // 只存恢复所需的最小集：整卷卡片 + 已答 + 当前题号 + 绝对截止时间（保证倒计时按真实时间走）
    localStorage.setItem(EXAM_KEY, JSON.stringify({
      title: E.title, items: E.items, cur: E.cur, total: E.total,
      deadline: E.deadline, minutes: E.minutes, examKey: E.examKey, savedAt: Date.now(),
    }));
  } catch (e) { /* 隐私模式/超配额时静默降级，不影响作答 */ }
}
function loadExamDraft() {
  try {
    const s = localStorage.getItem(EXAM_KEY); if (!s) return null;
    const o = JSON.parse(s);
    if (!o || !o.items || !o.items.length || !o.deadline) return null;
    if (o.deadline <= Date.now()) return null;   // 已超时的草稿不再恢复
    return o;
  } catch (e) { return null; }
}
function clearExamDraft() { try { localStorage.removeItem(EXAM_KEY); } catch (e) { } }
/* 恢复草稿：题目、已答、题号原样还原；倒计时用存下来的绝对 deadline，过期则直接按时间到交卷 */
function resumeExamDraft(o) {
  state.exam = {
    items: o.items, cur: Math.min(o.cur || 0, o.items.length - 1), total: o.items.length,
    deadline: o.deadline, minutes: o.minutes || 15,
    submitted: false, title: o.title || '模考',
    examKey: o.examKey || uuidv4(),   // 排雷批2：老草稿无幂等键时补生成
  };
  state._inExamView = true;
  saveExamDraft();
  renderExam();
  clearInterval(state.exam.timer);
  state.exam.timer = setInterval(examTick, 1000);
}

function viewExam() {
  const cats = BOOT.categories;
  const draft = loadExamDraft();
  // 配置页回填最近一次模考配置（题量/时长/模块），避免每次都显示默认 10/15。
  let lastCfg = null;
  try { lastCfg = JSON.parse(localStorage.getItem('kg_exam_last_cfg') || 'null'); } catch (e) { }
  let draftHtml = '';
  if (draft) {
    const answered = draft.items.filter(x => x.chosen).length;
    const left = Math.max(0, Math.floor((draft.deadline - Date.now()) / 1000));
    draftHtml = `<div class="card" style="max-width:640px;border-color:var(--warn)">
      <b>⏸ 有一场未完成的模考</b>
      <p class="sub" style="margin:6px 0 12px">${esc(draft.title)} · 共 ${draft.items.length} 题，已答 ${answered} 题，剩余 ${fmt(left)}</p>
      <div class="row" style="gap:8px">
        <button class="btn ok" id="e-resume">▶ 继续这场考试</button>
        <button class="btn ghost" id="e-discard">放弃并重新开始</button>
      </div>
    </div>`;
  }
  app.innerHTML = `
  <h1>模拟考试</h1><p class="sub">限定题量与时长，整卷作答，交卷即时判分并按记忆曲线记录</p>
  ${draftHtml}
  <div class="card" style="max-width:640px">
    <div class="filters">
      <label class="fld">模块<select id="e-mod"><option value="">全部混合</option>
        ${BOOT.modules.map(m => `<option value="${esc(m.module)}">${esc(m.module)}</option>`).join('')}</select></label>
      <label class="fld">大类<select id="e-cat"><option value="">全部大类</option>
        ${cats.map(c => `<option value="${esc(c.category)}">${esc(c.category)}</option>`).join('')}</select></label>
      <label class="fld">题量<input id="e-n" type="number" value="${lastCfg && lastCfg.n ? +lastCfg.n : 10}" min="5" max="60" style="width:90px"></label>
      <label class="fld">时长(分钟)<input id="e-t" type="number" value="${lastCfg && lastCfg.minutes ? +lastCfg.minutes : 15}" min="1" max="180" style="width:90px"></label>
    </div>
    <div class="row"><button class="btn big warn" id="e-go">▶ 开始模考</button></div>
  </div>
  <h2>历史记录</h2>
  <div class="card" style="padding:0;overflow:auto" id="e-hist"><div class="loading">加载历史…</div></div>`;
  if (draft) {
    document.getElementById('e-resume').onclick = () => resumeExamDraft(loadExamDraft() || draft);
    document.getElementById('e-discard').onclick = async () => {
      if (await confirmBox('放弃这场模考？', '已作答的内容将丢失，且不会计入成绩。', '放弃', '继续保留')) {
        clearExamDraft(); viewExam();
      }
    };
  }
  const emod = document.getElementById('e-mod');
  if (lastCfg && lastCfg.module) {
    emod.value = lastCfg.module;
    const cEl = document.getElementById('e-cat');
    cEl.innerHTML = '<option value="">全部大类</option>' + BOOT.categories.filter(x => x.module === lastCfg.module)
      .map(x => `<option value="${esc(x.category)}">${esc(x.category)}</option>`).join('');
    if (lastCfg.category) cEl.value = lastCfg.category;
  }
  emod.onchange = () => {
    const c = document.getElementById('e-cat'); const mv = emod.value;
    c.innerHTML = '<option value="">全部大类</option>' + BOOT.categories.filter(x => !mv || x.module === mv)
      .map(x => `<option value="${esc(x.category)}">${esc(x.category)}</option>`).join('');
  };
  document.getElementById('e-go').onclick = () => {
    const nEl = document.getElementById('e-n'), tEl = document.getElementById('e-t');
    const n = boundedInt(nEl, 5, 60, '题量'); if (n === null) return;
    const minutes = boundedInt(tEl, 1, 180, '时长'); if (minutes === null) return;
    startExam({ module: emod.value, category: document.getElementById('e-cat').value, n, minutes });
  };
  loadExamHistory();
}
async function loadExamHistory() {
  const box = document.getElementById('e-hist'); if (!box) return;
  const d = await API('/api/exam/history');
  if (!d.rows.length) { box.innerHTML = '<div class="empty" style="padding:24px">还没有模考记录</div>'; return; }
  box.innerHTML = `<table><thead><tr><th>时间</th><th>名称</th><th>题量</th><th>正确</th><th>得分</th><th>用时</th></tr></thead><tbody>
    ${d.rows.map(r => `<tr><td>${esc((r.ts || '').replace('T', ' ').slice(0, 16))}</td><td>${esc(r.title)}</td>
      <td>${r.total}</td><td style="color:var(--ok)">${r.correct}</td>
      <td><b style="color:${r.score >= 60 ? 'var(--ok)' : 'var(--warn)'}">${r.score}</b></td>
      <td>${Math.floor((r.duration || 0) / 60)}分${(r.duration || 0) % 60}秒</td></tr>`).join('')}</tbody></table>`;
}

async function startExam(cfg) {
  loading('组卷中…');
  const p = new URLSearchParams(); p.set('mode', 'new'); p.set('size', cfg.n);
  if (cfg.module) p.set('module', cfg.module);
  if (cfg.category) p.set('category', cfg.category);
  // 第 13 条：一次请求返回整卷完整卡（reveal=1），不再 N+1 逐题拉解析。
  p.set('reveal', '1');
  let res; try { res = await API('/api/next?' + p); } catch (e) { return fatal(e); }
  if (!res.cards.length) { app.innerHTML = `<div class="empty"><div class="big">📭</div><h2>该范围没有可组的新题</h2>
    <div class="row"><a class="btn" href="#/exam">返回</a></div></div>`; return; }
  state.exam = {
    items: res.cards.map(c => ({ card: c, chosen: null })),
    cur: 0, total: res.cards.length,
    deadline: Date.now() + cfg.minutes * 60 * 1000,
    minutes: cfg.minutes, submitted: false, title: (cfg.module || '全模块') + ' 模考',
    examKey: uuidv4(),   // 排雷批2：卷级幂等键，草稿持久化，重复交卷不双计
    cfg: { module: cfg.module || '', category: cfg.category || '', n: cfg.n, minutes: cfg.minutes },
  };
  // 记住最近一次模考配置：「再来一卷」沿用原卷题量/时长，不退回默认 10 题。
  try { localStorage.setItem('kg_exam_last_cfg', JSON.stringify(state.exam.cfg)); } catch (e) { }
  state._inExamView = true;
  renderExam();
  clearInterval(state.exam.timer);
  state.exam.timer = setInterval(examTick, 1000);
  saveExamDraft();   // 组卷完成立即落草稿，刷新也不会丢
}

function examTick() {
  const E = state.exam; if (!E || E.submitted) return;
  const remain = E.deadline - Date.now();
  const el = document.getElementById('ex-time');
  if (el) {
    const s = Math.max(0, Math.floor(remain / 1000));
    el.textContent = fmt(s); el.classList.toggle('low', s <= 60);
  }
  if (remain <= 0) { clearInterval(E.timer); examSubmit(true); }
}
function fmt(s) { const m = Math.floor(s / 60), r = s % 60; return (m < 10 ? '0' : '') + m + ':' + (r < 10 ? '0' : '') + r; }

/* 第 10 条：范围校验就地提示，不再把非法值静默改成默认值 */
function clearFieldError(el) {
  if (!el) return;
  el.classList.remove('invalid'); el.removeAttribute('aria-invalid');
  const tip = el.parentElement && el.parentElement.querySelector('.field-error');
  if (tip) tip.remove();
}
function showFieldError(el, msg) {
  if (!el) return;
  el.classList.add('invalid'); el.setAttribute('aria-invalid', 'true');
  let tip = el.parentElement && el.parentElement.querySelector('.field-error');
  if (!tip) { tip = document.createElement('div'); tip.className = 'field-error'; el.parentElement.appendChild(tip); }
  tip.textContent = msg; el.focus();
}
function boundedInt(el, min, max, label) {
  clearFieldError(el);
  const raw = String(el.value || '').trim();
  const n = Number(raw);
  if (!raw || !Number.isInteger(n) || n < min || n > max) {
    showFieldError(el, `${label}需为 ${min}—${max} 的整数`);
    return null;
  }
  return n;
}

function renderExam() {
  const E = state.exam; if (!E) return;
  const it = E.items[E.cur], c = it.card;
  app.innerHTML = `
  <div class="exam-timer"><div><b style="font-size:15px">模拟考试 · ${esc(E.title)}</b><div class="sub" style="margin:2px 0 0">第 ${E.cur + 1} / ${E.total} 题</div></div>
    <div style="text-align:right"><div class="t" id="ex-time">--:--</div><div class="sub" style="margin:0">剩余时间</div></div></div>
  <div class="exam-nav">${E.items.map((x, i) => `<button class="exam-dot ${x.chosen ? 'answered' : ''} ${i === E.cur ? 'cur' : ''}" onclick="examGoto(${i})">${i + 1}</button>`).join('')}</div>
  ${c.material ? `<details open class="material-wrap"><summary style="cursor:pointer;color:var(--brand);margin-bottom:8px">📄 给定材料 <span class="m-hint">（疑点提示将在作答后显示）</span></summary><div class="material" style="max-height:340px">${stripCallouts(c.material)}</div></details>` : ''}
  <div class="qhead"><span class="tag">${esc(c.module)}/${esc(c.category)}</span><span class="tag">${esc((c.kadian || '').split('/').pop().slice(0, 22))}</span></div>
  <div class="stem exam-q">${c.stem || '<i>（题干为图片）</i>'}</div>
  <div class="opts">${c.options.map(o => `<div class="opt ${it.chosen === o.key ? 'sel' : ''}" data-key="${o.key}">
    <span class="k">${o.key}</span><span class="body">${optBody(o)}</span></div>`).join('')}</div>
  <div class="row" style="margin-top:20px;justify-content:space-between">
    <button class="btn ghost" ${E.cur === 0 ? 'disabled' : ''} onclick="examGoto(${E.cur - 1})">← 上一题</button>
    <div class="row">
      ${E.cur < E.total - 1 ? `<button class="btn" onclick="examGoto(${E.cur + 1})">下一题 →</button>` : ''}
      <button class="btn ok" onclick="examSubmit(false)">✅ 交卷</button>
    </div>
  </div>`;
  examTick();
  document.querySelectorAll('.opt').forEach(el => el.onclick = () => {
    it.chosen = el.dataset.key; saveExamDraft();   // 选完立即存草稿
    renderExam();
  });
}
function examGoto(i) {
  const E = state.exam; if (!E || i < 0 || i >= E.total) return;
  E.cur = i; saveExamDraft(); renderExam();
}

/* 交卷确认弹窗。返回 Promise<boolean>：确认交卷 true，取消 false。
   blank>0 时给出未作答题数与影响说明（未作答按 0 分，不进错题本、不影响记忆曲线）。 */
function examConfirmBlank(blank, total) {
  return new Promise(resolve => {
    const answered = total - blank;
    const m = openModal(`
      <h2 style="margin-top:0">${blank > 0 ? '⚠️ 还有 ' + blank + ' 题未作答' : '🎯 确认交卷'}</h2>
      <p class="sub" style="margin-bottom:6px">本卷共 ${total} 题，已作答 <b style="color:var(--ok)">${answered}</b> 题${blank > 0 ? `，未作答 <b style="color:var(--warn)">${blank}</b> 题` : ''}。</p>
      ${blank > 0 ? `<p class="sub" style="margin-bottom:14px;font-size:12px">未作答的题按 <b>0 分</b> 计入总分，<b>不会</b>写入错题本，也不影响记忆曲线安排。</p>` : '<p class="sub" style="margin-bottom:14px"></p>'}
      <div class="row" style="gap:8px">
        <button class="btn ghost" id="ec-cancel" style="flex:1" data-modal-close>继续作答</button>
        <button class="btn ok" id="ec-ok" style="flex:1">${blank > 0 ? '仍要交卷' : '交卷'}</button>
      </div>`, { focus: '#ec-cancel', onClose: v => resolve(v === true) });
    m.box.querySelector('#ec-ok').onclick = () => m.close(true);
  });
}

async function examSubmit(auto) {
  const E = state.exam; if (!E || E.submitted) return;
  // 手动交卷前先确认：未作答题数 >0 时明确提示「未作答按 0 分计，且不会写入错题本」。
  if (!auto) {
    const blank = E.items.filter(x => !x.chosen).length;
    const ok = await examConfirmBlank(blank, E.total);
    if (!ok) return;
  }
  E.submitted = true; clearInterval(E.timer);
  clearExamDraft();   // 已交卷，草稿作废
  const used = Math.round((E.minutes * 60 * 1000 - Math.max(0, E.deadline - Date.now())) / 1000);
  // 排雷批2：只提交 choice，判分/得分/SRS/错题本全部由服务端按题库答案算；
  // 不再传 correct（伪造无效），也不依赖前端缓存的 card.answer。
  const items = E.items.map(x => ({
    id: x.card.id,
    answered: !!x.chosen,
    choice: x.chosen || '',
  }));
  let res; try {
    res = await POST('/api/exam/submit', { title: E.title, duration: used, items, exam_key: E.examKey });
  } catch (e) { return fatal(e); }
  if (!res || res.ok !== true) {   // 排雷批2：服务端拒绝（非法交卷）要提示，不假装成功
    E.submitted = false;
    return fatal('交卷失败：' + ((res && res.error) || '服务端拒绝'));
  }
  const answered = E.items.filter(x => x.chosen).length;
  app.innerHTML = `
  <div class="exam-result card">
    <div class="sub" style="margin-bottom:6px">${auto ? '⏰ 时间到，已自动交卷' : '🎉 交卷成功'}</div>
    <div class="score" style="color:${res.score >= 60 ? 'var(--ok)' : 'var(--warn)'}">${res.score}</div>
    <div class="sub">得分</div>
    <div class="row" style="justify-content:center;margin:16px 0">
      <span class="tag">共 ${res.total} 题</span><span class="tag review">答对 ${res.correct}</span>
      <span class="tag">作答 ${answered}</span>${res.blank ? `<span class="tag" style="color:var(--warn)">未作答 ${res.blank}</span>` : ''}<span class="tag">用时 ${Math.floor(used / 60)}分${used % 60}秒</span>
    </div>
    <p class="sub">已作答的题按实际对错写入记忆曲线（答对→按记忆强度计算间隔，答错→回落重置），错题自动进错题本${res.blank ? `；未作答的 ${res.blank} 题不计入记忆曲线，也不进错题本` : ''}。</p>
    ${res.day_dup ? `<p class="sub" style="color:var(--warn);font-size:12px">其中 ${res.day_dup} 题今天已计入 SRS，本次仅记录作答、不重复推进${res.srs_reset ? `；${res.srs_reset} 题因答错已重置复习` : ''}。</p>` : ''}
    <div class="row" style="justify-content:center">
      <button class="btn" onclick="examReview()">逐题查看</button>
      <button class="btn ok" onclick="restartExam()">再来一卷</button>
      <a class="btn ghost" href="#/wrongbook">看错题本</a>
      <a class="btn ghost" href="#/">返回总览</a>
    </div>
  </div>
  <div id="ex-review"></div>`;
  refreshSide();
}
function examReview() {
  const E = state.exam; const box = document.getElementById('ex-review');
  box.innerHTML = `<h2>逐题对照</h2>` + E.items.map((x, i) => {
    const c = x.card; const ok = x.chosen && x.chosen === c.answer;
    return `<div class="card" style="margin-bottom:12px">
      <div class="row" style="justify-content:space-between"><b>第 ${i + 1} 题</b>
        <span class="tag ${ok ? 'review' : 'learning'}">${ok ? '✓ 正确' : (x.chosen ? '✗ 选' + x.chosen + '，应' + c.answer : '未作答，应' + c.answer)}</span></div>
      ${c.material ? `<details class="material-wrap" style="margin:8px 0"><summary style="cursor:pointer;color:var(--brand)">📄 给定材料</summary><div class="material">${c.material}</div></details>` : ''}
      <div class="stem" style="margin:10px 0">${c.stem}</div>
      <div class="opts">${c.options.map(o => `<div class="opt ${o.is_answer ? 'show-ans' : ''} ${x.chosen === o.key && !o.is_answer ? 'wrong' : ''}">
        <span class="k">${o.key}</span><span class="body">${optBody(o)}</span>
        ${x.chosen === o.key && !o.is_answer ? '<span style="color:var(--bad);font-weight:800">✗ 你选的</span>' : ''}
        ${o.is_answer ? '<span style="color:var(--ok);font-weight:800">✔ 正确</span>' : ''}</div>`).join('')}</div>
    </div>`;
  }).join('');
  box.scrollIntoView({ behavior: 'smooth' });
}
function restartExam() {
  const old = state.exam;
  if (old && old.timer) clearInterval(old.timer);
  let cfg = (old && old.cfg);
  if (!cfg) { try { cfg = JSON.parse(localStorage.getItem('kg_exam_last_cfg') || 'null'); } catch (e) { } }
  if (!cfg || !cfg.n || !cfg.minutes) cfg = { module: '', category: '', n: 10, minutes: 15 };
  startExam(cfg);
}

/* ---------- stats ---------- */
async function viewStats() {
  loading('统计中…');
  const [st, heat, sk, acc, weak] = await Promise.all([
    API('/api/stats'), API('/api/heatmap?days=180'), API('/api/streak'), API('/api/accuracy'), API('/api/weak'),
  ]);
  const hm = {}; heat.days.forEach(d => hm[d.d] = d.n);
  const cells = [];
  const todayD = new Date();
  const N = 182;
  const start = new Date(todayD); start.setDate(start.getDate() - (N - 1));
  // align start to Sunday
  start.setDate(start.getDate() - start.getDay());
  for (let d = new Date(start); d <= todayD; d.setDate(d.getDate() + 1)) {
    const key = d.toISOString().slice(0, 10);
    const n = hm[key] || 0;
    let lv = 0; if (n >= 20) lv = 4; else if (n >= 10) lv = 3; else if (n >= 5) lv = 2; else if (n >= 1) lv = 1;
    cells.push(`<div class="heat-cell l${lv}" title="${key}: ${n} 题"></div>`);
  }
  const goalPct = sk.goal ? Math.min(100, Math.round(sk.today / sk.goal * 100)) : 0;
  const maxAcc = (a) => { const t = (a.c || 0) + (a.w || 0); return t ? Math.round(a.c / t * 100) : 0; };
  app.innerHTML = `
  <h1>数据统计</h1><p class="sub">学习节奏 · 正确率 · 薄弱考点，一眼看清</p>
  <div class="grid g4">
    <div class="card kpi ok"><div class="n">${sk.current}</div><div class="l">🔥 连续打卡(天)</div></div>
    <div class="card kpi purple"><div class="n">${sk.best}</div><div class="l">🏆 最长连续(天)</div></div>
    <div class="card kpi brand"><div class="n">${st.studied_today}</div><div class="l">✅ 今日已练</div></div>
    <div class="card kpi warn"><div class="n">${st.wrong}</div><div class="l">📕 错题总数</div></div>
  </div>
  <div class="card" style="margin-top:16px">
    <div class="ring-row">
      <div class="ring" style="--v:${goalPct}"><div class="in"><b>${sk.today}/${sk.goal}</b><span>今日目标</span></div></div>
      <div>
        <h2 style="margin:0 0 8px">每日目标</h2>
        <p class="sub" style="margin:0 0 12px">当前每天目标 <b>${sk.goal}</b> 题</p>
        <div class="row">
          <input id="g-in" type="number" min="1" max="500" value="${sk.goal}" style="width:100px">
          <button class="btn sm" id="g-set">更新目标</button>
        </div>
      </div>
    </div>
  </div>
  <h2>练习热力图（近半年）</h2>
  <div class="card"><div class="heat-wrap"><div class="heat-grid">${cells.join('')}</div></div>
    <div class="heat-legend">少 <span class="heat-cell"></span><span class="heat-cell l1"></span><span class="heat-cell l2"></span><span class="heat-cell l3"></span><span class="heat-cell l4"></span> 多</div></div>
  <h2>各模块正确率</h2>
  <div class="card">
    ${acc.module.map(a => { const pc = maxAcc(a); return `<div class="acc-row">
      <span class="name">${esc(a.k)}</span><div class="track"><i style="width:${pc}%"></i></div>
      <span class="pct">${pc}% · 对${a.c}/错${a.w}</span></div>`; }).join('') || '<div class="sub" style="margin:0">练习后这里会显示正确率</div>'}
  </div>
  <h2>各大类正确率</h2>
  <div class="card">
    ${acc.category.slice(0, 12).map(a => { const pc = maxAcc(a); return `<div class="acc-row">
      <span class="name" title="${esc(a.k)}">${esc((a.k || '').slice(0, 14))}</span><div class="track"><i style="width:${pc}%"></i></div>
      <span class="pct">${pc}% · 对${a.c}/错${a.w}</span></div>`; }).join('') || '<div class="sub" style="margin:0">暂无数据</div>'}
  </div>
  <h2>薄弱考点（错误 / 遗忘最多）</h2>
  <div class="grid g2">
    ${weak.rows.slice(0, 12).map(r => `<div class="card kd-card" onclick="goKadianBrowse('${enc(r.kd)}')">
      <div class="row" style="justify-content:space-between"><b>${esc((r.kd || '').split('/').pop().slice(0, 26))}</b><span class="tag">${esc(r.m)}</span></div>
      <div class="sub" style="margin:6px 0">做过 ${r.seen} · 对 ${r.c || 0} 错 ${r.w || 0} · 遗忘 ${r.lp || 0}</div>
      <div class="bar"><i style="width:${r.acc}%;background:linear-gradient(90deg,var(--bad),var(--warn))"></i></div>
      <div class="sub" style="margin:4px 0 0">正确率 ${r.acc}%</div>
    </div>`).join('') || '<div class="sub">还没有练过错题，暂无薄弱点</div>'}
  </div>`;
  document.getElementById('g-set').onclick = async () => {
    const el = document.getElementById('g-in');
    const v = boundedInt(el, 1, 500, '每日目标'); if (v === null) return;
    await POST('/api/goal', { value: v }); viewStats();
  };
}

/* ---------- settings ---------- */
function viewSettings() {
  app.innerHTML = `
  <h1>设置</h1><p class="sub">外观与学习习惯</p>
  <div class="card" style="max-width:640px">
    <h2 style="margin-top:0">外观</h2>
    <div style="margin:14px 0">
      <div class="sub" style="margin-bottom:8px">主题 · 当前：<b id="st-theme-name"></b>（顶栏按钮也可快速循环）</div>
      <div class="theme-cards" id="theme-cards">
        ${[
          ['A', '清爽浅色', ['#f3f6f8','#fff','#0e7c86']],
          ['B', '深色夜读', ['#111826','#1a2536','#38bdf8']],
          ['C', '国风书卷', ['#f4ecd9','#faf5e9','#a63d2f']],
          ['D', '活力刷题', ['#eef1ff','#fff','#6d28d9']],
          ['auto', '跟随系统', ['#eef2f7','#1a2536','#888']],
        ].map(([k, name, cols]) => `<button class="theme-card" data-theme="${k}" aria-label="使用${name}主题">
          <span class="tc-swatch"><i style="background:${cols[0]}"></i><i style="background:${cols[1]}"></i><i style="background:${cols[2]}"></i></span>
          <span class="tc-name">${name}</span><span class="tc-check">✓</span></button>`).join('')}
      </div>
    </div>
    <div style="margin:14px 0">
      <div class="sub" style="margin-bottom:8px">字号</div>
      <div class="row" id="st-fonts">
        ${[14, 15, 16, 17, 18, 19].map(px => `<button class="qtool" data-px="${px}" style="font-size:${px}px">${px}</button>`).join('')}
      </div>
    </div>
    <div class="row" style="justify-content:space-between;margin:14px 0">
      <span>专注模式（隐藏侧栏，居中窄列）</span>
      <button class="btn ghost" id="st-focus"></button>
    </div>
  </div>
  <div class="card" style="max-width:640px;margin-top:16px">
    <h2 style="margin-top:0">每日目标</h2>
    <div class="row"><input id="st-goal" type="number" min="1" max="500" style="width:100px"><button class="btn" id="st-goal-save">保存</button>
      <span class="sub" id="st-goal-cur" style="margin:0"></span></div>
  </div>
  <div class="card" style="max-width:640px;margin-top:16px">
    <h2 style="margin-top:0">📤 数据导出</h2>
    <p class="sub" style="margin:0 0 12px">将错题本 / 笔记导出为 Markdown 文件，可粘贴到 Obsidian、Notion 等笔记软件。导出内容仅含当前账号数据。</p>
    <div class="row">
      <button class="btn" id="st-exp-wb">📕 导出错题本 (.md)</button>
      <button class="btn" id="st-exp-note">📝 导出笔记 (.md)</button>
    </div>
  </div>
    <div class="card" style="max-width:640px;margin-top:16px">
    <h2 style="margin-top:0">👤 账号管理</h2>
    <div class="row" style="justify-content:space-between;gap:16px;flex-wrap:wrap">
      <div>当前账号：<b id="st-user">—</b>${(ME && ME.username) ? '（用户名 ' + esc(ME.username) + '）' : ''}<br><span class="sub" style="margin:4px 0 0">${(ME && ME.anon) ? '游客模式：学习数据保存在本浏览器对应的云端身份，清空浏览器数据后将无法恢复。' : '各账号的学习进度、收藏与笔记相互隔离，凭用户名 + 密码登录。'}</span></div>
      <div class="row">
        <button class="btn ghost" id="st-switch">切换账号</button>
        <button class="btn" id="st-pw">修改密码</button>
        <button class="btn" id="st-out">退出账号</button>
        <button class="btn danger" id="st-del">删除当前账号</button>
        <button class="btn ok" id="st-upgrade">升级为正式账号</button>
      </div>
    </div>
    ${(ME && ME.anon) ? '<p class="sub" style="margin:10px 0 0">游客模式无需登录即可使用；如需跨设备同步或在其它浏览器继续学习，可「升级为正式账号」设定用户名与密码。</p>' : ''}
  </div>
  <div class="card" style="max-width:640px;margin-top:16px">
    <h2 style="margin-top:0">关于</h2>
    <p class="sub" style="margin:0">题库与学习数据均保存在服务端数据库，登录后使用。共 ${BOOT.total.toLocaleString()} 题。
    重新导入题库不影响已积累的复习进度、笔记与收藏。</p>
  </div>`;
  // 主题卡：点击设定并同步选中态（跟随系统随系统深浅切换）
  const syncThemeCards = () => {
    const cur = getTheme();
    const nm = document.getElementById('st-theme-name'); if (nm) nm.textContent = themeName(cur);
    document.querySelectorAll('#theme-cards .theme-card').forEach(c => c.classList.toggle('on', c.dataset.theme === cur));
  };
  syncThemeCards();
  document.querySelectorAll('#theme-cards .theme-card').forEach(c => c.onclick = () => { setTheme(c.dataset.theme); syncThemeCards(); });
  const fs = getFont();
  document.querySelectorAll('#st-fonts .qtool').forEach(b => {
    if (+b.dataset.px === fs) b.classList.add('on');
    b.onclick = () => { setFont(+b.dataset.px); document.querySelectorAll('#st-fonts .qtool').forEach(x => x.classList.remove('on')); b.classList.add('on'); };
  });
  const fbtn = document.getElementById('st-focus');
  const syncFocus = () => { fbtn.textContent = isFocus() ? '已开启 · 关闭' : '已关闭 · 开启'; fbtn.className = 'btn ' + (isFocus() ? 'ok' : 'ghost'); };
  syncFocus(); fbtn.onclick = () => { setFocus(!isFocus()); syncFocus(); };
  API('/api/streak').then(s => {
    document.getElementById('st-goal').value = s.goal;
    document.getElementById('st-goal-cur').textContent = '今日 ' + s.today + '/' + s.goal;
  });
  document.getElementById('st-goal-save').onclick = async () => {
    const el = document.getElementById('st-goal');
    const v = boundedInt(el, 1, 500, '每日目标'); if (v === null) return;
    await POST('/api/goal', { value: v });
    const s = await API('/api/streak'); document.getElementById('st-goal-cur').textContent = '今日 ' + s.today + '/' + s.goal;
    toast('已保存每日目标：' + v + ' 题', 'success');
  };
  // 功能5：导出 / 功能6：账号管理
  document.getElementById('st-exp-wb').onclick = async () => {
    const d = await API('/api/export/wrongbook');
    if (!d.text) { toast('当前账号还没有错题', 'error'); return; }
    downloadMd(d.filename, d.text);
  };
  document.getElementById('st-exp-note').onclick = async () => {
    const d = await API('/api/export/notes');
    if (!d.text) { toast('当前账号还没有笔记', 'error'); return; }
    downloadMd(d.filename, d.text);
  };
  const su = document.getElementById('st-user'); if (su) su.textContent = ME ? (ME.name || ME.username) : '未登录';
  const anon = !!(ME && ME.anon);
  if (document.getElementById('st-switch')) document.getElementById('st-switch').onclick = logoutUser;   // 切换账号 = 退出后用另一账号登录
  const pwBtn = document.getElementById('st-pw'); if (pwBtn) pwBtn.style.display = anon ? 'none' : '';
  const delBtn = document.getElementById('st-del'); if (delBtn) delBtn.style.display = anon ? 'none' : '';
  const upBtn = document.getElementById('st-upgrade'); if (upBtn) upBtn.style.display = anon ? '' : 'none';
  if (pwBtn) pwBtn.onclick = changePassword;
  document.getElementById('st-out').onclick = logoutUser;
  if (delBtn) delBtn.onclick = doDeleteUser;
  if (upBtn) upBtn.onclick = upgradeAccount;
}

/* 游客账号升级为正式账号：设定用户名 + 密码，解除匿名 */
function upgradeAccount() {
  const m = openModal(`
    <h2 style="margin-top:0">🛡️ 升级为正式账号</h2>
    <p class="sub" style="margin-bottom:14px">为游客身份设定用户名和密码后，即可在任何浏览器凭账号登录、继续你的学习进度（数据不变）。</p>
    <label class="fld" style="display:block;margin-bottom:8px">用户名<input id="up-user" size="20" autocomplete="username"></label>
    <label class="fld" style="display:block;margin-bottom:8px">密码（至少 6 位）<input id="up-pw" type="password" size="20" autocomplete="new-password"></label>
    <button class="btn ok" id="up-go" style="width:100%">升级并保存</button>
    <button class="btn ghost" id="up-cancel" style="width:100%;margin-top:8px" data-modal-close>取消</button>
  `, { focus: '#up-user' });
  const $ = id => m.box.querySelector('#' + id);
  $('up-go').onclick = async () => {
    const username = $('up-user').value.trim();
    const password = $('up-pw').value;
    if (!username || password.length < 6) { toast('用户名不能为空，密码至少 6 位', 'error'); return; }
    try {
      const r = await POST('/api/auth/upgrade', { username, password });
      if (!r.ok) { toast(r.error || '升级失败', 'error'); return; }
      onLoginOk(r); m.close(); location.reload();
    } catch (e) { toast('操作失败：' + e, 'error'); }
  };
}

/* ---------- 主题 / 字号 / 专注（第二批：四主题系统） ---------- */
const THEME_ORDER = ['A', 'B', 'C', 'D', 'auto'];
const THEME_NAMES = { A: '清爽浅色', B: '深色夜读', C: '国风书卷', D: '活力刷题', auto: '跟随系统' };
const THEME_ICONS = { A: '☀️', B: '🌙', C: '📜', D: '⚡', auto: '🌓' };
function getTheme() {
  let t = '';
  try { t = localStorage.getItem('kg_theme_v2') || ''; } catch (e) { }
  if (THEME_ORDER.includes(t)) return t;
  // 兼容旧偏好：旧 dark→B、旧 light→A、旧 auto→auto；新用户默认 auto。
  try {
    const old = localStorage.getItem('kg_theme') || '';
    if (old === 'dark') return 'B';
    if (old === 'light') return 'A';
    if (old === 'auto') return 'auto';
  } catch (e) { }
  return 'auto';
}
function themeName(t) { return THEME_NAMES[t] || t; }
function resolveReal(t) {
  if (t === 'auto') return (window.matchMedia && matchMedia('(prefers-color-scheme: light)').matches) ? 'A' : 'B';
  return THEME_ORDER.includes(t) ? t : 'B';
}
function applyTheme(t) {
  const real = resolveReal(t);
  document.documentElement.setAttribute('data-theme', real);
  const b = document.getElementById('theme-toggle');
  if (b) { b.textContent = THEME_ICONS[t] || '🌓'; b.title = '主题：' + themeName(t) + '（点击切换）'; }
  // 顶栏/设置页主题名同步
  const tname = document.getElementById('st-theme-name'); if (tname) tname.textContent = themeName(t);
}
function setTheme(t, sync) {
  try { localStorage.setItem('kg_theme_v2', t); } catch (e) { }
  applyTheme(t);
  // 随账号同步（游客也存服务端，换设备凭 token 恢复）；sync=false 用于启动时应用，避免回声。
  if (sync !== false && tok()) POST('/api/theme', { theme: t }).catch(() => { });
}
function toggleTheme() {
  const cur = getTheme();
  const next = THEME_ORDER[(THEME_ORDER.indexOf(cur) + 1) % THEME_ORDER.length];
  setTheme(next);
}
function getFont() { try { return +(localStorage.getItem('kg_fontscale')) || 15; } catch (e) { return 15; } }
/* 统一字号变量：写入 --fs 供正文/题干/选项/卡片等派生，同时保留 html font-size 兜底。
   注意：body 等元素改为 var(--fs) 派生后，单纯改 html font-size 不再影响它们，
   所以这里必须写 --fs（旧版本只写 html font-size，导致选 19 后 body 仍 15px）。 */
function setFont(px) {
  try { localStorage.setItem('kg_fontscale', px); } catch (e) { }
  document.documentElement.style.setProperty('--fs', px + 'px');
  document.documentElement.style.fontSize = px + 'px';
}
function isFocus() { return document.documentElement.getAttribute('data-focus') === '1'; }
function setFocus(on) {
  if (on) document.documentElement.setAttribute('data-focus', '1'); else document.documentElement.removeAttribute('data-focus');
  try { localStorage.setItem('kg_focus', on ? '1' : '0'); } catch (e) { }
}

/* ---------- 账号：登录 / 注册 / 退出 / 密码 ---------- */
function syncUserChip() {
  const el = document.getElementById('user-name'); if (!el) return;
  el.textContent = ME ? (ME.name || ME.username) : '未登录';
}

function onLoginOk(d) {
  setTok(d.token); ME = d.user;
  try { localStorage.removeItem('kg_cur_user'); } catch (e) { }   // 老标识不再使用
  syncUserChip();
}

/* 登录 / 注册界面（未登录时全屏，不列出任何账号名，避免泄露他人昵称） */
function showLogin(msg) {
  // 登录是未登录态唯一入口，不允许 Esc/遮罩/切路由随手关闭（dismissable:false）。
  const m = openModal(`
    <h2 style="margin-top:0">🔐 考公脑库</h2>
    <p class="sub" style="margin-bottom:14px">${msg ? esc(msg) + '<br>' : ''}登录后使用，各账号的学习数据相互隔离。</p>
    <div class="row" style="gap:8px;margin-bottom:12px">
      <button class="qtool on" id="lg-tab-login">登录</button>
      <button class="qtool" id="lg-tab-reg">注册新账号</button>
    </div>
    <label class="fld" style="display:block;margin-bottom:8px">用户名<input id="lg-user" size="20" autocomplete="username"></label>
    <label class="fld" style="display:block;margin-bottom:8px">密码<input id="lg-pw" type="password" size="20" autocomplete="current-password"></label>
    <label class="fld" id="lg-name-wrap" style="display:none;margin-bottom:8px">昵称（可留空）<input id="lg-name" size="20" maxlength="12"></label>
    <button class="btn ok" id="lg-go" style="width:100%">登录</button>
    <div class="guest-sep"><span>或</span></div>
    <button class="btn guest" id="lg-guest" style="width:100%">🚪 游客模式 · 免注册直接使用</button>
    <p class="sub" style="margin:12px 0 0;font-size:12px">💡 首次使用点「注册新账号」。用户名 2-20 字，密码至少 6 位。<br>游客模式无需账号，进度仅保存在本浏览器对应的云端身份，清空浏览器数据后将无法恢复。</p>
  `, { dismissable: false, focus: '#lg-user' });
  const box = m.box;
  const $ = id => box.querySelector('#' + id);
  let mode = 'login';
  const setMode = m => {
    mode = m;
    $('lg-tab-login').classList.toggle('on', m === 'login');
    $('lg-tab-reg').classList.toggle('on', m === 'reg');
    $('lg-go').textContent = m === 'login' ? '登录' : '注册并进入';
    $('lg-name-wrap').style.display = m === 'reg' ? 'block' : 'none';
  };
  $('lg-tab-login').onclick = () => setMode('login');
  $('lg-tab-reg').onclick = () => setMode('reg');
  const submit = async () => {
    const username = $('lg-user').value.trim();
    const password = $('lg-pw').value;
    if (!username || !password) { toast('请输入用户名和密码', 'error'); return; }
    try {
      if (mode === 'reg') {
        const r = await authFetch('/api/auth/register', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ username, password, name: $('lg-name').value.trim() }),
        }).then(r => r.json());
        if (!r.ok) { toast(r.error || '注册失败', 'error'); return; }
        onLoginOk(r); box.remove(); location.reload();
      } else {
        const r = await authFetch('/api/auth/login', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ username, password }),
        }).then(r => r.json());
        if (r.need_password) { box.remove(); return showSetPassword(username); }
        if (!r.ok) { toast(r.error || '登录失败', 'error'); return; }
        onLoginOk(r); box.remove(); location.reload();
      }
    } catch (e) { toast('操作失败：' + e, 'error'); }
  };
  $('lg-go').onclick = submit;
  $('lg-pw').onkeydown = e => { if (e.key === 'Enter') submit(); };
  $('lg-guest').onclick = async () => {
    try {
      const r = await authFetch('/api/auth/guest', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
      }).then(r => r.json());
      if (!r.ok) { toast(r.error || '进入游客模式失败', 'error'); return; }
      onLoginOk(r); box.remove(); location.reload();
    } catch (e) { toast('操作失败：' + e, 'error'); }
  };
  $('lg-user').focus();
}

/* 老账号首次补设密码 */
function showSetPassword(username) {
  // 强制流程弹窗，不允许随手关闭。
  const m = openModal(`
    <h2 style="margin-top:0">🔑 为账号设置密码</h2>
    <p class="sub" style="margin-bottom:14px">账号「${esc(username)}」还没有设置密码。请设置一个密码来保护你的学习记录，设置后其他人就无法进入你的账号。</p>
    <label class="fld" style="display:block;margin-bottom:8px">用户名<input id="sp-user" size="20" value="${esc(username)}"></label>
    <label class="fld" style="display:block;margin-bottom:8px">新密码（至少 6 位）<input id="sp-pw" type="password" size="20" autocomplete="new-password"></label>
    <button class="btn ok" id="sp-go" style="width:100%">设置密码并进入</button>
    <p class="sub" style="margin:12px 0 0;font-size:12px">⚠️ 请尽快完成设置，在此之前任何知道你用户名的人都可能占用该账号。</p>
  `, { dismissable: false, focus: '#sp-pw' });
  const box = m.box;
  const $ = id => box.querySelector('#' + id);
  const submit = async () => {
    const username2 = $('sp-user').value.trim();
    const password = $('sp-pw').value;
    if (!username2 || password.length < 6) { toast('密码至少 6 位', 'error'); return; }
    let legacy_id = '';
    try { legacy_id = localStorage.getItem('kg_cur_user') || ''; } catch (e) { }
    const r = await authFetch('/api/auth/claim', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: username2, password, legacy_id }),
    }).then(r => r.json());
    if (!r.ok) { toast(r.error || '设置失败', 'error'); return; }
    onLoginOk(r); m.close(); location.reload();
  };
  $('sp-go').onclick = submit;
  $('sp-pw').onkeydown = e => { if (e.key === 'Enter') submit(); };
}

/* 账号菜单：只显示自己，不列出他人账号 */
function openUserMenu() {
  const anon = !!(ME && ME.anon);
  const m = openModal(`
    <h2 style="margin-top:0">👤 账号</h2>
    <p class="sub" style="margin-bottom:14px">当前登录：<b>${esc((ME && ME.name) || '—')}</b>${(ME && ME.username) ? '（用户名 ' + esc(ME.username) + '）' : ''}</p>
    ${anon ? `<div class="card" style="background:var(--soft);border-color:var(--warn);margin-bottom:12px">
      <p class="sub" style="margin:0 0 8px">⚠️ 当前是<b>游客身份</b>：学习数据绑定在本浏览器身份上，<b>退出会永久删除全部进度、错题与笔记，且无法恢复</b>。</p>
      <button class="btn ok" id="um-upgrade" style="width:100%">🛡️ 先升级为正式账号（保留数据）</button>
    </div>` : ''}
    ${anon ? '' : '<button class="btn" id="um-pw" style="width:100%;margin-bottom:8px">🔑 修改密码</button>'}
    <button class="btn danger" id="um-out" style="width:100%;margin-bottom:8px">${anon ? '退出并删除游客数据' : '退出账号'}</button>
    <a class="btn ghost" href="#/settings" style="width:100%;margin-bottom:8px" data-modal-close>⚙ 账号管理</a>
    <button class="btn ghost" id="um-close" style="width:100%" data-modal-close>关闭</button>
  `, { focus: '#um-close' });
  const $ = id => m.box.querySelector('#' + id);
  $('um-out').onclick = () => { m.close(); logoutUser(); };
  if ($('um-pw')) $('um-pw').onclick = () => { m.close(); changePassword(); };
  if ($('um-upgrade')) $('um-upgrade').onclick = () => { m.close(); upgradeAccount(); };
}

function changePassword() {
  const m = openModal(`
    <h2 style="margin-top:0">🔑 修改密码</h2>
    <label class="fld" style="display:block;margin-bottom:8px">原密码<input id="cp-old" type="password" size="20"></label>
    <label class="fld" style="display:block;margin-bottom:12px">新密码（至少 6 位）<input id="cp-new" type="password" size="20" autocomplete="new-password"></label>
    <div class="row" style="justify-content:flex-end">
      <button class="btn ghost" id="cp-cancel" data-modal-close>取消</button>
      <button class="btn ok" id="cp-go">确认修改</button>
    </div>
  `, { focus: '#cp-old' });
  const $ = id => m.box.querySelector('#' + id);
  $('cp-go').onclick = async () => {
    const old_password = $('cp-old').value, password = $('cp-new').value;
    if (password.length < 6) { toast('新密码至少 6 位', 'error'); return; }
    const r = await POST('/api/auth/password', { old_password, password });
    if (!r.ok) { toast(r.error || '修改失败', 'error'); return; }
    onLoginOk(r); m.close(); toast('密码已修改 ✓', 'success');
  };
}

/* 退出账号：游客彻底删除数据，正式账号仅清本机凭证、数据保留在服务端 */
async function logoutUser() {
  const anon = !!(ME && ME.anon);
  let ok;
  if (anon) {
    // 文案与后端真实后果一致：游客退出会彻底删除该身份的全部数据。
    ok = await confirmBox(
      '退出并删除游客数据？',
      '游客身份无密码，退出后本浏览器对应的全部学习数据（复习进度、错题本、收藏、笔记、模考记录）将被永久删除且无法恢复。\n若想保留数据，请先取消并「升级为正式账号」。',
      '仍要退出并删除', '取消');
    if (!ok) { toast('已取消，数据未变动', 'success'); return; }
  } else {
    ok = await confirmBox('退出当前账号？',
      '你的学习数据仍安全保存在服务器上，之后用用户名和密码重新登录即可继续。', '退出', '取消');
    if (!ok) return;
  }
  await authFetch('/api/auth/logout', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
  }).catch(() => { });
  setTok(''); ME = null;
  location.reload();
}

async function doDeleteUser() {
  if (!ME) return;
  if (!await confirmBox('删除账号「' + ME.name + '」？',
      '该账号的复习进度、错题本、收藏和笔记将被永久清除，且无法恢复。', '继续', '取消')) return;
  if (!await confirmBox('再次确认', '此操作不可撤销，真的要删除吗？', '确认删除', '取消')) return;
  const password = await promptBox('输入密码以确认删除', '删除后数据无法恢复，请输入当前密码。', '当前密码', '确认删除');
  if (password === null) return;
  const r = await POST('/api/users/delete', { password });
  if (!r.ok) { toast(r.error || '删除失败', 'error'); return; }
  setTok(''); ME = null;
  location.reload();
}

/* ---------- boot ---------- */
(async function boot() {
  // 注意：跳转中(HEALING)不 return。若 location.replace 因故未生效，
  // 页面还能继续正常渲染，避免永远停在"加载中…"。
  applyTheme(getTheme());
  setFont(getFont());
  const tb = document.getElementById('theme-toggle'); if (tb) tb.onclick = toggleTheme;
  const fe = document.getElementById('focus-exit'); if (fe) fe.onclick = () => { setFocus(false); };
  initChromeExtras();
  if (window.matchMedia) {
    try { matchMedia('(prefers-color-scheme: light)').addEventListener('change', () => { if (getTheme() === 'auto') applyTheme('auto'); }); } catch (e) { }
  }
  try { BOOT = await API('/api/bootstrap'); } catch (e) { return fatal('后端未就绪：' + e); }

  // 提速第1批：登录态随 bootstrap 一并返回，首屏少一次公网往返。
  // 兼容旧后端（bootstrap 尚无 me 字段）时回退到 /api/auth/me。
  let me = BOOT.me || { ok: false };
  if (BOOT.me === undefined) {
    try { me = await authFetch('/api/auth/me').then(r => r.json()); } catch (e) { }
  }
  if (me && me.ok && me.user) {
    ME = me.user;
    // 四主题：账号偏好优先（跨设备同步）；账号没设过则保留本地偏好。
    if (ME.theme && THEME_ORDER.includes(ME.theme)) {
      try { localStorage.setItem('kg_theme_v2', ME.theme); } catch (e) { }
      applyTheme(ME.theme);
    }
  } else {
    setTok('');
    let legacy = '';
    try { legacy = localStorage.getItem('kg_cur_user') || ''; } catch (e) { }
    showLogin(legacy ? '检测到本机已有账号但尚未设置密码，请输入用户名登录后设置。' : '');
    return;   // 登录成功后会 reload
  }

  const un = document.getElementById('user-name'); if (un) un.onclick = () => openUserMenu();
  syncUserChip();
  nav(); refreshSide();
})();
