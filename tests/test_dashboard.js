'use strict';
const assert=require('node:assert/strict');
class Node {
  constructor(name) {
    this.tagName=name.toUpperCase();
    this.dataset={};this.value="";this.style={setProperty(k,v){this[k]=v}};this.classList={add(){},toggle(){}};
    this.className='';this.children=[];this.text='';this.attributes={};
  }
  get firstChild(){return this.children[0]}
  setCustomValidity(text){this.validity=text}
  prepend(...kids){this.children.unshift(...kids)}
  add(option){if(!this.children.length)this.value=option.value;this.append(option)}
  querySelectorAll(s){
    return this.children.filter(c=>c instanceof Node).flatMap(c=>[
      ...(s==='[data-focus]'&&c.dataset.focus ? [c]:[]),...c.querySelectorAll(s)]);
  }
  set innerHTML(s) {
    this.children=[];
    for(const m of s.matchAll(/<([a-z]+) class="([^"]+)"/g)){
      const el=new Node(m[1]);el.className=m[2];this.append(el);
    }
  }
  set textContent(s){this.children=[];this.text=String(s)}
  get textContent(){return this.text+this.children.map(c=>typeof c==='string'?c:c.textContent).join('')}
  contains(obj){return obj===this || this.children.some(e=>e?.contains?.(obj))}
  getBoundingClientRect(){return {top:0}}
  focus(){document.activeElement=this}
  append(...children){this.children.push(...children)}
  replaceChildren(...children){this.children=children}
  addEventListener(event,fn){this['on'+event]=fn}
  click(){this.focus();this.onclick()}
  setAttribute(k,v){this.attributes[k]=v}
  getAttribute(k){return this.attributes[k]}
  querySelector(s){
    const parts=s.split('.');
    for(const c of this.children){
      if(!(c instanceof Node))continue;
      if(s==='[aria-pressed=true]'&&c.attributes['aria-pressed']==='true')return c;
      if(s==='[data-id="'+c.dataset.id+'"]'||s==='[data-date="'+c.dataset.date+'"]')return c;
      if((!parts[0]||parts[0].toUpperCase()===c.tagName)&&(!parts[1]||c.className.split(' ').includes(parts[1])))return c;
      const inside=c.querySelector(s);if(inside)return inside;
    }
    return null;
  }
}
let key,store='bad json',blocked=false,confirm=true,last,listener,root;
global.Option=class extends Node{
  constructor(text,value){super('option');this.textContent=text;this.value=value;}
};
global.CustomEvent=class{constructor(type){this.type=type}};
global.window={dispatchEvent(){}, addEventListener:(k,f)=>{if(k==='storage')listener=f},confirm:()=>confirm};
global.document={createTextNode:text=>text,activeElement:null,createElement:t=>new Node(t),createElementNS:(_,t)=>new Node(t)};
global.localStorage={getItem(){return store},setItem(k,v){key=k;if(blocked)throw Error();store=v}};
global.AdsbStation={tz:'Pacific/Auckland',simulated:true};
require('../source/dashboard/web/records.js');
const {mount,update}=window.SkyRecords;
const attach=()=>{root=new Node('section');mount(root,{play:(...args)=>last=args})};
const part=n=>root.querySelector('.sr-'+n),card=i=>part('extremes').children[i];
const choice=i=>part('options').children[i],row=i=>part('entries').children[i],toggle=i=>row(i).querySelector('.sr-toggle');
const ms=Date.UTC(2026,11,20,0,0,10);
const hit=(value,t=ms,hex='abc001',flight='FLY')=>({value,ms:t,hex,flight});
const fixture={
  records:{fastest:hit(1200),highest:hit(69900),lowest:hit(-950),closest:hit(0.3)},
  days:[{date:'2026-12-20',count:55,minutes:150}],
  airlines:[{code:'DAL',visits:15}],aircraft:[{hex:'a00123',visits:40,last:ms}],
  peaks:{minute:{ms,count:60}}
};
attach();update(fixture);
assert.match(card(3).textContent,/0.30/);card(3).click();assert.deepEqual(last,['abc001',ms]);
for(const n of [0,1,2])assert.match(card(n).textContent,/Awaiting track/);
assert.match(part('status').textContent,/Waiting/);
fixture.validation={version:1,ready:true,building:true,segments:12,skipped:0,bad_days:0,
  candidates:{highest:[hit(42000),hit(34000,ms,'bcde10')],lowest:[hit(750)],
    fastest:[hit(540),hit(525,ms-12000),hit(510,ms,'123456')]}};
