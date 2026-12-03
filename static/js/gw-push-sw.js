/* Service worker de las notificaciones de Orum (docs/30, fase 1). Solo hace tres cosas: recibe el aviso que empuja el servidor, lo muestra y le avisa a las pestañas abiertas para que
   la campana se actualice sola (sin que la página consulte nada). NO tiene manejador `fetch`: no intercepta ni guarda ninguna petición. */
self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (e) { e.waitUntil(self.clients.claim()); });

self.addEventListener('push', function (e) {
  var d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = {}; }
  var title = d.title || 'Orum';
  var tasks = [
    self.registration.showNotification(title, { body: d.body || '', tag: d.tag || 'gw', renotify: true, icon: '/static/img/orum-app-192.png', badge: '/static/img/favicon-32.png', data: { url: d.url || '/', id: d.id || null } }),
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (list) { list.forEach(function (c) { c.postMessage({ type: 'gw-notification', id: d.id || null, title: title, body: d.body || '', url: d.url || '/', unread: d.unread }); }); })
  ];
  if (typeof d.unread === 'number' && self.navigator && self.navigator.setAppBadge) tasks.push(self.navigator.setAppBadge(d.unread).catch(function () {}));
  e.waitUntil(Promise.all(tasks));
});

self.addEventListener('notificationclick', function (e) {
  e.notification.close();
  var data = e.notification.data || {};
  var url = (typeof data.url === 'string' && /^\/(?![\/\\])/.test(data.url)) ? data.url : '/';          // solo rutas internas
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (list) {
    for (var i = 0; i < list.length; i++) {
      var c = list[i];
      if ('focus' in c) { c.postMessage({ type: 'gw-notification-open', id: data.id || null, url: url }); if ('navigate' in c) { try { c.navigate(url); } catch (err) { /* otra pestaña sin permiso */ } } return c.focus(); }
    }
    return self.clients.openWindow(url);
  }));
});
