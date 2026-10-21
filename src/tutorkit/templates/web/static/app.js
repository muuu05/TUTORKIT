/* tutorkit 웹 앱 — 서비스 워커 등록, 홈 화면에 추가 안내, 알림 켜기/끄기 (학생 '내 과제' 화면의 #app-card).
 * 선생님 과제 현황의 #app-card는 홈 화면에 추가 안내만 (알림 칸 없음).
 * 알림 주소(구독)는 학생이 [알림 켜기]를 눌러 허락한 기기만 서버에 보낸다. */
(function () {
  'use strict';
  /* 코드 칸: 대문자로 바꾸고 세 글자마다 '-' (ABC-234) — 휴대폰 자판으로 넣기 쉽게. 검사는 서버가 한다 */
  var codeIn = document.getElementById('code');
  if (codeIn) {
    codeIn.addEventListener('input', function () {
      var raw = codeIn.value.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 6);
      var v = raw.length > 3 ? raw.slice(0, 3) + '-' + raw.slice(3) : raw;
      if (v !== codeIn.value) codeIn.value = v;
    });
  }
  if (!('serviceWorker' in navigator)) return;
  navigator.serviceWorker.register('/sw.js').catch(function () {});
  var card = document.getElementById('app-card');
  if (!card) return;

  var q = function (s) { return card.querySelector(s); };
  var ua = navigator.userAgent || '';
  var ios = /iPhone|iPad|iPod/i.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  var android = /Android/i.test(ua);
  var standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) ||
                   navigator.standalone === true;
  var vapid = card.getAttribute('data-vapid') || '';
  var pushable = !!vapid && 'PushManager' in window && 'Notification' in window;
  var show = function (el, on) { if (el) el.hidden = !on; if (on) card.hidden = false; };

  /* 1) 홈 화면에 추가 — 안드로이드 크롬은 버튼, 아이폰은 공유 메뉴 안내 */
  if (!standalone) {
    if (ios) { show(q('.app-ins'), true); show(q('.ins-ios'), true); }
    else if (android) { show(q('.app-ins'), true); show(q('.ins-other'), true); }
    window.addEventListener('beforeinstallprompt', function (e) {
      e.preventDefault();
      var btn = q('.ins-btn');
      show(q('.app-ins'), true); show(q('.ins-other'), false); show(btn, true);
      btn.onclick = function () {
        e.prompt();
        e.userChoice.then(function () { show(btn, false); }).catch(function () {});
      };
    });
  }

  /* 2) 알림 — 알림 칸이 있는 카드(학생)만 */
  if (!q('.app-push')) return;
  var msg = q('.push-msg'), on = q('.push-on'), off = q('.push-off');
  var TEXT = {
    on: '알림이 켜져 있어요. 새 과제가 오거나 마감이 다가오면 알려 드려요.',
    off: '새 과제와 마감 전날 알림을 받을 수 있어요.',
    denied: '알림이 막혀 있어요. 휴대폰 설정에서 이 앱(또는 브라우저)의 알림을 허용해 주세요.',
    ios: '아이폰 · 아이패드는 홈 화면에 추가한 앱에서 알림을 켤 수 있어요 (iOS 16.4 이상).',
    busy: '잠시만요…',
    fail: '알림을 켜지 못했어요. 잠시 뒤 다시 눌러 주세요.'
  };
  function setPush(state) {
    show(q('.app-push'), true);
    msg.textContent = TEXT[state];
    on.hidden = !(state === 'off' || state === 'fail');
    off.hidden = state !== 'on';
  }
  function api(path, body) {
    return fetch(path, {
      method: 'POST', credentials: 'same-origin', body: JSON.stringify(body),
      headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'tutorkit' }
    }).then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); });
  }
  function serverKey() {
    var s = vapid.replace(/-/g, '+').replace(/_/g, '/');
    s += '===='.slice(0, (4 - s.length % 4) % 4);
    var raw = atob(s), out = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
    return out;
  }
  function currentSub() {
    return navigator.serviceWorker.ready.then(function (r) { return r.pushManager.getSubscription(); });
  }

  if (ios && !standalone) {
    setPush('ios');                        /* 아이폰 알림은 홈 화면에 추가한 앱에서만 */
  } else if (pushable) {
    currentSub().then(function (sub) {
      if (Notification.permission === 'denied') return setPush('denied');
      if (sub && Notification.permission === 'granted') {
        setPush('on');
        return api('/api/push', sub.toJSON()).catch(function () {});   /* 서버에 다시 알려 둔다 (코드 재발급 뒤 등) */
      }
      setPush('off');
    }).catch(function () { setPush('off'); });

    on.addEventListener('click', function () {
      setPush('busy');
      Notification.requestPermission().then(function (p) {            /* 누른 순간에 물어야 한다 (아이폰) */
        if (p !== 'granted') { setPush(p === 'denied' ? 'denied' : 'off'); return null; }
        return navigator.serviceWorker.ready.then(function (r) {
          return r.pushManager.getSubscription().then(function (s) {
            return s || r.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: serverKey() });
          });
        }).then(function (sub) { return api('/api/push', sub.toJSON()); }).then(function () { setPush('on'); });
      }).catch(function () { setPush('fail'); });
    });

    off.addEventListener('click', function () {
      setPush('busy');
      currentSub().then(function (sub) {
        if (!sub) return null;
        return api('/api/push/off', { endpoint: sub.endpoint }).catch(function () {})
          .then(function () { return sub.unsubscribe(); });
      }).then(function () { setPush('off'); }).catch(function () { setPush('off'); });
    });
  }
})();
