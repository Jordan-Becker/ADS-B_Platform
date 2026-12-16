'use strict';
importScripts('station.js', 'flight-assets.js');
const DAY = 86400000, MIN = 60000, segmentLimit = 96*1024*1024;
const hexPattern = /^~?[a-f0-9]{6}$/i;
const texts = new TextDecoder(), encoder = new TextEncoder();
const isoDay = ms => new Date(ms).toISOString().slice(0,10);
const iso = ms => new Date(ms).toISOString();
function progress(msg, index=0, total=0) {
  self.postMessage({progress:total?msg+' · '+(index+1)+' of '+total:msg});
}
async function fetchArchive(path, options={}) {
  const response = await fetch('./replay-archive/'+path, {
    mode:'same-origin', cache:options.live?'no-store':'default', redirect:'error',
    signal:AbortSignal.timeout(60000)
  });
  if(!response.ok) throw Error(path+' returned HTTP '+response.status);
  if(!options.segment) {
    const obj=await response.json();
    if(obj.version!==1)throw Error('Unsupported archive format in '+path);
    return obj;
  }
  let bytes=new Uint8Array(await response.arrayBuffer());
  if(bytes[0]===31 && bytes[1]===139) {
    if(typeof DecompressionStream==='undefined')throw Error('This browser cannot unpack gzip recordings.');
    const reader=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip')).getReader();
    const chunks=[];let size=0;
    try {
      while(true){
        const {done,value}=await reader.read();
        if(done)break;
        size+=value.length;
        if(size>segmentLimit)throw Error('Recording exceeds the segment size limit');
        chunks.push(value);
      }
    }finally{await reader.cancel().catch(()=>{});}
    bytes=new Uint8Array(await new Blob(chunks).arrayBuffer());
  }
  if(bytes.length>segmentLimit)throw Error('Recording exceeds the segment size limit');
  if(options.bytes)return bytes;
  const obj=JSON.parse(texts.decode(bytes));
  if(obj.version!==1 || !Array.isArray(obj.frames))throw Error('Invalid recording');
  return obj;
}
async function catalog(start,end,notes) {
  const root=await fetchArchive('index.json',{live:true});
  if(!Array.isArray(root.days))throw Error('Invalid Playback archive index.');
  const days=[...new Set([...root.days,...(root.radioDays||[])])].filter(d=>typeof d==='string'&&
    /^\d{4}-\d{2}-\d{2}$/.test(d)&&d>=isoDay(start)&&d<=isoDay(end-1)).sort();
  const segments=[],radio=[];
  for(const day of days) {
    const meta=await fetchArchive(day+'/index.json',{live:true});
    if(meta.day!==day||!Array.isArray(meta.segments))throw Error('Invalid day index for '+day);
    for(const [a,b,file] of meta.segments){
      if(b<start||a>=end)continue;
      if(!Number.isSafeInteger(a)||!Number.isSafeInteger(b)||b<a||file!==a+'.json.gz'||isoDay(a)!==day)
        throw Error('Invalid snapshot entry for '+day);
      const stem=day+'/'+a;
      segments.push({a,file:stem+'.json.gz',detail:meta.details?.[file]>0?stem+'.details.json.gz':null});
    }
    for(const [name, info] of Object.entries(meta.radio||{})) {
      const match=/^(\d{15,17})\.radio\.gz$/.exec(name);
      if(!match || !Array.isArray(info)){notes.push(day+': invalid radio index entry');continue;}
      const first=Number(match[1]), minute=Math.floor(first/60000000)*MIN;
      if(!Number.isSafeInteger(first)||!Number.isSafeInteger(info[1])||info[1]<1||isoDay(minute)!==day)
        throw Error('Invalid radio entry for '+day);
      if(minute+MIN>start && first<end*1000)radio.push({file:day+'/'+name,first,minute,count:info[1]});
    }
  }
  segments.sort((a,b)=>a.a-b.a);radio.sort((a,b)=>a.first-b.first);
  return {segments,radio,cadence:root.sampleSeconds};
}
async function visitFrames(seg,start,end,visit) {
  const {fields,frames}=await fetchArchive(seg.file,{segment:true});
  if(!Array.isArray(fields)||!fields.includes('hex')||!fields.includes('flight')||new Set(fields).size!==fields.length)
    throw Error('Incompatible compact fields');
  const hi=fields.indexOf('hex'), fi=fields.indexOf('flight');
  for(const [stamp,rows] of frames){
    if(!Number.isSafeInteger(stamp)||!Array.isArray(rows))throw Error('Invalid snapshot');
    if(stamp>=start && stamp<end)visit(stamp,rows,fields,hi,fi);
  }
}
async function lookup(job,segments,notes) {
  const matches=new Set();
  for(const [i,seg] of segments.entries()){
    progress('Finding '+job.input,i,segments.length);
    try{
      await visitFrames(seg,job.start,job.end,(_stamp,rows,_fields,hi,fi)=>{
        for(const row of rows) {
          if(typeof row[fi]==='string'&&row[fi].trim().toUpperCase()===job.input && hexPattern.test(row[hi]))
            matches.add(row[hi].toLowerCase());
        }
      });
    }catch(e){notes.push(seg.file+': '+e.message);}
  }
  if(matches.size>1)throw Error('That callsign matched '+[...matches].join(', ')+'. Choose an aircraft address or a shorter time range.');
  if(!matches.size)throw Error('No snapshot matched '+job.input+' in the selected window. Check the date and time or search by aircraft address.'+
    (notes.length?' Some recordings could not be read. '+notes[0]:''));
  return [...matches][0];
}
async function snapshots(job,segments,address,notes) {
  const states=new Map(), samples=new Map();let scanned=0;
  for(const [i,seg] of segments.entries()){
    progress('Reading snapshots',i,segments.length);
    const hits=new Map();
    try{
      await visitFrames(seg,job.start,job.end,(stamp,rows,fields,hi)=>{
        if(states.has(stamp))return;
        const row=rows.find(r=>typeof r[hi]==='string'&&r[hi].toLowerCase()===address);
        if(!row){states.set(stamp,'aircraft_absent');return;}
        if(row.length!==fields.length)throw Error('Invalid target row');
        const core=Object.fromEntries(fields.map((k,j)=>[k,row[j]]));
        states.set(stamp,Number.isFinite(core.lat)&&Number.isFinite(core.lon)?null:'position_absent');
        const sample={ts_ms:stamp,core,detail:null,core_file:seg.file,detail_file:null};
        hits.set(stamp,sample);samples.set(stamp,sample);
      });
      scanned++;
    }catch(e){notes.push(seg.file+': '+e.message);}
    if(seg.detail && hits.size){
      try{
        const doc=await fetchArchive(seg.detail,{segment:true});
        for(const [t,aircraft] of doc.frames){
          const sample=hits.get(t),detail=aircraft?.[address];
          if(sample && detail && String(detail.hex).toLowerCase()===address){
            sample.detail=detail;sample.detail_file=seg.detail;
          }
        }
        const missing=[...hits.values()].filter(s=>!s.detail).length;
        if(missing)notes.push(seg.detail+': '+missing+' aircraft details missing');
      }catch(e){notes.push(seg.detail+': '+e.message);}
    }
  }
  return {states,samples:[...samples.values()].sort((a,b)=>a.ts_ms-b.ts_ms),scanned};
}
function gapsFor(states,job,cadence){
  if(!states.size)return [{kind:'no_archive_frames',start_ms:job.start,end_ms:job.end}];
  const gaps=[];let previous=job.start, current=null;
  function finish(){if(current)gaps.push(current);current=null;}
  for(const stamp of [...states.keys()].sort((a,b)=>a-b)){
    const kind=states.get(stamp);
    if(cadence>0 && stamp-previous>cadence*1500){
      finish();gaps.push({kind:'no_archive_frames',start_ms:previous,end_ms:stamp});
    }
    if(current&&current.kind!==kind)finish();
    if(kind){if(current)current.end_ms=stamp;else current={kind,start_ms:stamp,end_ms:stamp};}
    previous=stamp;
  }
  finish();
  if(cadence>0&&job.end-previous>cadence*1500)gaps.push({kind:'no_archive_frames',start_ms:previous,end_ms:job.end});
  return gaps;
}
const asHex=Array.from({length:256},(_,i)=>i.toString(16).toUpperCase().padStart(2,'0'));
function hex(bytes){return [...bytes].map(v=>asHex[v]).join('');}
function modeSCRC(bytes){
  let rem=0;
  for(const b of bytes){
    rem^=b<<16;
    for(let j=0;j<8;j++) rem=((rem<<1)^((rem&0x800000)?0xfff409:0))&0xffffff;
  }
  return rem;
}
const radioHeader='host_read_time_utc,host_read_epoch_us,aircraft_id,downlink_format,df18_control_field,beast_clock_hex,beast_signal_byte,message_hex\r\n';
function readRadio(bytes,seg,job,address) {
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
  if(bytes.length!==16+25*seg.count || texts.decode(bytes.subarray(0,8))!=='SWRADIO1' ||
     view.getUint32(8)*4294967296+view.getUint32(12)!==seg.minute)
    throw Error('Invalid radio header or recorded length');
  const other=address.startsWith('~'),wanted=parseInt(address.replace('~',''),16);
  const lines=[];let prior=-1,rejected=0,observed=false;
  for(let k=16;k<bytes.length;k+=25){
    const offset=view.getUint32(k), t=seg.minute*1000+offset;
    if(offset>=60000000||offset<prior||(prior===-1&&t!==seg.first))throw Error('Invalid packet timestamp');
    prior=offset;
    if(t<job.start*1000||t>=job.end*1000)continue;
    observed=true;
    const m=k+11,addr=bytes[m+1]*65536+bytes[m+2]*256+bytes[m+3];
    if(addr!==wanted)continue;
    const df=bytes[m]>>3, cf=bytes[m]&7;
    if(!((df===17&&!other)||(df===18&&cf===Number(other))))continue;
    const ticks=hex(bytes.subarray(k+4,k+10));
    if(ticks==='FF004D4C4154')continue;
    const msg=bytes.subarray(m,m+14);
    if(modeSCRC(msg)!==0){rejected++;continue;}
    const when=iso(Math.floor(t/1000)).slice(0,-1)+String(t%1000).padStart(3,'0')+'Z';
    lines.push([when,t,address,df,df===18?cf:'',ticks,bytes[k+10],hex(msg)].join(',')+'\r\n');
  }
  return {lines,rejected,observed};
}
async function radioFile(job,list,address,notes){
  const parts=[radioHeader], minutes=new Set();
  const stats={requested:job.raw,frames:0,segments_scanned:0,segments_skipped:0,minutes_with_radio:0,crc_rejected:0,warnings:[]};
  if(job.raw)for(const [i,seg] of list.entries()){
    progress('Reading radio messages',i,list.length);
    stats.segments_scanned++;
    try{
      const bytes=await fetchArchive(seg.file,{segment:true,bytes:true});
      const r=readRadio(bytes,seg,job,address);
      if(r.lines.length)parts.push(new Blob([r.lines.join('')]));
      stats.frames+=r.lines.length;stats.crc_rejected+=r.rejected;
      if(r.observed)minutes.add(seg.minute);
    }catch(e){
      stats.segments_skipped++;
      const note=seg.file+': '+e.message;
      stats.warnings.push(note);notes.push(note);
    }
  }
  stats.minutes_with_radio=minutes.size;
  return {blob:stats.frames?new Blob(parts):null,stats};
}
const stationParts = new Intl.DateTimeFormat('en-CA',{timeZone:AdsbStation.tz,year:'numeric',month:'2-digit',
  day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
function stationISO(ms){
  const p=Object.fromEntries(stationParts.formatToParts(ms).map(k=>[k.type,k.value]));
  const wall=p.year+'-'+p.month+'-'+p.day+'T'+p.hour+':'+p.minute+':'+p.second;
  const z=Math.round((Date.parse(wall+'Z')-Math.floor(ms/1000)*1000)/60000);
  return wall+'.'+String(ms%1000).padStart(3,'0')+(z<0?'-':'+')+
    String(Math.floor(Math.abs(z)/60)).padStart(2,'0')+':'+String(Math.abs(z)%60).padStart(2,'0');
}
function csvCell(v){
  if(v==null)return '';
  if(typeof v==='object')v=JSON.stringify(v);
  if(typeof v==='string'&&(/^\s*[=+@-]/.test(v)||/^[\t\r\n]/.test(v)))v="'"+v;
  const s=String(v);return /[,"\r\n]/.test(s)?'"'+s.replaceAll('"','""')+'"':s;
}
function dataCSV(samples) {
  const common=['hex','flight','lat','lon','alt','gs','track','seen','seen_pos','source'];
  const keys=(group)=>[...new Set(samples.flatMap(s=>Object.keys(s[group]||{})))].sort();
  const core=common.concat(keys('core').filter(k=>!common.includes(k))), detail=keys('detail');
  const lines=['\ufeff'+['time_station','time_utc','ts_ms',...core,...detail.map(k=>'detail.'+k)].map(csvCell).join(',')+'\r\n'];
  for(const s of samples)lines.push([stationISO(s.ts_ms),iso(s.ts_ms),s.ts_ms,...core.map(k=>s.core[k]),
    ...detail.map(k=>s.detail?.[k])].map(csvCell).join(',')+'\r\n');
  return new Blob(lines);
}
const crcTable=Uint32Array.from({length:256},(_,i)=>{
  let n=i;for(let b=0;b<8;b++)n=(n>>>1)^((n&1)?0xedb88320:0);
  return n>>>0;
});
async function zipEntries(files) {
  const local=[],directory=[]; let offset=0, directorySize=0;
  const now=new Date(), dosTime=now.getHours()<<11|now.getMinutes()<<5|now.getSeconds()>>1;
  const dosDate=(now.getFullYear()-1980)<<9|(now.getMonth()+1)<<5|now.getDate();
  for(const [name,blob] of files){
    if(blob.size>=0xffffffff)throw Error('This file exceeds the ZIP size limit. Shorten the time range.');
    const filename=encoder.encode(name);
    let crc=0xffffffff;
    const reader=blob.stream().getReader();
    while(true){
      const {done,value}=await reader.read();if(done)break;
      for(const b of value)crc=(crc>>>8)^crcTable[(crc^b)&255];
    }
    crc=(crc^0xffffffff)>>>0;
    let packed=blob,method=0,compressor;
    try{compressor=new CompressionStream('deflate-raw');}catch{}
    if(compressor){
      packed=await new Response(blob.stream().pipeThrough(compressor)).blob();
      method=8;
    }
    const header=new Uint8Array(30+filename.length),h=new DataView(header.buffer);
    h.setUint32(0,0x04034b50,true);h.setUint16(4,20,true);
    h.setUint16(8,method,true);h.setUint16(10,dosTime,true);h.setUint16(12,dosDate,true);
    h.setUint32(14,crc,true);h.setUint32(18,packed.size,true);h.setUint32(22,blob.size,true);
    h.setUint16(26,filename.length,true);header.set(filename,30);
    const central=new Uint8Array(46+filename.length),c=new DataView(central.buffer);
    c.setUint32(0,0x02014b50,true);c.setUint16(4,20,true);central.set(header.subarray(4,30),6);
    c.setUint32(42,offset,true);central.set(filename,46);
    local.push(header,packed);directory.push(central);
    offset+=header.length+packed.size;directorySize+=central.length;
    if(offset+directorySize>=0xffffffff)throw Error('The ZIP is too large. Shorten the time range.');
  }
  const end=new Uint8Array(22),e=new DataView(end.buffer);
  e.setUint32(0,0x06054b50,true);e.setUint16(8,files.length,true);e.setUint16(10,files.length,true);
  e.setUint32(12,directorySize,true);e.setUint32(16,offset,true);
  return new Blob([...local,...directory,end],{type:'application/zip'});
}
async function exportFlight(job){
  const {start,end,input,mode}=job;
  if(!Number.isSafeInteger(start)||!Number.isSafeInteger(end)||end<=start||
     !(mode==='icao'?hexPattern.test(input):mode==='callsign'&&/^[A-Z0-9]{1,8}$/.test(input)))
    throw Error('Enter an aircraft and a valid time range.');
  const warnings=[];
  const index=await catalog(start,end,warnings);
  const addr=mode==='callsign'?await lookup(job,index.segments,warnings):input.toLowerCase();
  const {states,samples,scanned}=await snapshots(job,index.segments,addr,warnings);
  const {blob,stats:radio}=await radioFile(job,index.radio,addr,warnings);
  if(!samples.length&&!radio.frames)throw Error('No saved observations or matching radio messages for '+input+
    ' in this time range.'+(warnings.length?' '+warnings[0]:''));
  const gaps=gapsFor(states,job,index.cadence);
  const details=samples.filter(s=>s.detail).length;
  const rows=samples.map(s=>{
    const row={...s.detail,...s.core,ts:s.ts_ms/1000};
    if([s.core.lat,s.core.lon,s.detail?.lat,s.detail?.lon].every(Number.isFinite)){
      row.lat=s.detail.lat;row.lon=s.detail.lon;
    }
    return row;
  });
  const positions=rows.filter(r=>Number.isFinite(r.lat)&&Number.isFinite(r.lon)).length;
  const notes=[...new Set(warnings)];
  const address=addr.toUpperCase();
  const meta={format:1,icao:address,requested_callsign:mode==='callsign'?input:null,timezone:AdsbStation.tz,
    start_utc_inclusive:iso(start),end_utc_exclusive:iso(end),start_station:stationISO(start),end_station:stationISO(end),
    stats:{frames:states.size,segments:scanned,sample_seconds:index.cadence??null,aircraft_samples:samples.length,
      position_samples:positions,detail_samples:details},radio,gaps,warnings:notes,samples,
    units:{ts_ms:'Unix milliseconds UTC at receiver snapshot',alt:'barometric feet or ground',gs:'knots',track:'degrees true',
      seen:'seconds since last message',seen_pos:'seconds since last position',lat:'degrees north',lon:'degrees east',rssi:'dBFS when available'}};
  const reportData={icao:address,start:start/1000,end:end/1000,receiver:[AdsbStation.lat,AdsbStation.lon],
    gap:45,rows,gaps,radio_count:radio.frames,radio_requested:job.raw,detail_count:details,warnings:notes,map:mapImage};
  const reportJSON=JSON.stringify(reportData).replace(/[&<>]/g,c=>({'<':'\\u003c','>':'\\u003e','&':'\\u0026'}[c]));
  const report=reportTemplate.replace('%%SNAPSHOTS%%',()=>reportJSON);
  progress('Creating the ZIP…');
  const files=[['report.html',new Blob([report])],['track.csv',dataCSV(samples)],
    ['observations.json',new Blob([JSON.stringify(meta,null,2)])]];
  if(blob)files.push(['radio.csv',blob]);
  return {zip:await zipEntries(files),address,samples:samples.length,positions,radio:radio.frames,warnings:notes.length};
}
self.onmessage=async({data})=>{
  try{self.postMessage(await exportFlight(data));}
  catch(e){self.postMessage({error:e.message||'Unable to read this recording.'});}
};
