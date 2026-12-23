const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('wallpanel/client.js', 'utf8');
const example = fs.readFileSync('wallpanel/example/dashboard.js', 'utf8');
function boot() {
  const events = {}, sockets = [], timers = new Map(), elements = {};
  const window = {
    location:{href:'https://test.example/dashboard/abc/?x=1#test'},
    addEventListener(name,fn){events[name]=fn;}
  };
  class WebSocket {
    constructor(url) {
      this.url=url;
      this.readyState=1;
      this.sent=[];
      sockets.push(this);
    }
    send(data){ this.sent.push(JSON.parse(data)); }
    frame(frame){this.onmessage({data:JSON.stringify(frame)});}
    close(code){this.readyState=3; if(this.onclose) this.onclose({code});}
  }
  const document = {
    getElementById(id) {
      assert(!elements[id], 'cached element '+id);
      return elements[id]={
        setAttribute(k,v){this[k]=v;},getAttribute(k){return this[k];},
        removeAttribute(k){delete this[k];}
      };
    }
  };
  const ctx=vm.createContext({
    window, WebSocket, document,
    setTimeout(fn,delay){timers.set(fn,delay);return fn;},
    clearTimeout(id){timers.delete(id);}
  });
  vm.runInContext(source,ctx);
  vm.runInContext(source,ctx);
  return {events, sockets, timers, elements, panel:window.Wallpanel, ws:sockets[0],
          load:()=>vm.runInContext(example,ctx)};
}

test('library and dashboard fit their source budgets',()=>{
  const hostBytes = fs.statSync('wallpanel/host.js').size;
  assert(Buffer.byteLength(source)+hostBytes<10000);
  const bytes=['wallpanel/client.js',...['index.html','style.css','dashboard.js']
    .map(name=>'wallpanel/example/'+name)].reduce((n,path)=>n+fs.statSync(path).size,0);
  assert(bytes+hostBytes<50000);
});

test('one socket, snapshot, delta, acknowledgement, stale data and reconnect',()=>{
  const {panel,sockets,ws,timers,events}=boot();
  const states=[], updates=[], replies=[];
  panel.onStatus(v=>states.push(v));
  panel.onAck(v=>replies.push(v.ok));
  panel.subscribe('temp',()=>{throw new Error('test');});
  panel.subscribe('temp',v=>updates.push(v));
  assert.equal(ws.url,'wss://test.example/dashboard/abc/ws');
  events.online(); events.pageshow();
  assert.equal(sockets.length,1);
  assert.equal(panel.action('play'),false);
  ws.frame({t:'state',s:{temp:'stale'}});
  ws.frame({t:'init',s:{temp:2}});
  ws.frame({t:'state',s:{other:'x'}});
  ws.frame({t:'state',s:{temp:3}});
  let late;
  panel.subscribe('temp',v=>{late=v;});
  assert.equal(late,3);
  assert(panel.action('volume',{volume_level:0.1}));
  assert.deepEqual(ws.sent,[{t:'action',id:'volume',p:{volume_level:0.1}}]);
  ws.frame({t:'ack',id:'volume',ok:false});
  assert.deepEqual(replies,[false]);
  ws.frame({t:'status',online:false});
  assert.equal(panel.action('play'),false);
  ws.frame({t:'init',s:{other:'x'}});
  assert.equal(late,null);
  assert.deepEqual(updates,[2,3,null]);
  assert.equal(timers.size,0);
  ws.close(1006);
  for (const delay of [1000,2000,4000,8000,16000,32000,60000,60000]) {
    assert.equal(timers.size,1);
    const [[retry,ms]]=timers;
    assert(ms>=delay && ms<delay+500);
    retry();
    assert.equal(timers.size,0);
    sockets.at(-1).close(1006);
  }
  events.online();
  const fresh=sockets.at(-1);
  assert.equal(timers.size,0);
  fresh.frame({t:'init',s:{temp:12}});
  assert.equal(late,12);
  assert.equal(fresh.sent.length,0);
  assert.deepEqual(states,['connecting','online','offline','online','offline','online']);
  events.pagehide();
  assert.equal(fresh.readyState,3);
  assert.equal(timers.size,0);
});

for (const [code,status] of [[4401,'expired'],[4403,'revoked'],[4410,'published']]) {
  test('no automatic retry or command on '+status,()=>{
    const {panel,ws,timers,events,sockets}=boot();
    let last;
    panel.onStatus(v=>last=v);
    ws.frame({t:'init',s:{}});
    ws.close(code);
    events.online();
    assert.equal(last,status);
    assert.equal(sockets.length,1);
    assert.equal(timers.size,0);
    assert.equal(panel.action('foo'),false);
  });
}

test('reference controls use granted aliases, display is text only, missing data disables controls',()=>{
  const {load,ws,elements:e}=boot();
  load();
  const sonos = {state:'playing',media_title:'<p>Title</p>',volume_level:0.4,cover_version:'v1'};
  ws.frame({t:'init',s:{light:'off',window:'on',sonos}});
  assert.equal(e.window.textContent,'Offen');
  assert.equal(e.light.disabled,false);
  assert.equal(e.play.disabled,false);
  assert.equal(e.title.textContent,'<p>Title</p>');
  assert.equal(e.cover.src,'cover/sonos?v=v1');
  e.volume.value='0.8';
  e.volume.onchange();
  e.light.onclick();
  assert.deepEqual(ws.sent,[{t:'action',id:'volume',p:{volume_level:0.8}},{t:'action',id:'light_toggle'}]);
  ws.frame({t:'ack',id:'volume',ok:false});
  assert.equal(e.volume.value,0.4);
  ws.frame({t:'state',s:{sonos:null,light:null}});
  assert.equal(e.play.disabled,true);
  assert.equal(e.light.disabled,true);
  assert.equal(e.cover.hidden,true);
});

