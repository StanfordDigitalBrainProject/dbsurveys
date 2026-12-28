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
    await until(()=>!q('.play').disabled);q('.play').click();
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
  await until(()=>!q('.play').disabled);q('.play').click();await until(()=>q('video').currentTime>=1.2);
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

async function runVideoRatingTimeoutBrowserTests() {
  const assertions=[], assert=(ok,message)=>{if(!ok)throw Error(message);assertions.push(message);};
  const wait=ms=>new Promise(r=>setTimeout(r,ms));
  const until=async fn=>{const start=performance.now();while(!fn()){if(performance.now()-start>20000)throw Error('Timed out');await wait(25);}};
  const originalNow=Date.now, originalLimits={...videoRatingPilotLimits};let offset=0;
  Date.now=()=>originalNow()+offset;
  const advance=async ms=>{offset+=ms;await wait(300);};
  let display=document.createElement('div'),result=null;
  document.body.replaceChildren(display);
  const q=s=>display.querySelector(s);
  const start=async()=>{
    result=null;new jsPsychVideoRating({finishTrial:d=>result=d}).trial(display,{heading:'Timeout verification',prompt:'Watch the clip.',video_url:new URL('media/caption.mp4',videoRatingPilotAssetBase).href});
    await until(()=>!q('.play').disabled);
  };
  const play=async()=>{q('.play').click();await until(()=>!q('.presence').hidden);};
  const answer=category=>{
    for(const c of ['captions','other_text','logos','scene_text'])q(`input[name="${c}"][value="${c===category?'yes':'no'}"]`).click();
    q('.presence button').click();
  };
  try {
    await start();assert(/30 s left/.test(q('.step-countdown').textContent),'ready video shows a 30 second countdown');
    q('video').dispatchEvent(new Event('waiting'));await advance(120000);
    assert(result===null,'buffering does not consume the Play allowance');
    q('video').dispatchEvent(new Event('canplay'));await advance(31000);
    assert(result.video_timeout_step==='ready' && Object.values(result.presence).every(v=>v===null),'Play timeout records unknown answers and skips the video');
    await start();await play();
    q('input[name="captions"][value="yes"]').click();q('input[name="scene_text"][value="no"]').click();await advance(61000);
    assert(result.video_timeout_step==='presence' && result.presence.captions===true && result.presence.scene_text===false && result.presence.logos===null,'question timeout preserves partial answers');
    for(const category of ['captions','other_text','logos']) {
      await start();await play();answer(category);await until(()=>!q('.drawing').hidden);
      q('video').dispatchEvent(new Event('seeking'));await advance(120000);
      assert(result===null,'annotation seeking time is excluded for '+category);
      q('video').dispatchEvent(new Event('seeked'));
      const drawing=q('.drawing'),r=drawing.getBoundingClientRect();drawing.setPointerCapture=()=>{};
      for(const [type,x,y] of [['pointerdown',.1,.1],['pointermove',.4,.4],['pointerup',.4,.4]])drawing.dispatchEvent(new PointerEvent(type,{button:0,pointerId:1,clientX:r.left+x*r.width,clientY:r.top+y*r.height}));
      if(category!=='logos')q('input[name="distraction"][value="3"]').click();await advance(61000);
      assert(result.video_timeout_step==='annotation_'+category && result.boxes.length===1 && result.boxes[0].category===category && result.distraction[category]===(category==='logos'?null:3),'annotation timeout preserves boxes and rating for '+category);
    }
    // Media errors have no running clock, even after an arbitrarily long wait.
    result=null;new jsPsychVideoRating({finishTrial:d=>result=d}).trial(display,{heading:'Error',video_url:new URL('media/missing.mp4',videoRatingPilotAssetBase).href});
    await until(()=>!q('.error').hidden);await advance(900000);
    assert(result===null,'media error time never causes inactivity');q('.skip').click();
    assert(result.video_timeout_step===null,'media errors do not count as timed-out videos');

    const pool=await (await fetch(new URL('pool.json',videoRatingPilotAssetBase))).json();
    const lists=await (await fetch(new URL('lists.json',videoRatingPilotAssetBase))).json();
    pool.base_url=videoRatingPilotAssetBase;
    const originalSync=window.dataSync;let uploads=[],completions=0;
    window.dataSync=()=>uploads.push(jsPsych.data.get().values());
    const fresh=()=>{jsPsych=initJsPsych({on_finish:()=>completions++});display=jsPsych.getDisplayElement();return videoRatingPilotTimeline(pool,lists,new URLSearchParams());};
    // Use the actual timeline nodes and hooks, including keyboard instruction navigation.
    for(const reason of ['consent','instructions','practice_feedback','test_intro','credits']) {
      const timeline=fresh();
      const nodes=timeline.flatMap(n=>n.timeline || [n]);
      const id=reason==='instructions'?'instructions':reason;
      const node=nodes.find(n=>n.data?.trial_id===id);
      const seed={type:jsPsychCallFunction,func:()=>{},data:{presence:{captions:true,other_text:true,logos:false,scene_text:false},notice_times:[1],distracting_times:[],practice_correct:false}};
      jsPsych.run(reason==='practice_feedback'?[seed,node]:[node]);display=jsPsych.getDisplayElement();
      await until(()=>q('.screen-warning'));
      if(reason==='instructions') {
        await advance(100000);q('#jspsych-instructions-next').click();await wait(50);await advance(91000);
        assert(!q('.inactivity-end'),'each instruction page receives its own allowance');
      } else await advance(((reason==='consent'?videoRatingPilotLimits.consent:120)-29)*1000);
      assert(!q('.screen-warning').hidden && /29 s left/.test(q('.screen-warning').textContent),'last-30-seconds warning on '+reason);
      const uploaded=uploads.length;await advance(31000);await until(()=>q('.inactivity-end'));
      if(reason==='consent') assert(completions===0 && uploads.length===uploaded && !jsPsych.data.get().values().some(d=>d.trial_id==='inactivity_end'),'consent timeout records and uploads nothing');
      else assert(completions===0 && uploads.at(-1).at(-1).early_end_reason===reason+'_timeout' && uploads.at(-1).at(-1).trial_id==='inactivity_end','screen timeout uploads partial data without completing: '+reason);
      q('button')?.click();await wait(20);assert(q('.inactivity-end'),'ended page has no route to completion');
    }
    // Two practices and a test video share one strike count; feedback is skipped.
    const timeline=fresh();videoRatingPilotLimits.play=.1;
    const chosen=[];let practice=0,test=0;
    for(let i=0;i<timeline.length;i++)if(timeline[i].type===jsPsychVideoRating) {
      if(timeline[i].data.exp_stage==='practice' && practice++<2){chosen.push(timeline[i],timeline[i+1],timeline[i+2]);}
      else if(timeline[i].data.exp_stage==='test' && test++<1)chosen.push(timeline[i],timeline[i+1]);
    }
    jsPsych.run(chosen);display=jsPsych.getDisplayElement();await until(()=>q('.inactivity-end'));
    const ended=uploads.at(-1),videos=ended.filter(d=>d.trial_id==='video_rating');
    assert(videos.length===3 && !ended.some(d=>d.trial_id==='practice_feedback') && videos.every(d=>d.video_timeout_step==='ready') && ended.at(-1).timed_out_video_count===3,'three strikes across practice and test end the session');
    assert(ended.at(-1).early_end_reason==='video_timeout_limit' && completions===0,'three strikes never invoke the deployment completion callback');
    const normal=fresh().find(n=>n.data?.trial_id==='end');jsPsych.run([normal]);display=jsPsych.getDisplayElement();
    await until(()=>q('.screen-warning'));await advance(61000);await until(()=>completions===1);
    assert(jsPsych.data.get().last(1).values()[0].auto_submitted===true,'Finish submits automatically after 60 seconds');
    window.dataSync=originalSync;
    return {assertions};
  } finally {Date.now=originalNow;Object.assign(videoRatingPilotLimits,originalLimits);}
}

