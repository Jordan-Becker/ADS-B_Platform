'use strict';
(() => {
  const el = name => document.getElementById('fx-' + name);
  const form = document.getElementById('flight-export-form');
  const script = document.currentScript;
  const workerURL = new URL(script.dataset.worker, script.src);
  const station = new Intl.DateTimeFormat('en-CA', {timeZone:AdsbStation.tz,
    year:'numeric', month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit', hourCycle:'h23'});
  const day = 86400000;
  let worker, downloadURL;
  function wall(ms, zone) {
    if (zone === 'UTC') return new Date(ms).toISOString().slice(0,16);
    const p = Object.fromEntries(station.formatToParts(ms).map(x => [x.type, x.value]));
    return p.year+'-'+p.month+'-'+p.day+'T'+p.hour+':'+p.minute;
  }
  function instant(value, zone) {
    const nominal = Date.parse(value+'Z');
    if (!Number.isFinite(nominal)) throw Error('Enter both dates and times.');
    if (zone === 'UTC') return nominal;
    const offsets = new Set([-day,0,day].map(delta => Date.parse(wall(nominal+delta,zone)+'Z') - (nominal+delta)));
    const options = [...offsets].map(offset => nominal-offset).filter(t => wall(t,zone)===value);
    if (options.length !== 1) throw Error(options.length ? 'That station time occurs twice. Select UTC and enter the intended UTC times.' :
      'That time does not occur on the station clock. Choose another time.');
    return options[0];
  }
  function message(text, error=false) {
    el('status').textContent=text; el('status').toggleAttribute('data-error',error);
  }
  function stop() {
    if (worker) worker.terminate();
    worker=null; el('submit').disabled=false; el('cancel').hidden=true;
    for (const key of ['mode','id','zone','start','end','radio']) el(key).disabled=false;
  }
  function setMode() {
    const isHex=el('mode').value==='icao';
    el('id-label').textContent=isHex?'Aircraft address':'Callsign';
    el('id').placeholder=isHex?'ABC123':'TEST124';
    el('id').pattern=isHex?'~?[A-Fa-f0-9]{6}':'[A-Za-z0-9]{1,8}';
  }
  el('mode').addEventListener('change',setMode);
  el('cancel').addEventListener('click',()=>{stop(); message('Export canceled.');});
  const query=new URLSearchParams(location.search);
  const now=Date.now(), initial= new Map([['start',now-3600000],['end',now]]);
  for(const [key,stamp] of initial) {
    const q=query.get(key);
    el(key).value=q && /^\d{4}-\d\d-\d\dT\d\d:\d\d$/.test(q)?q:wall(stamp,'station');
  }
  const flight=query.get('flight');
  if(flight && /^[a-z0-9]{1,8}$/i.test(flight)) el('id').value=flight.toUpperCase();
  setMode();
  form.addEventListener('submit', event=>{
    event.preventDefault();
    if(worker)return;
    try {
      const zone=el('zone').value;
      const start=instant(el('start').value,zone), end=instant(el('end').value,zone);
      if(end<=start)throw Error('The end must be later than the start.');
      const input=el('id').value.trim().toUpperCase();
      const mode=el('mode').value, raw=el('radio').checked;
      const filename=input+'_'+el('start').value.replace(':','-')+'_to_'+el('end').value.replace(':','-')+'_'+(zone==='UTC'?'UTC':'station')+'.zip';
      if(downloadURL){URL.revokeObjectURL(downloadURL); downloadURL=null;}
      el('save').hidden=true;el('save').removeAttribute('href');
      const job=new Worker(workerURL); worker=job;
      el('submit').disabled=true;el('cancel').hidden=false;
      for (const key of ['mode','id','zone','start','end','radio']) el(key).disabled=true;
      message('Reading the Playback archive…');
      job.onmessage=({data})=>{
        if(worker!==job)return;
        if(data.error){stop();message(data.error,true);return;}
        if(data.progress){message(data.progress);return;}
        stop();
        downloadURL=URL.createObjectURL(data.zip);
        const save=el('save');save.href=downloadURL;save.download=filename;save.hidden=false;
        save.click();
        message(input+' · '+data.address+' · '+data.samples.toLocaleString()+' snapshots · '+
          data.positions.toLocaleString()+' positions · '+(raw?data.radio.toLocaleString()+' radio messages':'raw messages omitted')+
          (data.warnings?' · '+data.warnings+' archive notes in the report.':'.'));
      };
      job.onerror=()=>{if(worker===job){stop();message('The export worker stopped. Refresh the dashboard and retry.',true);}};
      job.postMessage({start,end,input,mode,raw});
    }catch(e){stop();message(e.message,true);}
  });
})();
