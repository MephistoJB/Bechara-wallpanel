/* Included only for dashboards with alarm grants. Never expose the server's
   challenge or the entered code to the sandboxed document or its port. */
function createAlarmHost(send) {
  'use strict';
  var names = {armed_home:'Zuhause', armed_away:'Abwesend', armed_night:'Nacht',
    armed_vacation:'Urlaub', disarmed:'Unscharfschalten'};
  var pending, timer, dialog, field, digits = '', deadline;

  function reset() {
    clearTimeout(timer);
    pending = null;
    digits = '';
    if (!dialog) return;
    field.value = '';
    if (dialog.open) dialog.close();
    dialog.parentNode.removeChild(dialog);
    dialog = field = null;
  }
  function cancel() {
    var p = pending;
    if (!p) return;
    reset();
    send({t:'alarm_cancel',id:p.id,seq:p.seq});
  }
  function request(m) {
    if (m.t === 'alarm_cancel') {
      if (pending && m.id === pending.id && m.seq === pending.seq) cancel();
      return;
    }
    if (pending || document.hidden || typeof m.mode !== 'string' ||
        !Object.prototype.hasOwnProperty.call(names,m.mode) || typeof m.seq !== 'number' ||
        m.seq < 1 || m.seq > 2147483647 || m.seq % 1) return;
    pending = {t:'alarm_prepare',id:m.id,mode:m.mode,seq:m.seq};
    deadline = Date.now() + 30000;
    timer = setTimeout(cancel,30000);
    send(pending);
  }
  function prompt(m) {
    var p = pending, numeric = m.format === 'number', text = m.format === 'text';
    if (!p || dialog || m.id !== p.id || m.seq !== p.seq || m.mode !== p.mode) return;
    if ((!numeric && !text && (m.format !== null || m.mode === 'disarmed')) ||
        typeof m.challenge !== 'string' || !/^[a-zA-Z0-9_-]{32}$/.test(m.challenge) ||
        document.hidden || Date.now() >= deadline) return cancel();

    var box = document.createElement('dialog');
    if (!box.showModal) return cancel();
    dialog = box;
    box.id = 'wpAlarm';
    box.setAttribute('aria-labelledby','wpTitle');
    var style = document.createElement('style');
    style.textContent =
      '#wpAlarm{box-sizing:border-box;width:390px;max-width:96vw;max-height:96vh;overflow:auto;' +
      'padding:18px;border:1px solid #ecca87;border-radius:20px;background:linear-gradient(145deg,#322a21,#171614);' +
      'color:#fff3dd;font:18px Arial,sans-serif;text-align:center}' +
      '#wpAlarm::backdrop{background:#090704be}' +
      '#wpAlarm strong{display:block;color:#ffda93;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}' +
      '#wpTitle{font-size:23px;margin:9px 0}' +
      '#wpCode{display:block;box-sizing:border-box;width:100%;height:44px;background:#151411;color:#ffe1a6;' +
      'border:1px solid #8e744e;border-radius:10px;font:22px/42px Arial,sans-serif;text-align:center;overflow:hidden}' +
      '#wpAlarm button{position:static;min-height:50px;border-radius:12px;margin:3px 1%;width:31%;' +
      'border:1px solid #947953;background:#2c2823;color:#fff4de;font:21px Arial,sans-serif;touch-action:manipulation}' +
      '#wpAlarm footer{margin-top:7px}#wpAlarm footer button{font-size:17px;width:48%}' +
      '#wpAlarm #wpConfirm{background:#efcb88;color:#241a0c;font-weight:bold}' +
      '#wpAlarm button:disabled{opacity:.45}#wpAlarm button:active{border-color:white}';
    box.appendChild(style);
    function add(parent,tag,value,id) {
      var el = document.createElement(tag);
      if (id) el.id = id;
      if (value) el.textContent = value;
      parent.appendChild(el);
      return el;
    }
    var disarm = p.mode === 'disarmed';
    var title = (disarm ? '' : 'Scharfschalten · ') + names[p.mode];
    add(box,'strong',String(m.label || p.id));
    add(box,'div',title,'wpTitle');
    field = add(box,text ? 'input' : 'output',null,'wpCode');
    if (text) {
      field.type = 'password';
      field.autocomplete = 'off';
      field.setAttribute('autocorrect','off');
      field.setAttribute('autocapitalize','none');
      field.spellcheck = false;
      field.placeholder = 'Alarmcode';
      field.oninput = update;
    } else if (numeric) {
      var keys = add(box,'div');
      '123456789C0⌫'.split('').forEach(function (key) {
        add(keys,'button',key).onclick = function (e) {
          if (e.isTrusted && box === dialog) enter(key);
        };
      });
    } else {
      field.style.display = 'none';
    }
    field.setAttribute('aria-label','Alarmcode');
    var footer = add(box,'footer');
    var back = add(footer,'button','Abbrechen','wpCancel');
    var ok = add(footer,'button',disarm ? 'Unscharfschalten' : 'Scharfschalten','wpConfirm');
    function update() {
      if (numeric) field.value = digits ? new Array(digits.length+1).join('•') : 'Alarmcode';
      ok.disabled = numeric ? !digits : text && (!field.value || /[\x00-\x1f\x7f]/.test(field.value));
    }
    function enter(key) {
      if (key === 'C') digits = '';
      else if (key === '⌫') digits = digits.slice(0,-1);
      else if (digits.length < 128) digits += key;
      update();
    }
    box.onkeydown = function (e) {
      if (box !== dialog || !e.isTrusted) return;
      if (e.key === 'Escape') { e.preventDefault(); cancel(); }
      else if (numeric && (/^[0-9]$/.test(e.key) || e.key === 'Backspace')) {
        e.preventDefault();
        enter(e.key === 'Backspace' ? '⌫' : e.key);
      }
    };
    back.onclick = box.oncancel = function (e) {
      e.preventDefault();
      if (box === dialog) cancel();
    };
    ok.onclick = function (e) {
      if (p !== pending || !e.isTrusted || ok.disabled) return;
      if (document.hidden || Date.now() >= deadline) return cancel();
      var data = {t:'alarm_confirm',id:p.id,mode:p.mode,seq:p.seq,challenge:m.challenge};
      if (m.format) data.code = numeric ? digits : field.value;
      reset();
      send(data);
    };
    document.body.appendChild(box);
    update();
    try {
      box.showModal();
      (text ? field : back).focus();
    } catch (e) { cancel(); }
  }
  function consume(raw) {
    if (typeof raw !== 'string') return true;
    if (!pending && raw.indexOf('alarm_prompt') < 0) return false;
    var m;
    try { m = JSON.parse(raw); } catch (e) { return true; }
    if (m.t === 'alarm_prompt') {
      prompt(m);
      return true;
    }
    if (!pending) return false;
    if (m.t === 'init' || m.t === 'status' ||
        (m.t === 'alarm_result' && m.id === pending.id && m.seq === pending.seq)) reset();
    else if ((m.t === 'alarm' && m.id === pending.id) ||
        (m.t === 'state' && m.s && Object.prototype.hasOwnProperty.call(m.s,pending.id))) cancel();
    return false;
  }
  document.addEventListener('visibilitychange',function () { if (document.hidden) cancel(); });
  return {request:request,consume:consume,reset:reset};
}
