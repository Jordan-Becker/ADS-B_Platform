// node --test test-ui.mjs. Exercise the deployed scripts without a network or clock waits.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const asset = name => readFileSync(new URL('web/' + name, import.meta.url), 'utf8');
const app = asset('app.js');
const html = asset('index.html');
const login = asset('login.html');
const now = Math.floor(Date.now()/1000);
const north = {name:'North', online:true, last:now, monitored_s:90, down_s:5, unknown_s:10,
  healthy:true, aircraft:18, rtt_ms:22, uptime:null, outages:[[now-40,now-35]],
  series:[[now-30,25,50],[now-20,null,null],[now-10,22,100]]};
const west = {name:'West', online:false, last:now-41, monitored_s:30, down_s:11, unknown_s:0,
  healthy:null, aircraft:null, rtt_ms:null, uptime:63.33, outages:[[now-11,null]],
  series:[[now-20,31,100],[now-10,null,0]]};
const response = {generated:now, preview:false, hours:24, receivers:[north,west], monitor_gaps:[[now-30,now-20]]};
const flush = () => new Promise(resolve=>setImmediate(resolve));

test('Report freshness, monitor gaps, receiver weighting and transitions', () => {
  const module = {};
  vm.runInNewContext(app,{module});
  const {link, totals, series, usable, pct} = module.exports;
  assert.equal(usable(response,24,true,now),false);
  assert.equal(usable(response,1,false,now),false);
  assert.equal(usable(response,24,false,now+30),false);
  assert.equal(usable(response,24,false,now),true);
  assert.deepEqual(JSON.parse(JSON.stringify(series([north,west]))),
    [[now-30,25,50],[now-20,31,null],[now-10,22,50]]);
  assert.equal(totals([north,west]).uptime,null);
  assert.equal(totals([north,west]).rtt,22);
  assert.equal(totals([west]).rtt,null);
  assert.equal(totals([{...north,unknown_s:0},west]).uptime,100*104/120);
  assert.equal(link(north,now+15)[0],'Delayed');
  assert.equal(link(north,now+30)[0],'Offline');
  assert.equal(link({...west,awaiting:true},now)[0],'Checking');
  assert.equal(pct(99.9999),'>99.99%');
  assert.equal(pct(null),'—');
});

class Element {
  constructor(tag) {
    this.tag=tag; this.children=[]; this.dataset={}; this.clientWidth=350; this.clientHeight=150;
  }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children=nodes; }
  querySelectorAll() { return this.children; }
  setAttribute(k,v) { this[k]=v; }
  removeAttribute(k) { delete this[k]; }
  contains() {return false;}
  child() {const el=new Element(); this.append(el); return el;}
  createTHead() {return this.child();}
  createTBody() {return this.child();}
  insertRow() {return this.child();}
  insertCell() {return this.child();}
}
function elements(source) {
  const nodes={};
  for (const [tag,id] of source.matchAll(/<[^>]+\bid="([^"]+)"[^>]*>/g)) {
    nodes[id]=new Element(id);
    nodes[id].hidden=/\bhidden\b/.test(tag);
  }
  return nodes;
}

test('Native password and logout forms, remembered session opt-in, retry and reveal', () => {
  assert.match(login,/<form action="\/login" method="post"/);
  assert.match(login,/type="password" name="password"[^>]*autocomplete="current-password"/);
  assert.match(login,/type="checkbox" name="remember" value="yes"/);
  assert.doesNotMatch(login,/\bchecked\b/);
  assert.match(html,/<form action="\/logout" method="post"/);
  for (const page of [login,html]) {
    assert.doesNotMatch(page,/<style\b|\s(?:style|on\w+)=|<script(?! src=)/i);
  }
  for (const search of ['', '?error=1']) {
    const nodes=elements(login);
    const input=nodes.password;
    input.type='password';
    input.form={};
    vm.runInNewContext(asset('login.js'), {
      document:{getElementById:id=>nodes[id]}, location:{search}, URLSearchParams
    });
    assert.equal(nodes['login-error'].hidden,!search);
    if (search) {
      assert.equal(input['aria-invalid'],'true');
      input.oninput();
      assert.equal(nodes['login-error'].hidden,true);
      assert.equal(input['aria-invalid'],undefined);
    }
    nodes.reveal.onclick();
    assert.equal(input.type,'text');
    input.form.onsubmit();
    assert.equal(input.type,'password');
  }
});

async function dashboard(preview=false,hidden=false) {
  const nodes=elements(html);
  for (const [,hours] of html.matchAll(/data-hours="(\d+)"/g)) nodes.period.child().dataset.hours=hours;
  const listeners={}, timers=new Map(), reads=[], posts=[], redirects=[];
  const addEventListener=(name,fn)=>{listeners[name]=fn;};
  const document={getElementById:id=>nodes[id],createElement:t=>new Element(t),
    createElementNS:(_,t)=>new Element(t),addEventListener,hidden};
  const api={body:{...response,preview},status:200,browser:200};
  const schedule=(fn,delay)=>{timers.set(fn,delay);return fn;};
  const cancel=fn=>timers.delete(fn);
  const timer=delay=>[...timers].find(([,ms])=>ms===delay)?.[0];
  let elapsed=0;
  vm.runInNewContext(app,{
    document,window:{addEventListener},
    location:{pathname:preview?'/demo':'/',replace:path=>redirects.push(path)},
    setInterval:schedule, clearInterval:cancel, setTimeout:schedule, clearTimeout:cancel,
    AbortController, Option:Element, performance:{now:()=>elapsed+=29},
    fetch:async (url,options)=>{
      if (url==='/api/browser') {
        posts.push(options);
        if (api.hangBrowser) return new Promise((_,reject)=>options.signal.addEventListener('abort',reject));
        return {status:api.browser,ok:api.browser===200,json:async()=>({ok:api.browser===200})};
      }
      reads.push(url);
      if (api.hang) return new Promise((_,reject)=>options.signal.addEventListener('abort',reject));
      return {status:api.status,ok:api.status===200,json:async()=>api.body};
    }
  });
  await flush();
  return {nodes,timer,api,posts,reads,redirects,listeners,document};
}

