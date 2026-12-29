var event_boundary_pilot_experiment = [];

var eventBoundaryPilotMinutes = 13;
var eventBoundaryInactivityHTML='<section class="event-boundary inactivity-end"><h2>Study ended for inactivity</h2>'+
  '<p>This study ended because it was left idle and can no longer be completed.</p>'+
  '<p>Please return your submission on Prolific.</p></section>';

/* Session summary and the inactivity ending, as in video_rating_pilot. The
   terminal page never finishes its trial: the host's on_finish would upload
   status "finished", while dataSync uploads "started" without completing. */
function eventBoundarySession(instance) {
  var count=0, ended=false, terminalShown=false, reason=null;
  function properties(){
    var data={timed_out_clip_count:count,ended_early:ended,early_end_reason:reason};
    instance.data.addProperties(data);return data;
  }
  properties();
  return {
    clip:function(data){
      if(data.timed_out) count++;
      if(count>=eventBoundaryLimits.timedOutClips){ended=true;reason='clip_timeout_limit';}
      Object.assign(data,properties());
    },
    ended:function(){return ended;},
    end:function(display,why,details){
      if(terminalShown) return;
      ended=true;reason=why;terminalShown=true;
      instance.data.write(Object.assign({},details,properties()));
      instance.data.addDataToLastTrial({trial_id:'inactivity_end'});
      if(instance.pluginAPI) instance.pluginAPI.cancelAllKeyboardResponses();
      display.innerHTML=eventBoundaryInactivityHTML;
      if(typeof window.dataSync==='function') window.dataSync();
    }
  };
}

/* Adds a visible allowance to a screen trial. Instruction pages replace their
   section, which restarts the allowance for the new page. */
function eventBoundaryTimedScreen(node,session,seconds,reason) {
  var clock=null, observer=null, load=node.on_load;
  node.on_load=function(){
    var display=jsPsych.getDisplayElement(), section=null;
    function arm(){
      var next=display.querySelector('.event-boundary');
      if(!next || next===section) return;
      section=next;if(clock)clock.stop();
      var warning=document.createElement('p');warning.className='screen-warning';
      warning.setAttribute('role','status');section.appendChild(warning);
      clock=eventBoundaryTimer(seconds,function(left){
        warning.hidden=left>eventBoundaryLimits.warning;
        warning.textContent=left+' s left — continue or the study will end.';
      },function(){
        observer.disconnect();
        if(reason==='consent') display.innerHTML=eventBoundaryInactivityHTML;
        else session.end(display,reason+'_timeout',{timed_out_screen:node.data.trial_id,
          instruction_page:section.dataset.instructionPage ? Number(section.dataset.instructionPage) : null});
      });clock.resume();
    }
    observer=new MutationObserver(arm);observer.observe(display,{childList:true});arm();
    // Like a consent timeout, declining records and syncs nothing before consent.
    var decline=display.querySelector('.consent-decline');
    if(decline) decline.addEventListener('click',function(){clock.stop();observer.disconnect();});
    if(load) load();
  };
  var finish=node.on_finish;
  node.on_finish=function(data){if(clock)clock.stop();if(observer)observer.disconnect();if(finish)finish(data);};
  return node;
}

var jsPsychEventBoundaryIdleEnd=(function(){
  class IdleEnd {trial(display,trial){trial.end(display);}}
  IdleEnd.info={name:'event-boundary-idle-end',parameters:{end:{type:jsPsychModule.ParameterType.FUNCTION,default:undefined}}};
  return IdleEnd;
})();

