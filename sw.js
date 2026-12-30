// Network-first app shell cache: works offline, never serves a stale app when online.
// Firestore keeps its own offline cache, so data needs nothing here.
const C = 'ak-vault-v14'
self.addEventListener('install', e => self.skipWaiting())
self.addEventListener('activate', e => e.waitUntil(caches.keys().then(k => Promise.all(k.filter(x => x !== C).map(x => caches.delete(x)))).then(() => self.clients.claim())))
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url)
  if (e.request.method !== 'GET' || u.origin !== location.origin) return
  const nav = e.request.mode === 'navigate'
  // index.html never from the HTTP cache: new deploys show at once
  e.respondWith(fetch(e.request, nav ? { cache: 'no-cache' } : {}).then(r => {
    if (r.ok) { const copy = r.clone(); caches.open(C).then(c => c.put(e.request, copy)) }
    return r
  }).catch(() => caches.match(e.request).then(r => r || caches.match('./'))))
})
// Hashed bundles pile up across deploys: after the new page loads, drop assets it no longer uses.
self.addEventListener('message', e => {
  if (e.data?.keep) caches.open(C).then(c => c.keys().then(ks => ks.forEach(k => { const p = new URL(k.url).pathname; if (p.includes('/assets/') && !e.data.keep.some(x => p.endsWith(x))) c.delete(k) })))
})
