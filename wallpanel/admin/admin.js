'use strict';
// Build the admin DOM from text nodes. The only document accepting uploaded
// markup is the opaque, sandboxed preview below.
const $ = id => document.getElementById(id);
const heading = $('heading'), tabs = $('tabs'), workspace = $('workspace');
let overview, doc, catalog, active = '', dirty = false, busy = false, timer;
let currentFile, editor, resize, previewTimer;
let noteDirty = false;
const histories = new Map();
const observers=new Set();

function el(tag, className, ...children) {
  const node = document.createElement(tag);
  node.className = className;
  node.append(...children.filter(item => item != null));
  return node;
}
const row = (...nodes) => el('div','row',...nodes);
const spread = (...nodes) => el('div','spread',...nodes);
const stack = (...nodes) => el('div','stack',...nodes);
const panel = (...nodes) => el('section','panel stack',...nodes);
const muted = text => el('p','muted',text);
const title = text => el('h2','',text);
const label = (name, node) => el('label','',name,node);
const badge = (text, kind='') => el('span','badge '+kind,text);
const date = value => value ? new Date(value * 1000).toLocaleString('de-DE') : '–';
const size = n => n < 1024 ? n + ' B' : (n/1024).toFixed(1) + ' KB';
const changed = () => { dirty = true; };
const abandon = () => !(dirty || noteDirty) || confirm('Ungespeicherte Änderungen verwerfen?');
const abandonNote = () => !noteDirty || confirm(active === 'todos' ? 'Ungespeichertes To-do verwerfen?' : 'Ungespeicherten Eintrag verwerfen?');
function notify(message, error=false) {
  clearTimeout(timer);
  $('toast').className = error ? 'error' : '';
  $('toast').textContent = message;
  $('toast').hidden = false;
  timer = setTimeout(() => { $('toast').hidden = true; }, error ? 8000 : 3500);
}
async function run(fn) {
  if (busy) return;
  busy = true;
  try { await fn(); }
  catch (error) { notify(error.message, true); }
  finally { busy = false; }
}
function button(name, fn, style='') {
  const node = el('button',style,name);
  node.onclick = () => run(fn);
  return node;
}
function download(name, url) {
  const link = el('a','button',name);
  link.href = url;
  link.download = '';
  return link;
}
function input(value, update, type='text') {
  const node = el('input','');
  node.type = type;
  node.value = value ?? '';
  node.oninput = () => update(type === 'number' ? node.valueAsNumber : node.value);
  return node;
}
function choose(options, value, update) {
  const node = el('select','');
  for (const [id,name] of Object.entries(options)) node.add(new Option(name,id));
  node.value = value;
  node.onchange = () => update(node.value);
  return node;
}
function check(name, value, update) {
  const node = el('input','');
  node.type = 'checkbox';
  node.checked = !!value;
  node.onchange = () => update(node.checked);
  return el('label','check',node,name);
}
function table(headers, rows) {
  if (!rows.length) return muted('Keine Einträge vorhanden.');
  const tr = (tag, cells) => el('tr','', ...cells.map(c => el(tag,'',c)));
  return el('div','scroll',el('table','',el('thead','',tr('th',headers)),el('tbody','',...rows.map(r => tr('td',r)))));
}
function encode(text) {
  const bytes = new TextEncoder().encode(text);
  let str = '';
  for (let i=0; i<bytes.length; i+=8192) str += String.fromCharCode(...bytes.subarray(i,i+8192));
  return btoa(str);
}
const decode = data => new TextDecoder('utf-8',{fatal:true}).decode(Uint8Array.from(atob(data), c => c.charCodeAt(0)));
async function api(path='', payload) {
  const result = await fetch('api'+path, payload ? {
    method:'POST', headers:{'Content-Type':'application/json','X-Wallpanel':'1'},body:JSON.stringify(payload)
  } : {cache:'no-store'});
  const data = await result.json().catch(() => null);
  if (data?.error && data.report?.errors) {
    const box=el('details','panel',el('summary','','Fehlgeschlagener Build · '+data.report.dashboard),
      el('pre','component-report',JSON.stringify(data.report,null,2)));
    box.open=true;
    box.dataset.buildFailure='1';
    workspace.querySelector('[data-build-failure]')?.remove();
    workspace.prepend(box);
  } else if(data?.report || data?.ok) workspace.querySelector('[data-build-failure]')?.remove();
  if (!result.ok || !data || data.error) throw Error(data?.error || 'Ingress nicht erreichbar oder Zugriff verweigert ('+result.status+').');
  return data;
}
const post = (op, args) => api('', {op,...args});
function upload(name, accept, limit, handler, multiple=false) {
  return button(name, () => {
    const file = el('input','');
    Object.assign(file, {type:'file',accept,multiple});
    file.onchange = () => run(async () => {
      for (const item of file.files) {
        if (item.size > limit*1024*1024) throw Error('Datei größer als '+limit+' MiB.');
        const data = await new Promise((resolve,reject) => {
          const reader = new FileReader();
          reader.onerror = () => reject(Error('Lesefehler'));
          reader.onload = () => resolve(reader.result.split(',')[1]);
          reader.readAsDataURL(item);
        });
        await handler(item.name,data);
      }
    });
    file.click();
  });
}
function clearView() {
  noteDirty = false;
  clearTimeout(previewTimer);
  for(const observer of observers) observer.disconnect();
  observers.clear();
  editor = null;
  heading.replaceChildren();
  tabs.replaceChildren();
  workspace.replaceChildren();
}
async function refresh() {
  try {
    overview = await api();
    $('status').replaceChildren(badge(overview.ha ? 'HA verbunden' : 'HA getrennt', overview.ha ? 'good' : 'warn'));
  } catch (error) {
    $('status').replaceChildren(badge('HA getrennt','warn'));
    throw error;
  }
}
const pages = {boards:'Dashboards',components:'Komponenten',shared:'Gemeinsame Assets',intercom:'Intercom',diagnostics:'Diagnose'};
function navigation(key) {
  $('nav').replaceChildren(...Object.entries(pages).map(([id,name]) =>
    button(name, () => visit(id), id === key ? 'active' : '')));
}
async function visit(key='boards', force=false) {
  if (!force && !abandon()) return;
  await refresh();
  clearView();
  dirty = false;
  doc = null;
  active = key;
  navigation(key);
  heading.append(spread(el('h1','',pages[key]),button('Aktualisieren',() => visit(key))));
  if (key === 'boards') boards();
  if (key === 'components') await components();
  if (key === 'shared') assets(true);
  if (key === 'intercom') await intercomSettings();
  if (key === 'diagnostics') await diagnostics();
}
async function mutate(op, payload, key='boards') {
  await post(op,payload);
  await visit(key,true);
}
async function copy(value) {
  try { await navigator.clipboard.writeText(value); notify('Kopiert'); }
  catch {
    // Clipboard API is often unavailable in HTTP Ingress or an embedded frame.
    const field = el('textarea','copy-source');
    field.value = value;
    field.readOnly = true;
    const previous = document.activeElement;
    document.body.append(field);
    field.select();
    try { if (document.execCommand('copy')) return notify('Kopiert'); }
    catch { /* Browser policy may require manual copying. */ }
    finally { field.remove(); previous?.focus(); }
    prompt('Zum Kopieren markieren',value);
  }
}
function baseSettings() {
  const current = overview.base_url || '';
  const field = el('input','');
  Object.assign(field,{type:'url',required:true,spellcheck:false,autocomplete:'off',
    value:current,placeholder:'https://panel.example.org'});
  const save = el('button','primary','Basis-URL speichern');
  const form = el('form','stack divider',
    muted('Verwende die vom Tablet erreichbare Adresse des Dashboard-Servers mit http:// oder https:// und bei Bedarf einem Port. Der Pfad /dashboard/<id>/ wird automatisch ergänzt.'),
    row(label('Basis-URL für alle Dashboards',field),save),
    muted('Der Hostname muss sich von der HA-Anmeldung unterscheiden. HTTP erfordert die Freigabe in den App-Optionen.'));
  form.onsubmit = event => {
    event.preventDefault();
    run(async () => {
      const value = field.value.trim();
      if (current && !confirm('Diese Adresse gilt für alle Dashboards. Das Speichern entfernt bisherige Zusatzadressen. Links und Sitzungen können ungültig werden. Fortfahren?')) return;
      await mutate('base_url',{base_url:value});
      notify('Basis-URL gespeichert');
    });
  };
  const settings = el('details','panel base-settings',
    el('summary','','Basis-URL ',current ? el('code','',current) : badge('Einrichtung erforderlich','warn')),form);
  settings.open = !current;
  return settings;
}
function address(d) {
  if (!d?.published) return d?.enabled === false ? 'Erst veröffentlichen und aktivieren.' : 'Nach der Veröffentlichung verfügbar.';
  if (!d.enabled) return 'Veröffentlicht, aber deaktiviert. Zum Öffnen aktivieren.';
  return d.url || 'Für den Direktzugriff in der Übersicht die Basis-URL festlegen.';
}
function copyButton(d) {
  return d?.enabled && d.published && d.url ? button('URL kopieren',() => copy(d.url)) : null;
}
function boards() {
  heading.replaceChildren(spread(el('h1','','Dashboards'),row(
    upload('ZIP importieren','.zip',64,(_,data) => {
      if (confirm('Gleichnamige IDs werden überschrieben. Importierte Dashboards werden deaktiviert. Fortfahren?')) return mutate('import',{data});
    }), download('Alle exportieren','export'),button('+ Neues Dashboard',() => openBoard(), 'primary'))));
  const grid = el('div','tiles');
  for (const d of overview.dashboards) {
    const tools = row(button('Bearbeiten',() => openBoard(d.id),'primary'),
      button('Vorschau',() => openBoard(d.id,'preview')),download('ZIP','export/'+d.id),copyButton(d));
    grid.append(panel(
      spread(badge(!d.enabled ? 'Deaktiviert' : d.published ? 'Veröffentlicht' : 'Entwurf',!d.enabled ? '' : d.published ? 'good' : 'warn'),
        muted(d.clients+' verbunden')),
      stack(title(d.name),d.url ? el('code','',address(d)) : muted(d.id+' · '+address(d))),
      spread(muted('Geändert am '+date(d.updated)),
        button(todoCount(d.open_todos),() => openBoard(d.id,'todos'),'todo-count'+(d.open_todos ? ' pending' : ''))),tools,
      el('div','row divider',
        button('Duplizieren',() => {
          const target = prompt('Neue eindeutige ID',d.id+'-kopie');
          if (target) return mutate('duplicate',{id:d.id,target});
        },'plain'),
        button(d.enabled ? 'Deaktivieren':'Aktivieren',() => mutate('enable',{id:d.id,enabled:!d.enabled}),'plain'),
        button('Löschen',() => {
          if (confirm('Dashboard „'+d.name+'“ mit Dokumentation und To-dos löschen? Nur die App-Sicherung enthält auch diese Einträge.')) return mutate('delete',{id:d.id});
        },'danger plain'))));
  }
  workspace.append(baseSettings(),grid);
  if (!overview.dashboards.length) workspace.append(panel(title('Erstes Dashboard erstellen'),muted('Lege ein neues Dashboard an oder importiere ein ZIP-Archiv.')));
}
async function loadCatalog() {
  catalog = {entities:[],users:[]};
  try { catalog = await api('/catalog'); }
  catch { notify('HA-Katalog nicht verfügbar. IDs können manuell eingetragen werden.',true); }
  catalog.entities.unshift({entity:'wallpanel.clock',name:'Serveruhr',attributes:[]});
}
async function diagnostics() {
  await loadCatalog();
  const user = id => catalog.users.find(u => u.id === id)?.name || id;
  workspace.append(stack(
    panel(title('Aktive Verbindungen'),table(['Dashboard','Benutzer','HA','Browser','Verbunden','Letzte Aktivität','Nachrichten','Daten','Reconnects','Fehler'],
      overview.clients.map(c => [c.dashboard,user(c.user),badge(c.online?'Online':'Offline',c.online?'good':'warn'),c.agent,date(c.connected),date(c.last),c.messages,size(c.bytes),c.reconnects,c.errors]))),
    panel(title('Sitzungen'),table(['Dashboard','Benutzer','Status','Gültig bis','Verwalten'],overview.sessions.map(s => [
      s.dashboard,user(s.user),s.blocked?'Gesperrt':s.expires*1000>Date.now()?'Aktiv':'Abgelaufen',date(s.expires),
      row(button(s.blocked?'Entsperren':'Sperren',() => mutate('block',{id:s.id,blocked:!s.blocked},'diagnostics')),
        button('Widerrufen',() => {
          if (confirm('Sitzung widerrufen? Danach ist eine neue Anmeldung nötig.')) return mutate('revoke',{id:s.id},'diagnostics');
        },'danger'))])))));
}