function eventBoundaryPilotTimeline(manifest, bundle, params, manifestURL) {
  var esc=eventBoundaryPilot.escape, study=eventBoundaryStudy, timeline=[];
  var pid=params.get('PROLIFIC_PID') || params.get('PROLIFIC_ID');
  var efVars=(typeof window!=='undefined' && window.efVars) || {};
  var assignment=study.assignList(bundle,{groupIndex:efVars.group_index,pid:pid});
  var base=study.mediaURL(manifest.base_url,manifestURL);
  var byId=new Map(manifest.trials.map(function(t){return [t.trial_id,Object.assign({role:'main'},t)];}));
  manifest.attention_checks.forEach(function(t){byId.set(t.trial_id,Object.assign({role:'attention_check'},t));});
  var list=assignment.list.trial_ids.map(function(id){return byId.get(id);});
  var practice=manifest.practice;
  var bonus=Number(eventBoundaryPilotSettings.completion_bonus_usd);
  var bonusText='you will receive a bonus of $'+bonus.toFixed(2)+' for completing all clips';
  var session=eventBoundarySession(jsPsych), media=eventBoundaryPrefetcher();
  function url(clip){return study.mediaURL(clip.video_url,base);}
  var sequence=practice.concat(list).map(url);
  function screen(node,seconds,reason){return eventBoundaryTimedScreen(node,session,seconds,reason);}
  function save(){return {type:jsPsychCallFunction,data:{trial_id:'save'},func:function(){if(typeof window.dataSync==='function')window.dataSync();}};}
  function idleGate(){return {timeline:[{type:jsPsychEventBoundaryIdleEnd,end:function(display){session.end(display,'clip_timeout_limit');}}],conditional_function:session.ended};}
  jsPsych.data.addProperties({exp_id:'event_boundary_pilot', PROLIFIC_PID:pid,
    STUDY_ID:params.get('STUDY_ID'), SESSION_ID:params.get('SESSION_ID'),
    study_id:manifest.study_id, build_id:manifest.build_id, list_id:assignment.list.list_id, list_seed:bundle.seed,
    assignment_mode:assignment.mode, group_index:assignment.group_index, list_length:list.length});
  var answerLabel={boundary:'Event boundary',no_boundary:'No event boundary'};
  var scores={practice:[],attention:[]};

  timeline.push(screen({type:jsPsychEventBoundaryConsent,data:{trial_id:'consent'}},eventBoundaryLimits.consent,'consent'));
  timeline.push(save());
  timeline.push(screen({type:jsPsychInstructions, show_clickable_nav:true, data:{trial_id:'instructions'}, pages:[
    '<section class="event-boundary"><h1>Event boundaries in short videos</h1>'+
    '<p>You will watch short video clips, each about '+Math.round(manifest.context_seconds*2)+' seconds long. After each one, you will say whether an <strong>event boundary</strong> happened in it.</p>'+
    '<p>There are '+practice.length+' practice clips, each followed by the answer we would give, then '+list.length+' clips, with a short break halfway. Allow about '+eventBoundaryPilotMinutes+' minutes.</p>'+
    '<p>When you finish, '+bonusText+'.</p>'+
    '<p>Steps are timed; if the study is left idle, it ends and cannot be completed.</p></section>',
    '<section class="event-boundary"><h2>What is an event boundary?</h2>'+
    '<p>Videos show activities: someone cooking, a dog playing, a truck moving earth. After each clip, you will decide whether, in the clip, <strong>one natural and meaningful unit of activity ends and another begins</strong>. That moment is an <strong>event boundary</strong>.</p>'+
    '<p>For example: a person stops walking and starts digging; or the video changes from people talking in a kitchen to a car on a road.</p>'+
    '<p>There are no right or wrong answers. Use your own judgment.</p></section>',
    '<section class="event-boundary"><h2>Camera views</h2>'+
    '<p>Sometimes the picture suddenly changes to a different camera view.</p>'+
    '<p>A change of camera view can happen within the same activity or at the start of a new one. A new activity can also begin without any change of view.</p>'+
    '<p>Ask yourself: in this clip, did one natural and meaningful unit of activity end and another begin?</p><p>The next pages show two short examples.</p></section>'
  ].map(function(page,index){return page.replace('<section ','<section data-instruction-page="'+(index+1)+'" ');})},eventBoundaryLimits.screen,'instructions'));
  manifest.examples.forEach(function(clip,index){
    var watched={played_fully:false,media_error:null};
    timeline.push(screen({type:jsPsychHtmlButtonResponse,choices:['Continue'],data:{trial_id:'example',example_id:clip.trial_id},
      stimulus:'<section class="event-boundary example"><h2>Example '+(index+1)+': '+(clip.expected_response==='boundary'?'an event boundary':'no event boundary')+'</h2>'+
        '<div class="frame"><video playsinline muted preload="auto" src="'+esc(url(clip))+'"></video></div>'+
        '<p>'+esc(clip.caption)+'</p><button type="button" class="again" hidden>Play again</button></section>',
      on_load:function(){
        var display=jsPsych.getDisplayElement(), video=display.querySelector('video'), again=display.querySelector('.again');
        var next=display.querySelector('.jspsych-html-button-response-button button');
        next.disabled=true;
        function open(){next.disabled=false;again.hidden=false;}
        video.addEventListener('ended',function(){watched.played_fully=true;open();});
        video.addEventListener('error',function(){watched.media_error=video.error ? 'media_error_'+video.error.code : 'playback_failed';open();});
        again.onclick=function(){video.currentTime=0;video.play().catch(open);};
        video.play().catch(function(){video.controls=true;open();});
      },
      on_finish:function(data){Object.assign(data,watched);}},eventBoundaryLimits.screen,'example'));
  });
  timeline.push(screen({type:jsPsychHtmlButtonResponse,choices:['Start practice'],data:{trial_id:'how_to_answer'},
    stimulus:'<section class="event-boundary"><h2>How to answer</h2>'+
    '<p>Each clip plays once, automatically. Watch it to the end; then answer:</p>'+
    '<ul class="keys"><li><kbd>F</kbd> or the left button: <strong>Event boundary</strong></li>'+
    '<li><kbd>J</kbd> or the right button: <strong>No event boundary</strong></li></ul>'+
    '<p>You do not need to find the exact moment. If you are unsure, give your best guess. Each answer allows '+eventBoundaryLimits.response+' seconds.</p>'+
    '<p>First, '+practice.length+' practice clips. After each one, we show the answer we would give and why.</p></section>'},eventBoundaryLimits.screen,'instructions'));

  function clipTrial(clip,stage,index,total){
    var position=sequence.indexOf(url(clip));
    // The manifest's trial_id becomes clip_id; trial_id names the jsPsych row type.
    var data={trial_id:'boundary_judgement',clip_id:clip.trial_id,exp_stage:stage,
      trial_role:stage==='practice'?'practice':clip.role,list_position:stage==='practice'?null:index+1,
      expected_response:clip.expected_response || null};
    return {type:jsPsychBoundaryJudgement, video_url:url(clip), source:media.source,
      heading:(stage==='practice'?'Practice ':'Clip ')+(index+1)+' of '+total,
      progress:stage==='practice'?null:index/total, data:data,
      on_start:function(){media.prefetch(sequence.slice(position+1,position+4));},
      on_finish:function(result){
        media.release(url(clip));
        session.clip(result);
        // Practice and check answers are compared with the intended answer for
        // description only; nothing is graded or shown as right or wrong.
        if(result.expected_response){
          result.matches_expected=result.response===null ? null : result.response===result.expected_response;
          if(stage==='practice') scores.practice.push(result.matches_expected);
          else if(clip.role==='attention_check') scores.attention.push(result.matches_expected);
        }
      }};
  }
  practice.forEach(function(clip,index){
    timeline.push(clipTrial(clip,'practice',index,practice.length));timeline.push(idleGate());timeline.push(save());
    timeline.push({timeline:[screen({type:jsPsychHtmlButtonResponse,choices:['Continue'],data:{trial_id:'practice_feedback'},stimulus:function(){
      // Neutral feedback: the participant's answer beside ours, never a verdict.
      var last=jsPsych.data.get().filter({trial_id:'boundary_judgement'}).last(1).values()[0], yours;
      if(last.media_error) yours='<p>The clip could not play, so no answer was recorded.</p>';
      else if(last.response===null) yours='<p>No answer was recorded in time.</p>';
      else yours='<p>You answered: <strong>'+answerLabel[last.response]+'</strong>.</p>';
      return '<section class="event-boundary practice-feedback"><h2>Practice '+(index+1)+'</h2>'+yours+
        '<p>Our answer: <strong>'+answerLabel[clip.expected_response]+'</strong>.</p><p>'+esc(clip.feedback)+'</p></section>';
    }},eventBoundaryLimits.screen,'practice_feedback')],conditional_function:function(){return !session.ended();}});
  });
  timeline.push(screen({type:jsPsychHtmlButtonResponse,choices:['Begin'],data:{trial_id:'main_intro'},
    stimulus:'<section class="event-boundary"><h2>Practice complete</h2><p>Next come '+list.length+' clips, the same way, without feedback. There is a short break halfway.</p>'+
    '<p>Remember: <kbd>F</kbd> Event boundary, <kbd>J</kbd> No event boundary.</p></section>'},eventBoundaryLimits.screen,'main_intro'));
  var half=Math.floor(list.length/2);
  list.forEach(function(clip,index){
    if(index===half && index>0) timeline.push(screen({type:jsPsychHtmlButtonResponse,choices:['Continue'],data:{trial_id:'break'},
      stimulus:'<section class="event-boundary"><h2>Halfway there</h2><p>Take a short break if you like, then continue. '+(list.length-half)+' clips remain.</p></section>'},eventBoundaryLimits.screen,'break'));
    timeline.push(clipTrial(clip,'main',index,list.length));timeline.push(idleGate());
    if(index<list.length-1) timeline.push(save());
  });
  function count(values,value){return values.filter(function(v){return v===value;}).length;}
  // The study ends by itself after the last clip: the host then says it is
  // complete, makes the final save and returns the person.
  timeline.push({type:jsPsychCallFunction,data:{trial_id:'end'},func:function(){},
    on_finish:function(data){
      Object.assign(data,{practice_total:scores.practice.length,practice_matching_count:count(scores.practice,true),
        attention_total:scores.attention.length,attention_matching_count:count(scores.attention,true)});
    }});
  return timeline;
}

