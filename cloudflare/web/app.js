'use strict';
(() => {
  const steps = {1:10, 24:240, 168:1800};
  const finite = Number.isFinite;
  const mean = a => a.length ? a.reduce((s, x) => s + x, 0) / a.length : null;
  const sum = (rows, k) => rows.reduce((s, r) => s + r[k], 0);
  const ms = x => finite(x) ? Number(x.toFixed(1)) + ' ms' : '—';
  const pct = x => !finite(x) ? '—' : x > 99.99 && x < 100 ? '>99.99%' :
    x > 0 && x < .01 ? '<0.01%' : Number(x.toFixed(2)) + '%';
  function duration(n) {
    if (n < 60) return n + 's';
    if (n < 3600) return Math.floor(n/60)+'m '+n%60+'s';
    return Math.floor(n/3600)+'h '+ Math.floor(n%3600/60)+'m';
  }
  function link(r, now) {
    if (r.awaiting) return ['Checking', 'neutral'];
    if (!r.online || now-r.last >= 30) return ['Offline', 'bad'];
    return now-r.last >= 15 ? ['Delayed', 'warn'] : ['Online','good'];
  }
  function totals(rows) {
    const monitored = sum(rows, 'monitored_s'), down = sum(rows,'down_s'), unknown = sum(rows,'unknown_s');
    return {
      online:rows.filter(r => r.online).length,
      rtt:mean(rows.filter(r => r.online && finite(r.rtt_ms)).map(r => r.rtt_ms)),
      monitored, down, unknown, uptime: unknown || !monitored ? null : 100*(monitored-down)/monitored
    };
  }
  function series(rows) {
    // Each reporting receiver gets one vote per interval. Never interpolate missing samples.
    const bins = new Map();
    for (const r of rows) {
      for (const [t, rtt, up] of r.series) {
        if (!bins.has(t)) bins.set(t, {lat:[], uptime:[], unknown:false});
        const bin = bins.get(t);
        if (finite(rtt)) bin.lat.push(rtt);
        if (finite(up)) bin.uptime.push(up);
        else bin.unknown = true;
      }
    }
    return [...bins.entries()].sort(([a],[b]) => a-b)
      .map(([t,b]) => [t,mean(b.lat),b.unknown ? null : mean(b.uptime)]);
  }
  function usable(doc, hours, demo, now) {
    return !!doc && doc.preview === demo && doc.hours === hours &&
      Number.isInteger(doc.generated) && Math.abs(doc.generated-now) < 30 &&
      Array.isArray(doc.monitor_gaps) && Array.isArray(doc.receivers) &&
      doc.receivers.every(r => typeof r.name==='string' && Number.isInteger(r.last) &&
        typeof r.online === 'boolean' && Array.isArray(r.series) && Array.isArray(r.outages));
  }
  if (typeof document === 'undefined') {
    if (typeof module !== 'undefined') module.exports = {link,totals,series,usable,pct};
    return;
  }
  const get = id => document.getElementById(id);
  const el = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent=text;
    if (cls) node.className=cls;
    return node;
  };
  const shortTime = new Intl.DateTimeFormat(undefined,{hour:'numeric',minute:'2-digit'});
  const dateTime = new Intl.DateTimeFormat(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',second:'2-digit'});
  const stamp = t => dateTime.format(t*1000);
  const now = () => Math.floor(Date.now()/1000);
  const demo = location.pathname==='/demo';
  if (demo) {
    get('switch').textContent = 'Exit demo';
    get('switch').href = '/';
    get('title').textContent = 'Receiver health demo';
    get('demo-note').hidden = false;
    document.title='Demo · '+document.title;
  }
  get('zone').textContent = dateTime.resolvedOptions().timeZone || 'Local time';
  let hours = 24, selected='', data, points=[], fixed=null, pending, currentRoster='';
  const picker = get('receiver'), slider = get('bucket');
  function message(text, badge, tone='neutral') {
    if (!data) get('stamp').textContent='';
    get('connection').textContent = badge;
    get('connection').className = 'badge '+tone;
    get('notice').textContent = text;
    get('notice').hidden = !text;
    get('readings').hidden = !!text;
  }
  function card(label,value,sub,tone) {
    const box=el('div',null,'metric');
    box.append(el('span',label),el('strong',value,tone),el('small',sub));
    return box;
  }
  function table(id, labels, rows) {
    const parent=get(id), table=el('table'), tr=el('tr');
    for (const label of labels) {
      const th=el('th',label);
      th.scope='col';
      tr.append(th);
    }
    table.createTHead().append(tr);
    const body=table.createTBody();
    for (const values of rows) {
      const row=body.insertRow();
      values.forEach((value,i) => {
        const cell=row.insertCell();
        cell.dataset.label=labels[i];
        cell.append(value);
      });
    }
    const focused=parent.contains(document.activeElement) ? document.activeElement.textContent : null;
    parent.replaceChildren(table);
    if (focused) [...parent.querySelectorAll('button')].find(b => b.textContent===focused)?.focus({preventScroll:true});
  }
  function select(name) {
    selected=name;
    picker.value=name;
    fixed=null;
    if (data) render();
  }
  function tables(rows) {
    const t=data.generated;
    get('reset').hidden=!selected;
    table('receivers',['Receiver','Link','Last seen','Round trip','Decoder','Aircraft','Uptime'],rows.map(r => {
      const name=el('button',r.name,'name');
      name.onclick=() => { select(r.name); picker.focus(); };
      const [state,cls]=link(r,t);
      return [name,el('span',state,'badge '+cls),duration(Math.max(0,t-r.last))+' ago',ms(r.rtt_ms),
        r.healthy==null?'—':r.healthy?'Fresh':el('span','Stale','warn'),String(r.aircraft ?? '—'),
        r.unknown_s ? 'Unknown' : pct(r.uptime)];
    }));
    const events=data.monitor_gaps.map(([start,end]) => [start,end,'Monitor gap','Cloud monitor']);
    for (const r of rows) for (const [a,b] of r.outages) events.push([a,b,'Offline',r.name]);
    events.sort((a,b) => b[0]-a[0]);
    if (events.length) {
      table('events',['Event','Source','Start','End','Duration'],events.slice(0,60).map(([a,b,type,name]) =>
        [el('span',type,type==='Offline'?'bad':'warn'),name,stamp(a),b==null?'Ongoing':stamp(b),duration((b??t)-a)]));
      if (events.length>60) get('events').append(el('p','Showing the 60 most recent events.'));
    } else get('events').replaceChildren(el('p','No outages or gaps recorded in this period.'));
  }
  function vector(tag, attrs, text) {
    const v=document.createElementNS('http://www.w3.org/2000/svg',tag);
    for(const [key,val] of Object.entries(attrs)) v.setAttribute(key,String(val));
    if(text!=null) v.textContent=text;
    return v;
  }
  function chart(id,k) {
    const parent=get(id), w=parent.clientWidth, h=parent.clientHeight;
    if (!w || !h) return;
    const values=points.map(p=>p[k]).filter(finite);
    if (!values.length) {
      parent.textContent=k===1?'No round-trip samples yet':'No measured uptime in this period';
      return;
    }
    const max=k===2?100: Math.max(10,Math.ceil(Math.max(...values)/10)*10);
    const left=46, right=w-9, bottom=h-26;
    const x=i=>points.length===1 ? right : left+(right-left)*i/(points.length-1);
    const y=n=>bottom-(bottom-12)*n/max;
    const unit=k===1?' ms':'%';
    const a=vector('svg',{viewBox:'0 0 '+w+' '+h,role:'img',
      'aria-label':(k===1?'Round trip':'Uptime')+' from '+Math.min(...values)+unit+' to '+Math.max(...values)+unit+'. Use the time slider for details.'});
    for (const n of [0,max/2,max]) {
      a.append(vector('path',{class:'grid',d:'M'+left+' '+y(n)+'H'+right}),
        vector('text',{x:left-7,y:y(n)+4,'text-anchor':'end'},n+(k===2?'%':'')));
    }
    for (const i of new Set([0,points.length-1])) {
      const ts=points[i][0]*1000;
      const tick=points.at(-1)[0]-points[0][0]>=86400? new Date(ts).toLocaleDateString(undefined,{month:'short',day:'numeric'}) : shortTime.format(ts);
      a.append(vector('text',{x:x(i),y:h-4,'text-anchor':x(i)===right?'end':'start'},tick));
    }
    let d='', draw=false;
    points.forEach((p,i)=>{
      if (!finite(p[k])) {draw=false;return;}
      d+=(draw?'L':'M')+x(i).toFixed(1)+' '+y(p[k]).toFixed(1)+'h0';
      draw=true;
    });
    a.append(vector('path',{class:'trend',d}),vector('path',{class:'marker',d:'M'+x(+slider.value)+' 7V'+bottom}));
    parent.replaceChildren(a);
  }
  function inspect() {
    const point=points[+slider.value];
    if (!point) return;
    const [time,rtt,up]=point;
    get('bucket-label').textContent=stamp(time);
    get('rtt-value').textContent=ms(rtt);
    get('up-value').textContent=pct(up);
    slider.setAttribute('aria-valuetext',stamp(time)+', round trip '+ms(rtt)+', uptime '+pct(up));
    get('latest').disabled=fixed==null;
    chart('latency',1);
    chart('uptime',2);
  }
  function render() {
    const names=data.receivers.map(r=>r.name);
    if (currentRoster!==JSON.stringify(names)) {
      currentRoster=JSON.stringify(names);
      picker.replaceChildren(new Option('All receivers',''), ...names.map(name=>new Option(name,name)));
      if (!names.includes(selected)) selected='';
      picker.value=selected;
    }
    get('stamp').textContent='Updated '+new Date(data.generated*1000).toLocaleTimeString();
    message(names.length?'':'No receiver has checked in yet.', demo?'Simulated':'Connected',demo?'warn':'good');
    if (!names.length) return;
    const rows=data.receivers.filter(r=>!selected||selected===r.name);
    const stats=totals(rows);
    const [state,tone]=link(rows[0],data.generated);
    const gaps=data.monitor_gap_s ?? data.monitor_gaps.reduce((s,[a,b])=>s+((b??data.generated)-a),0);
    const scope=hours===168?'7 days':hours===24?'24 hours':'1 hour';
    get('summary').replaceChildren(
      selected?card('Receiver link',state,'Last seen '+duration(Math.max(0,data.generated-rows[0].last))+' ago',tone):
        card('Online',stats.online+' / '+rows.length,'Receivers in contact'),
      card('Round trip',ms(stats.rtt),selected?'Latest response':'Online mean'),
      card('Uptime',stats.unknown?'Unknown':pct(stats.uptime),duration(stats.down)+' offline'+(selected?'':' in total')),
      card('Monitor gaps',duration(gaps),'Past '+scope,gaps?'warn':''));
    tables(rows);
    points=series(rows);
    const step=data.bucket_s||steps[hours];
    get('interval').textContent=duration(step).replace(/m 0s$/,'m')+' intervals · '+(selected||'All receivers');
    slider.max=String(Math.max(0,points.length-1));
    const index=points.findIndex(p=>p[0]===fixed);
    if (index<0) fixed=null;
    slider.value=index<0?slider.max:String(index);
    slider.disabled=points.length<=1;
    if (points.length) inspect();
  }
  // Browser traffic is voluntary, confined to the live monitor and never resumed automatically.
  const action=get('browser-action'), feedback=get('browser-result');
  let test=null, poll, leaving=false;
  function stopTest(reason,failed=false) {
    if (!test) return;
    clearInterval(test.timer);
    test.request?.abort();
    test=null;
    action.textContent='Start browser test';
    action.className='';
    feedback.textContent=reason;
    feedback.className=failed?'warn':'neutral';
  }
  function pausePolling() {
    clearTimeout(poll);
    pending?.abort();
    pending=null;
  }
  function leave() {
    leaving=true;
    pausePolling();
    stopTest('Browser test stopped.');
    action.disabled=true;
    data=null;
    selected=currentRoster='';
    picker.replaceChildren(new Option('All receivers',''));
    message('Checking session…','Checking');
  }
  function signIn() {
    leave();
    location.replace('/login');
  }
  async function heartbeat(session) {
    if (test!==session || session.request) return;
    const request=session.request=new AbortController();
    const timer=setTimeout(()=>request.abort(),4200);
    try {
      const start=performance.now();
      const res=await fetch('/api/browser',{method:'POST',cache:'no-store',
        headers:{'Content-Type':'application/json','X-ADSB-Check':'browser'},
        body:JSON.stringify({rtt_ms:session.previous}),signal:request.signal});
      if (test!==session) return;
      if (res.status===401) return signIn();
      if (res.status===429) return stopTest('Too many check-ins. Close other test tabs and retry later.',true);
      if (!res.ok || (await res.json()).ok!==true) throw Error();
      if (test!==session) return;
      const elapsed=Math.round(performance.now()-start);
      if (elapsed>60000) throw Error();
      const first=session.previous==null;
      session.previous=elapsed;
      feedback.textContent='Running · '+ms(elapsed)+' round trip';
      feedback.className='good';
      if (first && !pending) refresh();
    } catch {
      if (test===session) stopTest('Test stopped. Check your link and try again.',true);
    } finally {
      clearTimeout(timer);
      session.request=null;
    }
  }
  if (!demo) {
    get('browser-test').hidden=false;
    action.onclick=()=>{
      if (test) {
        stopTest('Stopped. Browser-test will appear offline after 30 seconds without a check-in.');
        return;
      }
      if (!data || data.preview!==false || Math.abs(now()-data.generated)>=30) {
        action.disabled=true;
        refresh();
        return;
      }
      action.textContent='Stop browser test';
      action.className='running';
      feedback.textContent='Starting…';
      feedback.className='neutral';
      const session=test={previous:null};
      session.timer=setInterval(()=>heartbeat(session),5000);
      heartbeat(session);
    };
  }
  async function refresh() {
    if (leaving || document.hidden) return;
    pausePolling();
    const request=pending=new AbortController();
    const timeout=setTimeout(()=>request.abort(),9000);
    try {
      const result=await fetch((demo?'/api/demo':'/api/status')+'?hours='+hours,{cache:'no-store',signal:request.signal});
      if (request!==pending) return;
      if (result.status===401) return signIn();
      if (!result.ok) throw Error();
      const doc=await result.json();
      if (request!==pending) return;
      if (!usable(doc,hours,demo,now())) throw Error();
      data=doc;
      render();
      action.disabled=demo;
    } catch {
      if (request!==pending) return;
      data=null;
      action.disabled=true;
      stopTest('Browser test stopped. Monitor unavailable.',true);
      message('Fresh data unavailable. Retrying in 15 seconds.','Unavailable','warn');
    } finally {
      clearTimeout(timeout);
      if (pending===request) {
        pending=null;
        if (!document.hidden && !leaving) poll=setTimeout(refresh,15000);
      }
    }
  }
  for (const button of get('period').querySelectorAll('button')) button.onclick=()=>{
    if (hours===+button.dataset.hours) return;
    hours=+button.dataset.hours;
    fixed=data=null;
    for (const b of get('period').querySelectorAll('button')) b.setAttribute('aria-pressed',String(button===b));
    message('Loading history…','Checking');
    refresh();
  };
  slider.oninput=()=>{fixed=points[+slider.value][0];inspect();};
  get('latest').onclick=()=>{fixed=null;slider.value=slider.max;inspect();};
  picker.onchange=()=>select(picker.value);
  get('reset').onclick=()=>select('');
  get('refresh').onclick=refresh;
  get('logout').onsubmit=leave;
  window.addEventListener('pagehide',leave);
  window.addEventListener('pageshow',event=>{
    // A history navigation may restore this tab after another tab signed out.
    if (event.persisted) {
      leaving=false;
      refresh();
    }
  });
  window.addEventListener('resize',()=>{if(data) inspect();});
  document.addEventListener('visibilitychange',()=>{
    if (document.hidden) return pausePolling();
    if(data && Math.abs(data.generated-now())>=30) { data=null; message('Refreshing…','Checking'); }
    refresh();
  });
  refresh();
})();
