/* 健保支付標準查詢 — 離線快取
   外殼（index.html 等）：有網路就拿新版，沒網路用快取。
   資料（data.json 支付標準、drug.json 藥品、mat.json 特材、shape.json 藥品外觀、lic.json 適應症與管制級別）：先用快取，新資料由頁面檢查 version.json 後寫入 nhi-data。
   安裝時只先抓支付標準，藥品與特材由頁面在背景抓（檔案較大，不擋安裝）。 */
const DATA_FILES = ['data.json', 'drug.json', 'mat.json', 'shape.json', 'lic.json'];
const SHELL = 'nhi-shell-v67';
const DATA = 'nhi-data';
const SHELL_FILES = ['./', 'index.html', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png', 'icon-180.png'];

self.addEventListener('install', e => {
  e.waitUntil((async () => {
    const c = await caches.open(SHELL);
    await c.addAll(SHELL_FILES.map(u => new Request(u, { cache: 'reload' })));
    const d = await caches.open(DATA);
    const url = new URL('data.json', self.registration.scope).href;
    if (!(await d.match(url))) await d.add(url);
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', e => {
  e.waitUntil((async () => {
    for (const k of await caches.keys()) if (k !== SHELL && k !== DATA) await caches.delete(k);
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  const name = url.pathname.split('/').pop();

  if (name === 'version.json') return; // 一律走網路

  if (DATA_FILES.includes(name)) {
    e.respondWith((async () => {
      const d = await caches.open(DATA);
      const key = url.origin + url.pathname;
      if (req.cache !== 'reload') {
        const hit = await d.match(key);
        if (hit) return hit;
      }
      const res = await fetch(req);
      if (res.ok) await d.put(key, res.clone());
      return res;
    })());
    return;
  }

  e.respondWith((async () => {
    const c = await caches.open(SHELL);
    try {
      /* no-cache：每次都向伺服器確認，不用瀏覽器暫存的舊檔 */
      const res = await fetch(req.url, { cache: 'no-cache' });
      if (res.ok) await c.put(req, res.clone());
      return res;
    } catch (err) {
      const hit = await c.match(req, { ignoreSearch: true }) || (req.mode === 'navigate' ? await c.match('index.html') : null);
      if (hit) return hit;
      throw err;
    }
  })());
});
