// Shows a reminder on the iPhone when the page is closed. Newer iPhones do it without this.
self.addEventListener('push', (event) => {
  const { title, ...more } = event.data.json().notification;
  event.waitUntil(self.registration.showNotification(title, { ...more, icon: 'icon.png' }));
});
self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  event.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(([page]) => (page ? page.focus() : self.clients.openWindow('/'))));
});