update(fixture);assert.match(part('status').textContent,/Track checks active.*12 segments/);
assert.match(card(0).textContent,/540.0/);assert.match(card(1).textContent,/42,000/);assert.match(card(2).textContent,/750/);
assert.match(row(0).textContent,/2026-12-20 UTC/);assert.match(row(1).textContent,/2026-12-19 UTC/);
confirm=false;toggle(0).click();assert.match(card(0).textContent,/540.0/);
confirm=true;toggle(0).click();assert.match(card(0).textContent,/525.0/);assert.match(card(1).textContent,/42,000/);
assert.deepEqual(JSON.parse(store),['fastest|abc001|2026-12-20']);assert.match(key,/\.demo$/);
card(0).click();assert.deepEqual(last,['abc001',ms-12000]);row(0).querySelector('.sr-inspect').click();assert.deepEqual(last,['abc001',ms]);
choice(1).click();toggle(0).click();assert.match(card(1).textContent,/34,000/);
choice(2).click();toggle(0).click();assert.match(card(2).textContent,/All readings hidden/);assert.match(card(3).textContent,/0.30/);
attach();update(fixture);assert.match(card(0).textContent,/525.0/);assert.match(card(1).textContent,/34,000/);
toggle(0).click();assert.match(card(0).textContent,/540.0/);assert.match(card(1).textContent,/34,000/);
confirm=false;part('restore').click();assert.match(card(1).textContent,/34,000/);
confirm=true;part('restore').click();assert.match(card(1).textContent,/42,000/);assert.deepEqual(JSON.parse(store),[]);
blocked=true;toggle(0).click();assert.match(part('hint').textContent,/storage unavailable/);assert.match(card(0).textContent,/525.0/);
blocked=false;toggle(0).click();assert.equal(part('hint').textContent,'');store='["lowest|abc001|2026-12-20"]';listener({key:null});
assert.match(card(2).textContent,/All readings hidden/);
fixture.validation.building=false;update(fixture);assert.doesNotMatch(part('status').textContent,/Rechecking/);
fixture.validation.ready=false;update(fixture);assert.match(card(0).textContent,/Awaiting track/);
fixture.validation.ready=true;fixture.validation.candidates.fastest=[null,hit('bad'),hit(590,ms,'<script>')];update(fixture);
assert.match(card(0).textContent,/Awaiting track/);assert.match(part('peaks').textContent,/60 aircraft/);
console.log('PASS track status, stale/invalid records, playback, UTC rollover, local hide, next reading, restore, storage failure and sync');
// Spotting can be opened from a Playback selection before the first report.
const cache=new Map();
global.localStorage={getItem:k=>cache.get(k),setItem:(k,v)=>cache.set(k,v)};
require('../source/dashboard/web/cards.js');
const sample=window.SkyCards;
sample.watch('abc123');assert.ok(sample.has('ABC123'));
assert.equal(sample.watch('not an aircraft address'),false);
const collection=new Node('section');
sample.mount(collection,{play:(...a)=>last=a});
const find=k=>collection.querySelector('.sc-'+k);
assert.match(find('grid').textContent,/747-8/);
assert.match(find('grid').textContent,/V-22 Osprey/);
const demo={type:'B748',hex:'abc123',aircraft:1,visits:2,seconds:120,first:ms-1000,last:ms,flight:'TEST124',reg:'SIM-001'};
sample.update({types:[demo,{...demo,type:'B738',aircraft:4}],aircraft:[demo]});
assert.match(find('grid').textContent,/720 XP/);
find('play').click();assert.deepEqual(last,['abc123',ms]);
find('modes').children[1].click();
assert.equal(find('grid').children.length,1);
assert.match(find('grid').textContent,/747-8/);
find('watchbtn').click();
find('modes').children[2].click();
assert.match(find('matches').textContent,/TEST124/);
assert.equal(find('watchcount').textContent,'2');
assert.match(find('tags').textContent,/B748/);
AdsbStation.simulated=false;
delete require.cache[require.resolve('../source/dashboard/web/cards.js')];
require('../source/dashboard/web/cards.js');
assert.ok(!window.SkyCards.has('abc123'));
window.SkyCards.watch('bca987');
assert.ok(!sample.has('bca987'));
console.log('PASS collection, rare types, watchlist, replay and simulated/live isolation');

