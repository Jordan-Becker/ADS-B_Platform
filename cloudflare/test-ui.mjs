// node --test test-ui.mjs. Exercise the deployed scripts without a network or clock waits.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const asset = name => readFileSync(new URL('web/' + name, import.meta.url), 'utf8');
const app = asset('app.js');
const html = asset('index.html');
const login = asset('login.html');
const now = Math.floor(Date.now()/1000)+.375;
const north = {name:'North', online:true, last:now, monitored_s:90, down_s:5, unknown_s:10,
  interval_s:2, missed:0, deadline:now+4, pulses_today:46,
  healthy:true, aircraft:18, rtt_ms:22, uptime:null, outages:[[now-40,now-35]],
  series:[[now-30,25,50],[now-20,null,null],[now-10,22,100]]};
const west = {name:'West', online:false, last:now-15, monitored_s:30, down_s:11, unknown_s:0,
  interval_s:2, missed:2, deadline:now-11, pulses_today:9,
  healthy:null, aircraft:null, rtt_ms:null, uptime:63.33, outages:[[now-11,null]],
  series:[[now-20,31,100],[now-10,null,0]]};
const response = {generated:now, preview:false, hours:24, receivers:[north,west], monitor_gaps:[[now-30,now-20]]};
const flush = () => new Promise(resolve=>setImmediate(resolve));

