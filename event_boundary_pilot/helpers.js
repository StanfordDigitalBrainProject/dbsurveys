// Inactivity limits in seconds, except the clip count. The screen limits match
// video_rating_pilot; a third timed-out clip ends the session.
var eventBoundaryLimits = {
  start:30, response:30, consent:300, screen:120, finish:60, warning:30, responseWarning:10, timedOutClips:3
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
    pause:function(){if(!stopped){tick();since=null;}},
    stop:stop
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
