'use strict';
(() => {
  const folder = './replay-archive/';
  const zone = AdsbStation.tz;
  const isoDay = /^\d{4}-\d{2}-\d{2}$/;
  const dayMS = 86400000;
  const gapMS = 25000;
  const trailMS = 90000;
  const station = [AdsbStation.lat, AdsbStation.lon];
  const $ = name => document.getElementById('replay-' + name);
  const finite = Number.isFinite;
  const wallFormatter = new Intl.DateTimeFormat('en-CA', {
    timeZone:zone,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'
  });
  const clock = new Intl.DateTimeFormat('en-US', {timeZone:zone,hour:'numeric',minute:'2-digit',second:'2-digit',timeZoneName:'short'});
  const fullClock = new Intl.DateTimeFormat('en-US', {timeZone:zone,year:'numeric',month:'short',day:'numeric',hour:'numeric',minute:'2-digit',second:'2-digit',timeZoneName:'short'});
  const fields = ['hex','flight','lat','lon','alt','gs','track','seen','seen_pos','source'];
  const manifests = new Map(), chunks = new Map();
  let open = false, job = null, playing = false, stream = null, locationInArchive = null;
  let navigationPending = false, playbackAvailable = false;
  let scrubTimer = 0, periodic = 0;
  let root = null, segments = [], cursor = null, currentFrame = null, nextPoint = null, selected = '';
  let latest = null, earliest = null, metadataJob = null, pollFailed = false;
  let mapHits = [], drawnTrail = [];
  const canvas = $('map').querySelector('canvas');
  const ctx = canvas.getContext('2d');
  const region = new Image();
  region.addEventListener('load', () => { if (open) drawMap(); });
  let pendingEvent=null;
  function resetJob() {
    pendingEvent=null;
    cancelDetailLoad(); showRecord(null,'');
    selectedRadioStamp=null; updatePacketBrowser();
    if (job) job.abort();
    clearTimeout(scrubTimer);
    job = new AbortController();
    locationInArchive=null;
    resetTracks();
    navigationPending=true;
    updatePlayButton();
    return job.signal;
  }
  function updatePlayButton() {
    $('play').disabled=!playbackAvailable || (navigationPending && !playing);
  }
  function pause() {
    playing = false;
    if (stream) {
      cancelAnimationFrame(stream.raf);
      stream.controller.abort();
      stream=null;
      if (open && currentFrame) updatePlaybackPanel();
    }
    $('play').textContent = 'Play';
    updatePlayButton();
  }
  function wall(ms) {
    const p = {};
    for (const item of wallFormatter.formatToParts(ms)) p[item.type] = item.value;
    return {date:p.year+'-'+p.month+'-'+p.day,time:p.hour+':'+p.minute+':'+p.second};
  }
  function candidates(day, time) {
    if (!isoDay.test(day) || !/^\d\d:\d\d(:\d\d)?$/.test(time)) return [];
    const padded = time.length === 5 ? time+':00' : time;
    const nominal = Date.parse(day+'T'+padded+'Z');
    if (!finite(nominal)) return [];
    const offsets = new Set();
    for (const delta of [-dayMS,0,dayMS]) {
      const instant = nominal+delta;
      const local = wall(instant);
      offsets.add(Date.parse(local.date+'T'+local.time+'Z')-instant);
    }
    return [...offsets].map(off => nominal-off).filter(stamp => {
      const actual=wall(stamp);
      return actual.date===day && actual.time===padded;
    }).sort((a,b)=>a-b);
  }
  function utcDay(ms) { return new Date(ms).toISOString().slice(0,10); }
  function dayBounds(day) {
    const following = utcDay(Date.parse(day+'T12:00:00Z')+dayMS);
    return [candidates(day,'00:00')[0],candidates(following,'00:00')[0]];
  }
  function foldOptions(matching, selectedStamp) {
    $('fold-label').hidden = matching.length < 2;
    if (matching.length < 2) return;
    const key = matching.join(',');
    if ($('fold').dataset.times !== key) {
      $('fold').replaceChildren(...matching.map(ms => new Option(clock.format(ms), String(ms))));
      $('fold').dataset.times = key;
    }
    if (finite(selectedStamp)) $('fold').value = String(Math.floor(selectedStamp/1000)*1000);
  }
  function markTime(ms) {
    const parts = wall(ms);
    // Preserve typed edits while the date or time control has focus.
    if (document.activeElement !== $('time')) $('time').value=parts.time;
    if (document.activeElement !== $('day')) $('day').value=parts.date;
    if (document.activeElement !== $('time') && document.activeElement !== $('fold')) {
      foldOptions(candidates(parts.date,parts.time),ms);
    }
    $('timestamp').textContent=clock.format(ms);
    $('scrub').setAttribute('aria-valuetext',fullClock.format(ms));
    $('scrub').value=String(ms);
    showRadioMinute(ms);
  }
  function status(text) { if ($('state').textContent!==text) $('state').textContent=text; }
  function errorMessage(error, signal) {
    if (signal.aborted || !open) return;
    pause();
    currentFrame=null; drawnTrail=[]; nextPoint=null; $('next').hidden=true;
    renderFrame();
    status(error.message + ' Use Latest recording or the dashboard refresh button to retry.');
  }
  async function readFile(url, signal, compressed=false) {
    signal.throwIfAborted();
    const request = new AbortController();
    const abort = () => request.abort();
    signal.addEventListener('abort',abort,{once:true});
    const timeout = setTimeout(abort,14000);
    try {
      const r = await fetch(url,{signal:request.signal,cache:'no-store'});
      if (!r.ok) throw Error('Archive request returned HTTP '+r.status+'.');
      if (!compressed) return await r.json();
      const data = new Uint8Array(await r.arrayBuffer());
      if (data[0]===31 && data[1]===139) {
        if (!window.DecompressionStream) throw Error('This browser cannot unpack the recording. Open Playback in a current browser.');
        const decoded = new Blob([data]).stream().pipeThrough(new DecompressionStream('gzip'));
        return await new Response(decoded).json();
      }
      return JSON.parse(new TextDecoder().decode(data));
    } catch (error) {
      if (request.signal.aborted && !signal.aborted) throw Error('The receiver took too long to send the recording.');
      throw error;
    } finally {
      signal.removeEventListener('abort',abort); clearTimeout(timeout);
    }
  }
  function remember(cache, key, value, maximum) {
    cache.delete(key); cache.set(key,value);
    if (cache.size>maximum) cache.delete(cache.keys().next().value);
    return value;
  }
  async function dayCatalog(day,signal) {
    if(manifests.has(day))return manifests.get(day);
    const obj=await readFile(folder+day+'/index.json',signal);
    if (obj.version!==1 || !Array.isArray(obj.segments)) throw Error('Unrecognized recording index.');
    const rows=obj.segments.filter(a=>Array.isArray(a)&&finite(a[0])&&finite(a[1])&&a[1]>=a[0]&&/^\d+\.json\.gz$/.test(a[2])).map(a=>({
      start:a[0],end:a[1],url:folder+day+'/'+a[2],
      detailUrl:finite(obj.details?.[a[2]]) && obj.details[a[2]]>0 ? folder+day+'/'+a[2].replace('.json.gz','.details.json.gz') : null
    })).sort((a,b)=>a.start-b.start);
    signal.throwIfAborted();
    const radio=new Map();
    for(const [file,meta] of Object.entries(obj.radio||{})) {
      const match=/^([0-9]{15,17})[.]radio[.]gz$/.exec(file);
      if(!match || !Array.isArray(meta) || !Number.isSafeInteger(meta[0]) || meta[0]<=0 ||
          !Number.isSafeInteger(meta[1]) || meta[1]<=0)continue;
      const micros=Number(match[1]), firstMs=Math.floor(micros/1000);
      if(!Number.isSafeInteger(micros) || utcDay(firstMs)!==day)continue;
      const minute=rawMinute(firstMs);
      if(!radio.has(minute))radio.set(minute,[]);
      radio.get(minute).push({url:folder+day+'/'+file,size:meta[0],count:meta[1],firstMs});
    }
    for(const files of radio.values())files.sort((a,b)=>a.url.localeCompare(b.url));
    return remember(manifests,day,{rows,radio},4);
  }
  async function daySegments(day,signal) {
    return (await dayCatalog(day,signal)).rows;
  }
  async function getChunk(seg,signal) {
    if(chunks.has(seg.url)) return chunks.get(seg.url);
    const file=await readFile(seg.url,signal,true);
    if (file.version!==1 || !Array.isArray(file.fields) || !Array.isArray(file.frames)) throw Error('Unrecognized recording format.');
    const ix=fields.map(f=>file.fields.indexOf(f));
    if (ix.some(i=>i<0)) throw Error('The recording has missing fields.');
    const standardOrder=ix.every((column,index)=>column===index);
    const frames=file.frames.filter(f=>Array.isArray(f)&&finite(f[0])&&Array.isArray(f[1]))
      .map(([stamp, rows])=>[stamp, standardOrder ? rows.filter(Array.isArray) : rows.filter(Array.isArray).map(row=>ix.map(i=>row[i]))])
      .sort((a,b)=>a[0]-b[0]);
    signal.throwIfAborted();
    if(!frames.length) throw Error('The recording contains an empty minute.');
    return remember(chunks,seg.url,frames,24);
  }
  function controls(available) {
    $('day').disabled=!root?.days.length; $('time').disabled=$('go').disabled=!root?.days.length;
    playbackAvailable=available; updatePlayButton();
    $('scrub').disabled=!available || segments[0].start===segments[segments.length-1].end;
  }
  const noRadioFiles=[];
  let requestedMinutes=null, radioLookup=null, radioLookupError=null;
  let lastRadioPaint='', selectedRadioStamp=null, packetState=null;
  function rawMinute(stamp) { return Math.floor(stamp/60000)*60000; }
  function radioFor(stamp) {
    return finite(stamp)?manifests.get(utcDay(stamp))?.radio.get(rawMinute(stamp))||noRadioFiles:noRadioFiles;
  }
  function updatePacketBrowser() {
    if(!window.StationReplayRadio)return;
    const stamp=selectedRadioStamp;
    const allowed=!!(open && selected && finite(stamp) && locationInArchive && (!playing || Number($('speed').value)<=10));
    const files=allowed?radioFor(stamp):noRadioFiles;
    if(packetState && packetState.selected===selected && packetState.stamp===stamp &&
        packetState.files===files && packetState.allowed===allowed)return;
    packetState={selected,stamp,files,allowed};
    window.StationReplayRadio.setContext(selected,stamp,files,allowed);
  }
  function cancelRadioLookup() {
    if(radioLookup)radioLookup.controller.abort();
    radioLookup=null;
  }
  function showRadioMinute(at=cursor) {
    if(!open || !root)return;
    $('radio-follow').hidden=requestedMinutes===null;
    const current=finite(at)?at:root.radioStatus?.lastMessageAt;
    const minutes=requestedMinutes ?? (finite(current)?[rawMinute(current)]:[]);
    const radioDays=Array.isArray(root.radioDays)?root.radioDays:[];
    const missing=minutes.map(utcDay).find(day=>radioDays.includes(day) && !manifests.has(day));
    if(radioLookup && radioLookup.day!==missing)cancelRadioLookup();
    const loadAllowed=requestedMinutes!==null || !playing || Number($('speed').value)<=10;
    if(missing && loadAllowed && !radioLookup && radioLookupError!==missing) {
      const request={day:missing,controller:new AbortController()};
      radioLookup=request;
      dayCatalog(missing,request.controller.signal).catch(()=>{
        if(radioLookup===request && !request.controller.signal.aborted)radioLookupError=missing;
      }).finally(()=>{
        if(radioLookup!==request)return;
        radioLookup=null;
        showRadioMinute();
        updatePacketBrowser();
      });
    }
    const files=minutes.flatMap(radioFor);
    let note;
    if(!minutes.length)note=requestedMinutes===null?'Choose a station minute to find original messages.':'This station time does not exist. Choose another minute.';
    else {
      const times=minutes.map(ms=>fullClock.format(ms)).join(' / ');
      const which=requestedMinutes===null?'Playback minute':'Selected minute';
      note=which+' · '+times;
      if(!files.length)note+=' · '+(missing
        ? (radioLookupError===missing?'Radio index unavailable. Refresh Playback to retry.':loadAllowed?'Loading radio index…':'Pause to check this minute.')
        : 'No original radio messages archived for this minute.');
    }
    setText($('radio-minute'),note);
    const list=$('radio-files'), key=files.map(f=>f.url).join('|');
    if(lastRadioPaint!==key) {
      lastRadioPaint=key;
      list.replaceChildren();
      for(const [i,f] of files.entries()) {
        const li=document.createElement('li'), link=document.createElement('a');
        link.href=f.url; link.download=f.url.split('/').pop();
        const part=files.length>1?' '+(i+1)+' of '+files.length:'';
        const label=f.size<1048576?Math.ceil(f.size/1024)+' KiB':(f.size/1048576).toFixed(1)+' MiB';
        link.textContent='Download radio recording'+part+' · '+clock.format(f.firstMs)+' · '+f.count.toLocaleString('en-US')+' messages · '+label;
        li.append(link);list.append(li);
      }
    }
    list.hidden=!files.length;
  }
  function showRadioStatus() {
    const status=root.radioStatus;
    const parts=[];
    if(typeof status?.connected==='boolean')parts.push('Receiver feed '+(status.connected?'connected':'disconnected'));
    if(finite(root.radioMessages))parts.push(root.radioMessages.toLocaleString('en-US')+' DF17/DF18 messages archived');
    if(finite(root.radioBytes))parts.push((root.radioBytes/1073741824).toLocaleString('en-US',{maximumFractionDigits:2})+' GiB compressed');
    if(finite(status?.lastMessageAt))parts.push('Last message '+fullClock.format(status.lastMessageAt));
    if(status?.connected===false && typeof status.lastError==='string' && status.lastError)parts.push(status.lastError);
    if(finite(status?.storageWriteErrors) && status.storageWriteErrors>0 && typeof status.lastStorageError==='string' && status.lastStorageError)parts.push('Last write error '+status.lastStorageError);
    if(status && [status.disconnects,status.bufferDroppedMessages,status.storageDroppedMessages,status.storageWriteErrors].some(v=>finite(v) && v>0)) {
      const counts=[];
      for(const [key,label] of [['disconnects','disconnects'],['bufferDroppedMessages','buffer drops'],['storageDroppedMessages','storage drops'],['storageWriteErrors','write errors']])
        if(finite(status[key]))counts.push(status[key].toLocaleString('en-US')+' '+label);
      parts.push(counts.join(', ')+' since recorder start');
    }
    setText($('radio-status'),parts.join(' · ')||'Original 1090 MHz message capture has no status yet.');
    showRadioMinute();
  }
  $('radio-find').addEventListener('submit',e=>{
    e.preventDefault();
    const [day,time]=$('radio-time').value.split('T');
    requestedMinutes=candidates(day,time||'').map(rawMinute);
    radioLookupError=null; showRadioMinute();
  });
  $('radio-follow').addEventListener('click',()=>{
    requestedMinutes=null; radioLookupError=null; showRadioMinute();
  });
  function archiveInfo() {
    if (!root) return;
    const gb=b=>finite(b)?(b/1073741824).toLocaleString('en-US',{maximumFractionDigits:2}):'—';
    let msg=gb(root.chargedBytes??root.bytes)+' GiB archived';
    if(finite(root.usableArchiveBytes))msg+=' · '+gb(root.usableArchiveBytes)+' GiB archive capacity at current disk usage';
    else if(finite(root.byteLimit))msg+=' of '+gb(root.byteLimit)+' GiB';
    if(finite(root.diskFreeBytes))msg+=' · '+gb(root.diskFreeBytes)+' GiB disk space available';
    if(finite(root.freeReserve))msg+=' · '+gb(root.freeReserve)+' GiB kept free';
    if(finite(latest)) {
      const age=Math.max(0,Math.floor((Date.now()-latest)/60000));
      msg+=' · Last recorded '+fullClock.format(latest)+(age>=5?' ('+age.toLocaleString('en-US')+' min ago)':'');
    }
    if(pollFailed) msg+=' · Last-known archive status; metadata refresh failed';
    if(finite(root.estimatedFullDays))msg+=' · Estimated retention at this recording rate '+Math.round(root.estimatedFullDays).toLocaleString('en-US')+' days';
    else if(finite(root.usableArchiveBytes)) {
      msg+=' · Retention estimate after 24 hours of snapshots and radio capture';
      if(finite(root.combinedSampledHours))msg+=' ('+root.combinedSampledHours.toLocaleString('en-US',{maximumFractionDigits:1})+' h recorded)';
    }
    $('archive-info').textContent=msg;
    showRadioStatus();
  }
  async function chooseDay(day,wanted,signal) {
    if (!isoDay.test(day)) return;
    const [start,end]=dayBounds(day);
    if(!finite(start)||!finite(end)) throw Error('Invalid station date.');
    controls(false); currentFrame=null; drawnTrail=[]; nextPoint=null; $('next').hidden=true; renderFrame();
    const days=[...new Set([utcDay(start),utcDay(end-1)])].filter(d=>root.days.includes(d));
    const pairs=await Promise.all(days.map(d=>daySegments(d,signal)));
    signal.throwIfAborted();
    segments=pairs.flat().filter(s=>s.end>=start && s.start<end).sort((a,b)=>a.start-b.start);
    $('day').value=day;
    if (!segments.length) {
      $('first').textContent=$('last').textContent=$('timestamp').textContent='—';
      cursor=null; status('No recordings for this station date. Choose another day.'); controls(false); return;
    }
    const first=Math.max(start,segments[0].start), last=Math.min(end-1,segments[segments.length-1].end);
    $('scrub').min=String(first); $('scrub').max=String(last);
    $('first').textContent=clock.format(first); $('last').textContent=clock.format(last);
    controls(true); await seek(wanted??first,signal);
  }
  async function catalog(signal) {
    const obj=await readFile(folder+'index.json',signal);
    if(obj.version!==1 || !Array.isArray(obj.days)) throw Error('Unrecognized archive index.');
    obj.days=obj.days.filter(d=>typeof d==='string'&&isoDay.test(d)).sort();
    return obj;
  }
  async function pollMetadata() {
    if(metadataJob || !root || !open)return;
    const snapshot=root;
    const pending=new AbortController(); metadataJob=pending;
    try {
      const obj=await catalog(pending.signal);
      if(!open || pending.signal.aborted || root!==snapshot)return;
      const oldLast=latest;
      if(finite(obj.last)) latest=obj.last;
      if(finite(obj.first)) earliest=obj.first;
      root=obj; pollFailed=false;
      if(!obj.days.length) { reload(true); return; }
      if(snapshot.radioMessages!==obj.radioMessages) {
        const activeDay=obj.radioDays?.at(-1);
        if(activeDay)manifests.delete(activeDay);
      }
      if(oldLast!==latest) {
        if(finite(oldLast)) manifests.delete(utcDay(oldLast));
        if(finite(latest)) manifests.delete(utcDay(latest));
      }
      if(finite(earliest)) $('day').min=wall(earliest).date;
      if(finite(latest)) $('day').max=wall(latest).date;
    } catch {
      if(!pending.signal.aborted && open && root===snapshot)pollFailed=true;
    } finally {
      if(metadataJob===pending)metadataJob=null;
      if(open)archiveInfo();
    }
  }
  async function readRoot(wantLatest,signal,event=null) {
    pendingEvent=event;
    status('Reading archive…');
    const obj=await catalog(signal);
    signal.throwIfAborted();
    root=obj; pollFailed=false; manifests.clear(); latest=obj.last??null; earliest=obj.first??null;
    if(!obj.days.length) {
      currentFrame=null; cursor=null; segments=[]; nextPoint=null; drawnTrail=[];
      $('first').textContent=$('last').textContent=$('timestamp').textContent='—'; $('next').hidden=true;
      if(event){selected=event.hex;markTime(event.ms);}
      status(event?'No Playback recording is available for this event yet. New minutes are published as they finish.':
        'Waiting for the first recording. New samples are published about once a minute.');
      controls(false); renderFrame(); archiveInfo(); return;
    }
    if(!finite(earliest)) earliest=(await daySegments(obj.days[0],signal))[0]?.start;
    if(!finite(latest)) {
      const latestDay=await daySegments(obj.days[obj.days.length-1],signal);
      latest=latestDay[latestDay.length-1]?.end;
    }
    if(!finite(earliest)||!finite(latest)) throw Error('No recorded times in the archive.');
    $('day').min=wall(earliest).date; $('day').max=wall(latest).date;
    archiveInfo();
    if(event){
      selected=event.hex;
      if(event.ms<earliest || event.ms>latest){
        currentFrame=null;cursor=event.ms;segments=[];nextPoint=null;drawnTrail=[];
        $('next').hidden=true;
        $('first').textContent=$('last').textContent='—';
        controls(false);markTime(event.ms);renderFrame();
        if(event.ms<earliest)pendingEvent=null;
        status(event.ms<earliest?'This event predates the oldest recording in Playback.':
          'This event is newer than the latest published recording. Playback will check again in a minute.');
        return;
      }
      pendingEvent=null;
    }
    const target=event ? event.ms : (wantLatest||!finite(cursor)||cursor<earliest||cursor>latest ? latest : cursor);
    await chooseDay(wall(target).date,target,signal);
  }
  async function navigate(action,signal) {
    try {
      await action(signal);
    } catch(error) {
      errorMessage(error,signal);
    } finally {
      if(signal===job.signal && !signal.aborted) {
        navigationPending=false; updatePlayButton();
      }
    }
  }
  function start(action) {
    navigate(action,resetJob());
  }
  function reload(latestRequested=false,event=latestRequested?null:pendingEvent) {
    if (!open) return;
    if(metadataJob)metadataJob.abort();
    failedDetailUrl=null; radioLookupError=null; cancelRadioLookup();
    pause(); start(signal=>readRoot(latestRequested,signal,event));
  }
  function segmentAt(ms) {
    let lo=0,hi=segments.length;
    while(lo<hi) {
      const mid=(lo+hi)>>1;
      if(segments[mid].start<=ms)lo=mid+1; else hi=mid;
    }
    return lo-1;
  }
  async function seek(ms,signal) {
    if (!segments.length || !finite(ms)) return;
    cursor=ms; markTime(ms); nextPoint=null; $('next').hidden=true;
    const i=segmentAt(ms);
    const seg=segments[i];
    let frame=null, frames=null;
    if(seg && ms-seg.end<=gapMS && ms<=segments[segments.length-1].end) {
      frames=await getChunk(seg,signal);
      signal.throwIfAborted();
      for (const f of frames) {
        if(f[0]>ms) {nextPoint=f[0]; break;}
        frame=f;
      }
    }
    if(nextPoint==null && segments[i+1]) nextPoint=segments[i+1].start;
    // Show a frame only while the recorder is still supplying nearby samples.
    if(frame && (ms-frame[0]>=gapMS || (finite(nextPoint) && nextPoint-frame[0]>gapMS && ms-frame[0]>=(root.sampleSeconds||10)*1000))) frame=null;
    if(frame)await loadTrackHistory(frame,i,signal);
    signal.throwIfAborted();
    currentFrame=frame;
    locationInArchive=frame?{index:i, frames, offset:frames.indexOf(frame)}:null;
    drawnTrail=[];
    drawPlayback(frame,null,0);
    renderFrame();
    if (!frame) {
      pause();
      $('next').hidden=nextPoint==null;
      status('No recording at this time. '+(nextPoint==null?'End of this day’s recordings.':'There is a gap before the next recorded frame.'));
      return;
    }
    status('Recorded frame · '+clock.format(frame[0])+' · '+frame[1].length+' aircraft heard');
    if(selected) refreshTrail(signal).catch(()=>{});
    if(playing) beginPlayback();
  }
  function updatePlaybackPanel() {
    markTime(cursor);
    renderRows(); renderDetails();
    status('Recorded frame · '+clock.format(currentFrame[0])+' · '+currentFrame[1].length+' aircraft heard');
  }
  function prefetch(session) {
    const index=locationInArchive.index;
    // Keep enough compressed minutes in flight for fast playback over a WAN.
    const lookahead=Math.min(12,Math.max(2,Math.ceil(Number($('speed').value)/60)+2));
    for(let i=index+1; i<segments.length && i<=index+lookahead; i++) {
      if(segments[i].start-segments[i-1].end>gapMS)break;
      const segment=segments[i];
      if(chunks.has(segment.url)||session.loading.has(segment.url)||session.errors.has(segment.url))continue;
      if(session.loading.size>=4)break;
      session.loading.add(segment.url);
      getChunk(segment,session.controller.signal).catch(error=>{
        if(!session.controller.signal.aborted)session.errors.set(segment.url,error);
      }).finally(()=>{
        session.loading.delete(segment.url);
        if(session===stream)prefetch(session);
      });
    }
  }
  function endAtGap(nextStamp) {
    pause();
    cursor=currentFrame[0]+(root.sampleSeconds||10)*1000;
    currentFrame=null; locationInArchive=null; nextPoint=nextStamp; drawnTrail=[]; resetTracks();
    markTime(cursor); drawPlayback(null,null,0); renderFrame();
    $('next').hidden=false;
    status('No recording at this time. There is a gap before the next recorded frame.');
  }
  function playTick(session, now) {
    if(session!==stream || !playing || !open)return;
    const interval=1000/Number($('hz').value);
    // Keep fractional refresh intervals on 60, 90, 120 and 144 Hz displays.
    if(now+0.5<session.nextPaint) {
      session.raf=requestAnimationFrame(t=>playTick(session,t)); return;
    }
    const elapsed=Math.max(0,now-session.last);
    session.last=now;
    session.nextPaint+=Math.max(1,Math.floor((now+0.5-session.nextPaint)/interval)+1)*interval;
    const target=cursor+(session.buffering?0:elapsed*Number($('speed').value));
    let following=null, waiting=false;
    while(true) {
      const loc=locationInArchive, nextSeg=segments[loc.index+1];
      const inside=loc.offset+1<loc.frames.length;
      const frames=inside?loc.frames:(nextSeg && chunks.get(nextSeg.url));
      const offset=inside?loc.offset+1:0;
      following=frames?.[offset]||null;
      nextPoint=following?.[0]??nextSeg?.start??null;
      if(nextPoint===null) {
        cursor=currentFrame[0]; drawPlayback(currentFrame,null,0); pause();
        status('Reached the last recorded frame for this day.'); return;
      }
      if(nextPoint-currentFrame[0]>gapMS) {
        following=null;
        if(target>=currentFrame[0]+(root.sampleSeconds||10)*1000){endAtGap(nextPoint);return;}
        break;
      }
      if(!following) {
        // Freeze at the last drawable report until its neighbor is available.
        // Resume with a new wall-clock baseline so no recording time is lost.
        const error=session.errors.get(nextSeg.url);
        if(error){errorMessage(error,session.controller.signal);return;}
        cursor=Math.max(cursor,currentFrame[0]);
        waiting=true; break;
      }
      if(target<nextPoint)break;
      currentFrame=following; trackFrame(following);
      if(inside)loc.offset=offset;
      else {locationInArchive={index:loc.index+1,frames,offset};prefetch(session);}
    }
    if(!waiting)cursor=target;
    const blend=following?Math.max(0,Math.min(1,(cursor-currentFrame[0])/(following[0]-currentFrame[0]))):0;
    drawPlayback(currentFrame,following,blend);
    if(now-session.lastPanel>=250 || waiting!==session.buffering) {
      updatePlaybackPanel();
      if(waiting)status('Buffering the next recorded minute…');
      if(selected && session.lastTrail!==currentFrame[0]){
        session.lastTrail=currentFrame[0];
        refreshTrail(session.controller.signal).catch(()=>{});
      }
      session.lastPanel=now;
    }
    session.buffering=waiting;
    session.raf=requestAnimationFrame(t=>playTick(session,t));
  }
  function beginPlayback() {
    if(stream || !locationInArchive || !playing)return;
    const now=performance.now();
    const session={controller:new AbortController(), loading:new Set(), errors:new Map(),
      last:now, nextPaint:now, lastPanel:-Infinity, lastTrail:null, buffering:false, raf:0};
    stream=session;
    prefetch(session);
    session.raf=requestAnimationFrame(t=>playTick(session,t));
  }
  function togglePlay() {
    if(playing) { pause(); return; }
    if(navigationPending || !playbackAvailable || !segments.length) return;
    playing=true; $('play').textContent='Pause';
    renderDetails();
    if(!currentFrame && finite(nextPoint)) {start(signal=>seek(nextPoint,signal)); return;}
    if(!currentFrame || !finite(nextPoint)) {
      // At high rates offer at least thirty wall-clock seconds where available.
      const last=segments[segments.length-1].end;
      const span=Math.max(600000,30000*Number($('speed').value));
      let tail=segments.length-1;
      while(tail>0 && segments[tail].start-segments[tail-1].end<=gapMS && segments[tail].start>last-span) tail--;
      start(signal=>seek(Math.max(segments[tail].start,last-span),signal));
      return;
    }
    beginPlayback();
  }
  function wallSeek() {
    const times=candidates($('day').value,$('time').value);
    pause();
    if (!times.length) {
      foldOptions(times); status('This station time does not exist or is incomplete. Choose another time.'); return;
    }
    foldOptions(times);
    const target=times.length>1?Number($('fold').value):times[0];
    start(signal=>chooseDay($('day').value,target,signal));
  }
  function hasPos(row) { return finite(row[2]) && finite(row[3]); }
  function flight(row) { return String(row[1]||row[0]).trim(); }
  function altitude(alt) { return alt==='ground'?'Ground':finite(alt)?alt.toLocaleString('en-US')+' ft':'—'; }
  function source(row) { return hasPos(row)?String(row[9]&&row[9]!=='unknown'?row[9]:'plotted').toUpperCase():'Unlocated'; }
  const tableRows=new Map();
  let lastListFrame, lastSearch, lastSelection;
  function setText(node,value) { if(node.textContent!==value)node.textContent=value; }
  function renderRows() {
    const body=$('list').tBodies[0];
    const rows=currentFrame?.[1]||[];
    const search=$('search').value.trim().toUpperCase();
    if(currentFrame===lastListFrame && search===lastSearch && selected===lastSelection)return;
    lastListFrame=currentFrame; lastSearch=search; lastSelection=selected;
    const focusKey=body.contains(document.activeElement)?document.activeElement.dataset.hex:null;
    const sorted=rows.filter(row=>!search||flight(row).toUpperCase().includes(search)||String(row[0]).toUpperCase().includes(search))
      .slice().sort((a,b)=>flight(a).localeCompare(flight(b)));
    const wanted=new Set(sorted.map(row=>String(row[0])));
    for(const [id,item] of tableRows) {
      if(!wanted.has(id)) { item.tr.remove(); tableRows.delete(id); }
    }
    for(let i=0;i<sorted.length;i++) {
      const row=sorted[i], id=String(row[0]);
      let item=tableRows.get(id);
      if(!item) {
        const tr=document.createElement('tr'), button=document.createElement('button');
        button.type='button'; button.dataset.hex=id;
        tr.insertCell().append(button);
        item={tr,button,alt:tr.insertCell(),src:tr.insertCell()};
        tableRows.set(id,item);
      }
      const name=flight(row), active=id===selected;
      if(item.name!==name) {
        item.name=name; setText(item.button,name);
        item.button.title='Inspect '+name+' ('+id.toUpperCase()+')';
      }
      if(item.active!==active) {
        item.active=active; item.tr.classList.toggle('is-selected',active);
        item.button.setAttribute('aria-pressed',String(active));
      }
      if(item.altitude!==row[4]) { item.altitude=row[4]; setText(item.alt,altitude(row[4])); }
      setText(item.src,source(row));
      const at=body.children[i];
      if(at!==item.tr)body.insertBefore(item.tr,at||null);
    }
    const focused=focusKey&&tableRows.get(focusKey)?.button;
    if(focused && focused!==document.activeElement)focused.focus({preventScroll:true});
    setText($('count'),rows.length+' aircraft');
    $('empty').hidden=!!sorted.length;
    $('empty').textContent=!currentFrame?'No frame selected.':rows.length?'No matching aircraft.':'No aircraft heard in this frame.';
  }
  // A core frame always drives the map. Fetch one matching rich minute only when
  // someone is inspecting a track. Original compact recordings have no detail URL.
  let detailLoad=null, detailMinute=null, failedDetailUrl=null, shownRecord=null;
  const detailGroups=[
    ['Receiver', [
      ['rssi','Signal strength','dBFS'],['messages','Messages received'],['seen','Since last message','s'],
      ['seen_pos','Since last position','s'],['type','Best source']]],
    ['Flight', [
      ['flight','Callsign'],['hex','Address'],['gs','Ground speed','kt'],['track','Ground track','°'],
      ['alt_baro','Barometric altitude','ft'],['alt_geom','Geometric altitude','ft'],
      ['baro_rate','Barometric climb','ft/min'],['geom_rate','Geometric climb','ft/min'],
      ['ias','Indicated airspeed','kt'],['tas','True airspeed','kt'],['mach','Mach'],
      ['mag_heading','Magnetic heading','°'],['true_heading','True heading','°'],
      ['track_rate','Turn rate','°/s'],['roll','Roll','°'],['lat','Latitude','°'],['lon','Longitude','°'],
      ['squawk','Squawk'],['emergency','Emergency'],['category','Emitter category']]],
    ['Navigation', [
      ['nav_qnh','Altimeter setting','hPa'],['nav_altitude_mcp','Selected altitude (MCP)','ft'],
      ['nav_altitude_fms','Selected altitude (FMS)','ft'],['nav_heading','Selected heading','°'],
      ['nav_modes','Engaged modes']]],
    ['Position quality', [
      ['version','ADS-B version'],['nic','NIC'],['rc','Containment radius','m'],
      ['nac_p','NACp'],['nac_v','NACv'],['sil','SIL'],['sil_type','SIL basis'],
      ['gva','GVA'],['sda','SDA'],['nic_baro','Barometric NIC']]],
    ['Decoder calculations', [
      ['wd','Wind direction','°'],['ws','Wind speed','kt'],['oat','Static air temperature','°C'],
      ['tat','Total air temperature','°C']]],
    ['Aircraft database', [
      ['r','Registration'],['t','Type code'],['desc','Type description']]]
  ];
  const sourceNames={adsb_icao:'ADS-B / Mode S (ICAO)', adsb_icao_nt:'ADS-B (non-transponder)',
    adsb_other:'ADS-B (non-ICAO)', adsr_icao:'ADS-R (ICAO)', adsr_other:'ADS-R (non-ICAO)',
    tisb_icao:'TIS-B (ICAO)', tisb_other:'TIS-B (non-ICAO)', tisb_trackfile:'TIS-B (track file)',
    mode_s:'Mode S', mlat:'MLAT', adsc:'ADS-C', other:'Other'};
  function detailValue(record,key,unit) {
    const value=record[key];
    if(key==='type' && typeof value==='string' && Object.hasOwn(sourceNames,value))return sourceNames[value];
    if(Array.isArray(value))return value.join(', ');
    if(typeof value!=='number')return String(value).trim();
    const text=value.toLocaleString('en-US',{maximumFractionDigits:key==='lat'||key==='lon'?6:3});
    return unit?text+(unit==='°'?'':' ')+unit:text;
  }
  function showRecord(record,note) {
    const noteEl=$('detail-note');
    setText(noteEl,note); noteEl.hidden=!note;
    if(record===shownRecord)return;
    shownRecord=record;
    const fieldsEl=$('detail-fields'), rawEl=$('detail-all');
    fieldsEl.replaceChildren(); fieldsEl.hidden=!record; rawEl.hidden=!record;
    $('detail-json').textContent='';
    if(!record)return;
    for(const [title,group] of detailGroups) {
      const list=document.createElement('dl');
      for(const [key,label,unit] of group) {
        if(!Object.hasOwn(record,key) || record[key]==null || record[key]==='' ||
           (Array.isArray(record[key]) && !record[key].length))continue;
        const item=document.createElement('div'), name=document.createElement('dt'), val=document.createElement('dd');
        const origin=['mlat','tisb'].filter(s=>Array.isArray(record[s]) && record[s].includes(key))
          .map(s=>s==='mlat'?'MLAT':'TIS-B').join(' / ');
        name.textContent=label;
        val.textContent=detailValue(record,key,unit)+(origin?' · '+origin:'');
        item.append(name,val); list.append(item);
      }
      if(list.childElementCount) {
        const h=document.createElement('h3'); h.textContent=title; fieldsEl.append(h,list);
      }
    }
    rawEl.querySelector('summary').textContent='All recorded fields ('+Object.keys(record).length+')';
    if(rawEl.open)$('detail-json').textContent=JSON.stringify(record,null,2);
  }
  function aircraftIconMetadata(id, row, stamp) {
    return window.StationAircraftMetadata.lookup(id,stamp);
  }
  function cancelDetailLoad() {
    if(detailLoad)detailLoad.controller.abort();
    detailLoad=null;
  }
  function richDetails(stamp) {
    selectedRadioStamp=stamp; updatePacketBrowser();
    const inspecting=!!selected && finite(stamp);
    const show=(record,note)=>showRecord(inspecting?record:null,inspecting?note:'');
    const target=inspecting?stamp:currentFrame?.[0];
    if(!open || !finite(target) || !locationInArchive) {
      cancelDetailLoad(); show(null,''); return;
    }
    if(playing && Number($('speed').value)>10) {
      cancelDetailLoad(); show(null,'Pause or select 10× or slower to inspect the full recording.'); return;
    }
    const seg=segments[segmentAt(target)], url=seg?.detailUrl;
    if(!url || target>seg.end) {
      cancelDetailLoad(); show(null,'Original recording · basic aircraft fields only.'); return;
    }
    if(detailLoad && detailLoad.url!==url)cancelDetailLoad();
    if(detailMinute?.url===url) {
      if(!inspecting){show(null,'');return;}
      const rows=detailMinute.byStamp.get(stamp);
      const hasRecord=rows && Object.hasOwn(rows,selected);
      const data=hasRecord?rows[selected]:null;
      const record=data && typeof data==='object' && !Array.isArray(data)?data:null;
      show(record,record?'Receiver snapshot · '+clock.format(stamp):'No extended fields in this snapshot for this aircraft.');
      return;
    }
    if(failedDetailUrl===url) {
      show(null,'Extended fields unavailable. Refresh Playback to retry.'); return;
    }
    show(null,'Loading recorded aircraft details…');
    if(detailLoad)return;
    const controller=new AbortController(), request={url,controller}; detailLoad=request;
    readFile(url,controller.signal,true).then(data=>{
      if(detailLoad!==request)return;
      if(data.version!==1 || !Array.isArray(data.frames))throw Error('Unknown detail format.');
      const byStamp=new Map();
      for(const pair of data.frames) {
        if(Array.isArray(pair) && finite(pair[0]) && pair[1] && typeof pair[1]==='object' && !Array.isArray(pair[1]))
          byStamp.set(pair[0],pair[1]);
      }
      detailMinute={url,byStamp};
      window.StationAircraftMetadata.archived(byStamp);
    }).catch(()=>{
      if(detailLoad===request && !controller.signal.aborted)failedDetailUrl=url;
    }).finally(()=>{
      if(detailLoad!==request)return;
      detailLoad=null;
      if(open && !controller.signal.aborted)renderDetails();
    });
  }
  $('detail-all').addEventListener('toggle',()=>{
    $('detail-json').textContent=shownRecord && $('detail-all').open?JSON.stringify(shownRecord,null,2):'';
  });
  function renderDetails() {
    const observed=currentFrame?.[1].find(r=>String(r[0])===selected);
    if(!selected) {
      setText($('selection'),'Aircraft details'); setText($('detail'),'Select an aircraft on the map or in the list.');
      richDetails(null); return;
    }
    const estimate=replayEstimate(selected), row=observed||estimate?.row;
    if(!row) {
      setText($('selection'),selected.toUpperCase());
      setText($('detail'),'This aircraft is absent from the selected frame.');
      richDetails(null); return;
    }
    setText($('selection'),flight(row)+(flight(row).toUpperCase()!==selected.toUpperCase()?' · '+selected.toUpperCase():''));
    const recordedStamp=estimate?.stamp??currentFrame[0];
    const appearance=aircraftIconMetadata(selected,estimate?.row??row,recordedStamp);
    const icon=window.StationPlaneIcons.resolve(appearance);
    const details=[icon.label];
    if(!finite(row[6]))details.push('Track unavailable');
    if(estimate) {
      details.push('Estimated position '+estimate.lat.toFixed(3)+'°, '+estimate.lon.toFixed(3)+'°',
        Math.max(0,Math.round((cursor-estimate.fixTime)/1000))+' s after last fix');
    }
    if(!observed && estimate)details.push('Last observation '+clock.format(estimate.stamp));
    details.push(altitude(row[4]),finite(row[5])?Math.round(row[5])+' kt':null,
      finite(row[6])?Math.round(row[6])+'° track':null);
    if(hasPos(row)) {
      const [east,south]=projected(row[2],row[3]);
      const range=Math.hypot(east,south);
      const bearing=(Math.atan2(east,-south)/rad+360)%360;
      details.push('Recorded at '+row[2].toFixed(3)+'°, '+row[3].toFixed(3)+'°',source(row),
        range.toFixed(1)+' NM from station'+(range>0.01?' at '+(Math.round(bearing)%360)+'° true':''),
        finite(row[8])?'position age '+Math.round(row[8])+' s':null,'Trail · previous 90 s');
    } else {
      details.push('Heard without a recent position');
    }
    setText($('detail'),details.filter(s=>s&&s!=='—').join(' · '));
    richDetails(observed?currentFrame[0]:estimate.stamp);
  }
  const rad=Math.PI/180, baseLat=station[0]*rad, cosBase=Math.cos(baseLat), sinBase=Math.sin(baseLat);
  function projected(lat,lon) {
    const delta=(lon-station[1])*rad, angle=lat*rad;
    const east=Math.cos(angle)*Math.sin(delta);
    const north=cosBase*Math.sin(angle)-sinBase*Math.cos(angle)*Math.cos(delta);
    const dot=sinBase*Math.sin(angle)+cosBase*Math.cos(angle)*Math.cos(delta);
    const arc=Math.atan2(Math.hypot(east,north),dot);
    const scale=arc?3440.065*arc/Math.sin(arc):3440.065;
    return [east*scale,-north*scale];
  }
  const background=document.createElement('canvas');
  const baseCtx=background.getContext('2d');
  const homeRadius=250, minRadius=3, maxRadius=400;
  const regionHalfWidth=540, regionHalfHeight=440;
  const camera={east:0,south:0,radius:homeRadius};
  let iconScale=1, viewPaint=0, regionStarted=false, regionVectors=null, lastBase=null;
  const sizeInput=$('plane-size');
  const sizeKey='adsb-platform.replay.plane-size';
  function setPlaneSize(percent) {
    iconScale=percent/100;
    sizeInput.value=String(percent);
    sizeInput.setAttribute('aria-valuetext',percent+' percent');
    $('plane-size-value').textContent=percent+'%';
  }
  let savedPercent=100;
  try {
    const saved=Number(localStorage.getItem(sizeKey));
    if(saved>=50 && saved<=200)savedPercent=Math.round(saved/5)*5;
  } catch { /* The slider also works when storage is unavailable. */ }
  setPlaneSize(savedPercent);
  function queueMapPaint() {
    if(viewPaint || !open)return;
    viewPaint=requestAnimationFrame(()=>{viewPaint=0; drawMap();});
  }
  function clamp(value,low,high) {return Math.max(low,Math.min(high,value));}
  function mapScale(w,h,radius) {return Math.min(w,h)/(2*radius);}
  function constrainCamera(w,h) {
    const scale=mapScale(w,h,camera.radius);
    if(!scale)return;
    const eastLimit=Math.max(0,regionHalfWidth-w/(2*scale));
    const southLimit=Math.max(0,regionHalfHeight-h/(2*scale));
    camera.east=clamp(camera.east,-eastLimit,eastLimit);
    camera.south=clamp(camera.south,-southLimit,southLimit);
  }
  // Keep the ground point under the old anchor at the new anchor during wheel,
  // drag and pinch. Projection coordinates are always measured from the station.
  function moveCamera(from,to,zoom=1) {
    const w=canvas.clientWidth,h=canvas.clientHeight;
    if(!w || !h || !finite(zoom) || zoom<=0)return;
    const oldScale=mapScale(w,h,camera.radius);
    camera.radius=clamp(camera.radius/zoom,minRadius,maxRadius);
    const newScale=mapScale(w,h,camera.radius);
    camera.east+=(from.x-w/2)/oldScale-(to.x-w/2)/newScale;
    camera.south+=(from.y-h/2)/oldScale-(to.y-h/2)/newScale;
    constrainCamera(w,h);
    $('zoom-in').disabled=camera.radius<=minRadius;
    $('zoom-out').disabled=camera.radius>=maxRadius;
    queueMapPaint();
  }
  function zoomCenter(zoom) {
    const center={x:canvas.clientWidth/2,y:canvas.clientHeight/2};
    moveCamera(center,center,zoom);
  }
  function resetView() {
    camera.east=0;camera.south=0;camera.radius=homeRadius;
    $('zoom-in').disabled=false;$('zoom-out').disabled=false;
    queueMapPaint();
  }
  // The original SVG stores both positions and text size in nautical miles.
  // Draw its vectors with screen-sized labels and strokes when the map is enlarged.
  async function loadRegion() {
    if(regionStarted)return;
    regionStarted=true;
    const url='replay-region.svg';
    try {
      if(typeof Path2D==='undefined')throw Error();
      const response=await fetch(url);
      if(!response.ok)throw Error();
      const doc=new DOMParser().parseFromString(await response.text(),'image/svg+xml');
      if(doc.documentElement.localName!=='svg')throw Error();
      const shapes=Array.from(doc.querySelectorAll('g')).map(group=>({
        path:new Path2D(Array.from(group.querySelectorAll('path'),p=>p.getAttribute('d')).join(' ')),
        fill:group.getAttribute('fill'),stroke:group.getAttribute('stroke'),
        width:Number(group.getAttribute('stroke-width'))||1
      }));
      const places=Array.from(doc.querySelectorAll('circle')).flatMap(point=>{
        const label=point.nextElementSibling;
        return label?.localName==='text'?[{x:Number(point.getAttribute('cx')),y:Number(point.getAttribute('cy')),name:label.textContent}]:[];
      });
      if(!shapes.length)throw Error();
      regionVectors={shapes,places};
      queueMapPaint();
    } catch {region.src=url;}
  }
  function paintRegion(b,x0,y0,scale,w,h) {
    if(!regionVectors) {
      if(region.complete && region.naturalWidth)b.drawImage(region,x0-540*scale,y0-440*scale,1080*scale,880*scale);
      return;
    }
    b.save();
    b.translate(x0,y0); b.scale(scale,scale);
    b.beginPath(); b.rect(-regionHalfWidth,-regionHalfHeight,2*regionHalfWidth,2*regionHalfHeight); b.clip();
    b.lineJoin='round';
    for(const s of regionVectors.shapes) {
      if(s.fill && s.fill!=='none') {b.fillStyle=s.fill;b.fill(s.path);}
      b.strokeStyle=s.stroke;b.lineWidth=s.width/scale;b.stroke(s.path);
    }
    b.restore();
    b.font='10px Arial, sans-serif'; b.textAlign='left'; b.lineWidth=2.5; b.strokeStyle='#1d1d1b';
    const labels=[];
    for(const place of regionVectors.places) {
      const x=x0+place.x*scale,y=y0+place.y*scale;
      if(x<0 || y<0 || x>w || y>h)continue;
      const end=x+5+b.measureText(place.name).width;
      if(labels.some(box=>Math.abs(y-box.y)<13 && x<box.end+4 && end+4>box.x))continue;
      labels.push({x,y,end});
      b.fillStyle='#b1aaa0';b.beginPath();b.arc(x,y,1.5,0,2*Math.PI);b.fill();
      b.strokeText(place.name,x+4,y-3);b.fillStyle='#c9c3ba';b.fillText(place.name,x+4,y-3);
    }
  }
  // A 1/2/5 distance keeps the scale bar and receiver ring labels readable at any zoom.
  function stepNm(limit) {
    const power=10**Math.floor(Math.log10(limit)), fraction=limit/power;
    return (fraction>=5?5:fraction>=2?2:1)*power;
  }
  function paintBackground(w,h,dpr,radius,scale,x0,y0) {
    const source=regionVectors||!!(region.complete && region.naturalWidth);
    if(lastBase && lastBase.w===w && lastBase.h===h && lastBase.dpr===dpr && lastBase.radius===radius &&
       lastBase.x===x0 && lastBase.y===y0 && lastBase.source===source)return;
    lastBase={w,h,dpr,radius,x:x0,y:y0,source};
    if(background.width!==canvas.width)background.width=canvas.width;
    if(background.height!==canvas.height)background.height=canvas.height;
    const b=baseCtx;
    b.setTransform(dpr,0,0,dpr,0,0);
    b.fillStyle='#1d1d1b'; b.fillRect(0,0,w,h);
    paintRegion(b,x0,y0,scale,w,h);
    b.font='10px Arial, sans-serif'; b.textAlign='left'; b.strokeStyle='#7a7167'; b.lineWidth=1; b.fillStyle='#c2b9ae';
    b.setLineDash([3,5]);
    const step=stepNm(radius/3);
    const nearest=Math.hypot(Math.max(0,-x0,x0-w),Math.max(0,-y0,y0-h))/scale;
    const farthest=Math.hypot(Math.max(Math.abs(x0),Math.abs(w-x0)),Math.max(Math.abs(y0),Math.abs(h-y0)))/scale;
    for(let ring=Math.max(1,Math.ceil(nearest/step));ring*step<=farthest;ring++){
      const distance=ring*step;
      b.beginPath();b.arc(x0,y0,distance*scale,0,2*Math.PI);b.stroke();
      b.fillText(Number(distance.toFixed(2))+' NM',x0+4,y0-distance*scale-3);
    }
    b.setLineDash([]); b.fillStyle='#f0ece4'; b.textAlign='right';b.fillText('N ↑',w-10,17);b.textAlign='left';
    b.strokeStyle='#f0ece4'; b.fillStyle='#292724'; b.lineWidth=1.5;
    b.beginPath();b.arc(x0,y0,3.5,0,2*Math.PI);b.fill();b.stroke();
    b.font='bold 10px Arial, sans-serif'; b.lineWidth=3; b.strokeStyle='#1d1d1b';b.strokeText('Station',x0+6,y0+10);
    b.fillStyle='#f0ece4';b.fillText('Station',x0+6,y0+10);
    const distance=stepNm(75/scale), length=distance*scale, end=h-10;
    b.fillStyle='#1d1d1b';b.fillRect(6,end-18,Math.max(42,length+12),23);
    b.strokeStyle='#d3cdc3';b.lineWidth=1.5;b.beginPath();b.moveTo(11,end-3);b.lineTo(11,end);
    b.lineTo(11+length,end);b.lineTo(11+length,end-3);b.stroke();
    b.font='10px Arial, sans-serif';b.fillStyle='#f0ece4';b.fillText(Number(distance.toFixed(2))+' NM',11,end-5);
  }
  const frameGeometry=new WeakMap(), noMarkers=[];
  function geometry(frame) {
    let result=frameGeometry.get(frame);
    if(result)return result;
    result={markers:[],byId:new Map()};
    for(const row of frame[1]) {
      if(!hasPos(row))continue;
      const [x,y]=projected(row[2],row[3]), id=String(row[0]);
      const marker={id,x,y,row,stamp:frame[0],hit:[0,0,id,0]};
      result.markers.push(marker); result.byId.set(id,marker);
    }
    frameGeometry.set(frame,result);
    return result;
  }
  // Use adjacent snapshots with recent, advancing fixes of the same position source.
  // Project both observed endpoints once. The archive, table, and trail retain their recorded values.
  const knownSource=/^(adsb|adsr|mlat|tisb)(?:_|$)/;
  const coastLimitMs=90000, coastRangeNm=250, earthNm=3440.065;
  const lastFixes=new Map(), coastCandidates=new Map();
  let observedStamp=null;
  function continuityLimit() { return Math.min(gapMS,(Number(root?.sampleSeconds)||10)*1500); }
  function resetTracks() {
    lastFixes.clear(); coastCandidates.clear(); observedStamp=null;
  }
  function trackFrame(frame) {
    const [stamp,rows]=frame;
    if(observedStamp!==null && (stamp<=observedStamp || stamp-observedStamp>continuityLimit()))resetTracks();
    observedStamp=stamp;
    for(const row of rows) {
      const id=String(row[0]), speed=row[5], track=row[6];
      if(row[4]==='ground' || (speed!=null && !(finite(speed) && speed>0)) ||
        (track!=null && !(finite(track) && track>=0 && track<=360))) {
        lastFixes.delete(id); continue;
      }
      if(!hasPos(row) || !finite(row[8]) || row[8]<0 || row[8]*1000>continuityLimit())continue;
      if(!knownSource.test(row[9]) || !finite(row[4]) || !finite(speed) || !finite(track) ||
        Math.abs(row[2])>90 || Math.abs(row[3])>180) {
        lastFixes.delete(id); continue;
      }
      const [x,y]=projected(row[2],row[3]);
      if(Math.hypot(x,y)>coastRangeNm) { lastFixes.delete(id); continue; }
      const lat=row[2]*rad;
      lastFixes.set(id,{id,row,stamp,hit:[0,0,id,0],fixTime:stamp-row[8]*1000,x,y,
        sinLat:Math.sin(lat),cosLat:Math.cos(lat),sinTrack:Math.sin(track*rad),cosTrack:Math.cos(track*rad)});
    }
    coastCandidates.clear();
    for(const [id,fix] of lastFixes) {
      if(stamp-fix.fixTime>coastLimitMs)lastFixes.delete(id);
      else if(fix.stamp!==stamp)coastCandidates.set(id,fix);
    }
  }
  async function loadTrackHistory(frame,index,signal) {
    // A seek rebuilds the same bounded history used during sequential playback.
    const stamp=frame[0], groups=[];
    for(let i=index;i>=0 && segments[i].end>=stamp-coastLimitMs;i--) {
      if(i<index && segments[i+1].start-segments[i].end>continuityLimit())break;
      try { groups.unshift(await getChunk(segments[i],signal)); }
      catch(error) { signal.throwIfAborted(); break; } // An older minute may have just expired.
    }
    signal.throwIfAborted();
    resetTracks();
    for(const group of groups) {
      for(const f of group)if(f[0]<=stamp && f[0]>=stamp-coastLimitMs)trackFrame(f);
    }
  }
  function estimatePosition(fix,at) {
    const elapsed=at-fix.fixTime;
    if(elapsed<=0 || elapsed>coastLimitMs)return null;
    const arc=fix.row[5]*elapsed/(3600000*earthNm), s=Math.sin(arc), c=Math.cos(arc);
    const lat=Math.asin(Math.max(-1,Math.min(1,fix.sinLat*c+fix.cosLat*s*fix.cosTrack)));
    const lon=fix.row[3]+Math.atan2(fix.sinTrack*s*fix.cosLat,c-fix.sinLat*Math.sin(lat))/rad;
    const longitude=(lon+540)%360-180, latitude=lat/rad;
    const [x,y]=projected(latitude,longitude);
    return Math.hypot(x,y)<=coastRangeNm ? {row:fix.row,stamp:fix.stamp,fixTime:fix.fixTime,lat:latitude,lon:longitude,x,y} : null;
  }
  function canShowEstimates() {
    return currentFrame && currentFrame[0]===observedStamp && $('motion').value==='smooth' &&
      cursor>=observedStamp && cursor-observedStamp<=continuityLimit() &&
      (cursor===observedStamp || !finite(nextPoint) || nextPoint-observedStamp<=continuityLimit());
  }
  function replayEstimate(id) {
    const seed=coastCandidates.get(id);
    return seed && canShowEstimates()?estimatePosition(seed,cursor):null;
  }
  function paths(frame,next) {
    if(!frame)return noMarkers;
    const delta=next?next[0]-frame[0]:0;
    const nominal=(Number(root?.sampleSeconds)||10)*1000, maxInterval=Math.min(gapMS,nominal*1.5);
    const after=delta>0 && delta<=maxInterval ? geometry(next).byId : null;
    return geometry(frame).markers.map(a=>{
      const b=after?.get(a.id), r=a.row, n=b?.row;
      let dx=0,dy=0,turn=0;
      if(n && knownSource.test(r[9]) && n[9]===r[9] && finite(r[8]) && finite(n[8]) &&
        r[8]>=0 && n[8]>=0 && Math.max(r[8],n[8])*1000<=maxInterval) {
        const fixStep=delta+(r[8]-n[8])*1000;
        if(fixStep>0 && fixStep<=maxInterval) {
          dx=b.x-a.x; dy=b.y-a.y;
          if(finite(r[6]) && finite(n[6]))turn=((n[6]-r[6]+540)%360)-180;
        }
      }
      return {marker:a,dx,dy,turn};
    });
  }
  let mapFrame,followingFrame,mapPaths=noMarkers,mapBlend=0;
  function drawPlayback(frame,following,blend) {
    if(selected && (frame!==mapFrame || !following))drawnTrail=frame?cachedTrail(frame[0],selected):[];
    if(frame!==mapFrame || following!==followingFrame) {
      mapFrame=frame; followingFrame=following; mapPaths=paths(frame,following);
    }
    mapBlend=finite(blend)?Math.max(0,Math.min(1,blend)):0;
    paintMap();
  }
  function drawMap() {
    if(currentFrame!==mapFrame)drawPlayback(currentFrame,null,0);
    else paintMap();
  }
  // The basemap stays dark in both dashboard themes. Read the theme once per
  // change, leaving the hot path for drawing many aircraft free of DOM reads.
  const flightPaint = {
    light:{report:'#b29aff',trail:'#c5b5ff',ring:'#e5daff',selected:'#6246d9'},
    night:{report:'#c7b7ff',trail:'#d3c7ff',ring:'#f2edff',selected:'#6246d9'}
  };
  const flightTheme=()=>document.documentElement.classList.contains('bt-night')?flightPaint.night:flightPaint.light;
  let colors=flightTheme();
  const estimatedFill='#a7a9b6', markerOutline='#17142a';
  new MutationObserver(()=>{
    const next=flightTheme();
    if(next!==colors){colors=next;queueMapPaint();}
  }).observe(document.documentElement,{attributes:true,attributeFilter:['class']});
  function stampAircraft(marker, x, y, heading, estimated, w, h) {
    const meta=aircraftIconMetadata(marker.id, marker.row, marker.stamp);
    if(!marker.glyph || marker.meta!==meta) {
      marker.glyph=window.StationPlaneIcons.resolve(meta);
      marker.meta=meta;
    }
    const glyph=marker.glyph;
    const highlight=marker.id===selected;
    const r=glyph.radius*iconScale+(highlight?3:1);
    if(x < -r || y < -r || x>w+r || y>h+r)return;
    ctx.save();
    if(highlight){
      ctx.beginPath();
      ctx.arc(x,y,r,0,2*Math.PI);
      ctx.fillStyle=estimated?'#29283e':colors.selected;
      ctx.fill();
      if(estimated)ctx.setLineDash([3,3]);
      ctx.strokeStyle=estimated?estimatedFill:colors.ring;
      ctx.lineWidth=1.6;
      ctx.stroke();
      if(estimated)ctx.setLineDash([]);
    }
    ctx.translate(x,y);
    ctx.scale(iconScale,iconScale);
    const fill=estimated?estimatedFill:highlight?'#ffffff':colors.report;
    window.StationPlaneIcons.draw(ctx,glyph,heading,fill,highlight&&!estimated?'#4933ab':markerOutline);
    ctx.restore();
    marker.hit[0]=x; marker.hit[1]=y; marker.hit[3]=Math.max(12,r);
    mapHits.push(marker.hit);
  }
  function paintMap() {
    if(!ctx || !baseCtx || !open)return;
    const w=canvas.clientWidth,h=canvas.clientHeight;
    if(w<2||h<2)return;
    const dpr=Math.min(window.devicePixelRatio||1,2);
    if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){
      canvas.width=Math.round(w*dpr); canvas.height=Math.round(h*dpr);
    }
    constrainCamera(w,h);
    const radius=camera.radius, scale=mapScale(w,h,radius);
    const x0=w/2-camera.east*scale, y0=h/2-camera.south*scale;
    paintBackground(w,h,dpr,radius,scale,x0,y0);
    ctx.setTransform(dpr,0,0,dpr,0,0);
    ctx.drawImage(background,0,0,w,h);
    ctx.strokeStyle=markerOutline; ctx.lineWidth=3.75;
    ctx.beginPath();
    for(const [u,v,connected] of drawnTrail) {
      const x=x0+u*scale, y=y0+v*scale;
      if(connected)ctx.lineTo(x,y); else ctx.moveTo(x,y);
    }
    ctx.stroke();
    ctx.strokeStyle=colors.trail; ctx.lineWidth=1.9;ctx.stroke();
    mapHits.length=0;
    const blend=$('motion').value==='smooth'?mapBlend:0;
    const estimatesEnabled=canShowEstimates();
    let estimates=0,measured=0,selectedDraw=null;
    function plot(marker,x,y,heading,estimated) {
      if(marker.id===selected)selectedDraw=[marker,x,y,heading,estimated];
      else stampAircraft(marker,x,y,heading,estimated,w,h);
    }
    if(estimatesEnabled) {
      for(const fix of coastCandidates.values()) {
        const pos=estimatePosition(fix,cursor);
        if(!pos)continue;
        estimates++;
        plot(fix,x0+pos.x*scale,y0+pos.y*scale,fix.row[6],true);
      }
    }
    // The same aircraft can still be in the decoder after its last fresh position.
    for(const {marker,dx,dy,turn} of mapPaths) {
      if(estimatesEnabled && coastCandidates.has(marker.id))continue;
      measured++;
      const track=marker.row[6];
      plot(marker,x0+(marker.x+dx*blend)*scale,y0+(marker.y+dy*blend)*scale,
        finite(track)?track+turn*blend:null,false);
    }
    if(selectedDraw)stampAircraft(...selectedDraw,w,h);
    setText($('mapcount'),measured+' positioned'+(estimates?' · '+estimates+' estimated':'')+
      (measured+estimates>mapHits.length?' · '+mapHits.length+' in view':''));
  }
  let trailJob=null;
  function trailSegments(stamp) {
    let lo=0,hi=segments.length;
    while(lo<hi) {
      const mid=(lo+hi)>>>1;
      if(segments[mid].start<=stamp)lo=mid+1;else hi=mid;
    }
    const eligible=[];
    for(let i=lo-1;i>=0 && segments[i].end>=stamp-trailMS;i--)eligible.unshift(segments[i]);
    return eligible;
  }
  function cachedTrail(stamp,key) {
    const path=[];
    const freshLimit=Math.min(gapMS,(Number(root?.sampleSeconds)||10)*1500);
    let previousFix=-Infinity,previousSource=null,link=false;
    for(const seg of trailSegments(stamp)) {
      const frames=chunks.get(seg.url);
      if(!frames) { link=false; continue; }
      for(const [at,rows] of frames) {
        if(at>stamp || at<stamp-trailMS)continue;
        const row=rows.find(r=>String(r[0])===key);
        if(!row || !hasPos(row)) { link=false; continue; }
        const fix=at-(finite(row[8])?row[8]*1000:0);
        if(fix<stamp-trailMS || fix<=previousFix)continue;
        const [x,y]=projected(row[2],row[3]);
        path.push([x,y,link && fix-previousFix<=freshLimit && row[9]===previousSource]);
        previousFix=fix;previousSource=row[9];link=true;
      }
    }
    return path;
  }
  async function refreshTrail(parentSignal) {
    if(trailJob)trailJob.abort();
    const local=new AbortController(); trailJob=local;
    const abort=()=>local.abort();
    parentSignal.addEventListener('abort',abort,{once:true});
    const stamp=currentFrame?.[0], key=selected;
    try {
      if(!key||!finite(stamp))return;
      const missing=trailSegments(stamp).filter(seg=>!chunks.has(seg.url));
      if(!missing.length)return;
      for(const seg of missing)await getChunk(seg,local.signal);
      if(!parentSignal.aborted && currentFrame?.[0]===stamp && selected===key) {
        drawnTrail=cachedTrail(stamp,key);drawMap();
      }
    } finally {parentSignal.removeEventListener('abort',abort);}
  }
  function renderFrame() { renderRows();renderDetails();drawMap(); }
  function chooseAircraft(key) {
    selected=key;drawnTrail=currentFrame?cachedTrail(currentFrame[0],key):[];renderFrame();
    if(job&&!job.signal.aborted) refreshTrail(job.signal).catch(()=>{});
  }
  $('list').addEventListener('click',e=>{
    const b=e.target.closest('button[data-hex]'); if(b)chooseAircraft(b.dataset.hex);
  });
  const pointers=new Map(), dragSlop=5;
  let suppressMapClick=false;
  function localPoint(e) {
    const box=canvas.getBoundingClientRect();
    return {x:(e.clientX-box.left)*canvas.clientWidth/box.width,
            y:(e.clientY-box.top)*canvas.clientHeight/box.height};
  }
  function midpoint(a,b) {return {x:(a.x+b.x)/2,y:(a.y+b.y)/2};}
  function span(a,b) {return Math.hypot(a.x-b.x,a.y-b.y);}
  canvas.addEventListener('pointerdown',e=>{
    if(e.button!==0 || pointers.has(e.pointerId))return;
    const point=localPoint(e);
    if(!pointers.size)suppressMapClick=false;
    pointers.set(e.pointerId,{start:point,last:point});
    if(pointers.size>1) {
      suppressMapClick=true;
      canvas.classList.add('is-dragging');
    }
    try {canvas.setPointerCapture(e.pointerId);} catch { /* Pointer may already have ended. */ }
  });
  canvas.addEventListener('pointermove',e=>{
    const active=pointers.get(e.pointerId);
    if(!active)return;
    const next=localPoint(e);
    const prev=active.last;
    if(pointers.size===1) {
      if(!suppressMapClick && span(next,active.start)<dragSlop)return;
      suppressMapClick=true;
      canvas.classList.add('is-dragging');
      moveCamera(prev,next);
    } else {
      const [one,two]=pointers.values();
      if(active===one || active===two) {
        const other=(active===one?two:one).last;
        const oldSpan=span(other,prev),newSpan=span(other,next);
        const zoom=oldSpan>2 && newSpan>2 ? newSpan/oldSpan : 1;
        moveCamera(midpoint(other,prev),midpoint(other,next),zoom);
      }
    }
    active.last=next;
  });
  function endPointer(e) {
    const active=pointers.get(e.pointerId);
    if(!active)return;
    if(e.type!=='pointerup' || span(active.start,localPoint(e))>=dragSlop)suppressMapClick=true;
    pointers.delete(e.pointerId);
    if(!pointers.size)canvas.classList.remove('is-dragging');
  }
  function cancelMapGesture() {
    if(pointers.size)suppressMapClick=true;
    pointers.clear();canvas.classList.remove('is-dragging');
  }
  canvas.addEventListener('pointerup',endPointer);
  canvas.addEventListener('pointercancel',endPointer);
  canvas.addEventListener('lostpointercapture',endPointer);
  window.addEventListener('blur',cancelMapGesture);
  canvas.addEventListener('click',e=>{
    if(suppressMapClick) {suppressMapClick=false;return;}
    if(viewPaint)drawMap();
    const p=localPoint(e);
    let best=null,distance=Infinity;
    for(const [x,y,id,radius] of mapHits){
      const delta=Math.hypot(x-p.x,y-p.y);
      if(delta<=radius && delta<=distance){distance=delta;best=id;}
    }
    if(best)chooseAircraft(best);
  });
  canvas.addEventListener('wheel',e=>{
    e.preventDefault();
    const point=localPoint(e);
    const units=e.deltaMode===1?16:e.deltaMode===2?canvas.clientHeight:1;
    const pixels=clamp(e.deltaY*units,-300,300);
    moveCamera(point,point,Math.exp(-pixels*0.0025));
  },{passive:false});
  canvas.addEventListener('keydown',e=>{
    if(e.ctrlKey || e.metaKey || e.altKey)return;
    const step=Math.min(canvas.clientWidth,canvas.clientHeight)*0.18, center={x:0,y:0};
    switch(e.key) {
      case 'ArrowLeft':moveCamera(center,{x:step,y:0});break;
      case 'ArrowRight':moveCamera(center,{x:-step,y:0});break;
      case 'ArrowUp':moveCamera(center,{x:0,y:step});break;
      case 'ArrowDown':moveCamera(center,{x:0,y:-step});break;
      case '+':case '=':zoomCenter(Math.SQRT2);break;
      case '-':case '_':zoomCenter(1/Math.SQRT2);break;
      case 'Home':resetView();break;
      default:return;
    }
    e.preventDefault();
  });
  $('zoom-in').addEventListener('click',()=>zoomCenter(Math.SQRT2));
  $('zoom-out').addEventListener('click',()=>zoomCenter(1/Math.SQRT2));
  $('reset-view').addEventListener('click',resetView);
  sizeInput.addEventListener('input',()=>{
    const percent=Number(sizeInput.value);
    setPlaneSize(percent);
    queueMapPaint();
  });
  sizeInput.addEventListener('change',()=>{
    try {localStorage.setItem(sizeKey,sizeInput.value);} catch { /* Private storage may be disabled. */ }
  });
  $('day').addEventListener('change',()=>{
    if(!root||!isoDay.test($('day').value))return;
    pause(); start(signal=>chooseDay($('day').value,null,signal));
  });
  $('time').addEventListener('input',()=>{pause();foldOptions(candidates($('day').value,$('time').value));});
  $('time').addEventListener('keydown',e=>{if(e.key==='Enter')wallSeek();});
  $('go').addEventListener('click',wallSeek);
  $('fold').addEventListener('change',wallSeek);
  $('play').addEventListener('click',togglePlay);
  function changePlaybackRate() {
    if(!stream)return;
    stream.last=stream.nextPaint=performance.now();
    prefetch(stream);
  }
  $('speed').addEventListener('change',()=>{changePlaybackRate();renderDetails();});
  $('hz').addEventListener('change',changePlaybackRate);
  $('next').addEventListener('click',()=>{if(finite(nextPoint)){const ms=nextPoint;pause();start(signal=>seek(ms,signal));}});
  $('latest').addEventListener('click',()=>reload(true));
  $('motion').addEventListener('change',()=>{
    $('motion-note').textContent=$('motion').value==='smooth'?
      'Icons show relative aircraft size. Gray aircraft are estimated for up to 90 s within 250 NM.':'Icons show relative aircraft size at recorded positions.';
    drawMap(); renderDetails();
  });
  $('search').addEventListener('input',renderRows);
  $('scrub').addEventListener('keydown',e=>{
    const offsets={ArrowRight:10000,ArrowLeft:-10000,PageUp:60000,PageDown:-60000};
    if(!Object.hasOwn(offsets,e.key) || !finite(cursor)) return;
    e.preventDefault(); pause();
    const t=Math.max(Number($('scrub').min),Math.min(Number($('scrub').max),cursor+offsets[e.key]));
    start(signal=>seek(t,signal));
  });
  $('scrub').addEventListener('input',()=>{
    const ms=Number($('scrub').value);
    pause(); const signal=resetJob(); markTime(ms);
    scrubTimer=setTimeout(()=>navigate(s=>seek(ms,s),signal),100);
  });
  window.addEventListener('resize',()=>{if(open)drawMap();});
  document.addEventListener('visibilitychange',()=>{if(document.hidden && open)pause();});
  $('credit').textContent=AdsbStation.mapCredit||'Station coordinate grid';
  window.StationReplay={
    trailContext(hold=false) {
      if(!open || !selected || !currentFrame || navigationPending)return null;
      if(hold)pause();
      const hex=selected;
      const row=currentFrame[1].find(r=>String(r[0])===hex);
      const stamp=row?currentFrame[0]:replayEstimate(hex)?.stamp;
      if(!finite(stamp))return null;
      return {hex,stamp,daySegments,getChunk,projected,paintRegion,days:root.days,
        cadence:root.sampleSeconds||10,zone,seekHere:ms=>reload(false,{ms,hex})};
    },
    open(event=null) {
      if(open){if(event)reload(false,event);return;}
      open=true;
      window.StationAircraftMetadata.open(()=>{
        if(open) {drawMap(); if(selected)renderDetails();}
      });
      loadRegion(); queueMapPaint();
      reload(false,event);
      periodic=setInterval(()=>{
        if(document.hidden || !open)return;
        if(pendingEvent)reload(false,pendingEvent); else if(!root?.days.length)reload(true); else pollMetadata();
      },60000);
    },
    close() {
      if(!open)return;
      open=false;cancelMapGesture();cancelAnimationFrame(viewPaint);viewPaint=0;
      window.StationAircraftMetadata.close();pause(); cancelDetailLoad(); cancelRadioLookup(); detailMinute=null; showRecord(null,'');
      selectedRadioStamp=null; updatePacketBrowser();
      if(job)job.abort();if(trailJob)trailJob.abort();if(metadataJob)metadataJob.abort();
      clearInterval(periodic);clearTimeout(scrubTimer);
    },
    reload
  };
})();
