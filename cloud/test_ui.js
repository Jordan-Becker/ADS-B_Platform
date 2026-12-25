'use strict';
// Run with node cloud/test_ui.js. All responses are in memory.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {link, totals, series, usable, pct} = require('./web/app.js');
const now = Math.floor(Date.now()/1000);
const a = {name:'North', online:true, last:now, monitored_s:90, down_s:5, unknown_s:10,
  healthy:true, aircraft:18, rtt_ms:22, uptime:null, outages:[[now-40,now-35]],
  series:[[now-30,25,50],[now-20,null,null],[now-10,22,100]]};
const b = {name:'West', online:false, last:now-41, monitored_s:30, down_s:11, unknown_s:0,
  healthy:null, aircraft:null, rtt_ms:null, uptime:63.33, outages:[[now-11,null]],
  series:[[now-20,31,100],[now-10,null,0]]};
const response = {generated:now, preview:false, hours:24, receivers:[a,b], monitor_gaps:[[now-30,now-20]]};
assert.equal(usable(response,24,true,now),false);
assert.equal(usable(response,1,false,now),false);
assert.equal(usable(response,24,false,now+30),false);
assert.equal(usable(response,24,false,now),true);
assert.deepEqual(series([a,b]),[[now-30,25,50],[now-20,31,null],[now-10,22,50]]);
assert.equal(totals([a,b]).uptime,null);
assert.equal(totals([a,b]).rtt,22);
assert.equal(totals([b]).rtt,null);
assert.equal(totals([{...a,unknown_s:0},b]).uptime,100*104/120);
assert.equal(link(a,now+15)[0],'Delayed');
assert.equal(link(a,now+30)[0],'Offline');
assert.equal(link({...b,awaiting:true},now)[0],'Checking');
assert.equal(pct(99.9999),'>99.99%');
assert.equal(pct(null),'—');

class Element {
  constructor(tag) {
    this.tag=tag; this.children=[]; this.dataset={}; this.clientWidth=350; this.clientHeight=150;
  }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children=nodes; }
  querySelectorAll() { return this.children; }
  setAttribute(k,v) { this[k]=v; }
  contains() {return false;}
  child() {const el=new Element(); this.append(el); return el;}
  createTHead() {return this.child();}
  createTBody() {return this.child();}
  insertRow() {return this.child();}
  insertCell() {return this.child();}
}
async function run(preview) {
  const nodes={};
  const html=fs.readFileSync(path.join(__dirname,'web/index.html'),'utf8');
  for (const [,id] of html.matchAll(/id="([^"]+)"/g)) nodes[id]=new Element(id);
  for (const [,hours] of html.matchAll(/data-hours="(\d+)"/g)) nodes.period.child().dataset.hours=hours;
  const document={getElementById:id=>nodes[id], createElement:t=>new Element(t), createElementNS:(_,t)=>new Element(t), addEventListener(){}};
  let body={...response,preview}, route, accepted=true;
  const timers=new Map(), sent=[];
  let fakeTime=0;
  nodes['browser-test'].hidden=true;
  const context={document,window:{addEventListener(){}},location:{pathname:preview?'/demo':'/'},
    setInterval:cb=>{timers.set(cb,cb);return cb;}, clearInterval:cb=>timers.delete(cb),
    setTimeout,clearTimeout,AbortController,Option:Element,performance:{now:()=>fakeTime+=29},
    fetch:async (url,options)=>{
      if(url==='/api/browser'){
        sent.push(options);
        return {ok:accepted,json:async()=>({ok:accepted})};
      }
      route=url;
      return {ok:true,json:async()=>body};
    }};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'web/app.js'),'utf8'),context);
  const [poll]=timers.keys();
  const flush=()=>new Promise(resolve=>setImmediate(resolve));
  await flush();
  assert.equal(route,preview?'/api/demo?hours=24':'/api/status?hours=24');
  assert.equal(nodes.readings.hidden,false);
  assert.equal(nodes.connection.textContent,preview?'Simulated':'Connected');
  assert.equal(nodes.switch.href,preview?'/':undefined);
  assert.equal(nodes.summary.children[0].children[1].textContent,'1 / 2');
  assert.equal(nodes.latency.children[0].tag,'svg');
  assert.equal(nodes.uptime.children[0].tag,'svg');
  assert.equal(sent.length,0);
  assert.equal(nodes['browser-test'].hidden,preview);
  const action=nodes['browser-action'];
  if (preview) assert.equal(action.onclick,undefined);
  else {
    action.onclick();await flush();
    assert.equal(action.textContent,'Stop browser test');
    assert.equal(sent[0].method,'POST');
    assert.equal(sent[0].headers['X-ADSB-Check'],'browser');
    assert.equal(sent[0].headers['Content-Type'],'application/json');
    assert.deepEqual(JSON.parse(sent[0].body),{rtt_ms:null});
    const beat=[...timers.keys()][1];
    await beat();
    assert.deepEqual(JSON.parse(sent[1].body),{rtt_ms:29});
    action.onclick();
    assert.equal(timers.size,1);
    await beat();
    assert.equal(sent.length,2);
    accepted=false;
    action.onclick();await flush();
    assert.equal(timers.size,1);
    assert.equal(action.textContent,'Start browser test');
    assert.equal(nodes['browser-result'].className,'warn');
  }
  nodes.receiver.value='West';nodes.receiver.onchange();
  assert.equal(nodes.summary.children[0].children[1].textContent,'Offline');
  nodes.reset.onclick();
  body={...body,hours:1};
  nodes.period.children[0].onclick();await flush();
  assert.ok(route.endsWith('hours=1'));
  body={...body,preview:!preview};
  await poll();
  assert.equal(nodes.readings.hidden,true);
  assert.equal(nodes.connection.textContent,'Unavailable');
  assert.equal(action.disabled,true);
  body={...body,preview,receivers:[]};
  await poll();
  assert.equal(nodes.notice.textContent,'No receiver has checked in yet');
}
Promise.all([run(false),run(true)]).then(()=>console.log('PASS - live and demo views, outages, unknown time, charts, browser-only check-ins and stale data.'));
