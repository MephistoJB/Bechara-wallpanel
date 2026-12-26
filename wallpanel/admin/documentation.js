'use strict';

// Private Ingress data. Keep both the entries and the unsaved form out of doc.files.
async function documentation(dashboard) {
  const path = '/' + dashboard + '/documentation';
  const statuses = {open:'Offen',verified:'Geprüft',outdated:'Veraltet'};
  const template = '## Symptom\n\n\n## Abhängigkeiten\n\n\n## Lösung\n\n\n## Prüfung\n\n\n## Quellen\n';
  const root = stack(), list = stack(), reader = panel(), references = el('details','panel doc-references');
  const search = el('input','grow'), count = el('small','');
  let generation, selected;
  root.id = 'documentation';
  list.id = 'doc-list';
  reader.id = 'doc-reader';
  count.setAttribute('role','status');
  Object.assign(search,{id:'doc-search',type:'search',maxLength:200,placeholder:'Problem, Integration oder Entität'});
  search.setAttribute('aria-label','Dokumentation durchsuchen');
  const form = el('form','row',search,el('button','','Suchen'));
  form.onsubmit = event => {
    event.preventDefault();
    run(() => abandonNote() && load());
  };
  const create = button('Neuer Eintrag',() => { if (abandonNote()) edit(); },'primary');
  create.disabled = true;
  root.append(spread(form,create),el('div','doc-grid',panel(count,list),reader),references);
  workspace.append(root);

  function status(value) {
    return badge(statuses[value],value === 'verified' ? 'good' : value === 'open' ? 'warn' : '');
  }

  async function load(id) {
    const query = search.value.trim();
    // Keep an open form intact if a search fails, and prevent edits in flight.
    let result;
    reader.inert = true;
    try { result = await api(path + (query ? '?q='+encodeURIComponent(query) : '')); }
    finally { reader.inert = false; }
    const {entries,references:refs} = result;
    root.querySelector('.component-references')?.remove();
    if(result.components) root.append(el('details','panel component-references',
      el('summary','','Veröffentlichte Komponenten · '+result.components.length),
      table(['Komponente','Version','Instanz','Variante','Aliase und Aktionen'],result.components.map(x=>
        [x.id,x.version,x.instance,x.variant,[...x.bindings,...x.actions].join(', ')]))));
    generation = result.generation;
    create.disabled = false;
    count.textContent = entries.length === 1 ? '1 Eintrag' : entries.length + ' Einträge';
    list.replaceChildren(...entries.map(entry => {
      const item = button(entry.title,() => { if (abandonNote()) read(entry); });
      item.dataset.id = entry.id;
      item.append(row(status(entry.status),el('small','',date(entry.updated))));
      return item;
    }));
    if (!entries.length) list.append(muted(query ? 'Keine passenden Einträge.' : 'Noch keine Einträge.'));
    references.replaceChildren(el('summary','','Dashboard-Bezüge · '+refs.length),
      muted('Gespeicherte Entitäten und Aktionen aus Dashboard-Revision '+result.dashboard_revision+'. Ein Alias als Schlagwort verknüpft den Eintrag mit seiner Entität und ihren Aktionen.'),
      table(['Alias','Entität','Aktionen'],refs.map(ref => [
        el('code','',ref.alias),el('code','',ref.entity),ref.actions.join(', ') || '–'
      ])));
    read(entries.find(e => e.id === id) || entries[0]);
  }

  function highlight(id) {
    for (const item of list.querySelectorAll('button')) {
      item.classList.toggle('active',item.dataset.id === id);
      item.setAttribute('aria-current',String(item.dataset.id === id));
    }
  }

  function read(entry) {
    noteDirty = false;
    selected = entry;
    highlight(entry?.id);
    if (!entry) {
      reader.replaceChildren(title('Wissen für dieses Dashboard'),
        muted('Halte Probleme, Abhängigkeiten und geprüfte Lösungen fest. Codex kann nach Entitäten, Integrationen und Fehlermeldungen suchen und Einträge aktualisieren.'),
        muted('Unter „Dashboard-Bezüge“ findest du die gespeicherten Zuordnungen dieses Dashboards.'));
      return;
    }
    const {id,revision,tags,body} = entry;
    const markdown = ['# '+entry.title, dashboard+' / '+id+' · '+statuses[entry.status],
      tags.join(', '),body].filter(Boolean).join('\n\n');
    reader.replaceChildren(
      spread(row(status(entry.status),el('code','',id)),
        row(button('Kopieren',() => copy(markdown)),button('Bearbeiten',() => edit(entry)))),
      stack(title(entry.title),muted(date(entry.updated)+' · Revision '+revision)),
      ...(tags.length ? [row(...tags.map(tag => el('code','doc-tag',tag)))] : []),
      el('div','doc-text divider',body),
      row(button('Löschen',async () => {
        if (confirm('Eintrag „'+entry.title+'“ dauerhaft löschen?')) {
          await write({op:'delete',id,revision});
        }
      },'danger')));
  }

  async function write(payload) {
    root.inert = true;
    try {
      await api(path,{generation,...payload});
      noteDirty = false;
      notify(payload.op === 'save' ? 'Eintrag gespeichert' : 'Eintrag gelöscht');
      search.value = '';
      reader.replaceChildren();
      list.replaceChildren();
      await load(payload.entry?.id);
    } finally { root.inert = false; }
  }

  function edit(entry) {
    noteDirty = false;
    highlight(entry?.id);
    const mark = () => { noteDirty = true; };
    let manual = !!entry;
    const id = input(entry?.id,() => { manual = true; mark(); });
    const name = input(entry?.title,value => {
      mark();
      if (manual) return;
      const slug = value.trim().toLowerCase().replace(/ß/g,'ss').normalize('NFD')
        .replace(/[\u0300-\u036f]/g,'').replace(/[^a-z0-9]+/g,'-').replace(/^-+/,'');
      id.value = (slug.match(/^\d/) ? 'eintrag-'+slug : slug).slice(0,64).replace(/-+$/,'');
    });
    const state = choose(statuses,entry?.status || 'open',mark);
    const tags = input(entry?.tags.join(', '),mark);
    const body = el('textarea','');
    body.oninput = mark;
    Object.assign(name,{id:'doc-title',maxLength:160});
    Object.assign(id,{id:'doc-id',maxLength:64,readOnly:!!entry});
    state.id = 'doc-status';
    Object.assign(tags,{id:'doc-tags',placeholder:'z. B. mqtt, sensor.temperatur, Wallpanel 2.1'});
    Object.assign(body,{id:'doc-body',rows:15,value:entry?.body ?? template});
    function submit() {
      if (!name.value.trim()) throw Error('Bitte gib einen Titel ein.');
      if (!/^[a-z][a-z0-9-]{0,63}$/.test(id.value)) {
        throw Error('ID mit 1–64 Kleinbuchstaben, Ziffern oder Bindestrichen angeben. Mit einem Buchstaben beginnen.');
      }
      if (!body.value.trim() || body.value === template) throw Error('Bitte ergänze den Eintrag.');
      if (new TextEncoder().encode(body.value).length > 32768) throw Error('Der Text darf höchstens 32 KiB umfassen.');
      return write({op:'save',entry:{
        id:id.value,title:name.value.trim(),status:state.value,revision:entry?.revision ?? 0,
        tags:tags.value.split(',').map(t => t.trim()).filter(Boolean),body:body.value
      }});
    }
    reader.replaceChildren(title(entry ? 'Eintrag bearbeiten' : 'Neuer Eintrag'),
      label('Titel',name),el('div','doc-fields',label('ID',id),label('Status',state)),
      label('Schlagwörter · mit Kommas trennen',tags),
      muted('Verwende den Alias aus „Dashboard-Bezüge“, damit die Suche auch die passende Entität und ihre Aktionen findet.'),
      label('Text · Markdown als Klartext',body),
      muted('Keine Passwörter, Tokens oder vertraulichen URLs ablegen.'),
      row(button('Eintrag speichern',submit,'primary'),
        button('Abbrechen',() => { if (abandonNote()) read(selected); })));
    name.focus();
  }

  await load();
}
