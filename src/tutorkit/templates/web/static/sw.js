/* tutorkit 서비스 워커 — 알림 보여 주기 · 알림을 누르면 과제 열기 · 인터넷이 끊겼을 때 안내 화면.
 * 과제 · 답 · 학생 정보는 저장하지 않는다 (안내 화면과 그 모양에 필요한 파일만). 판을 바꾸면 CACHE 이름을 올린다. */
'use strict';
var CACHE = 'tutorkit-v2';      /* v2: 끊김 안내의 [다시 열기]가 보던 주소로 (선생님 앱) */
var PRECACHE = ['/offline', '/static/web.css', '/static/icon-192.png'];

self.addEventListener('install', function (e) {
  e.waitUntil(caches.open(CACHE).then(function (c) { return c.addAll(PRECACHE); })
    .then(function () { return self.skipWaiting(); }));
});

self.addEventListener('activate', function (e) {
  e.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k !== CACHE; }).map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

/* 화면 이동만 가로챈다: 먼저 인터넷으로, 안 되면 안내 화면. 그 밖의 요청은 브라우저에 그대로 맡긴다. */
self.addEventListener('fetch', function (e) {
  var r = e.request;
  if (r.method !== 'GET' || r.mode !== 'navigate') return;
  e.respondWith(fetch(r).catch(function () { return caches.match('/offline'); }));
});

self.addEventListener('push', function (e) {
  var d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = { body: e.data ? e.data.text() : '' }; }
  var opts = { body: d.body || '', data: { url: d.url || '/' }, icon: '/static/icon-192.png',
               badge: '/static/badge-72.png', lang: 'ko' };
  if (d.tag) { opts.tag = d.tag; opts.renotify = true; }
  /* 아이폰은 푸시마다 알림을 꼭 보여 줘야 한다 (조용한 푸시 없음) */
  e.waitUntil(self.registration.showNotification(d.title || 'tutorkit', opts));
});

self.addEventListener('notificationclick', function (e) {
  e.notification.close();
  var target = new URL((e.notification.data && e.notification.data.url) || '/', self.location.origin).href;
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (list) {
    for (var i = 0; i < list.length; i++) {
      if (list[i].url === target && 'focus' in list[i]) return list[i].focus();
    }
    for (var j = 0; j < list.length; j++) {
      var w = list[j];
      if ('navigate' in w && new URL(w.url).origin === self.location.origin) {
        return w.navigate(target).then(function (c) { return c ? c.focus() : self.clients.openWindow(target); })
          .catch(function () { return self.clients.openWindow(target); });
      }
    }
    return self.clients.openWindow(target);
  }));
});
