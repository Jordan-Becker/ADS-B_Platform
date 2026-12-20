/* Playback extension. Reads only the selected pass from existing compact recordings. */
'use strict';
(() => {
  const replay=window.StationReplay;
  const selection=document.getElementById('replay-selection');
  if (!replay?.trailContext || !selection || document.getElementById('trail-open')) return;
  const finite=Number.isFinite, clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
  const minute=60000, hour=60*minute, day=24*hour, stopGap=5*minute;
  const utcDay=ms=>new Date(ms).toISOString().slice(0,10);
  const number=new Intl.NumberFormat('en-US',{maximumFractionDigits:0});
  const open=document.createElement('button');
  open.id='trail-open'; open.type='button'; open.textContent='Full flight trail';
  open.setAttribute('aria-haspopup','dialog');
  open.hidden=true;
  selection.after(open);
  let active=null, redraw=0;
  function refreshButton() {
    if (redraw) return;
    redraw=requestAnimationFrame(()=>{
      redraw=0;
      open.hidden=!replay.trailContext();
    });
  }
  const watcher=new MutationObserver(refreshButton);
  for(const id of ['replay-selection','replay-detail','replay-state']) {
    const n=document.getElementById(id);
    if(n)watcher.observe(n,{childList:true,subtree:true,characterData:true});
  }
  refreshButton();

  const overlay=document.createElement('dialog');
  overlay.id='trail-dialog';
  overlay.setAttribute('aria-labelledby','trail-title');
  overlay.innerHTML=`
    <div class="tr-header">
      <div><span class="tr-kicker">Recorded flight trail</span><h2 id="trail-title"></h2></div>
      <button type="button" id="trail-close" autofocus>Close</button>
    </div>
    <div id="trail-status" role="status"></div>
    <div id="trail-results" hidden>
      <div class="tr-workspace">
        <div class="tr-map">
          <canvas id="trail-map" tabindex="0" aria-label="Recorded track. Drag to pan. Click a position to inspect it. Use arrow keys to pan, plus or minus to zoom, Home to fit the track."></canvas>
          <div class="tr-controls" role="group" aria-label="Map view">
            <button type="button" id="trail-in" aria-label="Zoom in">+</button>
            <button type="button" id="trail-out" aria-label="Zoom out">−</button>
            <button type="button" id="trail-fit">Fit</button>
          </div>
          <div class="tr-credit"></div>
        </div>
        <div class="tr-side">
          <div class="tr-when"><span id="trail-day"></span><b id="trail-time"></b></div>
          <div id="trail-position"></div>
          <div class="tr-graph">
            <div><span>Barometric altitude</span><b id="trail-alt"></b></div>
            <canvas id="trail-altplot" aria-label="Altitude over time"></canvas>
          </div>
          <div class="tr-graph">
            <div><span>Ground speed</span><b id="trail-speed"></b></div>
            <canvas id="trail-speedplot" aria-label="Ground speed over time"></canvas>
          </div>
          <button id="trail-seek" type="button">Open this frame in Playback</button>
        </div>
      </div>
      <div class="tr-range">
        <input id="trail-cursor" type="range" min="0" step="1" aria-label="Recorded sample">
        <div><button type="button" id="trail-first"></button><span id="trail-span"></span><button type="button" id="trail-last"></button></div>
      </div>
    </div>
    <div class="tr-end">
      <details><summary>How to read this trail</summary>
        <p>Select a map point or drag along a chart. The slider steps through saved frames. All times use the station clock.</p>
        <p>The map uses recorded positions. Green and orange mark the first and last available fixes. A break marks a gap in positions or a change of source. The charts can continue while an aircraft has no position.</p>
        <p>Playback follows one address in both directions until five minutes without a sighting, an archive boundary or the scan limit. Extend the search one hour at a time, up to six hours on each side. A temporary address may be reused. An observed pass can cover only part of a flight.</p>
      </details>
      <button type="button" id="trail-more" hidden>Extend search</button>
      <button type="button" id="trail-retry" hidden>Try again</button>
    </div>`;
  overlay.querySelector('.tr-credit').textContent=AdsbStation.mapCredit||'Station coordinate grid';
  document.body.append(overlay);
  const el=name=>overlay.querySelector('#trail-'+name);
  const write=(name,text)=>{el(name).textContent=text;};
  const map=el('map'), slider=el('cursor');
  function cleanup() {
    if (active) active.abort.abort();
    active=null;
  }
  function close() {cleanup();overlay.close();}
  el('close').onclick=close;
  overlay.addEventListener('cancel',cleanup);
  overlay.addEventListener('click',e=>{
    if(e.target!==overlay)return;
    const box=overlay.getBoundingClientRect();
    if(e.clientX<box.left||e.clientX>box.right||e.clientY<box.top||e.clientY>box.bottom)close();
  });
  window.addEventListener('hashchange',()=>{if(overlay.open)close();});
  function duration(ms) {
    const sec=Math.floor(ms/1000), min=Math.floor(sec/60);
    return [min>=60?Math.floor(min/60)+'h':'',min?min%60+'m':'',sec%60+'s'].filter(Boolean).join(' ');
  }

  function start(ctx) {
    cleanup();
    const format=opts=>new Intl.DateTimeFormat('en-US',{timeZone:ctx.zone,...opts});
    const s=active={
      ctx,abort:new AbortController(),read:new Map(),missing:new Set(),rows:new Map(),points:[],
      early:ctx.stamp,late:ctx.stamp,extend:[true,true],edge:[false,false],step:0,
      clock:format({hour:'numeric',minute:'2-digit',second:'2-digit',timeZoneName:'short'}),
      date:format({year:'numeric',month:'short',day:'numeric'}),
      gap:clamp((Number(ctx.cadence)||10)*1500,3000,25000),
      camera:{x:0,y:0,zoom:1},index:0
    };
    el('results').hidden=el('more').hidden=el('retry').hidden=true;
    overlay.scrollTop=0;
    write('title',ctx.hex.toUpperCase());
    if(!overlay.open)overlay.showModal();
    scan(s);
  }
  open.addEventListener('click',()=>{
    const ctx=replay.trailContext(true);
    if(ctx)start(ctx);
    else refreshButton();
  });
  el('retry').onclick=()=>{if(active)start(active.ctx);};
  el('more').onclick=()=>{if(active&&!active.busy)scan(active);};

  // Retain only this address. The existing replay reader bounds its own minute cache.
  async function read(s,seg) {
    if(s.read.has(seg.url))return s.read.get(seg.url);
    const {signal}=s.abort;
    const task=(async()=>{
      let frames;
      try { frames=await s.ctx.getChunk(seg,signal); }
      catch(e) {
        signal.throwIfAborted();
        s.missing.add(seg.url);
        return [];
      }
      signal.throwIfAborted();
      const result=[];
      for(const [t,rows] of frames) {
        if(!Number.isSafeInteger(t)||t<seg.start||t>seg.end)continue;
        const row=rows.find(r=>String(r[0])===s.ctx.hex);
        if(row)result.push([t,row]);
      }
      if(s.read.size%5===0)write('status','Reading recordings · '+s.read.size+' files');
      return result;
    })();
    s.read.set(seg.url,task);
    return task;
  }

  async function walk(s,catalog,sign,limit) {
    const n=sign<0?0:1;
    if(!s.extend[n])return;
    let cursor=sign<0?s.early:s.late;
    const bound=s.ctx.stamp+sign*limit;
    const list=sign<0?[...catalog].reverse():catalog;
    for(const seg of list) {
      if(sign<0?seg.start>=cursor:seg.end<=cursor)continue;
      const entry=sign<0?seg.end:seg.start;
      if((entry-cursor)*sign>stopGap) { s.extend[n]=false;break; }
      if((entry-bound)*sign>0)break;
      const found=await read(s,seg);
      s.abort.signal.throwIfAborted();
      for(const [t,row] of sign<0?[...found].reverse():found) {
        if((t-cursor)*sign<=0)continue;
        if((t-cursor)*sign>stopGap) { s.extend[n]=false;break; }
        s.rows.set(t,row);cursor=t;
      }
      if(!s.extend[n])break;
    }
    if(sign<0)s.early=cursor;else s.late=cursor;
    if(!s.extend[n])return;
    const end=sign<0?catalog[0].start:catalog.at(-1).end;
    if((bound-cursor)*sign>stopGap) {
      s.extend[n]=false;
      s.edge[n]=(end-cursor)*sign<stopGap;
    }
  }
  async function scan(s) {
    const {ctx}=s, {signal}=s.abort;
    s.busy=true;
    el('more').hidden=el('retry').hidden=true;
    write('status','Reading the selected pass…');
    try {
      // At most two archive reads in parallel. Expand only if a pass crosses an hour boundary.
      const limit=++s.step*hour;
      const from=ctx.stamp-limit,to=ctx.stamp+limit;
      const days=[...new Set([utcDay(from),utcDay(ctx.stamp),utcDay(to)])];
      const catalog=[];
      for(const date of days) {
        if(!ctx.days.includes(date))continue;
        try {
          const entries=await ctx.daySegments(date,signal);
          for(const seg of entries)if(seg.end>=from&&seg.start<=to)catalog.push(seg);
        } catch(e) {signal.throwIfAborted();s.missing.add(date);}
      }
      signal.throwIfAborted();
      catalog.sort((a,b)=>a.start-b.start);
      if(!s.rows.size) {
        const seed=catalog.find(seg=>seg.start<=ctx.stamp&&seg.end>=ctx.stamp);
        const pair=seed&&(await read(s,seed)).find(([t])=>t===ctx.stamp);
        if(!pair)throw Error('Selected frame unavailable.');
        s.rows.set(...pair);
      }
      if(!catalog.length)throw Error('Recording index unavailable.');
      await Promise.all([-1,1].map(sign=>walk(s,catalog,sign,limit)));
      signal.throwIfAborted();
      prepare(s);
      const flags=[];
      if(s.missing.size)flags.push('Incomplete · some recordings could not be read');
      if(s.edge[0])flags.push('Starts at archive edge');
      if(s.edge[1])flags.push('Ends at archive edge');
      if(s.extend.some(Boolean))flags.push(s.step>=6?'Six-hour scan limit reached':'More may be recorded');
      el('more').hidden=s.step>=6||!s.extend.some(Boolean);
      el('retry').hidden=!s.missing.size;
      write('status',[number.format(s.points.length)+' samples',number.format(s.fixes.length)+' positions',
        s.breaks?s.breaks+' track break'+(s.breaks>1?'s':''):'',s.longest?'Longest gap '+duration(s.longest):'',...flags].filter(Boolean).join(' · '));
    } catch(e) {
      if(!signal.aborted){
        write('status','Could not read this flight. Check Playback and retry.');
        el('retry').hidden=false;
      }
    } finally {s.busy=false;}
  }

  function prepare(s) {
    const selected=s.points[s.index]?.t??s.ctx.stamp;
    const pts=s.points=[],fixes=s.fixes=[];
    s.breaks=0;s.longest=0;
    let last=null,broken=false;
    const box=s.box={minX:Infinity,maxX:-Infinity,minY:Infinity,maxY:-Infinity};
    for(const [t,r] of [...s.rows].sort(([a],[b])=>a-b)) {
      const p={t,alt:r[4],speed:r[5],source:String(r[9]||'').toUpperCase(),heading:r[6]};
      pts.push(p);
      if(!finite(r[2])||!finite(r[3])||Math.abs(r[2])>90||Math.abs(r[3])>180) {broken=true;continue;}
      const [x,y]=s.ctx.projected(r[2],r[3]);
      if(!finite(x)||!finite(y)){broken=true;continue;}
      const time=t-(finite(r[8])?Math.round(r[8]*1000):0);
      Object.assign(p,{x,y,lat:r[2],lon:r[3],time,index:pts.length-1});
      if(last&&time<=last.time&&x===last.x&&y===last.y)continue;
      p.link=last&&!broken&&time>last.time&&time-last.time<=s.gap&&t-last.t<=s.gap&&last.source===p.source;
      if(last&&!p.link){
        s.breaks++;
        if(time-last.time>s.gap)s.longest=Math.max(s.longest,time-last.time);
      }
      fixes.push(p);last=p;broken=false;
      box.minX=Math.min(x,box.minX);box.maxX=Math.max(x,box.maxX);
      box.minY=Math.min(y,box.minY);box.maxY=Math.max(y,box.maxY);
    }
    const label=String(s.rows.get(s.ctx.stamp)[1]||'').trim().toUpperCase();
    const id=s.ctx.hex.toUpperCase();
    write('title',label&&label!==id?label+' · '+id:id);
    s.first=pts[0].t;s.last=pts.at(-1).t;
    write('first',s.clock.format(s.first));
    write('last',s.clock.format(s.last));
    write('span',duration(s.last-s.first));
    slider.max=String(pts.length-1);
    slider.disabled=pts.length<2;
    s.plots=['alt','speed'].map((key,k)=>{
      const vals=pts.map(p=>p[key]).filter(finite);
      let low=Infinity,high=-Infinity;
      for(const v of vals){low=Math.min(low,v);high=Math.max(high,v);}
      return {key,canvas:el(key+'plot'),low,high,color:getComputedStyle(overlay).getPropertyValue(k?'--tr-speed':'--tr-alt').trim()};
    });
    s.camera={x:0,y:0,zoom:1};
    for(const b of ['fit','in','out'])el(b).disabled=!fixes.length;
    el('results').hidden=false;
    select(s,pts.findIndex(p=>p.t===selected));
  }

  function select(s,index) {
    s.index=clamp(index,0,s.points.length-1);
    const p=s.points[s.index];
    const alt=p.alt==='ground'?'Ground':finite(p.alt)?number.format(p.alt)+' ft':'—';
    const speed=finite(p.speed)?number.format(p.speed)+' kt':'—';
    slider.value=String(s.index);
    slider.setAttribute('aria-valuetext',[s.clock.format(p.t),alt,speed].join(', '));
    write('day',s.date.format(p.t));
    write('time',s.clock.format(p.t));
    write('position',finite(p.x)?[p.source,p.lat.toFixed(3)+'°, '+p.lon.toFixed(3)+'°'].filter(Boolean).join(' · '):'No position in this frame');
    write('alt',alt);write('speed',speed);
    paint(s);
  }
  slider.oninput=()=>{if(active)select(active,Number(slider.value));};
  el('first').onclick=()=>{if(active)select(active,0);};
  el('last').onclick=()=>{if(active)select(active,active.points.length-1);};
  el('seek').onclick=()=>{
    const s=active;
    if(!s?.points.length)return;
    const target=s.points[s.index].t;
    close();s.ctx.seekHere(target);
    document.getElementById('replay-map')?.scrollIntoView({block:'center'});
  };
  function setup(canvas) {
    const w=canvas.clientWidth,h=canvas.clientHeight;
    const dpr=clamp(window.devicePixelRatio||1,1,2);
    if(!w||!h)return null;
    if(canvas.width!==Math.round(w*dpr))canvas.width=Math.round(w*dpr);
    if(canvas.height!==Math.round(h*dpr))canvas.height=Math.round(h*dpr);
    const c=canvas.getContext('2d');
    c.setTransform(dpr,0,0,dpr,0,0);
    c.clearRect(0,0,w,h);
    return {w,h,c};
  }
  function paint(s) {
    if(!s?.points.length||active!==s||!overlay.open)return;
    drawMap(s);
    for(const series of s.plots)plot(s,series);
  }
  function dot(c,x,y,r,fill,border) {
    c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.fillStyle=fill;c.fill();
    if(border){c.strokeStyle=border;c.lineWidth=1.7;c.stroke();}
  }
  function drawMap(s) {
    const frame=setup(map);
    if(!frame)return;
    const {c,w,h}=frame, {camera,box,fixes}=s;
    c.save();
    c.fillStyle='#181d34';c.fillRect(0,0,w,h);
    c.font='12px Arial';c.textAlign='center';c.fillStyle='#e1e6ff';
    if(!fixes.length) {
      c.fillText('No recorded positions for this pass',w/2,h/2);
      c.restore();return;
    }
    const scale=Math.max(.01,Math.min((w-88)/Math.max(12,box.maxX-box.minX),(h-112)/Math.max(12,box.maxY-box.minY)))*camera.zoom;
    const x0=w/2-((box.maxX+box.minX)/2+camera.x)*scale;
    const y0=h/2-((box.maxY+box.minY)/2+camera.y)*scale;
    s.view={x0,y0,scale};
    const X=p=>x0+p.x*scale,Y=p=>y0+p.y*scale;
    c.save();
    s.ctx.paintRegion(c,x0,y0,scale,w,h);
    c.restore();
    c.fillStyle='rgba(43,48,110,.18)';c.fillRect(0,0,w,h);
    c.lineJoin='round';c.lineCap='round';
    c.font='bold 11px Arial';c.textAlign='left';c.fillStyle='#e7eaff';
    c.fillText('N ↑',14,22);
    if(x0>0&&x0<w&&y0>0&&y0<h){
      dot(c,x0,y0,3.5,'#242b57','#dae2ff');
      c.fillStyle='#e7eaff';c.fillText('Station',x0+7,y0-6);
    }
    const raw=70/scale,pow=10**Math.floor(Math.log10(raw)),ratio=raw/pow,step=(ratio>=5?5:ratio>=2?2:1)*pow;
    c.fillStyle='#f6f8ff';c.fillText(Number(step.toFixed(3))+' NM',14,h-20);
    c.strokeStyle='#e7eaff';c.lineWidth=1.5;c.beginPath();
    c.moveTo(14,h-15);c.lineTo(14,h-12);c.lineTo(14+step*scale,h-12);c.lineTo(14+step*scale,h-15);c.stroke();
    const trail=new Path2D();
    for(const p of fixes) {
      if(p.link)trail.lineTo(X(p),Y(p));else trail.moveTo(X(p),Y(p));
    }
    c.strokeStyle='#161b3f';c.lineWidth=5;c.stroke(trail);
    const grad=c.createLinearGradient(0,0,w,h);
    grad.addColorStop(0,'#a28aff');grad.addColorStop(.5,'#c5b5ff');grad.addColorStop(1,'#e0d4ff');
    c.strokeStyle=grad;c.lineWidth=2.6;c.stroke(trail);
    for(const [i,p] of fixes.entries()) {
      if(!p.link||!fixes[i+1]?.link)dot(c,X(p),Y(p),2.4,'#ded6ff','#352577');
    }
    const first=fixes[0],last=fixes.at(-1);
    dot(c,X(first),Y(first),5,'#63f7c5','#0b3450');
    if(last!==first)dot(c,X(last),Y(last),5,'#ffb46b','#513b2a');
    const selected=s.points[s.index];
    if(finite(selected.x)) {
      const x=X(selected),y=Y(selected);
      dot(c,x,y,14,'#6246d9','#efe9ff');
      c.translate(x,y);
      if(finite(selected.heading)){
        c.rotate(selected.heading*Math.PI/180);
        c.fillStyle='white';
        c.fill(new Path2D('M0 -10 Q1.6 -10 1.6 -6 L1.6 -2 L9 2 L9 4 L1.6 1 L1 6 L4 8 L4 9 L0 8 L-4 9 L-4 8 L-1 6 L-1.6 1 L-9 4 L-9 2 L-1.6 -2 L-1.6 -6 Q-1.6 -10 0 -10Z'));
      }else dot(c,0,0,4,'white');
    }
    c.restore();
    el('in').disabled=camera.zoom>=32;
    el('out').disabled=camera.zoom<=.25;
  }
  function plot(s,series) {
    const frame=setup(series.canvas);
    if(!frame)return;
    const {c,w,h}=frame,{key,low,high,color}=series;
    c.save();c.font='11px Arial';c.textAlign='left';c.fillStyle=getComputedStyle(overlay).getPropertyValue('--tr-label').trim();
    if(!finite(low)){c.fillText('No readings',0,h/2);c.restore();return;}
    const left=44,right=w-4;
    const X=p=>left+(right-left)*(s.last===s.first ? .5 : (p.t-s.first)/(s.last-s.first));
    const Y=p=>high===low?h/2:8+(h-16)*(high-p[key])/(high-low);
    c.strokeStyle=getComputedStyle(overlay).getPropertyValue('--tr-grid').trim();c.lineWidth=1;
    for(const y of [8,h/2,h-8]){
      c.beginPath();c.moveTo(left,y);c.lineTo(right,y);c.stroke();
    }
    if(high!==low){c.fillText(number.format(high),0,12);c.fillText(number.format(low),0,h-4);}
    else c.fillText(number.format(high),0,h/2+4);
    const path=new Path2D();
    let prev=null;
    for(const p of s.points) {
      if(!finite(p[key])){prev=null;continue;}
      if(prev&&p.t-prev.t<=s.gap)path.lineTo(X(p),Y(p));
      else {path.moveTo(X(p),Y(p));dot(c,X(p),Y(p),1.5,color);}
      prev=p;
    }
    c.strokeStyle=color;c.lineWidth=2;c.lineJoin='round';c.stroke(path);
    const current=s.points[s.index],x=X(current);
    c.beginPath();c.moveTo(x,0);c.lineTo(x,h);c.lineWidth=1;c.strokeStyle='#707aa7';c.stroke();
    if(finite(current[key]))dot(c,x,Y(current),4.1,color,'white');
    c.restore();
  }
  for(const name of ['altplot','speedplot']){
    const canvas=el(name);
    function pick(e) {
      const s=active;
      if(!s?.points.length)return;
      const r=canvas.getBoundingClientRect(),x=clamp((e.clientX-r.left-44)/(r.width-48),0,1);
      const t=s.first+x*(s.last-s.first);
      let lo=0,hi=s.points.length-1;
      while(lo<hi){const m=(lo+hi)>>1;if(s.points[m].t<t)lo=m+1;else hi=m;}
      if(lo>0&&t-s.points[lo-1].t<s.points[lo].t-t)lo--;
      if(lo!==s.index)select(s,lo);
    }
    canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);pick(e);};
    canvas.onpointermove=e=>{if(canvas.hasPointerCapture(e.pointerId))pick(e);};
  }
  function zoom(delta,dx=0,dy=0) {
    const s=active;
    if(!s?.view)return;
    const z=clamp(s.camera.zoom*delta,.25,32);
    const shift=(1-s.camera.zoom/z)/s.view.scale;
    s.camera.x+=dx*shift;s.camera.y+=dy*shift;
    s.camera.zoom=z;drawMap(s);
  }
  el('in').onclick=()=>zoom(Math.SQRT2);
  el('out').onclick=()=>zoom(1/Math.SQRT2);
  el('fit').onclick=()=>{if(active){active.camera={x:0,y:0,zoom:1};drawMap(active);}};
  map.addEventListener('wheel',e=>{
    if(!active?.view||!e.deltaY)return;
    e.preventDefault();
    const r=map.getBoundingClientRect();
    zoom(e.deltaY<0?1.2:1/1.2,e.clientX-r.left-r.width/2,e.clientY-r.top-r.height/2);
  },{passive:false});
  map.onkeydown=e=>{
    const s=active;
    if(!s?.view)return;
    const d=60/s.view.scale;
    switch(e.key){
      case 'ArrowLeft': s.camera.x-=d; break;
      case 'ArrowRight': s.camera.x+=d; break;
      case 'ArrowUp': s.camera.y-=d; break;
      case 'ArrowDown': s.camera.y+=d; break;
      case '+':case '=':zoom(Math.SQRT2);break;
      case '-':zoom(1/Math.SQRT2);break;
      case 'Home':el('fit').click();break;
      default:return;
    }
    e.preventDefault();drawMap(s);
  };
  let drag=null;
  map.onpointerdown=e=>{
    if(e.button!==0||!active?.view||!e.isPrimary)return;
    map.setPointerCapture(e.pointerId);
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,cam:{...active.camera},moved:false};
  };
  map.onpointermove=e=>{
    if(!drag||drag.id!==e.pointerId||!active?.view)return;
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
    if(Math.hypot(dx,dy)<5&&!drag.moved)return;
    drag.moved=true;
    active.camera.x=drag.cam.x-dx/active.view.scale;active.camera.y=drag.cam.y-dy/active.view.scale;
    drawMap(active);
  };
  map.onlostpointercapture=()=>{drag=null;};
  map.onpointerup=e=>{
    const s=active;
    if(!drag||drag.id!==e.pointerId||!s?.view||drag.moved)return;
    const r=map.getBoundingClientRect(),{x0,y0,scale}=s.view;
    let distance=22,nearest=-1;
    for(const p of s.fixes) {
      const d=Math.hypot(x0+p.x*scale-e.clientX+r.left,y0+p.y*scale-e.clientY+r.top);
      if(d<distance){nearest=p.index;distance=d;}
    }
    if(nearest>=0)select(s,nearest);
  };
  if(typeof ResizeObserver==='function')new ResizeObserver(()=>paint(active)).observe(map);
  else window.addEventListener('resize',()=>paint(active));
})();
