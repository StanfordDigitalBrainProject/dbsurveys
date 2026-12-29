var jsPsychVideoRating = (function (jspsych) {
  'use strict';
  // Annotated categories: boxes and a distraction rating for each Yes.
  var categories = [
    {id:'captions', label:'Captions or subtitles', description:'Added text that writes out or translates speech or sounds. Not titles or labels.'},
    {id:'other_text', label:'Other added text', description:'Any other text added in editing: titles, title cards, name labels.'},
    {id:'logos', label:'Logos or watermarks', description:'Added branding: a channel name or @handle, a logo, a watermark.'}
  ];
  // Asked after the annotated categories, with no boxes or rating.
  var sceneQuestion = {id:'scene_text', label:'Writing in the scene', description:'Is there readable writing in the scene itself, such as on signs, clothing or products?'};
  var questions = categories.concat([sceneQuestion]);
  // Playback keys: presses are timestamped while the clip plays and never pause it.
  var pressKeys = {
    Space:{name:'notice', label:'Space', meaning:'captions or subtitles'},
    KeyD:{name:'distracting', label:'D', meaning:'distracting or inappropriate'}
  };
  class VideoRatingPlugin {
    constructor(jsPsych) { this.jsPsych = jsPsych; }
    trial(display, trial) {
      var jsPsych = this.jsPsych, started = performance.now(), phase = 'ready';
      var presence = {}, ratings = {}, boxes = [], current = 0, active = [], anchor = null, draft = null;
      var playedThrough = false, mediaError = null, playbackStarted = null, presenceStarted = null, presenceRT = null;
      var annotationStarted = null, requestedFrame = 0, frameSource = null;
      var stepClock=null, timedOutStep=null;
      var presses = {notice:{times:[], rts:[]}, distracting:{times:[], rts:[]}};
      display.innerHTML = '<section class="video-rating-pilot"><h2></h2>' +
        '<p class="step-countdown" role="timer" aria-label="Time remaining for this step"></p><p class="watch-prompt"></p><div class="trial-grid"><div class="video-panel">' +
        '<div class="frame"><video playsinline preload="auto" disablepictureinpicture></video>' +
        '<div class="drawing" hidden aria-label="Drag boxes around the selected category"></div></div>' +
        '<p class="key-reminder">' + Object.keys(pressKeys).map(function (code) {
          return '<span class="key key-' + pressKeys[code].name + '"><kbd>' + pressKeys[code].label + '</kbd> ' + pressKeys[code].meaning + '</span>';
        }).join('') + '</p>' +
        '<p class="status" role="status" aria-live="polite" tabindex="-1" hidden></p>' +
         '<button class="play">Play video</button></div><div class="question-panel">' +
        '<form class="presence" hidden><h3>What appeared anywhere in this video?</h3>' + questions.map(function (c) {
          return '<fieldset><legend>' + c.label + '</legend><p class="hint">' + c.description + '</p>' +
            '<label><input type="radio" name="' + c.id + '" value="yes" required> Yes</label> ' +
            '<label><input type="radio" name="' + c.id + '" value="no" required> No</label></fieldset>';
        }).join('') + '<button type="submit">Continue</button></form>' +
        '<form class="annotation" hidden><h3 class="category-title"></h3>' +
        '<p class="hint">Choose a frame, then drag a tight box around each example. You can draw more than one box, including on different frames.</p>' +
        '<label>Video frame <output class="frame-time">0.00 s</output><input class="seek" type="range" min="0" value="0" step="0.01"></label>' +
        '<p class="box-count"></p><button class="undo" type="button">Undo last box</button>' +
        '<button class="clear" type="button">Clear boxes for this category</button>' +
        '<fieldset class="distraction"><legend>How distracting was this category overall?</legend><div class="scale">' +
        ['Not at all','Slightly','Moderately','Very','Extremely'].map(function (label, i) {
          return '<label><input type="radio" name="distraction" value="' + (i+1) + '" required><span>' + (i+1) + '</span><span class="hint">' + label + '</span></label>';
        }).join('') + '</div></fieldset><button class="save" type="submit" disabled>Save category and continue</button></form>' +
        '<div class="error" hidden><p>Playback failed. You may retry or continue; missing ratings stay unknown.</p>' +
        '<button class="retry">Retry video</button><button class="skip">Continue without rating</button></div></div></div></section>';
      var q = function (s) {return display.querySelector(s);};
      var video = q('video'), drawing = q('.drawing'), viewing = videoRatingPilotViewing(video);
      q('h2').textContent = trial.heading;
      q('.watch-prompt').textContent = trial.prompt;
      // The status line stays hidden before playback so the Play screen fits the shortest window.
      function status(text) {q('.status').textContent = text; q('.status').hidden = false;}
      function stopClock(){if(stepClock)stepClock.stop();stepClock=null;}
      function readPresence(){
        questions.forEach(function(c){var input=q('input[name="'+c.id+'"]:checked');presence[c.id]=input ? input.value==='yes' : null;});
        categories.forEach(function(c){if(!(c.id in ratings))ratings[c.id]=null;});
      }
      function saveCategory(){
        var input=q('input[name="distraction"]:checked'), category=categories[current].id;
        var rating=input ? Number(input.value) : null;
        ratings[category]=rating;
        active.forEach(function(b){boxes.push(Object.assign({},b,{category:category,rating:rating}));});
      }
      function startClock(step,seconds){
        stopClock();
        stepClock=videoRatingPilotTimer(seconds,function(left,paused){
          q('.step-countdown').textContent=left+' s left'+(paused?' (loading — paused)':'');
        },function(){
          timedOutStep=step;
          if(phase==='ready' || phase==='presence')readPresence();
          if(phase==='presence')presenceRT=performance.now()-presenceStarted;
          if(phase==='draw')saveCategory();
          finish();
        });
      }
      function finish() {
        if (phase === 'finished') return;
        stopClock();phase = 'finished'; viewing.stop(); video.pause(); document.removeEventListener('keydown', onKey);
        jsPsych.finishTrial(Object.assign({notice_times:presses.notice.times, notice_rts_ms:presses.notice.rts,
          distracting_times:presses.distracting.times, distracting_rts_ms:presses.distracting.rts,
          annotation_frame_source:frameSource, presence:presence, distraction:ratings, boxes:boxes,
          presence_rt_ms:presenceRT, annotation_rt_ms:annotationStarted === null ? null : performance.now()-annotationStarted,
          rt:performance.now()-started, playback_start_rt_ms:playbackStarted === null ? null : playbackStarted-started,
          video_duration:Number.isFinite(video.duration) ? video.duration : null,
          video_width:video.videoWidth, video_height:video.videoHeight,
          video_timeout_step:timedOutStep, played_through:playedThrough, media_error:mediaError}, viewing.data()));
      }
      function playbackError() {
        if (phase === 'finished') return;
        mediaError = mediaError || (video.error ? 'media_error_'+video.error.code : 'playback_failed');
        stopClock();q('.step-countdown').textContent='Timer paused — media error';
        phase = 'error'; viewing.stop(); video.pause();
        ['.play','.key-reminder','.presence','.annotation','.drawing'].forEach(function (s) {q(s).hidden=true;});
        q('.error').hidden=false; status('Playback problem. Retry or continue without rating.');
      }
      function onKey(event) {
        var key=pressKeys[event.code];
        if(!key || phase!=='watch') return;
        event.preventDefault();
        // Held keys auto-repeat; presses before playback starts are ignored.
        if(event.repeat || playbackStarted===null || video.paused || video.ended) return;
        presses[key.name].times.push(video.currentTime);
        presses[key.name].rts.push(performance.now()-playbackStarted);
        var chip=q('.key-'+key.name);
        chip.classList.remove('pressed'); void chip.offsetWidth; chip.classList.add('pressed');
        status(key.label+' recorded. Keep watching until the video ends.');
      }
      document.addEventListener('keydown', onKey);
      q('.play').onclick = async function () {
        if(phase!=='ready' || video.readyState<3)return;
        stopClock();q('.step-countdown').textContent='';phase='watch'; q('.play').hidden=true; status('Please watch until the video ends. Press Space or D at any time.');
        try {await video.play();} catch (_) {playbackError();}
      };
      q('.play').disabled=true;
      function mediaReady(){
        if(phase==='ready'){q('.play').disabled=false;if(stepClock)stepClock.resume();}
        else if(phase==='draw')frameReady();
      }
      video.addEventListener('canplay',mediaReady);
      ['waiting','seeking','loadstart'].forEach(function(event){
        video.addEventListener(event,function(){if(stepClock)stepClock.pause();if(phase==='ready')q('.play').disabled=true;});
      });
      video.addEventListener('playing', function () {
        if(playbackStarted===null) playbackStarted=performance.now();
        if(phase==='watch') viewing.start();
      });
      video.addEventListener('error', playbackError);
      video.addEventListener('ended', function () {
        if(phase!=='watch') return;
        viewing.stop(); playedThrough=true; phase='presence'; presenceStarted=performance.now(); q('.key-reminder').hidden=true;
        q('.presence').hidden=false; startClock('presence',videoRatingPilotLimits.questions);stepClock.resume(); status('Answer Yes or No for each question.'); q('.status').focus();
      });
      function sizePicture() {
        if (!video.videoWidth || !video.videoHeight) return;
        var frame=q('.frame').getBoundingClientRect();
        var picture=videoRatingPilot.pictureRect(video.videoWidth, video.videoHeight, frame.width, frame.height);
        drawing.style.left=picture.x+'px'; drawing.style.top=picture.y+'px';
        drawing.style.width=picture.width+'px'; drawing.style.height=picture.height+'px';
      }
      video.addEventListener('loadedmetadata', sizePicture);
      function renderBoxes() {
        drawing.innerHTML='';
        active.forEach(function (b) {if(Math.abs(b.video_time-video.currentTime)<0.06) paint(b);});
        if(draft) paint(draft);
        q('.box-count').textContent=active.length+' box'+(active.length===1?'':'es')+' saved for this category.';
        q('.save').disabled=active.length===0 || !q('input[name="distraction"]:checked') || !!anchor;
      }
      function paint(b) {
        var box=document.createElement('div'); box.className='box';
        box.style.left=b.x*100+'%'; box.style.top=b.y*100+'%';
        box.style.width=b.width*100+'%'; box.style.height=b.height*100+'%'; drawing.appendChild(box);
      }
      function frameReady() {
        if(phase!=='draw' || video.seeking || video.readyState<2) return;
        if(Math.abs(video.currentTime-requestedFrame)>0.1) {mediaError='annotation_seek_failed'; playbackError(); return;}
        drawing.hidden=false; renderBoxes();if(stepClock)stepClock.resume();
        status((captionsFromNotice() && requestedFrame===firstNoticeFrame() ? 'This is the frame at your first Space press. ' : '')+
          'Drag a box around '+categories[current].label.toLowerCase()+'.');
      }
      video.addEventListener('seeked', frameReady); video.addEventListener('loadeddata', frameReady);
      function captionsFromNotice() {return categories[current].id==='captions' && frameSource==='first_notice';}
      function firstNoticeFrame() {return Math.min(presses.notice.times[0],Math.max(0,video.duration-0.05));}
      function seek(time) {
        if(stepClock)stepClock.pause();
        if(phase==='finished')return;
        anchor=null; draft=null; drawing.hidden=true;
        requestedFrame=Math.min(time,Math.max(0,video.duration-0.05));
        q('.seek').value=requestedFrame; q('.frame-time').textContent=requestedFrame.toFixed(2)+' s';
        video.currentTime=requestedFrame; frameReady();
      }
      function nextCategory() {
        while(current<categories.length && !presence[categories[current].id]) current++;
        if(current===categories.length) {finish(); return;}
        phase='draw'; active=[]; anchor=null; draft=null;
        q('.annotation').reset(); q('.annotation').hidden=false;
        q('.category-title').textContent='Locate: '+categories[current].label;
        q('.seek').max=Math.max(0,video.duration-0.05);
        startClock('annotation_'+categories[current].id,videoRatingPilotLimits.annotation);
        seek(captionsFromNotice() ? presses.notice.times[0] : 0);
      }
      q('.presence').onsubmit=function (event) {
        event.preventDefault(); if(phase!=='presence' || !q('.presence').reportValidity()) return;
        stopClock();readPresence();
        presenceRT=performance.now()-presenceStarted; q('.presence').hidden=true;
        annotationStarted=categories.some(function(c){return presence[c.id];}) ? performance.now() : null;
        if(presence.captions) frameSource=presses.notice.times.length ? 'first_notice' : 'clip_start';
        nextCategory();
      };
      q('.seek').oninput=function(){seek(Number(q('.seek').value));};
      q('.undo').onclick=function(){active.pop(); renderBoxes();};
      q('.clear').onclick=function(){active=[]; anchor=null; draft=null; renderBoxes();};
      q('.distraction').onchange=renderBoxes;
      function point(event) {
        var bounds=drawing.getBoundingClientRect();
        return {x:Math.max(0,Math.min(1,(event.clientX-bounds.left)/bounds.width)),
          y:Math.max(0,Math.min(1,(event.clientY-bounds.top)/bounds.height))};
      }
      function draw(event) {
        if(!anchor) return;
        draft=videoRatingPilot.rectangle(anchor,point(event)); renderBoxes();
      }
      drawing.onpointerdown=function(event){
        if(event.button!==0 || phase!=='draw' || drawing.hidden || video.seeking) return;
        event.preventDefault(); anchor=point(event); draft=null; drawing.setPointerCapture(event.pointerId); renderBoxes();
      };
      drawing.onpointermove=draw;
      drawing.onpointerup=function(event){
        if(!anchor) return;
        draw(event);
        if(draft.width>=0.005 && draft.height>=0.005) active.push(Object.assign({},draft,{video_time:video.currentTime}));
        anchor=null; draft=null; renderBoxes();
      };
      drawing.onpointercancel=function(){anchor=null; draft=null; renderBoxes();};
      q('.annotation').onsubmit=function(event){
        event.preventDefault();
        if(phase!=='draw' || anchor || !active.length || !q('.annotation').reportValidity()) return;
        stopClock();saveCategory();
        current++; nextCategory();
      };
      q('.skip').onclick=function(){
        frameSource=null;
        questions.forEach(function(c){presence[c.id]=null;}); categories.forEach(function(c){ratings[c.id]=null;}); boxes=[]; finish();
      };
      q('.retry').onclick=function(){
        viewing.retry(mediaError);stopClock();phase='ready'; mediaError=null;timedOutStep=null; playedThrough=false; playbackStarted=null; presenceStarted=null;
        presenceRT=null; annotationStarted=null; frameSource=null; presence={};
        presses={notice:{times:[], rts:[]}, distracting:{times:[], rts:[]}}; q('.key-reminder').hidden=false; ratings={}; boxes=[]; active=[]; current=0; anchor=null; draft=null;
        q('.presence').reset(); q('.annotation').reset(); q('.error').hidden=true; q('.play').hidden=false;
        q('.play').disabled=true;startClock('ready',videoRatingPilotLimits.play);
        video.load(); q('.status').hidden=true;
      };
      // Attach error handling before assigning src (cached media can fail immediately).
      startClock('ready',videoRatingPilotLimits.play);
      video.src=trial.video_url;
    }
  }
  VideoRatingPlugin.info={name:'video-rating',parameters:{
    video_url:{type:jspsych.ParameterType.STRING,default:undefined},
    heading:{type:jspsych.ParameterType.STRING,default:'Video'},
    prompt:{type:jspsych.ParameterType.STRING,default:'Watch the whole clip. Press Space or D whenever they apply; the video keeps playing.'}
  }};
  return VideoRatingPlugin;
})(jsPsychModule);