const sections = {code:'Code',components:'Komponenten',preview:'Vorschau',assets:'Assets',entities:'Entitäten & Aktionen',access:'Zugriffsberechtigungen',settings:'Einstellungen',versions:'Versionen',documentation:'Dokumentation',todos:'To-dos'};
const starter = '<!doctype html>\n<html lang="de">\n<head>\n  <meta charset="utf-8">\n  <meta name="viewport" content="width=device-width, initial-scale=1">\n  <link rel="stylesheet" href="style.css">\n  <script defer src="/client.js"></script>\n  <script defer src="dashboard.js"></script>\n</head>\n<body>\n  <h1>Mein Dashboard</h1>\n</body>\n</html>';
async function openBoard(id, section) {
  if (id) doc = await api('/'+id);
  else doc = {manifest:{id:'',name:'',description:'',width:1280,height:800,access:'admins',users:{},entities:[]},
    revision:0,versions:[],files:{'index.html':encode(starter),'style.css':encode('body { font: 20px system-ui; }\n'),'dashboard.js':''}};
  doc.manifest.entities ??= [];
  histories.clear();
  currentFile = 'index.html';
  dirty = !id;
  catalog = null;
  await show(section || (id ? 'code':'settings'));
}
async function save(publish) {
  const {manifest,files,revision} = doc;
  if (!manifest.name.trim() || !/^[a-z][a-z0-9-]{0,47}$/.test(manifest.id)) {
    await show('settings');
    throw Error('Name und gültige ID eintragen.');
  }
  const duration = manifest.longpress?.duration ?? 2000;
  if (!Number.isInteger(duration) || duration < 1500 || duration > 5000) {
    await show('settings');
    workspace.querySelector('input:invalid')?.focus();
    throw Error('Auslösedauer in ganzen Millisekunden von 1500 bis 5000 angeben.');
  }
  workspace.inert = true;
  try {
    await post('save',{manifest,files,revision,publish});
    dirty = false;
    await refresh();
    await openBoard(manifest.id,active);
    notify(publish ? 'Veröffentlicht' : 'Gespeichert');
  } finally { workspace.inert = false; }
}
async function show(section) {
  if (!abandonNote()) return;
  if (['access','entities'].includes(section) && !catalog) await loadCatalog();
  clearView();
  active = section;
  const m = doc.manifest;
  const board = doc.revision && overview.dashboards.find(d => d.id === m.id);
  const notes = section === 'documentation' || section === 'todos';
  heading.append(spread(row(button('‹ Übersicht',() => visit()),el('h1','',m.name || 'Neues Dashboard'),
    !board?.enabled && board ? badge('Deaktiviert','warn') : null,
    notes && board ? el('code','',board.id) : null,
    notes && board && dirty ? badge('Dashboard-Entwurf ungespeichert','warn') : null),notes ? null : row(
      copyButton(board),button('Speichern',() => save(false)),button('Veröffentlichen',() => save(true),'primary'))),
      muted(notes ? 'Nur für Administratoren. Einträge werden unabhängig vom Dashboard-Entwurf gespeichert.' :
        'Berechtigungen und Entitäten gelten sofort beim Speichern. Dateien werden erst mit der Veröffentlichung live.'));
  tabs.append(...Object.entries(sections).map(([id,name]) => button(name,() => show(id),active === id ? 'active':'')));
  if (notes) {
    if (doc.revision) await (section === 'todos' ? todos(m.id) : documentation(m.id));
    else workspace.append(panel(title('Dashboard zuerst speichern'),
      muted('Sobald das Dashboard eine feste ID hat, kannst du hier Einträge anlegen.'),
      row(button('Dashboard speichern',() => save(false),'primary'))));
  } else if (section === 'components') {
    await components(true);
  } else if (section === 'settings') {
    const set = key => value => { m[key] = value; changed(); };
    const id = input(m.id,set('id'));
    id.disabled = !!doc.revision;
    const desc = el('textarea','');
    desc.value = m.description || '';
    desc.oninput = () => set('description')(desc.value);
    const enabled = board ? button(board.enabled?'Dashboard deaktivieren':'Dashboard aktivieren',async () => {
      if (!abandon()) return;
      await post('enable',{id:board.id,enabled:!board.enabled});
      await refresh();
      await openBoard(m.id,'settings');
    }) : null;
    workspace.append(panel(title('Dashboard-Profil'),
      el('div','grid',label('Name',input(m.name,set('name'))),label('ID · a–z, 0–9 und Bindestrich, beginnt mit Buchstabe',id)),
      label('Beschreibung',desc),muted(address(board)),
      row(label('Breite (px)',input(m.width || 1280,set('width'),'number')),label('Höhe (px)',input(m.height || 800,set('height'),'number')),
        button('Drehen',() => { [m.width,m.height] = [m.height || 800,m.width || 1280]; changed(); return show('settings'); }),
        label('Zeitzone',input(m.timezone || 'Europe/Berlin',set('timezone')))),
      enabled ? row(enabled) : null),longpressSettings(m));
  } else if (section === 'versions') workspace.append(versions(false));
  else if (section === 'assets') assets(false);
  else if (section === 'access') permissions();
  else if (section === 'entities') entities();
  else if (section === 'preview') workspace.append(preview(true));
  else codeView();
}
function longpressSettings(m) {
  const config = {enabled:false,duration:2000,history:true,...m.longpress};
  function update(key, value) {
    config[key] = value;
    m.longpress = config;
    changed();
  }
  const duration = input(config.duration, value => update('duration',value),'number');
  Object.assign(duration,{min:1500,max:5000,step:1,required:true});
  const history = check('Letzte fünf Aktionen oder Fehler mitsenden',config.history,
    value => update('history',value));
  function toggle(enabled) {
    duration.disabled = history.querySelector('input').disabled = !enabled;
  }
  toggle(config.enabled);
  return panel(title('To-dos per Langdruck'),
    check('Langdruck-Meldungen aktivieren',config.enabled,enabled => {
      if (!enabled && !duration.validity.valid) {
        duration.value = 2000;
        update('duration',2000);
      }
      update('enabled',enabled);
      toggle(enabled);
    }),
    muted('Langes Drücken auf ein Element erstellt automatisch ein To-do mit dem betroffenen Element und den zugeordneten Zuständen. Nach dem Speichern das Dashboard auf dem Gerät neu laden.'),
    row(label('Auslösedauer in ms (1500–5000)',duration),history));
}
function versions(shared) {
  const items = shared ? overview.sharedVersions : doc.versions;
  return panel(title('Frühere Versionen'),table(['Version','Stand',''],items.map(v => [v.id,date(v.updated),
    button('Wiederherstellen',async () => {
      if (!confirm(shared ? 'Gemeinsame Dateien sofort für alle Dashboards ersetzen?' :
        'Entwurf ersetzen und alte Berechtigungen sofort übernehmen?')) return;
      await post('restore',{id:shared?'@':doc.manifest.id,version:v.id,revision:shared?overview.sharedRevision:doc.revision});
      if (shared) await visit('shared',true);
      else await openBoard(doc.manifest.id);
    })])));
}
function permissions() {
  const m = doc.manifest, roles = m.users;
  const users = new Map(catalog.users.map(user => [user.id,user]));
  for (const id of Object.keys(roles)) if (!users.has(id)) users.set(id,{id,name:'Nicht im Katalog'});
  const render = () => { changed(); permissions(); };
  const id = input('',()=>{});
  id.placeholder = 'Home-Assistant-Benutzer-ID';
  workspace.replaceChildren(panel(title('Zugriffsberechtigungen'),
    label('Zugriff für',choose({admins:'Nur Administratoren',all:'Alle angemeldeten Benutzer',selected:'Nur ausgewählte Benutzer'},m.access,v => { m.access = v; render(); })),
    muted('Ohne explizite Steuerfreigabe gilt Lesezugriff. Auch für Administratoren werden nur einzeln erlaubte Aktionen ausgeführt.'),
    table(['Benutzer','HA-ID','Rolle'],Array.from(users.values()).map(u => [
      u.name+(u.admin?' · Admin':''),el('code','',u.id),
      choose({ '':m.access==='selected'?'Kein Zugriff':'Standard',view:'Nur ansehen',control:'Steuern'},roles[u.id] || '',v => {
        if (v) roles[u.id] = v;
        else delete roles[u.id];
        changed();
      })])),
    row(id,button('ID ergänzen',() => {
      if (!/^[0-9a-f]{32}$/.test(id.value)) throw Error('32-stellige Benutzer-ID aus HA verwenden.');
      roles[id.value] ??= 'view';
      render();
    }))));
}
const assetTypes = '.png,.jpg,.jpeg,.webp,.gif,.ico,.avif,.woff,.woff2,.ttf,.mp3,.wav,.mp4,.svg';
function assets(shared) {
  const files = shared ? overview.shared : doc.files;
  const prefix = shared ? '' : 'assets/';
  const grid = el('div','tiles');
  const rerender = () => { changed(); assets(shared); };
  function add(name,data) {
    if (!name || name.includes('..') || !/^[a-zA-Z0-9_-][a-zA-Z0-9_./-]*$/.test(name)) throw Error('Ungültiger Dateiname');
    const key = prefix+name;
    if (Object.hasOwn(files,key) && !confirm(key+' ersetzen?')) return;
    files[key] = data;
    rerender();
  }
  const header = spread(title(shared?'Für alle Dashboards':'Lokale Dateien'),
    row(upload('Hochladen',assetTypes,8,add,true),
      shared ? button('Für alle speichern',() => mutate('shared',{files,revision:overview.sharedRevision},'shared'),'primary') : null));
  for (const [key,data] of Object.entries(files)) {
    if (!key.startsWith(prefix)) continue;
    const path = shared?'shared/'+key:key;
    const meta = muted(size(byteLength(data)));
    const block = panel(el('code','',path),meta);
    if (/\.(png|jpe?g|gif|webp|svg|ico|avif)$/i.test(key)) {
      const image = el('img','asset');
      image.alt = key;
      image.loading = 'lazy';
      image.onload = () => { meta.append(' · '+image.naturalWidth+' × '+image.naturalHeight+' px'); };
      image.src = dataURL(key,data);
      block.prepend(image);
    }
    block.append(row(button('Pfad kopieren',() => copy(path)),button('Umbenennen',() => {
      const target = prompt('Dateiname ohne Ordnerpräfix',key.slice(prefix.length));
      if (!target || target === key.slice(prefix.length)) return;
      if (Object.hasOwn(files,prefix+target)) throw Error('Datei existiert bereits.');
      add(target,data);
      delete files[key];
      rerender();
    }),button('Löschen',() => { if (confirm(path+' entfernen?')) { delete files[key]; rerender(); } },'danger')));
    if (/\.(png|jpe?g|gif|webp)$/i.test(key)) {
      const w = input(640,()=>{},'number'), h = input(400,()=>{},'number');
      block.append(row(label('Max. Breite',w),label('Max. Höhe',h),button('WebP-Kopie',async () => {
        const result = await post('optimize',{data,width:w.valueAsNumber,height:h.valueAsNumber});
        add(key.slice(prefix.length).replace(/\.[^.]+$/,'-'+w.value+'x'+h.value+'.webp'),result.data);
      })));
    }
    grid.append(block);
  }
  workspace.replaceChildren(stack(header,muted('Maximal 8 MiB je Datei, 16 MiB insgesamt. '+(shared?'Änderungen werden beim Speichern sofort wirksam.':'Pfade nach dem Umbenennen im Code anpassen.')),
    grid,shared?versions(true):null));
}

