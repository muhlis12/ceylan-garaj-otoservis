self.addEventListener('install', event => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil((async () => {
  for (const key of await caches.keys()) {
    if (key.startsWith('otoservis-pro-')) await caches.delete(key);
  }
  await self.clients.claim();
})()));
// Private pages are always network-only. Never cache customer pages.
