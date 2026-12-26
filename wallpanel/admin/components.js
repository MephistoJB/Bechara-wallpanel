'use strict';
// Each view owns its snapshot. Never retry a write with a newer revision.
const registry = '/components/library';
const pinOf = d => d.id+'@'+d.version;
const inspect = obj => el('pre','component-report',JSON.stringify(obj,null,2));
function jsonField(value, onChange=changed) {
  const box=el('textarea','component-source');
  box.spellcheck=false;
  box.value=JSON.stringify(value,null,2);
  box.oninput=onChange;
  return box;
}
function componentDownload(value, name) {
  const data=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}));
  const link=download('Export',data);
  link.download=name||pinOf(value)+'.json';
  link.click();
  setTimeout(()=>URL.revokeObjectURL(data),1000);
}
function comparisonSummary(report, data) {
  function matches(expected, actual) {
    return expected && actual && Object.keys(expected).length===Object.keys(actual).length &&
      Object.entries(expected).every(([k,v])=>Object.hasOwn(actual,k)&&actual[k]===v);
  }
  if(data.dashboard!==report.dashboard || !matches(report.hashes,data.after?.sha256) ||
     !matches(report.previous_hashes,data.before?.sha256)) {
    throw Error('Der Vergleich passt nicht zu beiden Dateiständen.');
  }
  const screens=Object.entries(data.screens);
  const rows=screens.map(([name,screen])=>{
    const images=Object.entries(screen.pixels_changed);
    if(!images.length || !images.every(([,v])=>Number.isSafeInteger(v)) ||
       !Array.isArray(screen.dom_changed)) throw Error('Unvollständige Bildprüfung');
    return [name,images.length,images.filter(([,v])=>v!==0).map(([id])=>id),screen.dom_changed];
  });
  const a=data.before.start_ms,b=data.after.start_ms;
  if(!rows.length || !Number.isSafeInteger(a.n) || a.n<1 || b.n!==a.n ||
    ![a.median,a.p95,b.median,b.p95].every(v=>Number.isFinite(v)&&v>=0)) throw Error('Messwerte fehlen');
  return {rows, passed:data.passed===true && rows.every(r=>!r[2].length&&!r[3].length),a,b};
}
function evidence(report) {
  if(!report.previous_hashes) return null;
  const result=stack();
  return stack(upload('Lokalen Bild- und Startvergleich prüfen','.json',4,(_,source)=>{
    result.replaceChildren();
    const comparison=JSON.parse(decode(source));
    const {rows,passed,a,b}=comparisonSummary(report,comparison);
    const timings=[['Start',a,b]];
    for(const [key,name] of [['open','Öffnen'],['close','Schließen'],['first_raf','Erster Frame']]){
      const old=comparison.before.reactions_ms?.[key],next=comparison.after.reactions_ms?.[key];
      if(old && next && [old.median,old.p95,next.median,next.p95].every(Number.isFinite))
        timings.push([name,old,next]);
    }
    result.append(title(passed?'Bild- und DOM-Vergleich bestanden':'Vergleich auffällig'),
      muted('Importierte Messung für beide Dateistände. Start in ms bei '+a.n+' Paaren.'),
      table(['Messung','Median alt','Median neu','P95 alt','P95 neu'],timings.map(([label,old,next])=>
        [label,...[old.median,next.median,old.p95,next.p95].map(String)])),
      table(['Profil','Bilder','Bildabweichungen','DOM-Abweichungen'],
        rows.map(([name,n,p,d])=>[name,String(n),p.join(', ')||'–',d.join(', ')||'–'])),
      muted('Die Dateizuordnung ist geprüft. Messquelle, Leistung und Funktion separat bewerten.'));
  }),result);
}
function reportView(report) {
  const sizes=report.sizes;
  const changes=report.changes;
  const checks=changes && Object.values(changes).every(paths=>paths.length===0)
    ? 'Alle Nutzdateien stimmen mit der Veröffentlichung überein.'
    : 'Funktions- und Bildvergleich offen.';

  return panel(title('Build-Bericht'),row(badge(report.dashboard+' · '+report.revision),
    badge(size(sizes.total)),badge('Gzip '+size(sizes.gzip)),
    badge(report.duration_ms+' ms'),badge(report.instances.length+' Instanzen')),
    muted(report.delta==null?'Erster Build':'Änderung zur Veröffentlichung in Byte '+report.delta),
    muted('Manifest, deklarierte Freigaben und Build geprüft. '+checks),
    changes?el('details','',el('summary','','Dateien im Vergleich'),inspect(changes)):null,
    evidence(report),inspect(report));
}
async function components(inBoard=false) {
  const snapshot=await api(registry);
  const items=snapshot.items;
  const released=items.filter(d=>d.state==='released');
  const categories=[...new Set(items.map(d=>d.category))].sort();
  const results=stack(), detail=stack();
  const search=input('',render);
  const category=choose({'':'Alle',...Object.fromEntries(categories.map(c=>[c,c]))},'',render);
  const current=new Map();
  for(const d of released) {
    const other=current.get(d.id);
    if(!other || other.localeCompare(d.version,'en',{numeric:true})<0) current.set(d.id,d.version);
  }
  async function edit(d) {
    if(!inBoard && !abandon()) return;
    if(!inBoard) dirty=false;
    const original=d.state ? (await api(registry+'?pin='+pinOf(d))).definition : d;
    const usage=items.filter(x=>x.id===d.id).flatMap(x=>x.uses.map(u=>({...u,version:x.version})));
    const meta=panel(title(d.name),muted(d.description||d.id),inspect({
      Version:d.version,Abhängigkeiten:d.dependencies,Dateien:d.resources,Optionen:d.options,
      Varianten:d.variants,Profile:d.profiles,Bindungen:d.bindings,Aktionen:d.actions,
      Änderung:date(d.updated),Verwendungen:usage
    }));
    const output=stack();
    if(inBoard) {
      const m=doc.manifest;
      const args={};
      const options={...d.options};
      for(const [key,type] of [['bindings','alias'],['actions','action']])
        for(const name of d[key]||[]) options[name]??={type};
      const controls=stack();
      if(d.variants?.length) options.variant={enum:d.variants};
      for(const [name,option] of Object.entries(options)) {
        const choices=option.type==='alias' ? [...m.entities.filter(r=>r.read),...(m.aggregates||[])].map(r=>r.alias)
          :option.type==='action'?m.entities.filter(r=>r.control).flatMap(r=>(r.actions||[]).map(a=>a.id))
          :option.type==='boolean'?['true','false']:option.enum;
        const set=v=>{if(v==='') delete args[name];else args[name]=v;};
        const field=choices?choose({'':'Standard',...Object.fromEntries(choices.map((v,i)=>[i+1,String(v)||'Leer']))},'',v=>{
          if(v==='')delete args[name];else args[name]=choices[Number(v)-1];
        })
          :input(option.default??'',set);
        controls.append(label(name,field));
      }
      function pin() {
        (m.components??={})[d.id]=d.version;
        if(['profile','theme'].includes(d.category)) m[d.category]=d.id;
        changed();
      }
      function insert() {
        const source=decode(doc.files['index.html']);
        const attrs=Object.entries(args).map(([k,v])=>' '+k+'="'+String(v).replaceAll('&','&amp;').replaceAll('"','&quot;').replaceAll('<','&lt;')+'"').join('');
        const html='<wp-'+d.id+attrs+'></wp-'+d.id+'>\n';
        const end=source.toLowerCase().lastIndexOf('</body>');
        const pos=end<0?source.length:end;
        doc.files['index.html']=encode(source.slice(0,pos)+html+source.slice(pos));
        pin();
        histories.delete('index.html');
        currentFile='index.html';
        return show('code');
      }
      meta.append(controls,row(button('Version wählen',()=>{pin();notify('Im Entwurf ausgewählt');}),
        ['theme','profile'].includes(d.category)?null:button('Einfügen und im Code anordnen',insert,'primary')));
      detail.replaceChildren(meta);
    } else {
      const rollout=stack();
      const box=jsonField(original,()=>{changed();rollout.replaceChildren();});
      const value=()=>JSON.parse(box.value);
      async function write(op) {
        const definition=value();
        if(op==='release'&&!confirm('Diese Version dauerhaft freigeben? Dashboards behalten ihre bisherige Veröffentlichung.'))return;
        await api(registry,{op,definition,pin:pinOf(d),revision:snapshot.revision});
        dirty=false;
        await visit('components',true);
      }
      const example=el('textarea','');
      example.value='<wp-'+d.id+'></wp-'+d.id+'>';
      const sample=jsonField({id:'preview',name:'Test',access:'admins',users:{},entities:[],components:{}},()=>{});
      async function test() {
        const definition=value();
        const manifest=JSON.parse(sample.value);
        (manifest.components??={})[definition.id]=definition.version;
        if(example.value==='<wp-'+d.id+'></wp-'+d.id+'>') example.value='<wp-'+definition.id+'></wp-'+definition.id+'>';
        const files={'index.html':encode('<!doctype html><html><head><script defer src="/client.js"></script></head><body>'+example.value+'</body></html>')};
        const result=await api(registry,{op:'compile',definition,manifest,files});
        resize?.disconnect();
        output.replaceChildren(reportView(result.report),preview(false,{manifest,files:result.files},true));
      }
      const versions=items.filter(x=>x.id===d.id);
      const compare=choose(Object.fromEntries(versions.map(x=>[pinOf(x),x.version])),pinOf(d),()=>{});
      meta.append(label('Definition und Dokumentation · JSON',box),
        row(button('Validieren',async()=>{await api(registry,{op:'validate',definition:value()});notify('Definition gültig');}),
          button('Entwurf speichern',()=>write('draft')),button('Version freigeben',()=>write('release'),'primary'),
          button('Duplizieren',()=>{box.value=JSON.stringify({...value(),id:value().id+'-copy',version:'1.0.0'},null,2);box.oninput();}),
          button('Exportieren',()=>componentDownload(value())),
          d.state&&d.state!=='draft'?button(d.state==='disabled'?'Aktivieren':'Deaktivieren',()=>write(d.state==='disabled'?'enable':'disable')):null),
        muted('Für Änderungen an einer freigegebenen Version die Versionsnummer erhöhen. Zur Wiederherstellung eine ältere Definition als neue Version speichern.'),
        el('details','',el('summary','','Synthetisches Testmanifest'),sample),label('Testaufruf ohne Gerätezugriff',example),button('Isoliert testen',test));
      if(d.state) meta.append(row(compare,button('Vergleichen',async()=>{
        const result=await api(registry+'?pin='+pinOf(d)+'&compare='+compare.value);
        output.replaceChildren(el('pre','component-report',result.diff||'Identisch'));
      })));
      if(d.state==='released'&&usage.length) {
        const selected=new Set();
        const targets=[...new Set(usage.map(u=>u.dashboard))];
        let plans=[], generation=0;
        const apply=button('Geprüfte Auswahl veröffentlichen',async()=>{
          if(!plans.length||!confirm('Alle geprüften Dateientwürfe gemeinsam veröffentlichen?'))return;
          await post('publish_components',{boards:plans});
          await visit('components',true);
        },'primary');
        apply.disabled=true;
        meta.append(rollout);
        rollout.append(title('Übernahme je Dashboard'),
          ...targets.map(id=>check(id,false,v=>{generation++;plans=[];apply.disabled=true;if(v)selected.add(id);else selected.delete(id);})),
          row(button('Auswirkungen prüfen',async()=>{
            output.replaceChildren();
            apply.disabled=true;
            const checked=generation, next=[];
            for(const id of [...selected]) {
              const board=await api('/'+id);
              const components={...board.manifest.components,[d.id]:d.version};
              const manifest={...board.manifest,components};
              const result=await api(registry,{op:'compile',manifest,files:board.files});
              output.append(muted(result.permissions_changed?"Freigaben prüfen":"Freigaben unverändert"),reportView(result.report),preview(false,{manifest,files:result.files},true));
              next.push({id,revision:board.revision,components,digest:result.report.digest});
            }
            if(checked!==generation)return;
            plans=next;
            apply.disabled=!plans.length;
          }),apply),muted('Die Prüfung kompiliert gespeicherte Entwürfe. Funktions- und Bildtests separat ausführen. Freigaben bleiben unverändert.'));
      }
      detail.replaceChildren(meta,output);
    }
    detail.scrollIntoView({block:'start'});
  }
  function render() {
    const term=search.value.toLowerCase();
    const rows=(inBoard?released:items).filter(d=>(!category.value||d.category===category.value)&&
      [d.name,d.id,d.description,d.category,d.documentation].join(' ').toLowerCase().includes(term));
    results.replaceChildren(table(['Komponente','Kategorie','Version','JSON / Gzip','Live',''],rows.map(d=>[
      d.name,d.category,d.version+' · '+({released:'Freigegeben',draft:'Entwurf',disabled:'Inaktiv'})[d.state],
      size(d.size)+' / '+size(d.gzip),
      d.uses.filter(u=>u.source==='live').map(u=>u.dashboard+' × '+u.instances.length+(current.get(d.id)!==d.version?' · älter':'')).join(', ')||'–',
      button(inBoard?'Auswählen':'Öffnen',()=>edit(d))])));
  }
  if(inBoard) {
    const result=stack(), layout=stack();
    async function arrange(action='list', index) {
      const source=doc.files['index.html'];
      const r=await api(registry,{op:'layout',source,action,index});
      if(doc.files['index.html']!==source) throw Error('Quelltext geändert. Aufrufe neu laden.');
      if(action!=='list'){
        doc.files['index.html']=r.source;
        histories.delete('index.html');
        changed();
        result.replaceChildren(muted('Entwurf geändert. Bitte Build und Vorschau prüfen.'));
      }
      const groups=new Map();
      r.calls.forEach((c,i)=>{
        if(!groups.has(c.parent)) groups.set(c.parent,[]);
        groups.get(c.parent).push(i);
      });
      layout.replaceChildren(table(['Aufruf','Instanz','Anordnung'],r.calls.map((c,i)=>{
        const group=groups.get(c.parent);
        return [c.id,c.instance||'automatisch',row(
          group[0]!==i?button('Nach oben',()=>arrange('up',i)):null,
          group.at(-1)!==i?button('Nach unten',()=>arrange('down',i)):null,
          button('Entfernen',()=>confirm(c.id+' samt Inhalt aus dem Entwurf entfernen?')&&arrange('remove',i)))];
      })));
    }
    workspace.append(panel(title('Komponenten im Entwurf'),
      muted('Benachbarte Aufrufe im selben Elternelement tauschen. Verschachtelung und Zuordnungen im Code bearbeiten. Eine gewählte Version gilt für alle Instanzen derselben Art.'),
      row(button('Build prüfen',async()=>{
        const r=await api(registry,{op:'compile',manifest:{...doc.manifest,components:doc.manifest.components||{}},files:doc.files});
        result.replaceChildren(reportView(r.report));
      }),button('Aufrufe anordnen',()=>arrange()),button('Code bearbeiten',()=>show('code'))),layout,
      result,doc.build?el('details','',el('summary','','Letzte Veröffentlichung'),reportView(doc.build)):null));
  } else {
    workspace.append(panel(title('Bibliothek'),muted(current.size+' freigegebene Arten einschließlich Ressourcen und Profilen'),
      row(button('Neue Komponente',()=>edit({id:'',version:'1.0.0',category:'',name:'',template:''}),'primary'),
        upload('JSON importieren','.json',24,(_,data)=>edit(JSON.parse(decode(data)))),
        button('Bibliothek exportieren',async()=>componentDownload(await api(registry+'?export=released'),'library.json')),
        upload('Bibliothek importieren','.json',60,async(_,data)=>{
          const definitions=JSON.parse(decode(data));
          if(!abandon()||!confirm(Object.keys(definitions).length+' Definitionen prüfen und unveränderlich freigeben?'))return;
          const result=await api(registry,{op:'import',revision:snapshot.revision,definitions});
          await visit('components',true);
          notify(result.installed+' neue Versionen installiert');
        }))));
  }
  workspace.append(panel(row(label('Suchen',search),label('Kategorie',category)),detail,results));
  render();
}
