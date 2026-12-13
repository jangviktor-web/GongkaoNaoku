/* 考公脑库 · 版本自愈 + 静态资源缓存 Service Worker
 *
 * 背景：页面曾被下发 Cache-Control: public, max-age=86400，浏览器和 CDN 边缘节点
 * 都会把旧版本留 24 小时，导致"改完代码打开还是旧界面"、甚至页面卡在加载中。
 *
 * 策略：
 *   1) 导航自愈（原有，不动）：拦截 / 与 /index.html，改取 /index.html?v=<ver>（必回源）。
 *   2) 静态资源缓存（第4批）：只缓存带 ?v=<ver> 的 /static/*.js|css。
 *      - 缓存名带版本号 → 版本升级时 SW 重装，activate 清理旧版本所有缓存，绝不残留旧文件。
 *      - URL 本身含 ?v= 版本号 → 版本变了 URL 就变，天然不会命中旧缓存。
 *      - 仅 GET、同源、/static/ 路径；绝不碰 /api/* 与图片，业务数据与题库图零影响。
 * 任何一步失败都退回普通网络请求，最坏情况等同于没有缓存。
 */
const SW_VER = '__APP_VER__';                 // 服务端下发时替换为当前版本号
const CACHE = 'kg-static-' + SW_VER;          // 版本隔离：每版一个缓存库

self.addEventListener('install', () => { self.skipWaiting(); });

self.addEventListener('activate', (e) => {
  e.waitUntil((async () => {
    // 清理所有非当前版本的缓存库（含历史遗留命名），杜绝旧文件被误用。
    const names = await caches.keys();
    await Promise.all(names
      .filter(n => n !== CACHE && n.indexOf('kg-static-') === 0)
      .map(n => caches.delete(n)));
    await self.clients.claim();
  })());
});

self.addEventListener('message', (e) => { if (e.data === 'skipWaiting') self.skipWaiting(); });

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  let url;
  try { url = new URL(req.url); } catch (err) { return; }
  if (url.origin !== self.location.origin) return;

  // ---- 1) 导航自愈（原有逻辑，保持不动）----
  const isNav = req.mode === 'navigate' ||
    (req.headers.get('accept') || '').indexOf('text/html') >= 0;
  if (isNav && (url.pathname === '/' || url.pathname === '/index.html')) {
    e.respondWith(
      fetch('/index.html?v=' + SW_VER, { cache: 'reload' })
        .then((res) => (res && res.ok ? res : fetch(req)))
        .catch(() => fetch(req))
        .catch(() => Response.error())
    );
    return;
  }

  // ---- 2) 静态资源缓存（第4批）----
  // 仅 /static/ 下、带 ?v= 版本参数的 js/css：URL 含版本号，缓存天然版本隔离。
  if (url.pathname.indexOf('/static/') === 0 && url.search.indexOf('v=') >= 0 &&
      /\.(js|css)$/.test(url.pathname)) {
    e.respondWith((async () => {
      const cache = await caches.open(CACHE);
      const hit = await cache.match(req);
      if (hit) return hit;                       // 命中：零网络往返
      try {
        const res = await fetch(req);
        if (res && res.ok) cache.put(req, res.clone());   // 未命中：回源并缓存
        return res;
      } catch (err) {
        return hit || Response.error();          // 网络失败：有旧缓存则用，否则报错
      }
    })());
  }
  // 其余请求（/api/*、图片、字体等）一律不拦截，走浏览器默认网络/HTTP 缓存。
});
