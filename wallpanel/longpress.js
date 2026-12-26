/* Executed only in an opted-in, published frame. No idle work or DOM scans. */
(function (duration, history) {
  'use strict';
  var press, guard, pending, timeout, toast, hide, log = [], client;
  var ignore = 'input,textarea,select,iframe,[contenteditable],[role=slider],[data-report-ignore]';
  var targets = '[data-report],[data-key],[data-heat],button,a,[role=button]';
  function listen(type, fn) { window.addEventListener(type, fn, true); }
  function note(kind, code) {
    if (!history || !code || !/^[a-zA-Z0-9_.:-]{1,90}$/.test(code)) return;
    if (log.length === 5) log.shift();
    log.push(new Date().toTimeString().slice(0,8)+' '+kind+' '+code);
  }
  function status(text) {
    if (!toast) {
      toast = document.createElement('div');
      toast.id = 'wp-hold-status';
      toast.setAttribute('role','status');
      toast.style.cssText = 'position:fixed;left:50%;bottom:6%;transform:translateX(-50%);z-index:2147483647;pointer-events:none;background:#221e19;color:#ffebcb;border:1px solid #e8c680;border-radius:12px;padding:12px 20px;font:18px sans-serif';
      document.body.appendChild(toast);
    }
    toast.textContent = text;
    toast.hidden = false;
    clearTimeout(hide);
    hide = setTimeout(function () { toast.hidden = true; },2700);
  }
  function bind() {
    client = window.Wallpanel;
    if (!client || !client.reportHold) return;
    client.onHoldResult = function (m) {
      if (m.id !== pending) return;
      clearTimeout(timeout);
      pending = null;
      status(m.number ? 'To-do #'+m.number+' erstellt' :
        m.error === 'limit' ? 'Zu viele Meldungen. Bitte später versuchen.' : 'To-do konnte nicht erstellt werden');
    };
    if (!history) return;
    client.onAck(function (m) { note('Antwort', m.id+':'+(m.ok?'ok':m.error)); });
    client.onMedia(function (m) { if (typeof m.ok === 'boolean') note('Medien',m.id+':'+(m.ok?'ok':'Fehler')); });
    client.onReportAction = function (id) { note('Aktion',id); };
    listen('error',function (e) {
      if (e.error) note('Fehler',e.error.name+':'+(e.filename || '').split('/').pop().split(/[?#]/)[0]+':'+e.lineno+':'+e.colno);
    });
  }
  function short(value,n) {
    return String(value == null ? '' : value).replace(/\s+/g,' ').trim().slice(0,n);
  }
  function attr(el,key) {
    var node = el.closest('['+key+']');
    return node && node.getAttribute(key);
  }
  function send(p) {
    if (pending) return status('Meldung wird gespeichert …');
    var el = p.el, b = p.box, info = {}, nonce = 'h', i, items = [];
    var random = window.crypto.getRandomValues(new Uint8Array(16));
    for (i=0;i<16;i++) nonce += ('0'+random[i].toString(16)).slice(-2);
    el.dispatchEvent(new CustomEvent('wallpanel-report',{bubbles:true,detail:info}));
    var key = attr(el,'data-key');
    var aliases = info.aliases || attr(el,'data-alias') || key || attr(el,'data-heat') || '';
    String(aliases).split(/\s+/).forEach(function (a) {
      if (items.length < 32 && /^[a-zA-Z][a-zA-Z0-9_-]{0,62}$/.test(a) && items.indexOf(a)<0) items.push(a);
    });
    var element = short(info.id || attr(el,'data-report-id') || b.id || key || el.id || b.localName,100);
    // Optional on older WebViews. No dependency on animation inspection.
    // eslint-disable-next-line compat/compat
    var animations = document.getAnimations;
    var msg = {t:'hold',id:nonce,area:short(info.area || attr(el,'data-report-area') || 'Dashboard',80),
      label:short(info.label || attr(el,'data-report') || element,100),element:element,aliases:items,
      value:short(info.value == null ? attr(el,'data-report-value') : info.value,42),
      disabled:!!b.disabled || b.getAttribute('aria-disabled')==='true',
      moving:!!(animations && animations.call(document).some(function (a) { return a.playState==='running'; })),
      point:[Math.round(p.x),Math.round(p.y),innerWidth,innerHeight],events:log.slice()};
    var trail = [], node = el;
    while (node && trail.length < 6) {
      if (node.id && /^[A-Za-z][A-Za-z0-9_-]{0,62}$/.test(node.id)) trail.push(node.id);
      node = node.parentElement;
    }
    if (trail.length) msg.trail = trail;
    while (items.length && JSON.stringify(msg).length > 1960) items.pop();
    if (!client || !client.reportHold || !client.reportHold(msg)) return status('Offline · kein To-do erstellt');
    pending = nonce;
    timeout = setTimeout(function () {
      pending = null;
      status('Keine Bestätigung · To-do-Liste prüfen');
    },8000);
  }
  function clear() {
    if (!press) return;
    clearTimeout(press.timer);
    if (press.box) press.box.classList.remove('wp-hold-mark');
    press = null;
  }
  function valid(p) {
    return p === press && !document.hidden && document.documentElement.contains(p.el) &&
      p.box.contains(document.elementFromPoint(p.x,p.y));
  }
  function mark() {
    var p = press;
    if (!p) return;
    p.box = p.el.closest(targets) || p.el.closest('[id]') || p.el;
    if (!valid(p)) return clear();
    guard = p.id;
    p.box.classList.add('wp-hold-mark');
    p.timer = setTimeout(function () {
      if (valid(p)) send(p);
      else clear();
    },Math.max(0,duration-(performance.now()-p.start)));
  }
  function down(e) {
    if (!e.isTrusted || !e.isPrimary || e.button !== 0) return clear();
    clear();
    guard = null;
    if (!e.target.closest || e.target.closest(ignore)) return;
    press = {id:e.pointerId,x:e.clientX,y:e.clientY,el:e.target,start:performance.now(),
      timer:setTimeout(mark,1000)};
  }
  function up(e) {
    if (press && press.id===e.pointerId) clear();
    if (guard !== e.pointerId) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    // Give existing press recognizers a cancellation, never a release action.
    e.target.dispatchEvent(new PointerEvent('pointercancel',{bubbles:true,pointerId:e.pointerId,
      pointerType:e.pointerType,isPrimary:true}));
  }
  function click(e) {
    if (guard != null && e.detail) {
      e.preventDefault();
      e.stopImmediatePropagation();
      guard = null;
    } else if (history && e.target.closest && !e.target.closest(ignore)) {
      var b = e.target.closest(targets+', [id]');
      if (b) note('Tipp',b.id || b.getAttribute('data-key'));
    }
  }
  if (!window.PointerEvent || !window.crypto || !window.crypto.getRandomValues) return;
  var style = document.createElement('style');
  style.textContent = '.wp-hold-mark{outline:2px solid #ebc57e!important;outline-offset:-3px!important}';
  document.head.appendChild(style);
  listen('pointerdown',down);
  listen('pointermove',function (e) {
    if (press && (Math.abs(e.clientX-press.x)>12 || Math.abs(e.clientY-press.y)>12)) clear();
  });
  listen('pointerup',up);
  listen('pointercancel',clear);
  listen('click',click);
  listen('contextmenu',function (e) { if (press) e.preventDefault(); });
  listen('blur',function (e) { if (e.target===window) clear(); });
  listen('pagehide',clear);
  document.addEventListener('visibilitychange',clear);
  document.addEventListener('DOMContentLoaded',bind);
})
