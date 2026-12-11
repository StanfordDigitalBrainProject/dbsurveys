var video_rating_pilot_experiment = [];

var videoRatingPilotMinutes = 12;
var videoRatingPilotQuestionLabels = {captions:'Captions or subtitles', other_text:'Other added text',
  logos:'Logos or watermarks', scene_text:'Writing in the scene'};

var videoRatingPilotInactivityHTML='<section class="video-rating-pilot inactivity-end"><h2>Study ended for inactivity</h2>'+
  '<p>This study ended because it was left idle and can no longer be completed.</p>'+
  '<p>Please return your submission on Prolific.</p></section>';

// The terminal page deliberately never finishes its trial. Deploy's on_finish
// uploads status "finished"; dataSync uploads "started" without completing a battery.
function videoRatingPilotSession(instance) {
  var count=0, ended=false, terminalShown=false, reason=null;
  function properties(){
    var data={timed_out_video_count:count,ended_early:ended,early_end_reason:reason};
    instance.data.addProperties(data);return data;
  }
  properties();
  return {
    video:function(data){
      if(data.video_timeout_step) count++;
      if(count>=videoRatingPilotLimits.timedOutVideos){ended=true;reason='video_timeout_limit';}
      Object.assign(data,properties());
    },
    ended:function(){return ended;},
    end:function(display,why,details){
      if(terminalShown) return;
      ended=true;reason=why;terminalShown=true;
      instance.data.write(Object.assign({},details,properties()));
      instance.data.addDataToLastTrial({trial_id:'inactivity_end'});
      if(instance.pluginAPI) instance.pluginAPI.cancelAllKeyboardResponses();
      display.innerHTML=videoRatingPilotInactivityHTML;
      if(typeof window.dataSync==='function') window.dataSync();
    }
  };
}

// Attach to existing plugins so instruction navigation and their response data
// stay intact. Instruction pages replace their section on both mouse/key navigation.
function videoRatingPilotTimedScreen(node,session,seconds,reason) {
  var clock=null, observer=null;
  node.on_load=function(){
    var display=jsPsych.getDisplayElement(), section=null;
    function arm(){
      var next=display.querySelector('.video-rating-pilot');
      if(!next || next===section) return;
      section=next;if(clock)clock.stop();
      var warning=document.createElement('p');warning.className='screen-warning';
      warning.setAttribute('role','status');section.appendChild(warning);
      clock=videoRatingPilotTimer(seconds,function(left){
        warning.hidden=left>videoRatingPilotLimits.warning;
        warning.textContent=left+' s left — '+(reason==='finish'?'responses submit automatically.':'continue or the study will end.');
      },function(){
        observer.disconnect();
        if(reason==='finish') jsPsych.finishTrial({auto_submitted:true});
        else if(reason==='consent') display.innerHTML=videoRatingPilotInactivityHTML;
        else session.end(display,reason+'_timeout',{timed_out_screen:node.data.trial_id,
          instruction_page:section.dataset.instructionPage ? Number(section.dataset.instructionPage) : null});
      });clock.resume();
    }
    observer=new MutationObserver(arm);observer.observe(display,{childList:true});arm();
    // Like a consent timeout, declining records and syncs nothing before consent.
    var decline=display.querySelector('.consent-decline');
    if(decline) decline.addEventListener('click',function(){clock.stop();observer.disconnect();});
  };
  var finish=node.on_finish;
  node.on_finish=function(data){if(clock)clock.stop();if(observer)observer.disconnect();if(finish)finish(data);};
  return node;
}

var jsPsychVideoRatingIdleEnd=(function(){
  class IdleEnd {
    trial(display,trial){trial.end(display);}
  }
  IdleEnd.info={name:'video-rating-idle-end',parameters:{end:{type:jsPsychModule.ParameterType.FUNCTION,default:undefined}}};
  return IdleEnd;
})();