test('room history uses the existing online socket and is never replayed',()=>{
  const {panel,ws,timers,sockets}=boot();
  const messages=[];
  panel.onHistory(m=>messages.push(m.seq));
  assert.equal(panel.history('r1',1),false);
  ws.frame({t:'init',s:{}});
  assert.equal(panel.history('r1',2),true);
  assert.deepEqual(ws.sent,[{t:'history',id:'r1',seq:2}]);
  ws.frame({t:'history',id:'r1',seq:2});
  ws.close(1006);
  assert.equal(panel.history('r1',3),false);
  ws.frame({t:'history',id:'r1',seq:3});
  assert.deepEqual(messages,[2]);
  [...timers.keys()][0]();
  sockets[1].frame({t:'init',s:{}});
  assert.deepEqual(sockets[1].sent,[]);
});

test('media messages stay on the online socket without replay',()=>{
  const {panel,ws,sockets}=boot(), replies=[];
  panel.onMedia(m=>replies.push(m.seq));
  assert.equal(panel.media('music',1,'browse'),false);
  ws.frame({t:'init',s:{}});
  assert.equal(panel.media('music',2,'browse'),true);
  assert.equal(panel.media('room',3,'volume',0),true);
  assert.equal(panel.media('music',4,'search','Concert'),true);
  assert.deepEqual(ws.sent,[
    {t:'media',id:'music',seq:2,op:'browse'},
    {t:'media',id:'room',seq:3,op:'volume',value:0},
    {t:'media',id:'music',seq:4,op:'search',value:'Concert'}
  ]);
  ws.frame({t:'media',seq:2,ok:true,items:[]});
  ws.frame({t:'status',online:false});
  ws.frame({t:'media',seq:3,ok:true});
  assert.equal(panel.media('music',5,'play'),false);
  ws.frame({t:'init',s:{}});
  assert.deepEqual(replies,[2]);
  assert.equal(ws.sent.length,3);
  assert.equal(sockets.length,1);
});

test('alarm permissions replay to late listeners only while online, never replay commands',()=>{
  const {panel,ws}=boot(), seen=[];
  const grant={t:'alarm',id:'alarm',state:'disarmed',modes:['armed_home']};
  assert.equal(panel.alarm('alarm','armed_home'),false);
  assert.equal(panel.cancelAlarm('alarm',1),false);
  ws.frame({t:'init',s:{}});
  ws.frame(grant);
  const unsubscribe=panel.onAlarm(m=>seen.push(m.t));
  const seq=panel.alarm('alarm','armed_home');
  assert.equal(seq,1);
  ws.frame({t:'alarm_prompt',id:'alarm',seq});
  assert.equal(panel.cancelAlarm('alarm',seq),true);
  ws.frame({t:'alarm_result',id:'alarm',seq,error:'cancelled'});
  ws.frame({t:'status',online:false});
  ws.frame(grant);
  panel.onAlarm(m=>seen.push(m.t));
  ws.frame({t:'init',s:{}});
  panel.onAlarm(m=>seen.push(m.t));
  assert.deepEqual(seen,['alarm','alarm_result']);
  assert.deepEqual(ws.sent,[
    {t:'alarm_prepare',id:'alarm',mode:'armed_home',seq},
    {t:'alarm_cancel',id:'alarm',seq}
  ]);
  unsubscribe();
  ws.frame(grant);
  assert.deepEqual(seen,['alarm','alarm_result','alarm','alarm']);
});

test('trusted host forwards short strings only as select options',()=>{
  const events={}, submitted=[], port={postMessage(){}};
  const frame={contentWindow:{},sandbox:'',getAttribute:k=>k};
  const win={MessageChannel:{},addEventListener:(k,fn)=>{events[k]=fn;}};
  win.top=win;
  let socket;
  class WebSocket {
    constructor(){socket=this;this.readyState=1;}
    send(s){submitted.push(JSON.parse(s));}
  }
  vm.runInNewContext(fs.readFileSync('wallpanel/host.js','utf8'),{
    document:{getElementById:id=>id==='panel'?frame:{}}, window:win, WebSocket,
    location:{protocol:'https:',host:'local',pathname:'/'},clearTimeout
  });
  events.message({source:frame.contentWindow,origin:'null',ports:[port],data:'data-frame'});
  socket.onmessage({data:'{"t":"init"}'});
  function send(p){port.onmessage({data:JSON.stringify({t:'action',id:'mode',p})});}
  send({option:'auto'});
  send({value:2});
  send({value:'2'});
  send({option:2});
  send({option:'x'.repeat(129)});
  send({option:['auto']});
  assert.deepEqual(submitted.map(m=>m.p),[{option:'auto'},{value:2}]);
  const dismiss = item => port.onmessage({data:JSON.stringify({t:'dismiss',id:'inbox',item,extra:'ignored'})});
  dismiss('all');
  dismiss('b'.repeat(32));
  dismiss(['d'.repeat(32)]);
  assert.equal(submitted.length,3);
  assert.deepEqual(submitted[2],{t:'dismiss',id:'inbox',item:'b'.repeat(32)});
});