test('Report freshness, monitor gaps, receiver weighting and transitions', () => {
  const module = {};
  vm.runInNewContext(app,{module});
  const {link, totals, series, usable, pct, duration} = module.exports;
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
  assert.equal(link(north)[0],'Online');
  assert.equal(link({...north,last:now-40,interval_s:80,deadline:now+120})[0],'Online');
  assert.equal(link({...north,last:now-2,missed:1})[0],'Delayed');
  assert.equal(link({...north,last:now-2,interval_s:1,missed:2,online:false})[0],'Offline');
  assert.equal(link({...west,awaiting:true})[0],'Checking');
  assert.equal(duration(.125),'125 ms');
  assert.equal(duration(8.3999999),'8.4s');
  assert.equal(duration(60.31),'1m 0s');
  assert.equal(pct(99.9999),'>99.99%');
  assert.equal(pct(.00001),'<0.01%');
  assert.equal(pct(0),'0.00%');
  assert.equal(pct(100),'100.00%');
  assert.equal(pct(98.1),'98.10%');
  assert.equal(pct(null),'—');
  const old={...north,last:Math.floor(now),missed:undefined,interval_s:undefined,deadline:undefined};
  assert.equal(usable({...response,receivers:[old]},24,false,now),true);
  for (const fields of [{interval_s:0},{interval_s:121},{missed:3},{last:NaN}]) {
    assert.equal(usable({...response,receivers:[{...north,...fields}]},24,false,now),false);
  }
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
  const api={body:{...response,preview},status:200,browser:200,interval:1,latency:29};
  const schedule=(fn,delay)=>{timers.set(fn,delay);return fn;};
  const cancel=fn=>timers.delete(fn);
  const timer=delay=>{
    const fn=[...timers].find(([,ms])=>ms===delay)?.[0];
    if (fn) return ()=>{timers.delete(fn);return fn();};
  };
  let elapsed=0;
  vm.runInNewContext(app,{
    document,window:{addEventListener},
    location:{pathname:preview?'/demo':'/',replace:path=>redirects.push(path)},
    setTimeout:schedule, clearTimeout:cancel,
    AbortController, Option:Element, performance:{now:()=>elapsed+=api.latency},
    fetch:async (url,options)=>{
      if (url==='/api/browser') {
        posts.push(options);
        if (api.hangBrowser) return new Promise((_,reject)=>options.signal.addEventListener('abort',reject));
        return {status:api.browser,ok:api.browser===200,json:async()=>({ok:api.browser===200,interval_s:api.interval})};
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
  assert.equal(nodes.accepted.hidden,preview);
  if (!preview) assert.match(nodes.accepted.textContent,/North 46 · West 9/);
  assert.equal(nodes.summary.children[0].children[1].textContent,'1 / 2');
  assert.equal(nodes.summary.children[2].children[1].textContent,'Unknown');
  assert.equal(nodes.latency.children[0].tag,'svg');
  assert.equal(nodes.uptime.children[0].tag,'svg');
  assert.equal(nodes['up-value'].textContent,'50.00%');
  assert.match(nodes.bucket['aria-valuetext'],/uptime 50\.00%/);
  assert.match(nodes.uptime.children[0]['aria-label'],/50\.00% to 50\.00%/);
  assert.deepEqual(nodes.uptime.children[0].children.filter(n=>n.tag==='text').slice(0,3).map(n=>n.textContent),
    ['0.00%','50.00%','100.00%']);
  const cells=nodes.receivers.children[0].children[1].children[1].children;
  assert.equal(cells[1].children[0].textContent,'Offline');
  assert.match(cells[1].children[0].title,/Offline threshold/);
  assert.equal(cells[2].children[0],'2s');
  assert.equal(cells[3].children[0].textContent,'2 / 2');
  assert.equal(cells[8].children[0],'63.33%');
  assert.equal(nodes['browser-test'].hidden,preview);
  if (preview) assert.equal(nodes['browser-action'].onclick,undefined);
  nodes.receiver.value='West'; nodes.receiver.onchange();
  assert.equal(nodes.summary.children[0].children[1].textContent,'Offline');
  assert.equal(nodes['up-value'].textContent,'0.00%');
  assert.equal(nodes.summary.children[2].children[1].textContent,'63.33%');
  nodes.reset.onclick();
  for (const i of [0,2]) {
    api.body.hours=i===0?1:168;
    nodes.period.children[i].onclick();
    await flush();
    assert.equal(reads.at(-1),route+api.body.hours);
  }
  api.body.preview=!preview;
  await timer(30000)();
  assert.equal(nodes.readings.hidden,true);
  assert.equal(nodes.connection.textContent,'Unavailable');
  assert.equal(nodes['browser-action'].disabled,true);
  api.body={...api.body,preview,receivers:[]};
  await timer(30000)();
  assert.match(nodes.notice.textContent,/No receiver/);
  assert.equal(posts.length,0);
});

test('Visible-only polling, timed-out reads and recovery',async()=>{
  const {nodes,timer,api,reads,listeners,document}=await dashboard(false,true);
  assert.equal(reads.length,0);
  document.hidden=false; listeners.visibilitychange(); await flush();
  assert.equal(reads.length,1);
  assert.equal(timer(15000),undefined);
  assert.ok(timer(30000));
  document.hidden=true; listeners.visibilitychange();
  assert.equal(timer(30000),undefined);
  api.hang=true;
  document.hidden=false; listeners.visibilitychange();
  timer(9000)(); await flush();
  assert.equal(nodes.connection.textContent,'Unavailable');
  api.hang=false;
  await timer(30000)();
  assert.equal(nodes.connection.textContent,'Connected');
});

test('Opt-in check-ins send only the previous RTT and stop on sign-out', async()=>{
  const {nodes,timer,posts,reads}=await dashboard();
  const action=nodes['browser-action'];
  action.onclick(); await flush();
  assert.equal(action.textContent,'Stop browser test');
  assert.match(nodes['browser-result'].textContent,/1s interval/);
  assert.equal(reads.length,2);
  assert.equal(posts[0].method,'POST');
  assert.equal(posts[0].headers['X-ADSB-Check'],'browser');
  assert.equal(posts[0].headers['X-ADSB-Adaptive'],'1');
  assert.equal(posts[0].headers['Content-Type'],'application/json');
  assert.deepEqual(JSON.parse(posts[0].body),{rtt_ms:null});
  const beat=timer(971);
  await beat();
  assert.deepEqual(JSON.parse(posts[1].body),{rtt_ms:29});
  assert.equal(reads.length,2);
  action.onclick();
  assert.match(nodes['browser-result'].textContent,/Two missed check-ins \(2s\)/);
  await beat();
  assert.equal(posts.length,2);
  assert.equal(timer(971),undefined);
  assert.equal(timer(30000),undefined);
  await timer(2250)();
  assert.equal(reads.length,3);
  assert.ok(timer(30000));
  action.onclick(); await flush();
  nodes.logout.onsubmit();
  assert.equal(nodes.readings.hidden,true);
  assert.equal(timer(971),undefined);
  assert.equal(timer(30000),undefined);
});

test('Browser honors each promised period start-to-start and avoids extra reads',async()=>{
  const {nodes,api,timer,reads,posts}=await dashboard();
  nodes['browser-action'].onclick(); await flush();
  let next=971;
  for (const [interval,latency] of [[2,160],[3,210],[80,19],[120,334],[1,1800],[1,29]]) {
    api.interval=interval;
    api.latency=latency;
    await timer(next)();
    assert.ok(nodes['browser-result'].textContent.includes(interval+'s interval'));
    next=Math.max(interval*1000-latency,0);
    assert.ok(timer(next));
  }
  assert.equal(posts.length,7);
  assert.equal(reads.length,2);
  api.hangBrowser=true;
  const pending=timer(next)();
  assert.equal(timer(next),undefined);
  assert.ok(timer(4200));
  nodes['browser-action'].onclick();
  await pending;
  assert.ok(posts.at(-1).signal.aborted);
  assert.equal(timer(4200),undefined);
});

test('Old Workers use five seconds and invalid intervals stop the test',async()=>{
  const {nodes,timer,api}=await dashboard();
  api.interval=undefined;
  nodes['browser-action'].onclick(); await flush();
  assert.match(nodes['browser-result'].textContent,/5s interval/);
  api.interval=0;
  await timer(4971)();
  assert.equal(nodes['browser-result'].className,'warn');
  assert.equal(timer(0),undefined);
  api.browser=429;
  nodes['browser-action'].onclick(); await flush();
  assert.match(nodes['browser-result'].textContent,/Too many check-ins/);
  assert.equal(nodes['browser-action'].textContent,'Start browser test');
});

test('Browser timeouts stop check-ins and restored pages require a new opt-in',async()=>{
  const {nodes,timer,api,listeners,posts}=await dashboard();
  api.hangBrowser=true;
  nodes['browser-action'].onclick();
  timer(4200)(); await flush();
  assert.equal(nodes['browser-result'].className,'warn');
  assert.equal(timer(971),undefined);
  api.hangBrowser=false;
  nodes['browser-action'].onclick(); await flush();
  listeners.pagehide();
  assert.equal(nodes.receiver.children.length,1);
  listeners.pageshow({persisted:true}); await flush();
  assert.equal(nodes.receiver.children.length,3);
  assert.equal(timer(971),undefined);
  assert.equal(posts.length,2);
  assert.equal(nodes['browser-action'].textContent,'Start browser test');
});

test('Cancellation before the first reply never invents an offline deadline',async()=>{
  const {nodes,timer,api,listeners,posts,document,reads}=await dashboard();
  api.hangBrowser=true;
  nodes['browser-action'].onclick();
  nodes['browser-action'].onclick();
  await flush();
  assert.ok(posts[0].signal.aborted);
  assert.match(nodes['browser-result'].textContent,/Stopped before the first reply/);
  assert.ok(timer(250));
  document.hidden=true; listeners.visibilitychange();
  assert.equal(timer(250),undefined);
  assert.equal(reads.length,1);
});

for (const endpoint of ['browser','status']) test(endpoint+' session expiry clears polling and returns to login',async()=>{
  const {nodes,timer,api,redirects}=await dashboard();
  nodes['browser-action'].onclick(); await flush();
  api[endpoint]=401;
  await timer(endpoint==='browser'?971:30000)();
  assert.deepEqual(redirects,['/login']);
  assert.equal(nodes.readings.hidden,true);
  assert.equal(timer(971),undefined);
  assert.equal(timer(30000),undefined);
});