const toggles = ['toggle','turn_on','turn_off'];
const services = {
  switch:toggles,fan:toggles,input_boolean:toggles,light:toggles,
  number:['set_value'],select:['select_option','set_program_and_options'],button:['press'],
  climate:['set_temperature'],cover:['open_cover','close_cover','stop_cover','set_cover_position'],
  media_player:['media_play_pause','media_play','media_pause','media_next_track','media_previous_track','volume_up','volume_down','volume_set']
};
const limits = {turn_on:['brightness',0,255],set_temperature:['temperature',5,35],set_cover_position:['position',0,100],volume_set:['volume_level',0,1],set_value:['value',null,null,null]};
const ovenBounds = {
  cooking_oven_option_setpoint_temperature:['Temperatur (°C)',30,275,5],
  b_s_h_common_option_duration:['Dauer (Sekunden)',300,10800,300]
};
const weatherFeeds = {forecast:'3 Folgetage',forecast_daily:'Bis zu 7 Tage',forecast_hourly:'Bis zu 23 kommende Stunden'};
const transforms = {raw:'Zustand',available:'Verfügbarkeit',changed:'Letzter Zustandswechsel (ms)',temperature:'Temperatur',number:'Zahl',weather:'Wetter',
  ...Object.fromEntries(Object.entries(weatherFeeds).map(([k,v])=>[k,'Direktabo · '+v])),
  todo:'Direktabo · Offene Aufgaben',calendar:'Kalender',media:'Medien',history:'Historie',time:'Uhrzeit',date:'Datum'};
