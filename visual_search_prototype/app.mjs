import {generateTrials,planSession,score,defaults} from './core.mjs';
const q=s=>document.querySelector(s),video=q('video');
const params=new URLSearchParams(location.search), results=[];
let trials=[],index=0,phase='loading',clock=null,response={},started=null,playback=null,session=null;
const config={...defaults};
function message(text){q('#message').textContent=text;}
function timer(seconds,expire){
 clock?.stop();clock=videoRatingPilotTimer(seconds,left=>q('#timer').textContent=`${left} s left`,expire);clock.resume();
}
function complete(kind){
 if(phase==='done') return;
 const oldPhase=phase;phase='done';clock?.stop();video.pause();
 response={...response,kind,elapsedMs:performance.now()-started,playbackElapsedMs:playback===null?null:performance.now()-playback,completionPhase:oldPhase};
 const trial=trials[index], scored=score(trial,response,config.tolerance);
 results.push({trial:structuredClone(trial),response,score:scored,config:{...config},recordedAt:new Date().toISOString()});
 q('#play').hidden=true;q('#absent').hidden=true;q('#next').hidden=false;
 message(trial.practice ? `Practice: ${scored.unscorable?'not scored':scored.correct?'correct':'incorrect'}. ${trial.present?'Press Space while the target is visible, then click inside it.':'The target was absent.'}` : 'Response recorded.');
}
function loadTrial(){
 if(index>=trials.length){phase='finished';video.hidden=true;q('#next').hidden=true;q('#download').hidden=false;q('#cue').textContent='Demo complete';q('#timer').textContent='';message(`${session.main.length?'':'Practice-only demo: too few trials for a separate main block. '}Download the trial and response data as JSON.`);return;}
 const trial=trials[index];phase='ready';response={};started=performance.now();playback=null;
 q('#progress').textContent=`${trial.practice?'Practice':'Trial'} ${index+1} / ${trials.length}`;q('#cue').textContent=trial.label;
 q('#next').hidden=true;q('#absent').hidden=true;q('#play').hidden=false;q('#play').disabled=true;
 video.src=trial.media;video.load();message('Ready: press Play clip.');timer(videoRatingPilotLimits.play,()=>complete('timeout'));
}
video.oncanplay=()=>{if(phase==='ready')q('#play').disabled=false;};
video.onerror=()=>{if(!['loading','finished','done'].includes(phase))complete('media_error');};
q('#play').onclick=async()=>{
 if(phase!=='ready')return;
 phase='starting';q('#play').hidden=true;clock?.stop();
 // Bound loading and buffering independently so a stalled media request cannot hang the demo.
 timer(trials[index].duration+videoRatingPilotLimits.play,()=>complete('timeout'));
 try {await video.play();}catch{complete('media_error');}
};
video.onplaying=()=>{if(phase==='starting'){phase='watch';playback=performance.now();message('Watch for the target. Press Space when it appears.');}};
document.addEventListener('keydown',event=>{
 if(event.code!=='Space' || event.repeat || phase!=='watch' || video.paused)return;
 event.preventDefault();response.keyTime=video.currentTime;response.keyRtMs=performance.now()-playback;
 video.pause();phase='click';message('Click the target on the frozen frame.');timer(videoRatingPilotLimits.annotation,()=>complete('timeout'));
});
video.onclick=event=>{
 if(phase!=='click')return;
 const rect=video.getBoundingClientRect(),picture=videoRatingPilot.pictureRect(video.videoWidth,video.videoHeight,rect.width,rect.height);
 const x=(event.clientX-rect.left-picture.x)/picture.width,y=(event.clientY-rect.top-picture.y)/picture.height;
 if(x<0 || x>1 || y<0 || y>1)return;
 response.click={x,y,time:video.currentTime,elapsedMs:performance.now()-started};complete('present');
};
video.onended=()=>{if(phase!=='watch')return;phase='absent';q('#absent').hidden=false;message('The clip has ended. If you did not see the target, choose Target absent.');timer(videoRatingPilotLimits.questions,()=>complete('timeout'));};
q('#absent').onclick=()=>{if(phase==='absent')complete('absent');};
q('#next').onclick=()=>{index++;loadTrial();};
q('#download').onclick=()=>{
 const url=URL.createObjectURL(new Blob([JSON.stringify({schemaVersion:1,annotationUrl,seed:session.seed,results},null,2)],{type:'application/json'}));
 const a=document.createElement('a');a.href=url;a.download='visual-search-results.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
};
let annotationUrl;
try {
 annotationUrl=new URL(params.get('annotations') || 'demo.json',location.href).href;
 const fetched=await fetch(annotationUrl);if(!fetched.ok)throw Error(`HTTP ${fetched.status}`);
 const annotation=await fetched.json();
 if(annotation.settings)Object.assign(config,annotation.settings);
 for(const clip of annotation.clips)clip.media=new URL(clip.media,annotationUrl).href;
 const generated=generateTrials(annotation,config);
 if(!generated.length)throw Error('No eligible targets; check visibility and generic-label settings.');
 session=planSession(generated,params.has('seed')?Number(params.get('seed')):crypto.getRandomValues(new Uint32Array(1))[0]);
 trials=[...session.practice,...session.main];loadTrial();
} catch(error){phase='error';message(`Cannot start: ${error.message}`);}
