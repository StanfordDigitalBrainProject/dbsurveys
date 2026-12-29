// Inactivity limits in seconds, except the clip count. The screen limits match
// video_rating_pilot; a third timed-out clip ends the session.
var eventBoundaryLimits = {
  start:30, response:30, consent:600, screen:120, warning:30, responseWarning:10, timedOutClips:3
};

var eventBoundaryPilot = {
  minimumWindow: {width:1000, height:520},
  /* The largest 16:9 frame that leaves room for the heading, progress bar and
     the two answer buttons, in steps of 16 px, between 480 and 1280 px wide. */
  frameWidth: function (viewportWidth, viewportHeight) {
    var width=Math.min(1280, viewportWidth-64, (viewportHeight-230)*16/9);
    return Math.max(480, Math.floor(width/16)*16);
  },
  escape: function (value) {
    return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, function(c){
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
    });
  },
  desktop: function () {
    var minimum=eventBoundaryPilot.minimumWindow;
    return window.innerWidth >= minimum.width && window.innerHeight >= minimum.height && window.matchMedia('(any-pointer: fine)').matches;
  }
};

// Elapsed time rather than interval counts: background tabs can throttle ticks.
// A paused clock excludes loading and buffering.
function eventBoundaryTimer(seconds, render, expire) {
  var remaining=seconds*1000, since=null, stopped=false;
  function tick() {
    if(stopped) return;
    if(since!==null) {var now=Date.now(); remaining-=now-since; since=now;}
    render(Math.max(0,Math.ceil(remaining/1000)),since===null);
    if(remaining<=0) {stop(); expire();}
  }
  var interval=setInterval(tick,250);
  function stop(){stopped=true; since=null; clearInterval(interval);}
  render(seconds,true);
  return {
    resume:function(){if(!stopped && since===null){since=Date.now();tick();}},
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
function eventBoundaryViewing(video) {
  var record={hidden_ms:null,hidden_count:null,hidden_clip_seconds:null,window_unfocused:null,playback_rates:null,playback_rate_changed:null,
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
    video.removeEventListener('ratechange',rate);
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
      if(record.hidden_ms===null) Object.assign(record,{hidden_ms:0,hidden_count:0,hidden_clip_seconds:0,window_unfocused:false,playback_rates:[],playback_rate_changed:false});
      document.addEventListener('visibilitychange',visibility);window.addEventListener('blur',blur);
      video.addEventListener('ratechange',rate);
      visibility();rate();if(!document.hasFocus()) blur();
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

/* Downloads upcoming clips so each one starts at once. A clip that has not
   arrived, or cannot be fetched (for example without CORS), plays from its address. */
function eventBoundaryPrefetcher() {
  var cache=new Map();
  return {
    prefetch:function(urls){
      urls.forEach(function(url){
        if(cache.has(url) || typeof fetch!=='function' || typeof URL.createObjectURL!=='function') return;
        var entry={objectURL:null};
        cache.set(url,entry);
        fetch(url).then(function(response){if(!response.ok)throw new Error(response.status);return response.blob();})
          .then(function(blob){if(cache.get(url)===entry)entry.objectURL=URL.createObjectURL(blob);})
          .catch(function(){});
      });
    },
    source:function(url){var entry=cache.get(url);return entry && entry.objectURL ? entry.objectURL : url;},
    release:function(url){var entry=cache.get(url);if(entry && entry.objectURL)URL.revokeObjectURL(entry.objectURL);cache.delete(url);}
  };
}