function entities() {
  const m = doc.manifest;
  const list = el('div','list'), cards = stack(), groups = stack();
  function add(entity) {
    if (!/^[a-z][a-z0-9_]*\.[a-z0-9_]+$/.test(entity)) throw Error('Gültige Entitäts-ID eingeben.');
    const alias = ('e_'+entity.split('.')[1]).slice(0,55);
    let next = alias, i=1;
    while (m.entities.some(e=>e.alias===next)) next=alias+'_'+i++;
    const entry = {entity,alias:next,read:true,control:false,actions:[],attributes:[],transform:entity==='wallpanel.clock'?'time':'raw'};
    if (entity==='wallpanel.notifications') entry.transform='persistent_notifications';
    m.entities.unshift(entry);
    cards.prepend(entityCard(entry));
    changed();
  }
  function search(query) {
    const words = query.toLowerCase().split(/\s+/);
    const matches = catalog.entities.filter(item => {
      const row = [item.entity,item.name,item.device,item.area].join(' ').toLowerCase();
      return words.every(word => row.includes(word));
    });
    list.replaceChildren(muted(matches.length+' Treffer · maximal 40 angezeigt'),...matches.slice(0,40).map(item => {
      const node = button('+ '+item.name,() => add(item.entity),'plain');
      node.append(el('small','',[item.entity,item.area,item.device].filter(Boolean).join(' · ')));
      return node;
    }));
  }
  const query = input('',search,'search');
  query.placeholder = 'ID, Name, Gerät, Bereich oder Domain';
  query.className = 'grow';
  search('');
  function remove(items,item,block) {
    items.splice(items.indexOf(item),1);
    block.remove();
    changed();
  }
  function actions(entry) {
    const domain = entry.entity.split('.')[0];
    if (domain === 'alarm_control_panel') {
      const modes = {armed_home:'Zuhause',armed_away:'Abwesend',armed_night:'Nacht',
        armed_vacation:'Urlaub',disarmed:'Entschärfen mit Code'};
      const choices = Object.entries(modes).map(([key,name]) =>
        check(name,entry.alarm?.includes(key),enabled => {
          const next = new Set(entry.alarm);
          if (enabled) next.add(key); else next.delete(key);
          if (next.size) entry.alarm = [...next]; else delete entry.alarm;
          changed();
        }));
      return stack(el('h3','','Alarmsteuerung'),row(...choices),
        muted('Nur von der Anlage unterstützte Modi sind bedienbar. Entschärfen nur bei aktiver Codeprüfung der Anlage freigeben. Codes gehören ausschließlich in den geschützten Dialog.'),
        overview.base_url?.startsWith('https://') ? null :
          badge('Die Alarmsteuerung benötigt eine HTTPS-Basis-URL. Aktuell ist nur die Anzeige möglich.','warn'));
    }
    const allowed = Object.hasOwn(services,domain) ? services[domain] : [];
    const result = stack();
    if (!allowed.length) return muted('Für diese Domain sind keine Steuerbefehle vorgesehen.');
    function draw(action) {
      const p = domain==='light'||action.service!=='turn_on' ? limits[action.service] : null;
      const line = row(label('Aktion',el('code','',action.service)),label('Aktions-ID',input(action.id,v => { action.id=v; changed(); })));
      const oven = action.service==='set_program_and_options';
      if (oven) {
        const device = input(action.device_id,v=>{ action.device_id=v.trim(); changed(); });
        device.pattern='[a-f0-9]{32}';
        device.required=true;
        line.append(stack(
          el('h3','','Home Connect · Backofen starten'),
          muted('Diese Aktion startet den Ofen. Nur das aktive Programm des zugehörigen Geräts verwenden. Die HA-Geräte-ID legt das Ziel fest. Eine zusätzliche Freigabe über select_option könnte die gewählten Grenzen umgehen.'),
          label('HA-Geräte-ID des Backofens',device)
        ));
        for (const [name,[caption,min,max,step]] of Object.entries(ovenBounds)) {
          const fields = row();
          ['Min.','Max.','Schrittweite'].forEach((text,i)=>{
            const field = input(action.params[name][i],v=>{ action.params[name][i]=v; changed(); },'number');
            Object.assign(field,{min:i===2?step:min,max,step,required:true});
            fields.append(label(caption+' · '+text,field));
          });
          line.append(stack(muted(caption+' · '+min+' bis '+max+' in Schritten von '+step),fields));
        }
      }
      if (oven || action.service==='select_option') {
        const key=oven?'program':'option';
        const options = el('textarea','');
        options.rows=4;
        options.value=action.params[key].join('\n');
        options.oninput=()=>{
          action.params[key]=options.value.split('\n').map(s=>s.trim()).filter(Boolean);
          changed();
        };
        line.append(label(oven?'Erlaubte Heizarten (HA-IDs), eine je Zeile':'Erlaubte HA-Optionen, eine je Zeile',options));
      }
      if (p) {
        const [name,lo,hi] = p;
        const bounds = row();
        function fields() {
          bounds.replaceChildren();
          if (!action.params?.[name]) return;
          const names = name==='value' ? ['Min.','Max.','Schrittweite'] : ['Min.','Max.'];
          for (const [i,text] of names.entries()) {
            const field = input(action.params[name][i],v => { action.params[name][i]=v; changed(); },'number');
            field.step='any';
            if (name!=='value') Object.assign(field,{min:lo,max:hi});
            bounds.append(label(text,field));
          }
        }
        fields();
        if (p[0]==='brightness') line.append(check(name,action.params?.[name],v => { action.params=v?{brightness:[0,255]}:{}; fields(); changed(); }));
        else line.append(el('code','',name));
        line.append(bounds);
      }
      line.append(button('Entfernen',() => remove(entry.actions,action,line),'danger plain'));
      result.append(line);
    }
    const picker = choose(Object.fromEntries(allowed.map(k=>[k,k])),allowed[0],()=>{});
    result.append(row(picker,button('+ Aktion',() => {
      const service = picker.value, a = {id:entry.alias+'_'+service,service,params:{}};
      const p = limits[service];
      if (p && service!=='turn_on') a.params[p[0]]=p.slice(1);
      if (service==='select_option') a.params.option=[];
      if (service==='set_program_and_options') {
        a.id=entry.alias.slice(0,63-service.length-1)+'_'+service;
        a.device_id='';
        a.params.program=[];
        for (const [name,[,,,step]] of Object.entries(ovenBounds)) a.params[name]=[null,null,step];
      }
      entry.actions ??= [];
      entry.actions.push(a);
      draw(a);
      changed();
    })));
    for (const a of entry.actions || []) draw(a);
    return result;
  }
  function entityCard(entry) {
    const card = panel();
    function draw() {
      const current = catalog.entities.find(item => item.entity===entry.entity);
      const attrs = new Set([...(current?.attributes || []),...(entry.attributes || [])]);
      if (entry.transform==='media' && entry.entity.startsWith('media_player.')) attrs.add('cover_version');
      const set = key => v => { entry[key]=v; changed(); };
      const entity = input(entry.entity,v => {
        if (entry.alarm && v !== entry.entity) {
          delete entry.alarm;
          entry.control = false;
        }
        set('entity')(v);
        if (v==='wallpanel.notifications') {
          entry.transform='persistent_notifications';
          entry.control=false;
        } else if (entry.transform==='persistent_notifications') {
          entry.transform='raw';
          entry.control=false;
          delete entry.dismiss;
        }
      });
      entity.onchange = draw;
      const available = {...transforms};
      const inbox = entry.entity==='wallpanel.notifications';
      if (inbox) available.persistent_notifications='Direktabo · Persistente Mitteilungen';
      if (!entry.entity.startsWith('weather.')) {
        for (const key of Object.keys(weatherFeeds)) if (entry.transform!==key) delete available[key];
      }
      const forecast = Object.hasOwn(weatherFeeds,entry.transform);
      if (!entry.entity.startsWith('todo.') && entry.transform!=='todo') delete available.todo;
      const mode = choose(available,entry.transform || 'raw',v => {
        if (v==='available') {
          if (entry.attributes?.length && !confirm('Für die Verfügbarkeit alle ausgewählten Attribute entfernen?')) { draw(); return; }
          Object.assign(entry,{read:true,attributes:[]});
        }
        set('transform')(v); draw();
      });
      const fields = row(label('Entitäts-ID',entity),label('Alias',input(entry.alias,set('alias'))),label('Aufbereitung',mode));
      if (['number','temperature'].includes(entry.transform)) fields.append(label('Stellen',input(entry.digits??1,set('digits'),'number')));
      const isAlarm = entry.entity.startsWith('alarm_control_panel.');
      const needsRead = /^(number|select|button)\./.test(entry.entity);
      const read = check('Lesen',entry.read,set('read'));
      if (inbox) {
        mode.disabled=true;
        read.querySelector('input').disabled=entry.control;
      }
      if ((needsRead && entry.control) || entry.transform==='available') read.querySelector('input').disabled=true;
      if (isAlarm && entry.control) {
        read.querySelector('input').disabled = true;
        mode.disabled = true;
      }
      const flags = row(read,check(inbox?'Einzeln in HA entfernen':'Steuern',entry.control,v => {
        if (inbox) {
          if (v && !confirm('Die Aktion entfernt die ausgewählte Mitteilung in Home Assistant für alle Benutzer. Freigeben?')) { draw(); return; }
          if (v) Object.assign(entry,{read:true,control:true,dismiss:true,actions:[],attributes:[]});
          else { entry.control=false; delete entry.dismiss; }
          changed(); draw(); return;
        }
        if (!v && (entry.actions?.length || entry.alarm?.length) && !confirm('Alle Aktionen dieser Entität entfernen?')) { draw(); return; }
        if (!v) { entry.actions=[]; delete entry.alarm; }
        if (v && needsRead) entry.read=true;
        if (v && isAlarm) {
          if ((entry.attributes?.length || entry.actions?.length || (entry.transform || 'raw')!=='raw') &&
              !confirm('Für Alarmaktionen nur den Zustand lesen und bisherige Attribute und Aktionen entfernen?')) { draw(); return; }
          Object.assign(entry,{read:true,transform:'raw',attributes:[],actions:[]});
        }
        set('control')(v); draw();
      }));
      const attr = input('',()=>{});
      attr.placeholder = 'Attributname';
      const choices = row(...Array.from(attrs).map(name=>check(name,entry.attributes?.includes(name),value => {
        const selected = new Set(entry.attributes);
        if (value) selected.add(name); else selected.delete(name);
        set('attributes')([...selected]);
      })));
      card.replaceChildren(spread(title(current?.name || entry.entity),button('Entfernen',() => remove(m.entities,entry,card),'danger plain')),
        fields, flags);
      if (!(isAlarm && entry.control) && entry.read && !inbox && entry.entity!=='wallpanel.clock' && !forecast && !['changed','available','history','todo'].includes(entry.transform)) {
        card.append(el('h3','','Attribute'),choices,row(attr,button('Ergänzen',() => {
          if (!attr.value) return;
          set('attributes')([...new Set([...(entry.attributes || []),attr.value])]); draw();
        })));
      } else if (entry.attributes?.length) card.append(choices);
      if (entry.transform==='available') card.append(muted('Liefert true, wenn Home Assistant die Entität kennt und ihr Zustand nicht unavailable ist. Auch unknown gilt als verfügbar, etwa bei einer noch nie gedrückten Taste. Fehlende Entitäten liefern false.'));
      if (entry.transform==='changed') card.append(muted('Zeitpunkt des letzten Zustandswechsels in Unix-Millisekunden. Nur Lesen aktivieren und Attribute abwählen.'));
      if (inbox) card.append(muted('Bis zu 32 Mitteilungen inklusive Text aus dem HA-Konto des Benutzers. Für öffentlich einsehbare Anzeigen ungeeignet. Das Entfernen muss gesondert freigegeben werden und wirkt für alle Benutzer in HA.'));
      if (entry.control && entry.entity.startsWith('button.')) card.append(muted('Jeder Tastendruck löst die Aktion der gewählten Taste in Home Assistant aus.'));
      else if (entry.control && needsRead) card.append(muted('Werte und Optionen müssen sowohl hier als auch aktuell in Home Assistant erlaubt sein.'));
      if (forecast || entry.transform==='todo') {
        const info = forecast ? 'Wetterentität (weather.*) · '+weatherFeeds[entry.transform]+'.' : 'Aufgabenliste (todo.*) für bis zu zehn offene Titel.';
        card.append(el('p','',info+' Nur Lesen aktivieren und Attribute abwählen.'));
      }
      if (entry.control && !inbox) card.append(actions(entry));
    }
    draw();
    return card;
  }
  function groupCard(g) {
    const block = row(label('Alias',input(g.alias,v=>{g.alias=v;changed();})),
      label('Berechnung',choose({any:'Mindestens eines aktiv',sum:'Summe',count:'Anzahl aktiv',mean:'Mittelwert'},g.op,v=>{g.op=v;changed();})),
      label('Quell-Aliase, mit Komma getrennt',input(g.sources.join(', '),v=>{g.sources=v.split(',').map(x=>x.trim()).filter(Boolean);changed();})),
      button('Entfernen',()=>remove(m.aggregates,g,block),'danger'));
    groups.append(block);
  }
  (m.aggregates || []).forEach(groupCard);
  m.entities.forEach(entry=>cards.append(entityCard(entry)));
  workspace.append(stack(panel(title('Entitäten freigeben'),row(query,button('ID manuell hinzufügen',()=>add(query.value))),
    muted('Für persistente HA-Mitteilungen die ID wallpanel.notifications einmal manuell hinzufügen.'),list),
    panel(spread(title('Gruppen'),button('+ Gruppe',()=>{
      m.aggregates ??= [];
      const g = {alias:'',op:'any',sources:[]};
      m.aggregates.push(g);
      groupCard(g);
      changed();
    })),groups),cards));
}

