/* Run in Chrome on a page loading the experiment scripts, e.g. through
   chrome-devtools-axi eval. Returns observable DOM/data assertions, not snapshots. */
async function runVideoRatingBrowserTests() {
  const assertions=[];
  const assert=(value,message)=>{if(!value)throw new Error(message);assertions.push(message);};
  const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const until=async predicate=>{
    const deadline=performance.now()+20000;
    while(!predicate()){if(performance.now()>deadline)throw new Error('Browser condition timed out');await wait(25);}
  };
  const display=document.createElement('div');document.body.replaceChildren(display);
  let result=null;
  const plugin=new jsPsychVideoRating({finishTrial:data=>{result=data;}});
  const q=s=>display.querySelector(s);
  const start=url=>{result=null;plugin.trial(display,{heading:'Browser verification',video_url:new URL(url,videoRatingPilotAssetBase).href});};
  const key=(code,repeat=false)=>document.dispatchEvent(new KeyboardEvent('keydown',{code,key:code==='Space'?' ':'d',repeat,bubbles:true,cancelable:true}));
  const play=async(presses=[])=>{
    q('.play').click();
    for(const [code,time] of presses){await until(()=>q('video').currentTime>=time);key(code);}
    await until(()=>!q('.presence').hidden);
  };
  const presence=values=>{
    for(const [category,value] of Object.entries(values))q(`input[name="${category}"][value="${value?'yes':'no'}"]`).click();
    q('.presence button').click();
  };
  const seek=async time=>{q('.seek').value=time;q('.seek').dispatchEvent(new Event('input'));await until(()=>!q('.drawing').hidden);};
  const draw=(x=.1,y=.7,w=.6,h=.2)=>{
    const drawing=q('.drawing'), bounds=drawing.getBoundingClientRect();
    // Synthetic pointer dispatch has no active OS pointer; native capture is
    // separately exercised by chrome-devtools-axi drag in the local smoke test.
    const capture=drawing.setPointerCapture;drawing.setPointerCapture=()=>{};
    for(const [type,px,py] of [['pointerdown',x,y],['pointermove',x+w,y+h],['pointerup',x+w,y+h]])
      drawing.dispatchEvent(new PointerEvent(type,{button:0,pointerId:1,clientX:bounds.left+px*bounds.width,clientY:bounds.top+py*bounds.height}));
    drawing.setPointerCapture=capture;
  };
  // Consent: both boxes are required; declining ends without finishing the trial.
  let consented=null;
  const consent=()=>{consented=null;new jsPsychVideoRatingConsent({finishTrial:d=>{consented=d;},data:{addProperties:()=>{}}}).trial(display);};
  consent();
  assert(q('.consent-text').textContent.includes('between 18-50 years of age') && q('.consent-accept').disabled,'consent shows the protocol text and starts disabled');
  q('input[name="agree"]').click();
  assert(q('.consent-accept').disabled,'agreement alone cannot start the study');
  q('input[name="age"]').click();q('input[name="agree"]').click();
  assert(q('.consent-accept').disabled,'the age confirmation alone cannot start the study');
  q('input[name="agree"]').click();q('.consent-accept').click();
  assert(consented && consented.consent_age_18_to_50 && consented.consent_agreed && !isNaN(Date.parse(consented.consent_time)),'consent records both confirmations and the time');
  consent();q('.consent-decline').click();
  assert(consented===null && /chosen not to take part/.test(display.textContent) && !q('button'),'declining ends the session without recording anything');
  const save=rating=>{q(`input[name="distraction"][value="${rating}"]`).click();q('.save').click();};
  start('media/caption.mp4');
  assert(q('.presence').hidden,'questions are hidden until full playback');
  assert(!q('.key-reminder').hidden && q('.key-notice').textContent.includes('Space') && q('.key-notice').textContent.includes('captions') && !q('.key-notice').textContent.includes('logo') && q('.key-distracting').textContent.includes('D'),'a key reminder under the video ties Space to captions only before playback');
  key('Space');key('KeyD');
  q('.play').click();await until(()=>q('video').currentTime>=1.2);
  const pausedBefore=q('video').paused;key('Space');
  assert(!pausedBefore && !q('video').paused,'Space never pauses playback');
  assert(q('.key-notice').classList.contains('pressed'),'Space gives a visible acknowledgement');
  key('Space',true);await until(()=>q('video').currentTime>=2.2);key('KeyD');
  assert(q('.key-distracting').classList.contains('pressed') && !q('video').paused,'D is acknowledged without pausing playback');
  await until(()=>q('video').currentTime>=2.6);key('Space');
  await until(()=>!q('.presence').hidden);
  assert(q('.key-reminder').hidden,'the key reminder is hidden after playback');
  assert(!q('.presence').hidden && q('.annotation').hidden,'overlay presence is asked first after playback');
  assert(!q('form:not(.presence):not(.annotation)'),'no feelings or suitability questions are asked');
  q('input[name="captions"][value="yes"]').click();q('input[name="other_text"][value="yes"]').click();q('input[name="logos"][value="no"]').click();q('.presence button').click();
  assert(!q('.presence').hidden,'all four presence answers are required, including writing in the scene');
  assert(q('input[name="scene_text"]') && q('.presence').textContent.includes('Writing in the scene') && q('.presence').textContent.includes('signs, clothing or products'),'the scene-writing question is asked with the other three');
  presence({captions:true,other_text:true,logos:false,scene_text:true});await until(()=>!q('.drawing').hidden);
  assert(Math.abs(Number(q('.seek').value)-1.2)<.15 && q('.status').textContent.includes('first Space press'),'captions annotation opens on the frame of the first Space press');
  await seek(2);
  assert(q('.save').disabled,'a positive answer requires boxes and a rating');
  draw();assert(q('.save').disabled,'boxes alone cannot submit a category');
  await seek(3);draw(.2,.1,.3,.15);
  assert(q('.box-count').textContent.startsWith('2 '),'boxes survive frame changes');
  q('.undo').click();assert(q('.box-count').textContent.startsWith('1 '),'undo removes only the last box');
  draw(.2,.1,.3,.15);save(1);await until(()=>!q('.drawing').hidden);
  assert(Number(q('.seek').value)===0 && !q('.status').textContent.includes('first Space press'),'other categories open at the clip start despite a Space press');
  await seek(1.5);draw(.1,.1,.4,.1);save(5);
  assert(!Object.keys(result).some(k=>/feelings|suitability/.test(k)),'no feelings or suitability fields are recorded');
  assert(result.played_through && result.media_error===null,'successful video records full playback');
  assert(result.presence.captions && result.presence.other_text && !result.presence.logos && result.presence.scene_text===true,'presence remains separate across all four questions');
  assert(!('scene_text' in result.distraction) && result.boxes.every(b=>b.category!=='scene_text'),'writing in the scene gets no boxes or rating');
  assert(result.distraction.captions===1 && result.distraction.other_text===5 && result.distraction.logos===null,'present and not distracting is allowed; absent ratings remain null');
  assert(result.boxes.length===3,'multiple category boxes are saved');
  assert(result.boxes[0].category==='captions' && result.boxes[0].rating===1 && Math.abs(result.boxes[0].video_time-2)<.1,'each box records category, rating and actual video time');
  assert(Math.abs(result.boxes[0].x-.1)<.001 && Math.abs(result.boxes[0].width-.6)<.001,'box coordinates are normalized to the video frame');
  assert(result.notice_times.length===2 && result.notice_times[0]>=1.2 && result.notice_times[0]<result.notice_times[1],'Space presses record ordered video times, ignoring pre-playback and held-key repeats');
  assert(result.distracting_times.length===1 && Math.abs(result.distracting_times[0]-2.2)<.15,'D presses are recorded separately');
  assert(result.notice_rts_ms.length===2 && result.notice_rts_ms[0]>=1000 && result.distracting_rts_ms[0]>result.notice_rts_ms[0],'each press records elapsed time since playback start');
  assert(result.annotation_frame_source==='first_notice','the captions annotation frame source is recorded');
  assert(result.rt>=4000 && result.presence_rt_ms>=0 && result.annotation_rt_ms>=0,'trial timing records actual elapsed browser time');
  const annotated=result;
  start('media/caption.mp4');await play([['KeyD',0.5]]);presence({captions:true,other_text:false,logos:false,scene_text:false});
  await until(()=>!q('.drawing').hidden);
  assert(Number(q('.seek').value)===0,'without a Space press, captions annotation opens at the clip start');
  draw();save(2);
  assert(result.notice_times.length===0 && Array.isArray(result.notice_rts_ms) && result.distracting_times.length===1,'no Space press is an empty list, not an answer');
  assert(result.annotation_frame_source==='clip_start','the clip-start frame source is recorded');
  start('media/no-caption.mp4');await play([['Space',0.5]]);presence({captions:false,other_text:true,logos:false,scene_text:false});
  await until(()=>!q('.drawing').hidden);
  assert(Number(q('.seek').value)===0,'other categories open at the clip start when captions are absent');
  draw();save(2);
  assert(result.notice_times.length===1 && result.annotation_frame_source===null,'the frame source stays null when captions are absent');
  start('media/no-caption.mp4');await play();presence({captions:false,other_text:false,logos:false,scene_text:true});
  assert(result.notice_times.length===0 && result.distracting_times.length===0 && result.annotation_frame_source===null,'no presses and no captions leave empty lists and a null frame source');
  assert(result.boxes.length===0 && Object.values(result.distraction).every(v=>v===null) && result.presence.scene_text===true,'a trial with only writing in the scene ends without drawing or ratings');
  start('media/does-not-exist.mp4');await until(()=>!q('.error').hidden);
  q('.retry').click();assert(!q('.play').hidden,'media errors offer retry');
  await until(()=>!q('.error').hidden);q('.skip').click();
  assert(result.media_error && Object.keys(result.presence).length===4 && Object.values(result.presence).every(v=>v===null) && result.boxes.length===0,'failed media never becomes an absence answer');
  return {assertions,annotated};
}
