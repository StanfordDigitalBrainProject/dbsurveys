var jsPsychBoundaryJudgement = (function (jspsych) {
  'use strict';
  // Left key and button mean a boundary; right mean none.
  var answers = [
    {response:'boundary', label:'Event boundary', code:'KeyF', key:'F'},
    {response:'no_boundary', label:'No event boundary', code:'KeyJ', key:'J'}
  ];
  class BoundaryJudgementPlugin {
    constructor(jsPsych) { this.jsPsych = jsPsych; }
    trial(display, trial) {
      var jsPsych=this.jsPsych, started=performance.now(), phase='loading';
      var clock=null, timeoutStep=null, mediaError=null, playedFully=false, replays=0;
      var playbackStarted=null, answerOpened=null, stallStarted=null, stallMs=0;
      display.innerHTML='<section class="event-boundary trial"><div class="trial-head"><h2></h2>'+
        '<p class="countdown" role="timer" aria-live="polite"></p></div>'+
        (trial.progress===null ? '' : '<div class="progress" aria-hidden="true"><span></span></div>')+
        '<div class="frame"><video playsinline preload="auto" disablepictureinpicture></video></div>'+
        '<p class="status" role="status" aria-live="polite"></p>'+
        '<div class="answers">'+answers.map(function(a){
          return '<button type="button" class="answer" data-response="'+a.response+'" disabled>'+a.label+' <kbd>'+a.key+'</kbd></button>';
        }).join('')+'</div>'+
        '<div class="controls"><button type="button" class="play" hidden>Play clip</button>'+
        '<button type="button" class="replay" hidden>Watch again</button></div>'+
        '<div class="error" hidden><p>The clip could not play. Retry, or skip it; a skipped clip is recorded as unanswered.</p>'+
        '<button type="button" class="retry">Retry</button><button type="button" class="skip">Skip this clip</button></div></section>';
      var q=function(s){return display.querySelector(s);};
      var video=q('video');
      q('h2').textContent=trial.heading;
      if(trial.progress!==null) q('.progress span').style.width=Math.round(trial.progress*100)+'%';
      function status(text){q('.status').textContent=text;}
      function stopClock(){if(clock)clock.stop();clock=null;q('.countdown').textContent='';}
      function startClock(step,seconds,warnAt){
        stopClock();
        clock=eventBoundaryTimer(seconds,function(left){
          q('.countdown').textContent=left<=warnAt ? left+' s left' : '';
        },function(){timeoutStep=step;finish(null,null);});
        clock.resume();
      }
      function setAnswers(open){display.querySelectorAll('.answer').forEach(function(b){b.disabled=!open;});}
      function finish(response,via){
        if(phase==='finished') return;
        phase='finished';stopClock();video.pause();document.removeEventListener('keydown',onKey);
        if(stallStarted!==null) stallMs+=performance.now()-stallStarted;
        jsPsych.finishTrial({response:response, response_method:via,
          rt:response && answerOpened!==null ? Math.round(performance.now()-answerOpened) : null,
          timed_out:timeoutStep!==null, timeout_step:timeoutStep, played_fully:playedFully,
          media_error:mediaError, replay_count:replays,
          playback_start_delay_ms:playbackStarted===null ? null : Math.round(playbackStarted-started),
          stall_ms:Math.round(stallMs), clip_seconds:Number.isFinite(video.duration) ? video.duration : null,
          trial_duration_ms:Math.round(performance.now()-started)});
      }
      function onKey(event){
        var answer=answers.find(function(a){return a.code===event.code;});
        if(!answer || phase!=='answer' || event.repeat) return;
        event.preventDefault();finish(answer.response,'key');
      }
      document.addEventListener('keydown',onKey);
      display.querySelectorAll('.answer').forEach(function(button){
        button.onclick=function(){if(phase==='answer')finish(button.dataset.response,'button');};
      });
      async function play(){
        q('.play').hidden=true;q('.replay').hidden=true;
        if(phase==='answer'){replays++;setAnswers(false);if(clock)clock.pause();}
        phase='playing';status('Watch the clip.');
        try {await video.play();}
        catch(error){
          if(phase!=='playing') return;
          // Autoplay was refused: one click starts the clip, within the start limit.
          phase='blocked';q('.play').hidden=false;status('Click Play clip to start.');
          startClock('start',eventBoundaryLimits.start,eventBoundaryLimits.start);
        }
      }
      q('.play').onclick=function(){if(phase==='blocked'){stopClock();play();}};
      q('.replay').onclick=function(){if(phase==='answer'){video.currentTime=0;play();}};
      video.addEventListener('canplay',function(){if(phase==='loading')play();});
      video.addEventListener('playing',function(){
        if(playbackStarted===null) playbackStarted=performance.now();
        if(stallStarted!==null){stallMs+=performance.now()-stallStarted;stallStarted=null;}
      });
      video.addEventListener('waiting',function(){if(phase==='playing' && playbackStarted!==null && stallStarted===null)stallStarted=performance.now();});
      video.addEventListener('ended',function(){
        if(phase!=='playing') return;
        playedFully=true;phase='answer';setAnswers(true);
        status('Was there an event boundary in this clip? Press F or J, or click a button.');
        if(trial.allow_replay) q('.replay').hidden=false;
        if(answerOpened===null){answerOpened=performance.now();startClock('response',eventBoundaryLimits.response,eventBoundaryLimits.responseWarning);}
        else if(clock) clock.resume();
      });
      video.addEventListener('error',function(){
        if(phase==='finished') return;
        mediaError=video.error ? 'media_error_'+video.error.code : 'playback_failed';
        phase='error';stopClock();setAnswers(false);q('.play').hidden=true;q('.replay').hidden=true;
        q('.error').hidden=false;status('');
      });
      q('.retry').onclick=function(){
        if(phase!=='error') return;
        mediaError=null;playedFully=false;playbackStarted=null;answerOpened=null;phase='loading';
        q('.error').hidden=true;video.src=trial.video_url;video.load();
      };
      q('.skip').onclick=function(){if(phase==='error')finish(null,null);};
      status('Loading the clip…');
      video.src=trial.source ? trial.source(trial.video_url) : trial.video_url;
    }
  }
  BoundaryJudgementPlugin.info={name:'boundary-judgement',parameters:{
    video_url:{type:jspsych.ParameterType.STRING,default:undefined},
    // Returns the address to play: a downloaded copy when ready, else video_url.
    source:{type:jspsych.ParameterType.FUNCTION,default:null},
    heading:{type:jspsych.ParameterType.STRING,default:'Clip'},
    progress:{type:jspsych.ParameterType.FLOAT,default:null},
    allow_replay:{type:jspsych.ParameterType.BOOL,default:false}
  }};
  BoundaryJudgementPlugin.answers=answers;
  return BoundaryJudgementPlugin;
})(jsPsychModule);