// The serialized draft is Base64 of the original bytes. Count padding without
// decoding all files on every keystroke (UTF-8 characters can span several bytes).
function byteLength(data) {
  return data.length * 3 / 4 - (data.endsWith('==') ? 2 : data.endsWith('=') ? 1 : 0);
}
const bytes = n => n.toLocaleString('de-DE') + ' B';
function sourceSizes(sources, names) {
  const meter = el('div','sizes');
  meter.setAttribute('aria-label','Quelltextgrößen in UTF-8, unkomprimiert');
  const groups = {html:'HTML',css:'CSS',js:'JS',total:'Gesamt'};
  const values = {};
  for (const [key,label] of Object.entries(groups)) {
    const value = el('strong','');
    value.dataset.size = key;
    values[key] = value;
    meter.append(el('div','',el('span','',label),value));
  }
  meter.title = 'Alle HTML-, CSS- und JS-Dateien des Entwurfs in UTF-8, ohne Assets und /client.js';
  function refresh() {
    const counts = {html:0,css:0,js:0,total:0};
    for (const [i,name] of sources.entries()) {
      const n = byteLength(doc.files[name]);
      const text = name+' · '+bytes(n);
      if (names.options[i].text !== text) names.options[i].text = text;
      counts[name.split('.').pop()] += n;
      counts.total += n;
    }
    for (const [key,value] of Object.entries(values)) {
      const text = bytes(counts[key]);
      if (value.textContent !== text) value.textContent = text;
    }
  }
  refresh();
  return {meter, refresh};
}