async function runVideoRatingFeedbackBrowserTests() {
  const pool=await (await fetch(new URL('study/pool.json',videoRatingPilotAssetBase))).json();
  const lists=await (await fetch(new URL('study/lists.json',videoRatingPilotAssetBase))).json();
  const assertions=[];
  for(let i=0;i<pool.practice_ids.length;i++) {
    jsPsych=initJsPsych();
    const feedback=videoRatingPilotTimeline(pool,lists,new URLSearchParams()).flatMap(n=>n.timeline||[n]).filter(n=>n.data?.trial_id==='practice_feedback')[i];
    const clip=pool.clips.find(c=>c.clip_id===pool.practice_ids[i]);
    const data={presence:{...clip.expected_presence,logos:!clip.expected_presence.logos},practice_correct:false,notice_times:[1.23,2.5],distracting_times:[.5]};
    jsPsych.run([{type:jsPsychCallFunction,func:()=>{},data},feedback]);
    await new Promise(r=>setTimeout(r,50));
    const cards=[...document.querySelectorAll('.feedback-answers article')];
    if(cards.length!==4 || document.querySelector('.practice-feedback table'))throw Error('Feedback must have four cards');
    if(!cards.some(c=>c.textContent.includes('✗ Mismatch')) || !cards.some(c=>c.textContent.includes('✓ Match')))throw Error('Matches need words and symbols');
    if(!cards.every(c=>c.textContent.includes('You answered:') && c.textContent.includes('Correct answer:') && getComputedStyle(c).textAlign==='left' && parseFloat(getComputedStyle(c).fontSize)>=17))throw Error('Feedback answers must be readable and left aligned');
    const warning=document.querySelector('.screen-warning');warning.hidden=false;warning.textContent='29 s left — continue or the study will end.';
    for(const el of [document.scrollingElement,document.querySelector('.jspsych-content-wrapper')])if(el && (el.scrollHeight>el.clientHeight+1 || el.scrollWidth>el.clientWidth+1))throw Error('Practice '+(i+1)+' scrolls at '+innerWidth+' × '+innerHeight);
    assertions.push('Practice '+(i+1)+' has readable mixed feedback and no scroll, including its warning');
    document.querySelector('#jspsych-html-button-response-button-0 button').click();
  }
  return {assertions};
}