// Real receiver reports and a valid delay before hardware data becomes available.
require('../source/dashboard/web/health.js');
const panel={daily:new Node('section'),gains:new Node('section'),feeders:new Node('section')};
const d='2026-12-20';
window.SkyHealth.mount(panel);
window.SkyHealth.update({ts:ms/1000,today:d,daily:{[d]:{minutes:40,expected:1440,peak_aircraft:42}},
  gains:{steps:[{gain:36.4,minutes:30},{gain:38.6,minutes:35}],pairs:[{a:36.4,b:38.6,minutes:32,hours:2,left:[100],right:[114]}]},
  feeders:{1:[{name:'Test receiver',up:90,down:30,losses:1,longest:30,current:1,bins:[[30,90]]}]}});
assert.match(panel.daily.textContent,/40 \/ 1,440/);
assert.match(panel.gains.textContent,/\+14%/);
assert.match(panel.feeders.textContent,/75\.00%/);
console.log('PASS receiver history, comparable gains and feeder uptime');

// Exercise heat aggregation independently of graphics drivers and map downloads.
const heatNodes=new Map();
function control(key){
  if(!heatNodes.has(key))heatNodes.set(key,new Node('div'));
  return heatNodes.get(key);
}
for(const key of ['numbers','nav'])control(key).append(new Node('b'),new Node('b'),new Node('b'));
const heatCanvas=control('map canvas');
const graphics={
  createImageData:(w,h)=>({data:new Uint8ClampedArray(4*w*h)}), putImageData(){}
};
heatCanvas.getContext=()=>graphics;
const create=document.createElement;
document.createElement=t=>t==='canvas'?{getContext:()=>graphics}:create(t);
global.requestAnimationFrame=()=>1;
global.ResizeObserver=class{observe(){}};
global.fetch=async()=>({ok:false});
require('../source/dashboard/web/heat.js');
window.SkyHeat.mount({querySelector:s=>control(s.slice(4))});
window.SkyHeat.update({size:4,rows:[[0,0,0,3,4,7],[0,0,4,5,24,47],[2,-3,4,1,2,5]]});
assert.equal(control('total').textContent,'30 direct samples · 2 cells');
control('filters').children[1].click();
assert.equal(control('total').textContent,'4 direct samples · 1 cell');
control('time').children[0].click();
assert.equal(control('total').textContent,'3 direct samples · 1 cell');
control('peak').click();
assert.match(control('inspect span').textContent,/3 samples · 2.8 NM · 135°/);
control('filters').children[6].click();
assert.ok(control('peak').disabled);
assert.equal(control('total').textContent,'0 direct samples · 0 cells');
console.log('PASS heatmap aggregation, altitude, date, peak and empty bands');

// A compact report keeps browsing optional. Verify ranks and Playback past row 20.
async function checkRankings() {
  const rows=Array.from({length:87},(_,i)=>[
    (0xaa0000+i).toString(16),'B748','N'+i,'TST'+i,ms,ms+i,i+1,30,1,'[]'
  ]);
  const ranked={...fixture,ranking:{version:1,revision:ms,aircraft:87},
    aircraft:rows.slice(-5).reverse().map(r=>({hex:r[0],last:r[5],visits:r[6]})),
    airlines:Array.from({length:26},(_,i)=>({code:i===25?'UAL':'XX'+String.fromCharCode(65+i),visits:26-i}))};
  const aircraft=part('aircraft'), airlines=part('airlines');
  const list=panel=>panel.querySelector('ol').children;
  const search=(panel,q)=>{
    const field=panel.querySelector('.sr-rank-search');
    field.value=q;
    field.oninput();
  };
  let requests=0;
  global.fetch=async(url,options)=>{
    assert.equal(url,'./spotter-data/cards.json');
    assert.equal(options.mode,'same-origin');
    return {ok:++requests>1,json:async()=>({now:ms,rows:rows.slice()})};
  };
  update(ranked);
  assert.equal(list(aircraft).length,5);
  airlines.querySelector('.sr-more').click();
  assert.equal(list(airlines).length,25);
  search(airlines,'united');
  assert.equal(list(airlines)[0].value,26);
  assert.equal(requests,0);
  aircraft.querySelector('.sr-more').click();
  await new Promise(resolve=>setImmediate(resolve));
  const notice=aircraft.querySelector('.sr-rank-notice');
  assert.match(notice.textContent,/Retry/);
  notice.querySelector('button').click();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(list(aircraft).length,25);
  const jump=aircraft.querySelector('.sr-rank-jump');
  jump.valueAsNumber=4;
  jump.onchange();
  assert.equal(list(aircraft).length,12);
  assert.equal(list(aircraft)[0].value,76);
  search(aircraft,'tst0');
  assert.equal(list(aircraft).length,1);
  assert.equal(list(aircraft)[0].value,87);
  list(aircraft)[0].querySelector('button').click();
  assert.deepEqual(last,['aa0000',ms]);
  search(aircraft,'');
  const size=aircraft.querySelector('.sr-rank-size');
  size.value='100';
  size.onchange();
  assert.equal(list(aircraft).length,87);
  update({...ranked,ranking:{...ranked.ranking,revision:ms+1}});
  assert.match(notice.textContent,/Newer data/);
  assert.equal(requests,2);
  aircraft.querySelector('.sr-return').click();
  assert.equal(list(aircraft).length,5);
  console.log('PASS all indexed rankings, search, paging, retry, manual refresh and Playback');
}
checkRankings().catch(err=>{console.error(err);process.exitCode=1;});