function videoRatingPilotTimeline(pool, bundle, params) {
  var pid=params.get('PROLIFIC_PID') || params.get('PROLIFIC_ID');
  var efVars=(typeof window!=='undefined' && window.efVars) || {};
  var assignment=videoRatingPool.assignList(bundle,{groupIndex:efVars.group_index,pid:pid});
  var list=assignment.list;
  var byId=new Map(pool.clips.map(function(c){return [c.clip_id,c];}));
  var selected=list.clip_ids.map(function(id){return byId.get(id);});
  var practice=pool.practice_ids.map(function(id){return byId.get(id);});
  var base=videoRatingPool.mediaURL(pool.base_url,new URL(videoRatingPilotSettings.manifest,videoRatingPilotAssetBase));
  var esc=videoRatingPilot.escape, timeline=[], session=videoRatingPilotSession(jsPsych);
  function screen(node,seconds,reason){return videoRatingPilotTimedScreen(node,session,seconds,reason);}
  function idleGate(){return {timeline:[{type:jsPsychVideoRatingIdleEnd,end:function(display){session.end(display,'video_timeout_limit');}}],conditional_function:session.ended};}
  jsPsych.data.addProperties({exp_id:'video_rating_pilot', PROLIFIC_PID:pid,
    STUDY_ID:params.get('STUDY_ID'), SESSION_ID:params.get('SESSION_ID'),
    pool_id:pool.pool_id, list_id:list.list_id, list_seed:bundle.seed,
    assignment_mode:assignment.mode, group_index:assignment.group_index, main_count:bundle.main_count,
    actual_sample_size:selected.length});
  var frames=new Map(pool.example_frames.map(function(f){return [f.id,f];}));
  // Example frames are optional per category; a missing id simply shows no picture.
  function example(ids){
    var shown=ids.map(function(id){return frames.get(id);}).filter(Boolean);
    return shown.length ? '<div class="examples'+(shown.length>1?' two':'')+'">'+shown.map(function(f){
      return '<figure><img src="'+esc(videoRatingPool.mediaURL(f.image_url,base))+'" alt="'+esc(f.caption)+'"><figcaption>'+esc(f.caption)+'</figcaption></figure>';
    }).join('')+'</div>' : '';
  }
  function definition(title, body, ids){
    return '<section class="video-rating-pilot definition"><h2>'+title+'</h2><div class="definition-body"><div>'+body+'</div>'+example(ids)+'</div></section>';
  }
  timeline.push(screen({type:jsPsychVideoRatingConsent,data:{trial_id:'consent'}},videoRatingPilotLimits.consent,'consent'));
  timeline.push(screen({type:jsPsychInstructions, show_clickable_nav:true, data:{trial_id:'instructions'}, pages:[
    '<section class="video-rating-pilot"><h1>Video Rating Pilot</h1>'+
    '<p>You will watch '+selected.length+' short videos after '+practice.length+' practice videos. Allow about '+videoRatingPilotMinutes+' minutes.</p>'+
    '<p>Steps are timed; if the study is left idle, it ends and cannot be completed.</p>'+
    '<p>The next pages explain what to look for. Please read them carefully.</p></section>',
    '<section class="video-rating-pilot"><h2>What to look for</h2><p>Videos are often edited before they are posted. We want to know what was <strong>added on top of the picture</strong> in editing. After each video you will answer four Yes or No questions:</p>'+
    '<ol><li><strong>Captions or subtitles</strong></li><li><strong>Other added text</strong></li><li><strong>Logos or watermarks</strong></li><li><strong>Writing in the scene</strong>: writing that was filmed, not added</li></ol>'+
    '<p>The next pages show a real example of each.</p></section>',
    definition('Captions or subtitles','<p>Added text that <strong>writes out or translates speech or sounds</strong>: what someone says, narration, or sound descriptions such as [music].</p>'+
      '<p>Titles and name labels are <strong>not</strong> captions, even near the bottom of the picture. They count as other added text.</p>',['captions']),
    definition('Other added text','<p>Any <strong>other text added in editing</strong>: titles, title cards, name labels, ingredient or step labels, dates, and explanatory text.</p>'+
      '<p>Channel names and @handles are not other added text; they count as logos or watermarks.</p>',['other_text']),
    definition('Logos or watermarks','<p><strong>Branding added on top of the video</strong>, often small and in a corner. Any of these counts:</p>'+
      '<ul><li>a graphic logo or emblem;</li><li>a channel name or @handle written as text;</li><li>a stock-footage watermark across the picture.</li></ul>',['logos','logos_text']),
    definition('Writing in the scene does not count as added','<p>Logos and writing <strong>physically in the filmed scene</strong>, such as on clothing, products, signs or storefronts, are not captions, added text or logos.</p>'+
      '<p>Answer Yes to the last question, <strong>Writing in the scene</strong>, when you can read writing like this.</p>'+
      '<p>Ignore arrows, circles and similar drawn marks.</p>',['scene_text']),
    '<section class="video-rating-pilot"><h2>While each video plays</h2><p>Rest one hand near the Space bar and the D key. The video keeps playing whenever you press a key, and you can press either key more than once.</p>'+
    '<p>Press <strong>Space</strong> as soon as you notice captions or subtitles: text showing what is said or heard. Do not press Space for other added text or logos; you will mark those after the video.</p>'+
    '<p>Press <strong>D</strong> whenever something is distracting or inappropriate.</p>'+
    '<p>If you miss a moment, keep watching; you will answer questions about the whole clip afterwards.</p></section>',
    '<section class="video-rating-pilot"><h2>After each video</h2><p>Answer Yes or No for each of the four questions.</p>'+
    '<p>For each Yes to captions, other added text or logos, use the frame slider to find an example and drag a tight box around it. For captions, if you pressed Space, the first frame shown is from your first press. Draw more boxes for additional examples; you can use different frames.</p>'+
    '<p>Then rate how distracting that category was overall, from 1 (not at all) to 5 (extremely). Something can be present and not distracting. Writing in the scene needs no boxes or rating.</p>'+
    '<p>Use a computer with a keyboard and a mouse or trackpad, and keep this browser window at its current size.</p></section>'
  ].map(function(page,index){return page.replace('<section ', '<section data-instruction-page="'+(index+1)+'" ');})},videoRatingPilotLimits.screen,'instructions'));
  var practicePrompts=['Practice: press Space as soon as captions appear. You will get feedback after each practice.',
    'Practice: press Space only for captions, and press D once to try it.'];
  function trial(clip,stage,index){var node={
    type:jsPsychVideoRating, heading:stage==='practice'?'Practice '+(index+1)+' of '+practice.length:'Video '+(index+1)+' of '+selected.length,
    video_url:videoRatingPool.mediaURL(clip.video_url,base),
    data:{trial_id:'video_rating',exp_stage:stage,clip_id:clip.clip_id,source_id:clip.source_id,
      channel_id:clip.channel_id,manifest_duration:clip.duration,list_position:stage==='test'?index+1:null,
      expected_presence:stage==='practice'?clip.expected_presence:null,
      license:clip.license || null,attribution:clip.attribution || null},
    on_finish:function(data){
      session.video(data);
      if(stage!=='practice') return;
      if(data.media_error){data.practice_question_correct=null;data.practice_correct=null;return;}
      var scores=Object.fromEntries(videoRatingPool.questions.map(function(c){
        return [c,data.presence[c]===null ? null : data.presence[c]===clip.expected_presence[c]];}));
      data.practice_question_correct=scores;
      data.practice_correct=data.video_timeout_step || Object.values(scores).includes(null) ? null : Object.values(scores).every(Boolean);
    }
  };
  if(stage==='practice') node.prompt=practicePrompts[index] || 'Practice: watch the whole clip and answer as you will for the real videos.';
  return node;}
  function pressFeedback(times,label,note){
    return (times && times.length ? label+' was recorded '+times.length+(times.length===1?' time':' times')+', first at '+times[0].toFixed(1)+' s.' :
      'No '+label+' press was recorded.')+' '+note;
  }
  function answer(value){return value===true?'Yes':value===false?'No':'—';}
  practice.forEach(function(clip,index){
    timeline.push(trial(clip,'practice',index));timeline.push(idleGate());
    timeline.push({timeline:[screen({type:jsPsychHtmlButtonResponse, choices:['Continue'],data:{trial_id:'practice_feedback'},stimulus:function(){
      var last=jsPsych.data.get().last(1).values()[0];
      if(last.media_error) return '<section class="video-rating-pilot"><h2>Practice feedback</h2><p>Playback failed, so this practice was not scored. The correct answers were:</p>'+
        '<ul>'+videoRatingPool.questions.map(function(c){return '<li><strong>'+videoRatingPilotQuestionLabels[c]+':</strong> '+esc(clip.feedback[c])+'</li>';}).join('')+'</ul></section>';
      return '<section class="video-rating-pilot practice-feedback"><h2>Practice feedback</h2><p>'+(last.practice_correct?'All four answers were correct.':'Some answers differ from ours. Read why before continuing.')+'</p>'+
        '<div class="feedback-answers">'+videoRatingPool.questions.map(function(c){
          var right=last.presence[c]===clip.expected_presence[c];
          return '<article class="'+(right?'right':'wrong')+'"><h3>'+videoRatingPilotQuestionLabels[c]+'</h3><div><p><strong>'+(right?'✓ Match':'✗ Mismatch')+'</strong> · You answered: '+answer(last.presence[c])+' · Correct answer: '+answer(clip.expected_presence[c])+'</p><p>'+esc(clip.feedback[c])+'</p></div></article>';
        }).join('')+'</div><p class="hint">'+
        pressFeedback(last.notice_times,'Space',clip.expected_presence.captions?'In the videos, press Space as soon as you notice captions or subtitles.':'This example has no captions, so Space was not needed.')+' '+
        (index===1?pressFeedback(last.distracting_times,'D','In the videos, press D whenever something is distracting or inappropriate.'):'')+'</p></section>';
    }},videoRatingPilotLimits.screen,'practice_feedback')],conditional_function:function(){return !jsPsych.data.get().last(1).values()[0].video_timeout_step;}});
  });
  timeline.push(screen({type:jsPsychHtmlButtonResponse,choices:['Begin videos'],data:{trial_id:'test_intro'},
    stimulus:'<section class="video-rating-pilot"><h2>Practice complete</h2><p>The next '+selected.length+' videos use the same steps, without feedback. Please watch each one through.</p></section>'},videoRatingPilotLimits.screen,'test_intro'));
  selected.forEach(function(clip,index){
    timeline.push(trial(clip,'test',index));timeline.push(idleGate());
    timeline.push({type:jsPsychCallFunction,func:function(){if(typeof window.dataSync==='function')window.dataSync();}});
  });
  // Only clips that carry an attribution (the CC BY fixture) need a credits page.
  var credits=selected.concat(practice).filter(function(c){return c.attribution;});
  for(var creditIndex=0;creditIndex<credits.length;creditIndex+=3) {
  timeline.push(screen({type:jsPsychHtmlButtonResponse,choices:['Continue'],data:{trial_id:'credits',credits_page:creditIndex/3+1},
    stimulus:'<section class="video-rating-pilot"><h2>Video credits</h2><div class="video-credits"><ul>'+credits.slice(creditIndex,creditIndex+3).map(function(c){
      return '<li><strong>'+esc(c.clip_id)+'</strong>: '+esc(c.attribution)+'</li>';
    }).join('')+'</ul></div></section>'},videoRatingPilotLimits.screen,'credits'));
  }
  timeline.push(screen({type:jsPsychHtmlButtonResponse,choices:['Finish'],data:{trial_id:'end'},
    stimulus:'<section class="video-rating-pilot"><h2>Thank you</h2><p>Click Finish to submit your responses, then follow the deployment page’s instructions.</p></section>'},videoRatingPilotLimits.finish,'finish'));
  return timeline;
}