function codeView() {
  const sources = Object.keys(doc.files).filter(k=>/\.(html|css|js)$/.test(k));
  if (!sources.includes(currentFile)) currentFile = 'index.html';
  function selectFile(name) { currentFile = name; return show('code'); }
  function put(name,data,rename=false) {
    if (!name || name===currentFile && rename) return;
    if (!/^[\w-][\w.-]*\.(html|css|js)$/.test(name)) throw Error('Dateiname ohne Ordner mit Endung .html, .css oder .js verwenden.');
    decode(data);
    if (Object.hasOwn(doc.files,name) && !confirm(name+' überschreiben?')) return;
    if (rename) delete doc.files[currentFile];
    doc.files[name] = data;
    histories.delete(name);
    changed();
    return selectFile(name);
  }
  const names = choose(Object.fromEntries(sources.map(k=>[k,k])),currentFile,selectFile);
  names.setAttribute('aria-label','Datei');
  const menu = row(names, button('+ Datei',() => put(prompt('Dateiname'),'') ),
    upload('Importieren','.html,.css,.js',1,(name,data)=>put(name,data),true));
  if (currentFile!=='index.html') menu.append(
    button('Umbenennen',()=>put(prompt('Dateiname',currentFile),doc.files[currentFile],true)),
    button('Löschen',()=> {
      if (!confirm(currentFile+' entfernen?')) return;
      delete doc.files[currentFile];
      histories.delete(currentFile);
      changed();
      return selectFile('index.html');
    },'danger'));
  const search = input('',()=>{},'search'), replacement = input('',()=>{});
  search.placeholder = 'Suchen';
  replacement.placeholder = 'Ersetzen durch';
  search.className = replacement.className = 'grow';
  function find() {
    const term = search.value;
    if (!term) { search.focus(); return; }
    const value = editor.getValue();
    let index = value.indexOf(term,editor.indexFromPos(editor.getCursor('to')));
    if (index < 0) index = value.indexOf(term);
    if (index < 0) return notify('Kein Treffer');
    editor.setSelection(editor.posFromIndex(index),editor.posFromIndex(index+term.length));
    editor.focus();
  }
  search.onkeydown = e => { if (e.key==='Enter') find(); };
  const host = el('div','');
  const tools = row(button('Rückgängig',()=>editor.undo()),button('Wiederholen',()=>editor.redo()));
  const aliases = [...doc.manifest.entities,...(doc.manifest.aggregates||[])].map(e=>e.alias);
  if (aliases.length && !currentFile.endsWith('.css')) {
    const alias = choose(Object.fromEntries(aliases.map(a=>[a,a])),aliases[0],()=>{});
    tools.append(alias,button('Einfügen',()=>{
      const name = alias.value;
      if (!/^[a-zA-Z][\w-]*$/.test(name)) throw Error('Alias prüfen.');
      const js = "Wallpanel.subscribe('"+name+"', function (value) {\n  document.getElementById('"+name+"').textContent = value == null ? '–' : value;\n});";
      editor.replaceSelection(currentFile.endsWith('.js') ? js : '<span id="'+name+'">–</span>');
      editor.focus();
    }));
  }
  const sizes = sourceSizes(sources,names);
  const controls = panel(menu,sizes.meter,tools,host,row(search,button('Weiter',find)),row(replacement,
    button('Ersetzen',()=>{
      if (search.value && editor.getSelection()===search.value) editor.replaceSelection(replacement.value);
      find();
    }),button('Alle',()=>{
      if (!search.value) return;
      const source = editor.getValue();
      const chunks = source.split(search.value);
      if (source.length+(chunks.length-1)*(replacement.value.length-search.value.length) > 1048576) throw Error('Ergebnis zu groß.');
      const text = chunks.join(replacement.value);
      editor.replaceRange(text,{line:0,ch:0},editor.posFromIndex(editor.getValue().length));
    })));
  const live = preview(false);
  workspace.append(el('div','split',controls,live));
  const mode = currentFile.endsWith('.js')?'javascript':currentFile.endsWith('.css')?'css':'htmlmixed';
  editor = CodeMirror(host,{
    value:decode(doc.files[currentFile]),mode,lineNumbers:true,
    indentUnit:2,smartIndent:true,autoCloseBrackets:true,autoCloseTags:true,matchBrackets:true,
    extraKeys:{'Cmd-S':()=>run(()=>save(false)),'Ctrl-S':()=>run(()=>save(false)),
      'Ctrl-F':()=>search.focus(),'Cmd-F':()=>search.focus()}
  });
  if (histories.has(currentFile)) editor.setHistory(histories.get(currentFile));
  editor.on('changes',cm=>{
    doc.files[currentFile]=encode(cm.getValue());
    sizes.refresh();
    histories.set(currentFile,cm.getHistory());
    changed();
    clearTimeout(previewTimer);
    previewTimer = setTimeout(()=>live.render(),500);
  });
}
function dataURL(key,data) {
  const ext = key.split('.').pop();
  const mime = {js:'text/javascript',css:'text/css',html:'text/html',jpg:'image/jpeg',ico:'image/x-icon',svg:'image/svg+xml',
    mp3:'audio/mpeg',wav:'audio/wav',mp4:'video/mp4',ttf:'font/ttf',woff:'font/woff',woff2:'font/woff2'}[ext] || 'image/'+ext;
  return 'data:'+mime+';base64,'+data;
}
// The preview uses synthetic state and has no path to a live HA account.
function previewClient() {
  const sample = {time:'17:28',date:'Montag, 21. Dezember',weather:{state:'Sonnig',temperature:15},
    temp:'21,5 °C',humidity:'45',light:'on',window:'off',door:'off',person:'home',
    sonos:{state:'playing',media_title:'Gold',media_artist:'Beispiel',volume_level:0.3}};
  window.Wallpanel = {
    subscribe(alias,cb) { cb(Object.hasOwn(sample,alias)?sample[alias]:null); },
    onStatus(cb) { cb('online'); }, onAck(){}, action(){ return false; }
  };
}
function previewPage(compiled) {
  const files = {...compiled};
  for (const [name,data] of Object.entries(overview.shared)) files['shared/'+name]=data;
  function local(url) {
    const path = url.replace(/^\.\//,'').split(/[?#]/)[0];
    if (path === '/client.js') return dataURL('client.js',encode('('+previewClient.toString()+')();'));
    if (!Object.hasOwn(files,path)) return url;
    if (path.endsWith('.css')) return dataURL(path,encode(css(decode(files[path]))));
    return dataURL(path,files[path]);
  }
  function css(source) {
    return source.replace(/url\(\s*(['"]?)([^'")]+)\1\s*\)/gi,(all,q,url) =>
      /\.(?:css|html|js)(?:[?#]|$)/i.test(url) ? all : 'url("'+local(url)+'")');
  }
  const isolated = document.implementation.createHTMLDocument('');
  isolated.documentElement.innerHTML = decode(files['index.html']);
  for (const node of isolated.querySelectorAll('base,meta[http-equiv],iframe,object,embed')) node.remove();
  for (const node of isolated.querySelectorAll('[src],link[href],video[poster]')) {
    for (const attr of ['src','href','poster']) {
      if (node.hasAttribute(attr)) node.setAttribute(attr,local(node.getAttribute(attr)));
    }
  }
  for (const node of isolated.querySelectorAll('style')) node.textContent=css(node.textContent);
  for (const node of isolated.querySelectorAll('[style]')) node.setAttribute('style',css(node.getAttribute('style')));
  const policy = isolated.createElement('meta');
  policy.httpEquiv = 'Content-Security-Policy';
  policy.content = "default-src 'none'; script-src data: 'unsafe-inline'; style-src data: 'unsafe-inline'; img-src data:; media-src data:; font-src data:; base-uri 'none'; form-action 'none'; connect-src 'none'; frame-src 'none'; worker-src 'none'";
  isolated.head.prepend(policy);
  return dataURL('index.html',encode('<!doctype html>'+isolated.documentElement.outerHTML));
}
function preview(large, board=doc, prepared=false) {
  let frame = el('iframe','');
  frame.title = 'Isolierte Dashboard-Vorschau';
  frame.setAttribute('sandbox','allow-scripts');
  frame.referrerPolicy = 'no-referrer';
  const stage = el('div','preview',frame);
  function fit() {
    if (!stage.isConnected || !w.value || !h.value) return;
    const width = Math.min(8192,Math.max(100,w.valueAsNumber));
    const height = Math.min(8192,Math.max(100,h.valueAsNumber));
    const scale = Math.min(1,stage.clientWidth/width,stage.clientHeight/height);
    frame.width=width;
    frame.height=height;
    frame.style.transform='scale('+scale+')';
    frame.style.left=(stage.clientWidth-width*scale)/2+'px';
    frame.style.top=(stage.clientHeight-height*scale)/2+'px';
  }
  const w = input(board.manifest.width || 1280,fit,'number'), h = input(board.manifest.height || 800,fit,'number');
  const full = button('Vollbild',()=>{
    const expanded = view.classList.toggle('full');
    full.textContent = expanded ? 'Schließen':'Vollbild';
    if (expanded && view.requestFullscreen) view.requestFullscreen().catch(()=>{});
    if (!expanded && document.fullscreenElement) document.exitFullscreen();
  });
  const view = panel(spread(title('Live-Vorschau'),badge('Beispieldaten')),row(label('Breite',w),label('Höhe',h),
    button('Drehen',()=>{ [w.value,h.value]=[h.value,w.value]; fit(); }),
    button('1280 × 800',()=>{ w.value=1280; h.value=800; fit(); }),full),stage);
  view.classList.add('previewpanel');
  if (large) stage.style.minHeight='55vh';
  let ticket=0;
  view.render = async () => {
    const current=++ticket;
    let source;
    try {
      const {manifest,files}=board;
      const result=!prepared && manifest.components ? await api(registry,{op:'compile',manifest,files}) : {files};
      if(current!==ticket) return;
      source=previewPage(result.files);
    } catch (error) {
      if(current===ticket) notify(error.message,true);
      return;
    }
    const next = frame.cloneNode(false);
    next.addEventListener('load',() => {
      if (next === frame && next.isConnected) next.contentWindow.postMessage(source,'*');
    }, {once:true});
    next.src='preview';
    frame.replaceWith(next);
    frame = next;
    fit();
  };
  resize = new ResizeObserver(fit);
  resize.observe(stage);
  observers.add(resize);
  view.render();
  return view;
}
window.addEventListener('beforeunload',event=>{
  if (dirty || noteDirty) { event.preventDefault(); event.returnValue=''; }
});
navigation('boards');
run(()=>visit());

// Ingress only. Keep the draft across tabs, but never send it with a sound test.
async function intercomSettings() {
  let data = await api('/intercom'), tab = 0;
  const tests = [];
  const discard = button('Verwerfen', reload);
  const save = button('✓  Änderungen übernehmen', async () => {
    const {revision, rooms, multi, delay, gain, boost} = data;
    await replace({op:'save',revision,multi,delay,gain,boost,
      rooms:rooms.map(({id,volume,boards}) => ({id,volume,boards}))});
    notify('Änderungen übernommen. Die neuen Einstellungen sind sofort wirksam.');
  }, 'primary');
  heading.replaceChildren(spread(el('div','ic-intro',el('h1','','Intercom'),
    muted('Lege fest, welche Räume die Tablets erreichen dürfen.')),row(discard,save)));

  async function replace(payload) {
    workspace.inert = true;
    try {
      data = await api('/intercom',payload);
      dirty = false;
      render();
    } finally { workspace.inert = false; }
  }
  async function reload() {
    if (abandon()) await replace();
  }
  function controls() {
    discard.disabled = save.disabled = !dirty;
    for (const [btn,room] of tests) {
      btn.disabled = dirty || !room.available || !room.boards.length;
      btn.title = dirty ? 'Bitte zuerst Änderungen übernehmen oder verwerfen.' :
        !room.available ? room.reason || 'Nicht erreichbar' :
        !room.boards.length ? 'Keine Freigabe' : 'Testton abspielen';
    }
  }
  function edit() {
    changed();
    controls();
  }
  function toggle(name, checked, update) {
    const node = el('input','ic-switch');
    node.type = 'checkbox';
    node.setAttribute('role','switch');
    node.setAttribute('aria-label',name);
    node.checked = checked;
    node.onchange = () => { update(node.checked); edit(); };
    return node;
  }
  function slider(name, value, max, unit, update) {
    const node = el('input','ic-slider');
    const result = el('output','');
    Object.assign(node,{type:'range',min:1,max,value});
    node.setAttribute('aria-label',name);
    function paint() {
      result.textContent = node.value+' '+unit;
      node.setAttribute('aria-valuetext',result.textContent);
      node.style.setProperty('--fill',100*(node.valueAsNumber-1)/(max-1)+'%');
    }
    node.oninput = () => { paint(); update(node.valueAsNumber); edit(); };
    paint();
    return el('div','ic-level',node,result);
  }
  function icon(path) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 24 24');
    svg.setAttribute('aria-hidden','true');
    const line = document.createElementNS(svg.namespaceURI,'path');
    line.setAttribute('d',path);
    svg.append(line);
    return svg;
  }
  function speaker(room) {
    const type = room.volume_limit || room.temporary_volume ? 'pod' : /playbar|beam|arc/i.test(room.model) ? 'bar' : /roam/i.test(room.model) ? 'roam' :
      /one/i.test(room.model) ? 'one' : 'era';
    const dot = el('span','ic-dot'+(room.available ? '' : ' offline'));
    dot.title = room.available ? 'Erreichbar' : room.reason || 'Nicht erreichbar';
    return el('div','ic-room',el('div','ic-product',el('span',type)),
      el('div','',el('strong','',dot,room.label),muted(room.model),room.temporary_volume ? muted('Temporär · nur im Ruhezustand') : room.volume_limit ? muted('Lautstärkegrenze · nur im Ruhezustand') : null,
        room.available ? null : el('small','danger',dot.title)));
  }
  function permit(room,board) {
    if (!room.eligible.includes(board.id)) return muted('Nicht freigebbar');
    return toggle(board.name+' → '+room.label,room.boards.includes(board.id),on => {
      room.boards = on ? [...room.boards,board.id] : room.boards.filter(id => id !== board.id);
    });
  }
  function test(room) {
    const btn = button(icon('M7 4L20 12L7 20Z'), async () => {
      if (dirty || !confirm('Kurzen Testton in „'+room.label+'“ mit '+(room.volume_limit?'höchstens ':'')+room.volume+' % abspielen?')) return;
      const result = await api('/intercom',{op:'test',revision:data.revision,id:room.id});
      notify(result.status);
    },'ic-test');
    btn.setAttribute('aria-label','Testton '+room.label);
    tests.push([btn,room]);
    return btn;
  }
  function receivers() {
    const count = data.rooms.filter(r => r.available).length;
    const heads = ['Empfänger','Durchsagelautstärke',
      ...data.boards.map(b => [b.profile,b.name].filter(Boolean).join(' · ')),'Test'];
    const list = table(heads,data.rooms.map(r => [speaker(r),
      slider((r.volume_limit?'Lautstärkegrenze ':'Durchsagelautstärke ')+r.label,r.volume,30,'%',v => r.volume=v),
      ...data.boards.map(b => permit(r,b)),test(r)]));
    for (const line of list.querySelectorAll('tbody tr')) {
      Array.from(line.cells).forEach((cell,i) => cell.dataset.label = heads[i]);
    }
    return el('section','panel ic-table',spread(title(data.rooms.some(r=>r.volume_limit || r.temporary_volume)?'Lautsprecher':'Sonos-Lautsprecher'),
      badge(count+' erreichbar',count ? 'good' : 'warn')),list);
  }
  function multiple() {
    const delay = choose({1:'1 Sekunde',2:'2 Sekunden',3:'3 Sekunden',4:'4 Sekunden',5:'5 Sekunden'},
      data.delay,v => { data.delay=Number(v); edit(); });
    delay.setAttribute('aria-label','Abbruchfrist');
    return panel(spread(row(icon('M3 9H6L11 5V19L6 15H3ZM15 8Q19 12 15 16M18 5Q25 12 18 19'),
      title('Mehrfachdurchsagen')),toggle('Mehrfachdurchsagen',data.multi,v => data.multi=v)),
      muted('Mehrere Räume gleichzeitig ansprechen.'),spread('Abbruchfrist',delay));
  }
  function quality(detail) {
    const level = slider('Maximale Sprachanhebung',data.boost,12,'dB',v => data.boost=v);
    const wave = el('div','ic-wave');
    wave.setAttribute('aria-hidden','true');
    for (const h of [2,3,7,10,6,9,13,22,16,10,5,8,7,12,22,28,21,14,9,6,11,15,12,7,4,5,9,17,14,10,8,5,3,4,6,9,6,4,3,2]) {
      const bar = el('i','');
      bar.style.height = h+'px';
      wave.append(bar);
    }
    function gain(on) {
      data.gain = on;
      wave.classList.toggle('inactive',!on);
      level.firstChild.disabled = !on;
    }
    gain(data.gain);
    return panel(spread(row(icon('M2 10V14M6 6V18M10 2V22M14 8V16M18 5V19M22 10V14'),
      title('Automatische Sprachanhebung')),toggle('Automatische Sprachanhebung',data.gain,gain)),
      muted('Leise Sprache anheben und laute Spitzen begrenzen.'),wave,
      detail ? spread('Maximale Anhebung',level) : null,
      muted('ⓘ  Die normale Musiklautstärke bleibt unverändert.'));
  }
  function diagnosis() {
    return stack(panel(spread(title('Tablets'),button('Aktualisieren',reload)),
      table(['Dashboard','Geräteprofil','Verbindungen'],data.boards.map(b =>
        [b.name,b.profile,badge(String(b.online),b.online ? 'good' : 'warn')]))),
      panel(title('Lautsprecher'),table(['Empfänger','Modell','Status','Freigegeben für'],
        data.rooms.map(r => [r.label,r.model,r.available ? 'Erreichbar' : r.reason || 'Nicht erreichbar',
          data.boards.filter(b => r.boards.includes(b.id)).map(b => b.name).join(', ') || '–']))),
      panel(title('Letzte Ereignisse'),table(['Zeit','Dashboard','Empfänger','Ergebnis'],
        data.events.map(e => [date(e.time),e.board,e.room,e.status]))));
  }
  function render() {
    tests.length = 0;
    tabs.replaceChildren(...['Räume & Freigaben','Sprachqualität','Diagnose'].map((name,i) =>
      button(name,() => { tab = i; render(); },i === tab ? 'active' : '')));
    const view = tab === 0 ? stack(receivers(),el('div','grid ic-options',multiple(),quality(false))) :
      tab === 1 ? stack(quality(true),panel(title('Durchsagelautstärke'),
        muted('Die Lautstärke für jeden Raum lässt sich unter „Räume & Freigaben“ von 1 bis 30 % einstellen.'),
        ...data.rooms.map(r => spread(r.label+(r.volume_limit?' · Obergrenze':''),slider((r.volume_limit?'Lautstärkegrenze ':'Durchsagelautstärke ')+r.label,r.volume,30,'%',v => r.volume=v))))) :
      diagnosis();
    view.classList.add('ic');
    workspace.replaceChildren(view);
    controls();
  }
  render();
}
