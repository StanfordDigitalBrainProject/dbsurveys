var videoRatingPilot = {
  minimumWindow: {width:1000, height:520},
  frameWidth: function (viewportWidth, viewportHeight) {
    var width=Math.min(660, viewportWidth-520, (viewportHeight-220)*16/9);
    return Math.max(480, Math.floor(width/16)*16);
  },
  rectangle: function (start, end) {
    return {x:Math.min(start.x,end.x), y:Math.min(start.y,end.y),
      width:Math.abs(end.x-start.x), height:Math.abs(end.y-start.y)};
  },
  escape: function (value) {
    return String(value || '').replace(/[&<>"']/g, function(c){
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
    });
  },
  pictureRect: function (width, height, frameWidth, frameHeight) {
    var scale=Math.min(frameWidth/width, frameHeight/height);
    var pictureWidth=width*scale, pictureHeight=height*scale;
    return {x:(frameWidth-pictureWidth)/2,y:(frameHeight-pictureHeight)/2,width:pictureWidth,height:pictureHeight};
  },
  desktop: function () {
    var minimum=videoRatingPilot.minimumWindow;
    return window.innerWidth >= minimum.width && window.innerHeight >= minimum.height && window.matchMedia('(any-pointer: fine)').matches;
  }
};

// All inactivity policy values are seconds, except the video count.
var videoRatingPilotLimits = {
  play:30, questions:60, annotation:60, consent:600, screen:120,
  warning:30, timedOutVideos:3
};

// Use elapsed time rather than interval counts: background tabs can throttle ticks.
// A paused clock excludes loading, buffering, seeking and media errors.
function videoRatingPilotTimer(seconds, render, expire) {
  var remaining=seconds*1000, since=null, stopped=false;
  function tick() {
    if(stopped) return;
    if(since!==null) {
      var now=Date.now(); remaining-=now-since; since=now;
    }
    render(Math.max(0,Math.ceil(remaining/1000)),since===null);
    if(remaining<=0) {stop(); expire();}
  }
  var interval=setInterval(tick,250);
  function stop(){stopped=true; since=null; clearInterval(interval);}
  render(seconds,true);
  return {
    resume:function(){if(!stopped && since===null){since=Date.now();tick();}},
    pause:function(){if(!stopped){tick();since=null;}},
    stop:stop
  };
}

/* Records how a clip was watched, to be saved with its answer. It only listens:
   nothing the participant sees or can do depends on it. Conditions of play stay
   null for a clip that never started; they add up over retries. Browsers pause
   some hidden clips and play on with others, so the part of the clip that passed
   while hidden is kept beside the time. The window size and zoom are followed
   until the answer is given: a smaller window can push the picture or the
   buttons off the screen. */
function videoRatingPilotViewing(video) {
  var record={hidden_ms:null,hidden_count:null,hidden_clip_seconds:null,window_unfocused:null,playback_rates:null,playback_rate_changed:null,
    muted_at_start:null,volume_at_start:null,sound_changed:null,
    window_width_at_start:null,window_height_at_start:null,smallest_window_width:null,smallest_window_height:null,
    pixel_ratio_at_start:null,pixel_ratio_changed:null};
  var errors=[], playing=false, hiddenSince=null, hiddenAt=0;
  function visibility(){
    if(document.hidden && hiddenSince===null){hiddenSince=performance.now();hiddenAt=video.currentTime;record.hidden_count++;}
    else if(!document.hidden) closeHidden();
  }
  function closeHidden(){
    if(hiddenSince===null) return;
    record.hidden_ms+=performance.now()-hiddenSince;hiddenSince=null;
    record.hidden_clip_seconds+=Math.max(0,video.currentTime-hiddenAt);
  }
  function blur(){record.window_unfocused=true;}
  function rate(){
    var value=video.playbackRate, rates=record.playback_rates;
    if(rates[rates.length-1]!==value) rates.push(value);
    if(value!==1) record.playback_rate_changed=true;
  }
  function sound(){if(video.muted!==record.muted_at_start || video.volume!==record.volume_at_start)record.sound_changed=true;}
  function size(){
    if(record.window_width_at_start===null) return;
    record.smallest_window_width=Math.min(record.smallest_window_width,window.innerWidth);
    record.smallest_window_height=Math.min(record.smallest_window_height,window.innerHeight);
    if(window.devicePixelRatio!==record.pixel_ratio_at_start) record.pixel_ratio_changed=true;
  }
  function stop(){
    if(!playing) return;
    playing=false;closeHidden();
    document.removeEventListener('visibilitychange',visibility);window.removeEventListener('blur',blur);
    video.removeEventListener('ratechange',rate);video.removeEventListener('volumechange',sound);
  }
  return {
    start:function(){
      if(playing) return;
      playing=true;
      if(record.window_width_at_start===null){
        Object.assign(record,{window_width_at_start:window.innerWidth,window_height_at_start:window.innerHeight,
          smallest_window_width:window.innerWidth,smallest_window_height:window.innerHeight,
          pixel_ratio_at_start:window.devicePixelRatio,pixel_ratio_changed:false});
        window.addEventListener('resize',size);
      }
      if(record.hidden_ms===null) Object.assign(record,{hidden_ms:0,hidden_count:0,hidden_clip_seconds:0,window_unfocused:false,playback_rates:[],playback_rate_changed:false,
        muted_at_start:video.muted,volume_at_start:video.volume,sound_changed:false});
      document.addEventListener('visibilitychange',visibility);window.addEventListener('blur',blur);
      video.addEventListener('ratechange',rate);video.addEventListener('volumechange',sound);
      visibility();rate();sound();if(!document.hasFocus()) blur();
    },
    stop:stop,
    // The clip leaves the screen with its answer.
    end:function(){stop();size();window.removeEventListener('resize',size);},
    retry:function(error){errors.push(error);},
    data:function(){
      return Object.assign({},record,{hidden_ms:record.hidden_ms===null ? null : Math.round(record.hidden_ms),
        hidden_clip_seconds:record.hidden_clip_seconds===null ? null : Math.round(record.hidden_clip_seconds*1000)/1000,
        retry_count:errors.length,earlier_errors:errors});
    }
  };
}
