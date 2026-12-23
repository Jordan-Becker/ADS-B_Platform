'use strict';
(async()=>{
  const step = ms=>new Promise(r=>setTimeout(r,ms));
  const fx = k=>document.getElementById('fx-'+k);
  const expect=(yes,why)=>{if(!yes)throw Error(why);};
  let stage='', result, body;
  const until=async(f)=>{
    for(let i=0;i<160;i++){if(f())return;await step(40);}
    throw Error('Timed out '+stage+' '+fx('status').textContent+' '+document.getElementById('replay-state').textContent);
  };
  const text=selector=>document.querySelector(selector)?.textContent || '';
  const outer=parent.document.getElementById('out');
  const errors=[];
  window.addEventListener('error',e=>errors.push(e.message));
  window.addEventListener('unhandledrejection',e=>errors.push(String(e.reason)));
  try {
    for(const key of ['StationShared','StationReplay','SkyCards','SkyHeat','SkyHealth','SkyRecords'])
      expect(window[key],key+' failed to initialize');
    const demo=location.hash.startsWith('#replay?');
    if(demo){
      stage='sample flight';
      await until(()=>text('#replay-list').includes('TEST124')&&!document.getElementById('replay-play').disabled);
      const play=document.getElementById('replay-play');
      play.click();
      await until(()=>play.textContent.includes('Pause'));
      play.click();
      document.querySelector('nav a[href="#overview"]').click();
    }
    stage='appearance';
    expect(document.querySelector('link[rel="icon"][href*="airspace-jet.svg"]'),'tab icon');
    const toggle=document.querySelector('.bt-switch');
    toggle.click();
    expect(document.documentElement.classList.contains('bt-night'),'night theme');
    toggle.click();
    expect(!document.documentElement.classList.contains('bt-night'),'day theme');
    stage='overview';
    await until(()=>text('#kpis').includes('150.1'));
    for(const width of [1280,390]){
      frameElement.style.width=width+'px';
      for(const name of ['overview','trends','cooling','replay','spotting','shared','events','coverage','records','system','links','export']){
        stage=name+' at '+width;
        outer.textContent=stage;
        document.querySelector('nav a[href="#'+name+'"]').click();
        await until(()=>!document.getElementById('page-'+name).hidden);
        await step(95);
        expect(document.querySelectorAll('section.page:not([hidden])').length===1,'page count');
        if(name==='shared'){
          document.getElementById('sh-demo').click();
          await until(()=>text('#sh-planes').includes('TEST124') && text('#sh-raw').length>20);
        }
        if(name==='spotting')await until(()=>document.querySelector('#sky-cards .sc-watchcount'));
        if(name==='records' && demo)await until(()=>text('#sky-records').includes('TEST124'));
        if(name==='coverage' && demo)await until(()=>document.querySelector('#sky-heat canvas'));
        if(name==='events'){
          await until(()=>text('#air-events-log').includes('TEST124'));
          const entry=document.querySelector('#air-events-log details');
          entry.open=true;
          await until(()=>entry.querySelectorAll('tbody tr').length===13);
        }
        if(name==='links')await until(()=>document.querySelectorAll('#receiver-links a').length>2);
        if(name==='replay'){
          await until(()=>text('#replay-list').includes('TEST124'));
          const canvas=document.querySelector('#replay-map canvas');
          expect(canvas.width>0&&canvas.height>0,'playback canvas');
        }
        if(name==='export')expect(fx('id').value==='TEST124','export prefill');
        expect(document.documentElement.scrollWidth<=innerWidth+1,'width '+document.documentElement.scrollWidth+' > '+innerWidth);
      }
    }
    stage='flight download';
    let dest=null;
    const click=HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click=function(){if(this.id==='fx-save')dest=this.href;else click.call(this);};
    if(demo){
      expect(fx('start').value==='2026-12-10T02:30'&&fx('end').value==='2026-12-10T02:41','demo dates');
    }else{
      fx('zone').value='UTC';fx('start').value='2026-12-10T02:30';fx('end').value='2026-12-10T03:20';
    }
    fx('radio').checked=true;fx('submit').click();await until(()=>!fx('submit').disabled);
    expect(dest,fx('status').textContent);
    const zip=await (await fetch(dest)).blob();
    stage='track only';
    fx('mode').value='icao';fx('mode').dispatchEvent(new Event('change'));fx('id').value='ABC123';fx('radio').checked=false;
    dest=null;fx('submit').click();await until(()=>!fx('submit').disabled);
    expect(dest&&fx('status').textContent.includes('raw messages omitted'),'track-only export');
    fx('mode').value='callsign';fx('mode').dispatchEvent(new Event('change'));fx('id').value='NOTHERE';
    dest=null;fx('submit').click();await until(()=>!fx('submit').disabled);
    expect(!dest&&fx('status').textContent.includes('No snapshot matched'),'missing callsign');
    fx('id').value='TEST124';fx('submit').click();fx('cancel').click();
    expect(!fx('submit').disabled&&fx('status').textContent.includes('canceled'),'cancel');
    expect(!errors.length,'browser errors '+errors.join('/'));
    body=zip;result='ok';outer.textContent='Browser checks passed. See the terminal for ZIP verification.';
  }catch(e){body=stage+' '+e.message+' '+errors.join(', ')+' '+e.stack;result='failed';outer.textContent=body;}
  await fetch('/RESULT_TOKEN',{method:'POST',headers:{'X-Result':result},body});
})();
