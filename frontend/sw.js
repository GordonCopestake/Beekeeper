const CACHE='beekeeper-shell-v12';
const SHELL=['/','/assets/styles.css','/assets/app.js','/manifest.webmanifest','/offline.html','/icons/icon-192.png','/icons/icon-512.png'];
self.addEventListener('install',e=>e.waitUntil(caches.open(CACHE).then(c=>c.addAll(SHELL)).then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{const r=e.request,u=new URL(r.url);if(r.method!=='GET'||u.origin!==location.origin||u.pathname.startsWith('/api/'))return;if(r.mode==='navigate'){e.respondWith(fetch(r).then(x=>{const copy=x.clone();caches.open(CACHE).then(c=>c.put('/',copy));return x}).catch(()=>caches.match('/').then(x=>x||caches.match('/offline.html'))));return}e.respondWith(caches.match(r).then(c=>c||fetch(r).then(x=>{if(x.ok)caches.open(CACHE).then(cache=>cache.put(r,x.clone()));return x}))) });