for (const preview of [true,false]) test((preview?'Demo':'Live')+' views, filters and isolation',async()=>{
  const {nodes,timer,api,reads,posts}=await dashboard(preview);
  const route=preview?'/api/demo?hours=':'/api/status?hours=';
  assert.deepEqual(reads,[route+'24']);
  assert.equal(nodes.readings.hidden,false);
  assert.equal(nodes.connection.textContent,preview?'Simulated':'Connected');
  assert.equal(nodes['demo-note'].hidden,!preview);
  assert.equal(nodes.summary.children[0].children[1].textContent,'1 / 2');
  assert.equal(nodes.summary.children[2].children[1].textContent,'Unknown');
  assert.equal(nodes.latency.children[0].tag,'svg');
  assert.equal(nodes.uptime.children[0].tag,'svg');
  assert.equal(nodes['browser-test'].hidden,preview);
  if (preview) assert.equal(nodes['browser-action'].onclick,undefined);
  nodes.receiver.value='West'; nodes.receiver.onchange();
  assert.equal(nodes.summary.children[0].children[1].textContent,'Offline');
  nodes.reset.onclick();
  for (const i of [0,2]) {
    api.body.hours=i===0?1:168;
    nodes.period.children[i].onclick();
    await flush();
    assert.equal(reads.at(-1),route+api.body.hours);
  }
  api.body.preview=!preview;
  await timer(15000)();
  assert.equal(nodes.readings.hidden,true);
  assert.equal(nodes.connection.textContent,'Unavailable');
  assert.equal(nodes['browser-action'].disabled,true);
  api.body={...api.body,preview,receivers:[]};
  await timer(15000)();
  assert.match(nodes.notice.textContent,/No receiver/);
  assert.equal(posts.length,0);
});

test('Visible-only polling, timed-out reads and recovery',async()=>{
  const {nodes,timer,api,reads,listeners,document}=await dashboard(false,true);
  assert.equal(reads.length,0);
  document.hidden=false; listeners.visibilitychange(); await flush();
  assert.equal(reads.length,1);
  document.hidden=true; listeners.visibilitychange();
  assert.equal(timer(15000),undefined);
  api.hang=true;
  document.hidden=false; listeners.visibilitychange();
  timer(9000)(); await flush();
  assert.equal(nodes.connection.textContent,'Unavailable');
  api.hang=false;
  await timer(15000)();
  assert.equal(nodes.connection.textContent,'Connected');
});

test('Opt-in check-ins send only the previous RTT and stop on sign-out', async()=>{
  const {nodes,timer,posts}=await dashboard();
  const action=nodes['browser-action'];
  action.onclick(); await flush();
  assert.equal(action.textContent,'Stop browser test');
  assert.equal(posts[0].method,'POST');
  assert.equal(posts[0].headers['X-ADSB-Check'],'browser');
  assert.equal(posts[0].headers['Content-Type'],'application/json');
  assert.deepEqual(JSON.parse(posts[0].body),{rtt_ms:null});
  const beat=timer(5000);
  await beat();
  assert.deepEqual(JSON.parse(posts[1].body),{rtt_ms:29});
  action.onclick();
  await beat();
  assert.equal(posts.length,2);
  assert.equal(timer(5000),undefined);
  action.onclick(); await flush();
  nodes.logout.onsubmit();
  assert.equal(nodes.readings.hidden,true);
  assert.equal(timer(5000),undefined);
  assert.equal(timer(15000),undefined);
});

test('Browser timeouts stop check-ins and restored pages require a new opt-in',async()=>{
  const {nodes,timer,api,listeners,posts}=await dashboard();
  api.hangBrowser=true;
  nodes['browser-action'].onclick();
  timer(4200)(); await flush();
  assert.equal(nodes['browser-result'].className,'warn');
  assert.equal(timer(5000),undefined);
  api.hangBrowser=false;
  nodes['browser-action'].onclick(); await flush();
  listeners.pagehide();
  assert.equal(nodes.receiver.children.length,1);
  listeners.pageshow({persisted:true}); await flush();
  assert.equal(nodes.receiver.children.length,3);
  assert.equal(timer(5000),undefined);
  assert.equal(posts.length,2);
  assert.equal(nodes['browser-action'].textContent,'Start browser test');
});

for (const endpoint of ['browser','status']) test(endpoint+' session expiry clears polling and returns to login',async()=>{
  const {nodes,timer,api,redirects}=await dashboard();
  nodes['browser-action'].onclick(); await flush();
  api[endpoint]=401;
  await timer(endpoint==='browser'?5000:15000)();
  assert.deepEqual(redirects,['/login']);
  assert.equal(nodes.readings.hidden,true);
  assert.equal(timer(5000),undefined);
  assert.equal(timer(15000),undefined);
});