async function runVideoRatingExampleBrowserTests() {
  const pool=await (await fetch(new URL('study/pool.json',videoRatingPilotAssetBase))).json();
  const lists=await (await fetch(new URL('study/lists.json',videoRatingPilotAssetBase))).json();
  const assertions=[];
  for(let i=2;i<=5;i++) {
    jsPsych=initJsPsych();
    const instructions=videoRatingPilotTimeline(pool,lists,new URLSearchParams()).find(n=>n.data?.trial_id==='instructions');
    jsPsych.run([{...instructions,pages:[instructions.pages[i]]}]);
    await new Promise(r=>setTimeout(r,50));
    await Promise.all([...document.images].map(image=>image.decode()));
    const images=[...document.querySelectorAll('.examples img')];
    const bounds=images.map(image=>image.getBoundingClientRect());
    const paired=images.length===2;
    if(bounds.some(b=>b.width<(paired?256:400)-1))throw Error('Examples must be no smaller than the earlier 400 px single and 256 px paired sizes');
    if(innerWidth>=1280 && innerHeight>=720 && bounds.some(b=>b.width<(paired?500:650)))throw Error('Instruction examples must use the available width');
    if(paired && (Math.abs(bounds[0].width-bounds[1].width)>1 || Math.abs(bounds[0].top-bounds[1].top)>1 || bounds[0].right>bounds[1].left))throw Error('Paired examples must be equally large and side by side');
    if(bounds.some(b=>Math.abs(b.width/b.height-16/9)>.01) || images.some(image=>getComputedStyle(image).objectFit!=='contain'))throw Error('Examples must preserve the picture aspect ratio');
    const text=document.querySelector('.definition-body > div').getBoundingClientRect();
    const below=bounds.every(b=>b.top>=text.bottom), beside=!paired && innerHeight<575 && bounds.every(b=>b.left>=text.right);
    if(!below && !beside)throw Error('Examples must sit below the definition text, or beside it for a single example on a short window');
    const warning=document.querySelector('.screen-warning');warning.hidden=false;warning.textContent='29 s left — continue or the study will end.';
    for(const el of [document.scrollingElement,document.querySelector('.jspsych-content-wrapper')])if(el.scrollHeight>el.clientHeight+1 || el.scrollWidth>el.clientWidth+1)throw Error('Instruction '+(i+1)+' scrolls at '+innerWidth+' × '+innerHeight);
    assertions.push('Instruction '+(i+1)+' has large, undistorted examples '+(below?'below':'beside')+' readable text without scrolling');
    document.querySelector('#jspsych-instructions-next').click();
  }
  return {assertions};
}