/* Renders the protocol text without changing a word: blank lines become
   paragraphs, line breaks stay, and leading CAPITALIZED labels are bolded. */
function eventBoundaryConsentHTML(text) {
  var esc=eventBoundaryPilot.escape;
  return text.trim().split(/\n\s*\n/).map(function(block){
    return '<p>'+block.split('\n').map(function(line){
      var label=/^(\s*[A-Z][A-Z' ]+:)(.*)$/.exec(line);
      return label ? '<strong>'+esc(label[1])+'</strong>'+esc(label[2]) : esc(line);
    }).join('<br>')+'</p>';
  }).join('');
}

/* Both confirmations are required to start. Declining never finishes the
   trial, so nothing is saved or synced. */
var jsPsychEventBoundaryConsent=(function(){
  class Consent {
    constructor(instance){this.jsPsych=instance;}
    trial(display){
      var instance=this.jsPsych, started=performance.now();
      display.innerHTML='<section class="event-boundary consent"><h2>Consent to participate</h2>'+
        '<div class="consent-text" tabindex="0">'+eventBoundaryConsentHTML(eventBoundaryPilotConsentText)+'</div>'+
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
        display.innerHTML='<section class="event-boundary"><h2>You have chosen not to take part</h2>'+
          '<p>No responses were recorded. You may close this window now and return the study on Prolific.</p></section>';
      };
    }
  }
  Consent.info={name:'event-boundary-consent',parameters:{}}; return Consent;
})();

// Loading is a real trial: the host calls init synchronously before jsPsych.run.
var jsPsychEventBoundaryLoad=(function(){
  class Load {
    constructor(instance){this.jsPsych=instance;}
    trial(display){
      var instance=this.jsPsych;
      display.innerHTML='<section class="event-boundary"><p role="status">Loading the study…</p><button hidden>Retry</button></section>';
      async function load(){
        var message=display.querySelector('p'), retry=display.querySelector('button'); retry.hidden=true;
        if(!eventBoundaryPilot.desktop()){
          var minimum=eventBoundaryPilot.minimumWindow;
          message.textContent='Please use a desktop or laptop with a mouse or trackpad and a keyboard. This study needs a browser window of at least '+minimum.width+' × '+minimum.height+
            ' pixels; yours is '+window.innerWidth+' × '+window.innerHeight+'. Maximize the window, or zoom out with Ctrl and minus (Cmd and minus on a Mac), then click Retry.';
          retry.hidden=false; return;
        }
        var frameWidth=eventBoundaryPilot.frameWidth(window.innerWidth,window.innerHeight);
        document.documentElement.style.setProperty('--event-frame-width',frameWidth+'px');
        instance.data.addProperties({video_frame_width:frameWidth,video_frame_height:frameWidth*9/16});
        message.textContent='Loading the study…';
        try {
          var studyBase=new URL(eventBoundaryPilotSettings.study_base,eventBoundaryPilotAssetBase);
          var urls=['manifest.json','lists.json'].map(function(name){return new URL(name,studyBase).href;});
          var files=await Promise.all(urls.map(async function(url){var response=await fetch(url,{cache:'no-cache'}); if(!response.ok)throw new Error('Could not load '+url); return response.json();}));
          var manifest=eventBoundaryStudy.validateManifest(files[0],urls[0]);
          var lists=eventBoundaryStudy.validateLists(manifest,files[1]);
          instance.addNodeToEndOfTimeline({timeline:eventBoundaryPilotTimeline(manifest,lists,new URLSearchParams(window.location.search),urls[0])});
          instance.finishTrial({trial_id:'study_loaded'});
        } catch(error){message.textContent='The study could not load. Please retry. '+error.message; retry.hidden=false;}
      }
      display.querySelector('button').onclick=load; load();
    }
  }
  Load.info={name:'event-boundary-load',parameters:{}}; return Load;
})();
function event_boundary_pilot_init(){event_boundary_pilot_experiment.length=0;event_boundary_pilot_experiment.push({type:jsPsychEventBoundaryLoad});}
