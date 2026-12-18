'use strict';
// Original-message inspector. Keep raw-minute downloads opt-in, and retain only
// direct messages whose address type and address match the selected track.
(() => {
  const host = document.getElementById('replay-radio-packets');
  if (!host) return;
  const pageSize = 20;
  const time = new Intl.DateTimeFormat('en-GB', {
    timeZone:AdsbStation.tz, hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23'
  });
  const hexByte = Array.from({length:256}, (_,i)=>i.toString(16).padStart(2,'0').toUpperCase());
  let context = null, job = null, reports = [], page = 0;
  function element(tag, value) {
    const el = document.createElement(tag);
    if(value !== undefined) el.textContent = value;
    return el;
  }
  function button(label, action) {
    const el = element('button',label);
    el.type = 'button'; el.className = 'subtlebtn'; el.addEventListener('click', action);
    return el;
  }
  const load = button('Show original radio messages', inspect);
  const box = element('div');
  const note = element('p');
  note.setAttribute('role','status');
  const table = element('table');
  table.style.cssText = 'width:100%;font:12px var(--mono);text-align:left';
  const wrap = element('div');
  wrap.style.cssText = 'max-width:100%;overflow:auto';
  wrap.append(table);
  const head = table.createTHead().insertRow();
  for(const name of ['Station time','DF','Signal¹','Message hex']) head.append(element('th', name));
  const body = table.createTBody();
  const footer = element('p');
  const prev = button('Previous messages',()=>{page--; render();});
  const next = button('Next messages',()=>{page++; render();});
  const pos = element('span');
  footer.append(prev,document.createTextNode(' '),pos,document.createTextNode(' '),next);
  const legend = element('small','¹ Original receiver signal byte (0–255). Station time is when the recorder read the message.');
  box.append(note,wrap,footer,legend); host.append(load,box);
  host.hidden = box.hidden = true;

  function clear() {
    job?.abort(); job = null; reports = []; page = 0;
    body.replaceChildren(); box.hidden = true; load.hidden = false; load.disabled = false;
    load.textContent = 'Show original radio messages';
  }

  function setContext(hex, stamp, segments, allowed) {
    const id = String(hex||'').toLowerCase();
    if(!allowed || !/^~?[0-9a-f]{6}$/.test(id) || !Number.isFinite(stamp) || !segments?.length) {
      if(context) clear();
      context = null; host.hidden = true; return;
    }
    const minute = Math.floor(stamp/60000)*60000;
    const key = id+'|'+minute+'|'+segments.map(s=>s.url).join('|');
    if(context?.key !== key) clear();
    context = {id,stamp,segments,minute,key};
    host.hidden = false;
  }

  async function readBytes(response, entry, signal) {
    const expected = 16 + 25 * entry.count;
    if(!Number.isSafeInteger(expected) || entry.count<1 || expected>16*1024*1024)
      throw Error('Unsupported radio file size.');
    if(!response.ok) throw Error('Radio archive returned HTTP '+response.status+'.');
    const stored = new Uint8Array(await response.arrayBuffer());
    signal.throwIfAborted();
    if(stored[0]!==31 || stored[1]!==139) {
      if(stored.length!==expected) throw Error('Incomplete radio file.');
      return stored;
    }
    if(typeof DecompressionStream==='undefined') throw Error('Open this recording in a browser with gzip support.');
    const bytes = new Uint8Array(expected);
    const reader = new Blob([stored]).stream().pipeThrough(new DecompressionStream('gzip')).getReader();
    let filled = 0;
    try {
      while(true) {
        signal.throwIfAborted();
        const {done,value} = await reader.read();
        if(done) break;
        if(filled+value.length>expected) throw Error('Radio file exceeds its recorded size.');
        bytes.set(value,filled); filled+=value.length;
      }
    } finally { await reader.cancel().catch(()=>{}); }
    if(filled!==expected) throw Error('Incomplete radio file.');
    return bytes;
  }

  function selectPackets(chunk, target, collected) {
    const v = new DataView(chunk.buffer,chunk.byteOffset,chunk.byteLength);
    const minuteMs = v.getUint32(8)*4294967296+v.getUint32(12);
    if(String.fromCharCode(...chunk.subarray(0,8))!=='SWRADIO1' || minuteMs!==target.minute)
      throw Error('Unrecognized radio file header or recording minute.');
    const nonICAO = target.id.startsWith('~'), address = parseInt(target.id.replace('~',''),16);
    for(let k=16;k+25<=chunk.length;k+=25) {
      const m=k+11, df=chunk[m]>>3, cf=chunk[m]&7;
      if(!((df===17 && !nonICAO) || (df===18 && cf===(nonICAO?1:0)))) continue;
      if(address!==(chunk[m+1]*65536+chunk[m+2]*256+chunk[m+3]))continue;
      const offset=v.getUint32(k);
      if(offset>=60000000) throw Error('Invalid packet time.');
      let hex='',ticks='';
      for(let i=m;i<m+14;i++) hex+=hexByte[chunk[i]];
      for(let i=k+4;i<k+10;i++) ticks+=hexByte[chunk[i]];
      collected.push({offset, df, level:chunk[k+10], hex, ticks});
    }
  }

  async function inspect() {
    if(!context) return;
    clear();
    const target=context, controller=new AbortController(); job=controller;
    load.hidden=true; box.hidden=false; note.textContent='Reading this minute’s radio messages…';
    wrap.hidden=footer.hidden=legend.hidden=true;
    const result=[];
    try {
      for(const entry of target.segments) {
        const url = new URL(entry.url,document.baseURI);
        if(url.origin!==location.origin || !/\/\d{4}-\d{2}-\d{2}\/\d{15,17}\.radio\.gz$/.test(url.pathname))
          throw Error('Unexpected radio archive link.');
        const response=await fetch(url,{signal:controller.signal});
        const chunk=await readBytes(response,entry,controller.signal);
        controller.signal.throwIfAborted();
        selectPackets(chunk,target,result);
      }
      if(job!==controller || target.key!==context?.key)return;
      reports=result.sort((a,b)=>a.offset-b.offset);
      const cursor=(target.stamp-target.minute)*1000;
      let first=reports.findIndex(r=>r.offset>=cursor);
      if(first<0)first=reports.length-1;
      page=Math.max(0,Math.floor(first/pageSize)); render();
    } catch(e) {
      if(job!==controller || controller.signal.aborted)return;
      note.textContent='Could not open original messages. '+e.message;
      load.textContent='Retry original radio messages'; load.hidden=false;
    }
  }
  function render() {
    const start=page*pageSize, end=Math.min(start+pageSize,reports.length);
    note.textContent=reports.length
      ? reports.length.toLocaleString()+' direct ADS-B messages from '+context.id.toUpperCase()+' in this minute.'
      : 'No direct ADS-B messages matched this aircraft in this recorded minute.';
    wrap.hidden=legend.hidden=!reports.length; footer.hidden=reports.length<=pageSize;
    const fragment=document.createDocumentFragment();
    for(const r of reports.slice(start,end)) {
      const tr=element('tr');
      const stamp=time.format(context.minute+Math.floor(r.offset/1000))+'.'+String(r.offset%1000000).padStart(6,'0');
      const first=tr.insertCell();first.textContent=stamp;first.title='Receiver clock (hex) '+r.ticks;
      tr.insertCell().textContent=String(r.df);
      tr.insertCell().textContent=String(r.level);
      tr.insertCell().textContent=r.hex;
      fragment.append(tr);
    }
    body.replaceChildren(fragment);
    pos.textContent=(start+1)+'–'+end+' of '+reports.length;
    prev.disabled=page===0; next.disabled=end>=reports.length;
  }
  window.StationReplayRadio = {setContext};
})();
