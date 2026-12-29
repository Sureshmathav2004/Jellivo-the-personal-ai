// When the laptop can't be reached, an icon on the Home Screen would open an empty page, without a way to try again. So this page tries by itself.
const AWAY = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><title>No connection</title>
<style>:root { color-scheme: dark; } body { margin: 0; min-height: 100vh; min-height: 100dvh; display: grid; place-content: center; gap: 12px; padding: 24px; box-sizing: border-box; text-align: center; background: #0b0a14; color: #ece9f8; font: 17px/1.5 system-ui; }
h1 { font-size: 22px; margin: 0; } p { margin: 0; max-width: 34ch; opacity: .8; } button { justify-self: center; min-height: 48px; padding: 0 24px; border: 0; border-radius: 24px; font: inherit; background: #6d5cf0; color: #fff; }</style>
<h1>I can’t reach your laptop</h1><p>Is it on, and awake? Is Tailscale turned on, on this phone and on the laptop? I keep trying.</p><button onclick="location.reload()">Try now</button>
<script>const look = async () => { try { if ((await fetch('/manifest.json', { cache: 'no-store', signal: AbortSignal.timeout(5000) })).ok) return location.reload(); } catch {} setTimeout(look, 3000); }; setTimeout(look, 2000); document.addEventListener('visibilitychange', () => document.hidden || look());</script>`;
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('fetch', (event) => {
  if (event.request.mode !== 'navigate') return;
  event.respondWith(fetch(event.request, { signal: AbortSignal.timeout(10000) }).catch(() => new Response(AWAY, { headers: { 'Content-Type': 'text/html; charset=utf-8' } })));
});
// Shows a reminder on the iPhone when the page is closed. Newer iPhones do it without this.
self.addEventListener('push', (event) => {
  const { title, ...more } = event.data.json().notification;
  event.waitUntil(self.registration.showNotification(title, { ...more, icon: 'icon.png' }));
});
self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  event.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(([page]) => (page ? page.focus() : self.clients.openWindow('/'))));
});
