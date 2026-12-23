/* Local direct-position grid, using the same east/south projection as Playback. */
(() => {
  'use strict';
  const bands = ['All altitudes', 'Below 5,000', '5,000–9,999', '10,000–19,999',
    '20,000–29,999', '30,000 and up', 'Ground or unknown'];
  const palette = ['#5146b9', '#436ff0', '#1eb5de', '#35debd', '#ffda58', '#ff7856', '#ff4177'];
  const count = new Intl.NumberFormat('en-US');
  const fmt = n => count.format(n);
  const limit = (v, min, max) => Math.max(min, Math.min(max,v));
  const positive = n => Number.isSafeInteger(n) && n > 0;
  const svg = path => '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none">'+path+'</svg>';
  const aim = svg('<circle cx="12" cy="12" r="7"/><path d="M12 2v5m0 10v5M2 12h5m10 0h5"/>');
  let instance;
  let geography;

  // Read only geometry and label text. The SVG stays local and is never inserted into the page.
  async function loadMap() {
    const response = await fetch('./replay-region.svg', {mode:'same-origin'});
    if (!response.ok) throw Error('Region unavailable');
    const xml = new DOMParser().parseFromString(await response.text(),'image/svg+xml');
    const lines = [...xml.querySelectorAll('g')].map(g => new Path2D(
      [...g.querySelectorAll('path')].map(p => p.getAttribute('d')).join(' ')));
    const places = [...xml.querySelectorAll('circle')].map(c =>
      [Number(c.getAttribute('cx')), Number(c.getAttribute('cy')), c.nextElementSibling?.textContent?.trim()])
      .filter(([x,y,label]) => Number.isFinite(x+y) && label);
    if (!lines.length) throw Error('Invalid map');
    // The default station grid is a single unfilled path without town labels.
    const fills = [...xml.querySelectorAll('g')].map(g => !!g.getAttribute('fill') && g.getAttribute('fill')!=='none');
    return {lines, places, fills};
  }
  function neat(n) {
    const p = 10 ** Math.floor(Math.log10(n));
    return p * [1,2,5,10].find(step => step*p >= n);
  }
  function create(root) {
    root.innerHTML = `<section class="sky-heat" aria-label="Coverage heatmap">
      <div class="sh-top">
        <div><h2>Coverage heatmap</h2><p class="sh-total"></p></div>
        <div class="sh-time" role="group" aria-label="Coverage period"></div>
      </div>
      <div class="sh-layout">
        <div class="sh-map">
          <canvas tabindex="0" aria-label="Direct ADS-B position counts. Arrow keys to pan, plus and minus to zoom, Enter to select, Home to reset."></canvas>
          <div class="sh-nav">
            <button type="button" aria-label="Zoom in" title="Zoom in">${svg('<path d="M5 12h14M12 5v14"/>')}</button>
            <button type="button" aria-label="Zoom out" title="Zoom out">${svg('<path d="M5 12h14"/>')}</button>
            <button type="button" aria-label="Reset map" title="Reset map">${aim}</button>
          </div>
          <div class="sh-empty" role="status">Waiting for coverage data</div>
          <div class="sh-key" hidden>
            <div>Samples per cell</div>
            <div class="sh-bar"></div>
            <div class="sh-numbers"><span>1</span><span></span><span></span></div>
          </div>
          <div class="sh-credit"></div>
        </div>
        <div class="sh-levels">
          <div class="sh-subhead"><span>Altitude (ft)</span><span>Samples</span></div>
          <div class="sh-filters" role="group" aria-label="Barometric altitude in feet"></div>
          <label class="sh-small">Altitude (ft)<select aria-label="Barometric altitude in feet"></select></label>
        </div>
      </div>
      <div class="sh-read">
        <span class="sh-inspect">${aim}<span></span></span>
        <button type="button" class="sh-peak" disabled>Find busiest cell</button>
      </div>
      <details class="sh-notes"><summary>Reading the map</summary>
        <p>Each square spans <span class="sh-distance"></span> nautical miles per side. Colors count direct ADS-B positions up to 10 seconds old in each saved Playback frame, within 400 NM of the station. The scale is logarithmic and adjusts to the displayed peak. Dark areas have no samples in this selection.</p>
        <p>The 7-day and 30-day views include today in station time. Coverage fills in as the receiver reads older recordings.</p>
        <p>Flight paths, traffic volume and time in range all affect the counts. A quiet area can simply have fewer flights. Altitude uses reported barometric feet. Ground reports and missing heights share one filter.</p>
        <p>Drag to pan. Pinch or scroll over the map to zoom. Tap a square to hold its count, distance and true bearing from the station to the center of the cell. Tap again to release. Use the arrow keys, +, −, Enter or Home on a keyboard.</p>
      </details>
    </section>`;
    const get = s => root.querySelector('.sh-'+s);
    const canvas = get('map canvas');
    const ctx = canvas.getContext('2d');
    const grid = document.createElement('canvas');
    const guide = get('key'), bar = get('bar'), keyNums = get('numbers').children;
    const empty = get('empty'), peak = get('peak'), readout = get('inspect span');
    const widthNm=540, heightNm=440;
    let frame=0, terrain=null, cell=4, period=-1, filter=0, windows=[], counts;
    let w=0, h=0, scale=1, ox=0, oy=0, cols=0, rows=0;
    let east=0, south=0, radius=250, marked=null, hover=null, maxAt=null;
    const nav = get('nav').children, picker = get('small select'), times = get('time');
    const filters = bands.map((name,i) => {
      const b = document.createElement('button');
      b.type='button';
      const title=document.createElement('span'), val=document.createElement('b'), line=document.createElement('i');
      title.textContent=name;
      b.append(title,val,line);
      b.setAttribute('aria-pressed',String(i===filter));
      b.onclick=() => choose(i);
      get('filters').append(b);
      picker.add(new Option(name,String(i)));
      return {b, val, line};
    });
    picker.onchange=() => choose(Number(picker.value));
    function choose(i) {
      filter=i;
      picker.value=String(i);
      aggregate();
    }
    function update(data) {
      if (!data || !(Array.isArray(data.windows)||Array.isArray(data.rows))) return;
      cell=Number.isFinite(data.size) && data.size>=1 && data.size<=50 ? data.size : 4;
      const old = windows[period]?.label;
      // Share a single array across all three windows. Counts begin at column three.
      windows=Array.isArray(data.rows)?
        ['Today','7 days','30 days'].map((label,i)=>({label,cells:data.rows,column:3+i})):
        data.windows.filter(v => v && Array.isArray(v.cells) && typeof v.label==='string');
      period=windows.findIndex(v => v.label===(old || '7 days'));
      if(period<0) period=0;
      if(times.childElementCount!==windows.length ||
        windows.some((v,i) => times.children[i].textContent!==v.label)) {
        times.replaceChildren(...windows.map((v,i) => {
          const b=document.createElement('button');
          b.type='button';
          b.textContent=v.label;
          b.onclick=() => {period=i; aggregate();};
          return b;
        }));
      }
      aggregate();
    }
    function aggregate() {
      [...times.children].forEach((b,i) => b.setAttribute('aria-pressed',String(i===period)));
      cols=Math.ceil(widthNm/cell);
      rows=Math.ceil(heightNm/cell);
      // One source pixel per measured cell. Empty squares stay transparent.
      grid.width=cols*2; grid.height=rows*2;
      counts=new Float64Array(grid.width*grid.height);
      const totals = bands.map(()=>0);
      let max=0, used=0;
      maxAt=null;
      const selected=windows[period];
      for(const row of selected?.cells || []) {
        if(!Array.isArray(row)) continue;
        const [x,y,band] = row, n=row[selected.column??3];
        if(!Number.isInteger(x)||!Number.isInteger(y)||x< -cols||x>=cols||y< -rows||y>=rows||
          !Number.isInteger(band)||band<0||band>=bands.length-1||!positive(n)) continue;
        totals[0]+=n;
        totals[band+1]+=n;
        if(filter!==0 && band+1!==filter) continue;
        const k=(y+rows)*grid.width+x+cols;
        if(counts[k]===0) used++;
        counts[k]+=n;
        if(counts[k]>max) {max=counts[k];maxAt={x,y};}
      }
      const total=totals[filter];
      get('total').textContent=fmt(total)+' direct '+(total===1?'sample':'samples')+' · '+fmt(used)+(used===1?' cell':' cells');
      get('distance').textContent=fmt(cell);
      filters.forEach(({b,val,line},i) => {
        b.setAttribute('aria-pressed',String(i===filter));
        val.textContent=fmt(totals[i]);
        line.style.setProperty('--share',(totals[0]?totals[i]*100/totals[0]:0)+'%');
      });
      empty.hidden=!!max;
      empty.textContent = !windows.length ? 'Waiting for coverage data' : 'No positions in this selection';
      peak.disabled=!max;
      guide.hidden=!max;
      if(max) {
        const layer=grid.getContext('2d');
        const image=layer.createImageData(grid.width,grid.height);
        const stops=palette.map(hex=>[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)));
        const unit = max===1 ? 0 : (stops.length-1)/Math.log(max);
        for(let i=0;i<counts.length;i++) if (counts[i]) {
          const value=Math.log(counts[i])*unit;
          const from=Math.min(Math.floor(value),stops.length-2);
          const mix=value-from;
          for(let k=0;k<3;k++) image.data[i*4+k]=Math.round(stops[from][k]*(1-mix)+stops[from+1][k]*mix);
          image.data[i*4+3]=255;
        }
        layer.putImageData(image,0,0);
        bar.style.background=max===1 ? palette[0] : 'linear-gradient(90deg,'+palette.join(',')+')';
        keyNums[1].textContent=max>=8?fmt(Math.round(Math.sqrt(max))):'';
        keyNums[2].textContent=max>1?fmt(max):'';
      }
      inspect();
      drawSoon();
    }

    function drawSoon() {
      if(!frame) frame=requestAnimationFrame(paint);
    }
    function paint() {
      frame=0;
      w=canvas.clientWidth;h=canvas.clientHeight;
      if(w<1||h<1) return;
      const dpr=limit(window.devicePixelRatio || 1,1,2);
      const sw=Math.round(w*dpr), sh=Math.round(h*dpr);
      if(sw!==canvas.width || sh!==canvas.height) {canvas.width=sw;canvas.height=sh;}
      ctx.setTransform(sw/w,0,0,sh/h,0,0);
      scale=Math.min(w,h)/(2*radius);
      east=limit(east,-widthNm,widthNm);south=limit(south,-heightNm,heightNm);
      ox=w/2-east*scale;oy=h/2-south*scale;
      const sea=ctx.createRadialGradient(w/2,h/2,0,w/2,h/2,Math.hypot(w,h)/2);
      sea.addColorStop(0,'#1a2744');sea.addColorStop(1,'#0a1026');
      ctx.fillStyle=sea;ctx.fillRect(0,0,w,h);
      ctx.save();ctx.translate(ox,oy);ctx.scale(scale,scale);
      ctx.beginPath();ctx.rect(-widthNm,-heightNm,2*widthNm,2*heightNm);ctx.clip();
      if(terrain) {
        ctx.fillStyle='#273f61';terrain.lines.forEach((line,i)=>{if(terrain.fills[i])ctx.fill(line);});
      }
      if(counts&&maxAt) {
        ctx.imageSmoothingEnabled=false;
        ctx.drawImage(grid,-cols*cell,-rows*cell,cols*2*cell,rows*2*cell);
      }
      if(terrain) {
        ctx.lineJoin='round';
        terrain.lines.forEach((line,i) => {
          ctx.strokeStyle=['#82b4d68c','#7e9fc770','#afc4ec9c'][i]||'#aabbe090';
          ctx.lineWidth=(i===2?1.2:0.85)/scale;ctx.stroke(line);
        });
      }
      ctx.restore();
      const occupied=[];
      function text(s,x,y,ink,size,weight='normal') {
        ctx.font=weight+' '+size+'px Arial, sans-serif';
        const end=x+ctx.measureText(s).width;
        if(x<4||end>w-4||y<14||y>h-4||occupied.some(b=>Math.abs(y-b[1])<size+4&&x<b[2]+5&&end+5>b[0]))return false;
        occupied.push([x,y,end]);
        ctx.lineWidth=3;ctx.strokeStyle='rgba(6,13,33,.89)';ctx.strokeText(s,x,y);
        ctx.fillStyle=ink;ctx.fillText(s,x,y);return true;
      }
      ctx.save();ctx.lineJoin='round';
      occupied.push([w-66,28,w],[w-66,46,w],[w-66,64,w],[w-66,82,w],[w-66,100,w],[w-66,118,w],[w-66,136,w]);
      if(!guide.hidden) for(let y=h-78;y<h;y+=14) occupied.push([0,y,200]);
      occupied.push([0,22,38],[0,38,38],[w-105,h-12,w],[w-105,h-28,w],[w-105,h-44,w]);
      ctx.setLineDash([3,5]);
      const step=neat((w<520?48:68)/scale);
      const far=Math.hypot(Math.max(ox,w-ox),Math.max(oy,h-oy))/scale;
      const near=Math.hypot(Math.max(-ox,0,ox-w),Math.max(-oy,0,oy-h))/scale;
      ctx.lineWidth=1;
      for(let nm=Math.max(1,Math.ceil(near/step))*step;nm<=far;nm+=step) {
        ctx.beginPath();ctx.arc(ox,oy,nm*scale,0,2*Math.PI);ctx.strokeStyle='#e7efff54';ctx.stroke();
        text(fmt(nm)+' NM',ox+3,oy-nm*scale-4,'#d3dcfc',10);
      }
      ctx.setLineDash([]);
      if(terrain) for(const [e,s,name] of terrain.places) {
        const x=ox+e*scale,y=oy+s*scale;
        if(x<4||x>w-5||y<12||y>h-5 || Math.hypot(x-ox,y-oy)<16)continue;
        if(text(name,x+5,y-3,'#ebefff',w<520?10:12)) {
          ctx.fillStyle='#edf1ff';ctx.beginPath();ctx.arc(x,y,1.8,0,2*Math.PI);ctx.fill();
        }
      }
      ctx.beginPath();ctx.arc(ox,oy,5,0,Math.PI*2);
      ctx.fillStyle='#fff';ctx.fill();ctx.lineWidth=2.5;ctx.strokeStyle='#15203e';ctx.stroke();
      ctx.beginPath();ctx.arc(ox,oy,9,0,Math.PI*2);ctx.lineWidth=1;ctx.strokeStyle='white';ctx.stroke();
      const point=marked||hover;
      if(point) {
        const side=Math.max(9,scale*cell), x=ox+(point.x+.5)*cell*scale, y=oy+(point.y+.5)*cell*scale;
        ctx.strokeStyle='#091027';ctx.lineWidth=4;ctx.strokeRect(x-side/2,y-side/2,side,side);
        ctx.strokeStyle='#fff';ctx.lineWidth=1.7;ctx.strokeRect(x-side/2,y-side/2,side,side);
      }
      ctx.font='bold 12px Arial,sans-serif';ctx.textAlign='center';ctx.fillStyle='#eff4ff';
      ctx.fillText('N',22,22);ctx.beginPath();ctx.moveTo(22,27);ctx.lineTo(28,42);ctx.lineTo(22,39);ctx.lineTo(16,42);ctx.fill();
      const unit=neat((w<480?22:37)/scale),len=unit*scale;
      ctx.lineWidth=1.4;ctx.beginPath();ctx.moveTo(w-17-len,h-35);ctx.lineTo(w-17-len,h-31);
      ctx.lineTo(w-17,h-31);ctx.lineTo(w-17,h-35);ctx.strokeStyle='#e5eaff';ctx.stroke();
      ctx.textAlign='right';ctx.font='11px Arial,sans-serif';ctx.fillText(fmt(unit)+' NM',w-17,h-39);
      ctx.restore();
    }
    function at(point) {
      const x=Math.floor((point.x-ox)/scale/cell),y=Math.floor((point.y-oy)/scale/cell);
      return x>=-cols&&x<cols&&y>=-rows&&y<rows?{x,y}:null;
    }
    function inspect() {
      const p=marked||hover;
      if(!p||!counts) {readout.textContent='Select a cell to inspect';return;}
      const n=counts[(p.y+rows)*grid.width+p.x+cols]||0;
      const heading=Math.round(Math.atan2(p.x+.5,-p.y-.5)*180/Math.PI+360)%360;
      const nm=Math.hypot(p.x+.5,p.y+.5)*cell;
      readout.textContent=fmt(n)+(n===1?' sample':' samples')+' · '+nm.toFixed(1)+' NM · '+String(heading).padStart(3,'0')+'°';
    }
    function pointTo(p) {
      if(marked&&p&&marked.x===p.x&&marked.y===p.y) marked=null;
      else marked=p;
      hover=null;inspect();drawSoon();
    }
    function reset() {
      radius=250;east=0;south=0;pointTo(null);
    }
    // Drag and zoom keep the same geographic point under the gesture anchor.
    function transform(from,to,zoom) {
      if(!w||!h) return;
      const r=limit(radius/zoom,10,420);
      const px=Math.min(w,h)/2;
      east+=((from.x-w/2)*radius-(to.x-w/2)*r)/px;
      south+=((from.y-h/2)*radius-(to.y-h/2)*r)/px;
      radius=r;hover=null;inspect();drawSoon();
    }
    function magnify(factor) {
      const center={x:w/2,y:h/2};transform(center,center,factor);
    }
    nav[0].onclick=()=>magnify(1.5);
    nav[1].onclick=()=>magnify(1/1.5);
    nav[2].onclick=reset;
    peak.onclick=()=>{
      if(!maxAt)return;
      marked=maxAt;hover=null;
      east=(marked.x+.5)*cell;south=(marked.y+.5)*cell;
      radius=Math.min(radius,85);
      inspect();drawSoon();
    };
    const pointer=e=>{const r=canvas.getBoundingClientRect();return {x:e.clientX-r.left,y:e.clientY-r.top};};
    const pressed=new Map();
    let tap=null;
    function touchFrame() {
      const [a,b]=pressed.values();
      if(!b)return {...a,d:1};
      return {x:(a.x+b.x)/2,y:(a.y+b.y)/2,d:Math.max(1,Math.hypot(a.x-b.x,a.y-b.y))};
    }
    canvas.addEventListener('pointerdown',e=>{
      if(e.button!==0)return;
      canvas.setPointerCapture(e.pointerId);
      pressed.set(e.pointerId,pointer(e));tap=pressed.size===1?pointer(e):null;
      canvas.classList.add('sh-held');
    });
    canvas.addEventListener('pointermove',e=>{
      const p=pointer(e);
      if(!pressed.has(e.pointerId)) {
        if(e.pointerType==='mouse'&&!marked&&!pressed.size) {hover=at(p);inspect();drawSoon();}
        return;
      }
      if(tap&&Math.hypot(p.x-tap.x,p.y-tap.y)<4)return;
      tap=null;
      const a=touchFrame();pressed.set(e.pointerId,p);const b=touchFrame();
      transform(a,b,b.d/a.d);
    });
    function release(e) {
      if(!pressed.delete(e.pointerId))return;
      if(tap&&e.type==='pointerup') pointTo(at(pointer(e)));
      tap=null;
      if(!pressed.size)canvas.classList.remove('sh-held');
    }
    for(const event of ['pointerup','pointercancel','lostpointercapture'])canvas.addEventListener(event,release);
    canvas.addEventListener('pointerleave',()=>{if(hover){hover=null;inspect();drawSoon();}});
    canvas.addEventListener('wheel',e=>{
      if(e.ctrlKey||e.metaKey || !e.deltaY)return;
      e.preventDefault();
      const p=pointer(e);transform(p,p,Math.exp(-limit(e.deltaY*(e.deltaMode?16:1),-150,150)/350));
    },{passive:false});
    canvas.addEventListener('keydown',e=>{
      if(e.ctrlKey||e.metaKey||e.altKey)return;
      const center={x:w/2,y:h/2},d=Math.min(w,h)*.13;
      switch(e.key) {
        case '+':case '=':magnify(1.5);break;
        case '-':magnify(1/1.5);break;
        case 'ArrowRight':transform({x:d,y:0},{x:0,y:0},1);break;
        case 'ArrowLeft':transform({x:-d,y:0},{x:0,y:0},1);break;
        case 'ArrowUp':transform({x:0,y:-d},{x:0,y:0},1);break;
        case 'ArrowDown':transform({x:0,y:d},{x:0,y:0},1);break;
        case 'Enter':pointTo(at(center));break;
        case 'Escape':pointTo(null);break;
        case 'Home':reset();break;
        default:return;
      }
      e.preventDefault();
    });
    const observer=new ResizeObserver(drawSoon);
    observer.observe(canvas);
    get('distance').textContent=fmt(cell);
    inspect();
    get('credit').textContent=AdsbStation.mapCredit||'Station coordinate grid';
    if(!geography)geography=loadMap();
    geography.then(data=>{terrain=data;drawSoon();}).catch(()=>{get('credit').textContent='Map unavailable';});
    return {update,close(){observer.disconnect();cancelAnimationFrame(frame);}};
  }
  window.SkyHeat=Object.freeze({
    mount(root){if(instance)instance.close();instance=create(root);},
    update(data){instance?.update(data);}
  });
})();