/* Renders the protocol text without changing a word: blank lines become
   paragraphs, line breaks stay, and leading CAPITALIZED labels are bolded. */
function videoRatingPilotConsentHTML(text) {
  var esc=videoRatingPilot.escape;
  return text.trim().split(/\n\s*\n/).map(function(block){
    return '<p>'+block.split('\n').map(function(line){
      var label=/^(\s*[A-Z][A-Z' ]+:)(.*)$/.exec(line);
      return label ? '<strong>'+esc(label[1])+'</strong>'+esc(label[2]) : esc(line);
    }).join('<br>')+'</p>';
  }).join('');
}

/* Consent: both confirmations are required to start. Declining ends the
   session on this screen: the trial never finishes, so nothing is saved or synced. */
var jsPsychVideoRatingConsent=(function(){
  class Consent {
    constructor(instance){this.jsPsych=instance;}
    trial(display){
      var instance=this.jsPsych, started=performance.now();
      display.innerHTML='<section class="video-rating-pilot consent"><h2>Consent to participate</h2>'+
        '<div class="consent-text" tabindex="0">'+videoRatingPilotConsentHTML(videoRatingPilotConsentText)+'</div>'+
        '<label><input type="checkbox" name="age"> I confirm that I am between 18 and 50 years of age.</label>'+
        '<label><input type="checkbox" name="agree"> I have read this form and I agree to participate in this research.</label>'+
        '<div><button class="consent-accept" disabled>I agree — start the study</button><button class="consent-decline">I do not agree</button></div></section>';
      var q=function(s){return display.querySelector(s);};
      function update(){q('.consent-accept').disabled=!(q('input[name="age"]').checked && q('input[name="agree"]').checked);}
      q('input[name="age"]').onchange=update; q('input[name="agree"]').onchange=update;
      q('.consent-accept').onclick=function(){
        if(q('.consent-accept').disabled) return;
        var time=new Date().toISOString();
        instance.data.addProperties({consent_given:true, consent_time:time});
        instance.finishTrial({trial_id:'consent', consent_given:true, consent_age_18_to_50:true, consent_agreed:true,
          consent_time:time, consent_protocol:'IRB-79011', rt:performance.now()-started});
      };
      q('.consent-decline').onclick=function(){
        display.innerHTML='<section class="video-rating-pilot"><h2>You have chosen not to take part</h2>'+
          '<p>No responses were recorded. You may close this window now and return the study on Prolific.</p></section>';
      };
    }
  }
  Consent.info={name:'video-rating-consent',parameters:{}}; return Consent;
})();

// Loading is a real trial: deploy calls init synchronously before jsPsych.run.
var jsPsychVideoRatingLoad=(function(){
  class Load {
    constructor(instance){this.jsPsych=instance;}
    trial(display){
      var instance=this.jsPsych;
      display.innerHTML='<section class="video-rating-pilot"><p role="status">Loading video lists…</p><button hidden>Retry</button></section>';
      async function load(){
        var message=display.querySelector('p'), retry=display.querySelector('button'); retry.hidden=true;
        if(!videoRatingPilot.desktop()){
          var minimum=videoRatingPilot.minimumWindow;
          message.textContent='Please use a desktop or laptop with a mouse or trackpad. This study needs a browser window of at least '+minimum.width+' × '+minimum.height+
            ' pixels; yours is '+window.innerWidth+' × '+window.innerHeight+'. Maximize the window, or zoom out with Ctrl and minus (Cmd and minus on a Mac), then click Retry.';
          retry.hidden=false; return;
        }
        var frameWidth=videoRatingPilot.frameWidth(window.innerWidth,window.innerHeight);
        document.documentElement.style.setProperty('--video-frame-width',frameWidth+'px');
        instance.data.addProperties({video_frame_width:frameWidth,video_frame_height:frameWidth*9/16});
        message.textContent='Loading video lists…';
        try {
          var urls=[videoRatingPilotSettings.manifest,videoRatingPilotSettings.lists].map(function(p){return new URL(p,videoRatingPilotAssetBase).href;});
          var files=await Promise.all(urls.map(async function(url){var response=await fetch(url,{cache:'no-cache'}); if(!response.ok)throw new Error('Could not load '+url); return response.json();}));
          var pool=videoRatingPool.validatePool(files[0],urls[0]);
          var lists=videoRatingPool.validateLists(pool,files[1]);
          instance.addNodeToEndOfTimeline({timeline:videoRatingPilotTimeline(pool,lists,new URLSearchParams(window.location.search))});
          instance.finishTrial({trial_id:'pool_loaded'});
        } catch(error){message.textContent='The video lists could not load. Please retry. '+error.message; retry.hidden=false;}
      }
      display.querySelector('button').onclick=load; load();
    }
  }
  Load.info={name:'video-rating-load',parameters:{}}; return Load;
})();
function video_rating_pilot_init(){video_rating_pilot_experiment.length=0;video_rating_pilot_experiment.push({type:jsPsychVideoRatingLoad});}