// Exercise the actual local poll, Overview link, Trends controls and SVG chart
// together. Keep this fixture separate from the other tests' globals.
async function checkReceiverMeasurements() {
  const vm = require('node:vm'), fs = require('node:fs');
  const elements = new Map();
  class Element extends Node {
    constructor(tag) {
      super(tag);
      this.handlers={};
      this.clientWidth=720;
    }
    append(...children) {
      for(const c of children) if(c instanceof Element)c.parentElement=this;
      super.append(...children);
    }
    after(child) { elements.set(child.id,child); }
    before() {}
    removeAttribute(k) { delete this.attributes[k]; }
    addEventListener(key,f) { (this.handlers[key]??=[]).push(f); }
    dispatchEvent(e) { for(const f of this.handlers[e.type]||[])f(e); }
    click() {
      const e={type:'click',button:0,target:this};
      this.dispatchEvent(e);
      this.parentElement?.dispatchEvent(e);
    }
    closest() { return this; }
    get flat() { return [this,...this.children.flatMap(c=>c.flat||[])]; }
    querySelectorAll(s) { return this.flat.slice(1).filter(c=>c.tagName===s.toUpperCase()); }
    querySelector(s) {
      if(s.includes('data-hours'))return this.children.find(c=>s.includes(c.dataset.hours));
      return super.querySelector(s);
    }
  }
  function get(id) {
    if(!elements.has(id))elements.set(id,new Element('div'));
    return elements.get(id);
  }
  for(const h of [1,24,168]) {
    const b=new Element('button');b.dataset.hours=String(h);get('window').append(b);
  }
  get('feedbadge').lastElementChild=new Element('span');
  get('feedbadge').parentElement=new Element('header');
  get('metric').value='msg_s';
  const doc=Object.assign(new Element('document'),{
    body:new Element('body'),documentElement:{hasAttribute:()=>false},
    createElement:tag=>new Element(tag),createElementNS:(_,tag)=>new Element(tag),
    getElementById:id=>id==='cm-picker'?null:get(id),createTextNode:text=>text
  });
  const location=new URL('https://station.invalid/dashboard/#overview');
  const win=Object.assign(new Element('window'),{location,StationReplay:{close(){}},StationAircraftEvents:{close(){}}});
  const own='abcdef123456', peer='abcdef654321';
  let now=1800000322, response;
  const context=vm.createContext({
    window:win,document:doc,location,console,performance,URL,URLSearchParams,AbortSignal,
    AdsbStation:{tz:'UTC'},Date:class extends Date {static now(){return now*1000;}},
    Option:global.Option,ResizeObserver:global.ResizeObserver,setInterval(){},
    CustomEvent:class {constructor(type,{detail}){this.type=type;this.detail=detail;}},
    fetch:url=>url==='community.json'?Promise.resolve({ok:true,json:async()=>response}):new Promise(()=>{})
  });
  function load(name) {
    const file=require.resolve('../source/dashboard/web/'+name+'.js');
    vm.runInContext(fs.readFileSync(file,'utf8'),context,{filename:file});
  }
  function documentForReceiver() {
    const station={id:own,name:'Receiver',since:now-90000,last:now,online:true,missed:0,
      uptime1:100,uptime24:99.91,uptime7:null,unknown1:0,unknown24:0,unknown7:17,down1:0,down24:79,down7:79};
    // Two receivers intentionally share a label. Never take the first one.
    const receivers=[{...station,id:peer,uptime24:3},station];
    const windows={};
    for(const [h,step,total] of [[1,10,100],[24,240,200],[168,1800,300]]) {
      windows[h]={step,start:Math.floor(now/step)*step-4*step,
        bins:[[0,1],[200,2],[0,0],[100,5],[total,2]]};
    }
    return {version:1,generated:now,state:'live',self:own,receivers,
      cloud:{generated:now,receivers,monitor:{gaps:[]}},localTrend:{id:own,generated:now,windows}};
  }
  const flush=()=>new Promise(resolve=>setImmediate(resolve));
  async function refresh(update,advance=5) {
    now+=advance;
    response={...documentForReceiver(),...update};
    get('refresh').click();
    await flush();
  }
  response=documentForReceiver();
  load('plots');load('app');load('community');
  await flush();
  const summary=get('receiver-uptime');
  const values=()=>summary.querySelectorAll('strong').map(c=>c.textContent);
  assert.deepEqual(values(),['100.00%','99.91%','Unknown','50.0 ms']);
  assert.ok(!summary.hidden);
  summary.querySelector('.su-link').click();
  location.hash='#trends';
  win.dispatchEvent({type:'hashchange'});
  assert.equal(get('metric').value,'receiver_rtt');
  assert.equal(get('metric-title').textContent,'Average round trip');
  assert.ok(get('metric').querySelectorAll('option').some(o=>o.value==='receiver_rtt'));
  for(const [i,expected] of ['40.0 ms','50.0 ms','60.0 ms'].entries()) {
    get('window').children[i].click();
    const stats=get('trend-stats').querySelectorAll('strong').map(c=>c.textContent);
    assert.deepEqual(stats,[expected,'0.0 ms',i===2?'150.0 ms':'100.0 ms','10']);
    const svg=get('trend-plot').firstChild;
    assert.equal(svg.querySelectorAll('path').filter(k=>k.attributes.stroke).length,2);
    for(let n=0;n<2;n++)svg.dispatchEvent({type:'keydown',key:'ArrowLeft',preventDefault(){}});
    assert.match(get('trend-plot').textContent,/No measurement/);
  }
  // A receiver change can race with a monitor snapshot generated in the same second.
  const replacement=documentForReceiver().localTrend;
  replacement.id=peer;
  replacement.windows[168].bins[4]=[150,2];
  await refresh({self:peer,localTrend:replacement},0);
  assert.equal(values()[1],'3.00%');
  assert.match(get('trend-stats').textContent,/45\.0 ms/);
  await refresh({cloud:{...response.cloud,receivers:[response.cloud.receivers[0]]}});
  assert.doesNotMatch(summary.textContent,/\d+\.\d+%/);
  assert.equal(values().at(-1),'50.0 ms');
  await refresh({localTrend:{...response.localTrend,id:peer}});
  assert.equal(values()[1],'99.91%');
  assert.doesNotMatch(values().at(-1),/\d+.*ms/);
  assert.doesNotMatch(get('trend-stats').textContent,/60\.0 ms/);
  await refresh({state:'unavailable',cloud:null,receivers:[]});
  assert.doesNotMatch(summary.textContent,/\d+\.\d+%/);
  assert.equal(values().at(-1),'50.0 ms');
  await refresh({cloud:{...documentForReceiver().cloud,generated:now-121}});
  assert.doesNotMatch(summary.textContent,/\d+\.\d+%/);
  await refresh({state:'test'});
  assert.match(summary.textContent,/Simulated/i);
  assert.match(get('trend-group').textContent,/Simulated/i);
  await refresh({state:'live'},0);
  assert.doesNotMatch(get('trend-group').textContent,/Simulated/i);
  await refresh({state:'off',self:null,receivers:[],cloud:null,localTrend:null});
  assert.ok(summary.hidden);
  assert.equal(get('metric').value,'msg_s');
  assert.equal(get('metric-title').textContent,'Message rate');
  assert.ok(!get('metric').querySelectorAll('option').some(o=>o.value==='receiver_rtt'));
  console.log('PASS local uptime, receiver isolation, weighted RTT, three plot ranges, gaps and opt-out');
}
checkReceiverMeasurements().catch(err=>{console.error(err);process.exitCode=1;});
