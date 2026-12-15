// Pure functions shared by browser task and offline scoring. Times are seconds.
export const defaults = {genericLabels:['object','food piece','person','container'], absentShare:.25, tolerance:.025, minOnset:.5, maxVisibleShare:.9};
const labelKey = label => label.trim().toLowerCase();
const epsilon = 1e-9;
export function union(intervals) {
 const result=[];
 for(const [start,end] of [...intervals].sort((a,b)=>a[0]-b[0])) {
  const last=result.at(-1);
  if(last && start<=last[1]) last[1]=Math.max(last[1],end); else result.push([start,end]);
 }
 return result;
}
export function validateAnnotation(annotation) {
 const fail=(where,problem)=>{throw Error(`Invalid annotation: ${where}: ${problem}`);};
 if(!Array.isArray(annotation?.clips)) fail('file','clips must be an array');
 const clipIds=new Set();
 for(const clip of annotation.clips) {
  const at=`clip ${clip.id}`;
  if(clipIds.has(clip.id)) fail(at,'clip IDs must be unique');
  clipIds.add(clip.id);
  if(typeof clip.media!=='string' || !clip.media) fail(at,'media must be a nonempty URL string');
  if(!(clip.duration>0)) fail(at,'duration must be a positive number');
  if(!Array.isArray(clip.segments) || !clip.segments.length) fail(at,'segments must be a nonempty array');
  const segments=[...clip.segments].sort((a,b)=>a.start-b.start), stable=new Map(), segmentIds=new Set();
  segments.forEach((segment,i)=>{
   const where=`${at} segment ${segment.id}`, expected=i?segments[i-1].end:0;
   if(segmentIds.has(segment.id)) fail(where,'segment IDs must be unique within a clip');
   segmentIds.add(segment.id);
   if(Math.abs(segment.start-expected)>epsilon) fail(where,`starts at ${segment.start}, expected ${expected}; segments must cover the clip without gaps or overlap`);
   if(!(segment.end>segment.start)) fail(where,'end must be after start');
   if(!Array.isArray(segment.objects)) fail(where,'objects must be an array');
   const ids=new Set();
   for(const object of segment.objects) {
    const o=`${where} object ${object.id}`;
    if(typeof object.label!=='string' || !object.label.trim()) fail(o,'label must be a nonempty string');
    const label=labelKey(object.label);
    if(ids.has(object.id)) fail(o,'track IDs must be unique within a segment');
    ids.add(object.id);
    if(object.stableId!==undefined) {
     const seen=stable.get(object.stableId);
     if(seen?.segment===segment.id) fail(o,`stableId "${object.stableId}" appears more than once in the segment`);
     if(seen && seen.label!==label) fail(o,`stableId "${object.stableId}" has labels "${seen.label}" and "${label}"`);
     stable.set(object.stableId,{segment:segment.id,label});
    }
    if(!Array.isArray(object.visibility) || !Array.isArray(object.regions)) fail(o,'visibility and regions must be arrays');
    const check=(kind,[start,end])=>{
     if(!(Number.isFinite(start) && Number.isFinite(end) && start<end)) fail(o,`${kind} [${start},${end}] must have finite start < end`);
     if(start<segment.start-epsilon || end>segment.end+epsilon) fail(o,`${kind} [${start},${end}] lies outside segment [${segment.start},${segment.end}]; times must be absolute clip seconds`);
    };
    object.visibility.forEach(interval=>check('visibility',interval));
    for(const region of object.regions) {
     check('region',[region.start,region.end]);
     const box=region.box, [x,y,w,h]=box ?? [];
     if(!Array.isArray(box) || box.length!==4 || !box.every(Number.isFinite) || x<0 || y<0 || w<=0 || h<=0 || x+w>1+epsilon || y+h>1+epsilon) fail(o,`box ${JSON.stringify(box)} must be [x,y,width,height] with positive size inside [0,1]`);
    }
    const covered=union(object.regions.map(r=>[r.start,r.end]));
    for(const [start,end] of object.visibility) if(!covered.some(([s,e])=>s<=start+epsilon && e>=end-epsilon)) fail(o,`visibility [${start},${end}] is not covered by regions`);
   }
  });
  if(Math.abs(segments.at(-1).end-clip.duration)>epsilon) fail(at,`segments end at ${segments.at(-1).end}, expected duration ${clip.duration}`);
 }
}
const sortedSegments=clip=>[...clip.segments].sort((a,b)=>a.start-b.start);
export function mergeObjects(clip) {
 const merged=new Map();
 for(const segment of sortedSegments(clip)) for(const object of segment.objects) {
  const key=object.stableId!==undefined ? `stable:${object.stableId}` : `track:${segment.id}:${object.id}`;
  let match=merged.get(key);
  if(!match) {match={id:object.stableId ?? `${segment.id}:${object.id}`,stableId:object.stableId,label:labelKey(object.label),visibility:[],regions:[],sources:[]};merged.set(key,match);}
  match.sources.push({segment:segment.id,id:object.id});
  match.visibility=union([...match.visibility,...object.visibility]);
  match.regions.push(...structuredClone(object.regions));match.regions.sort((a,b)=>a.start-b.start);
 }
 return [...merged.values()];
}
function iou(a,b) {
 if(!a || !b) return 0;
 const area=Math.max(0,Math.min(a[0]+a[2],b[0]+b[2])-Math.max(a[0],b[0]))*Math.max(0,Math.min(a[1]+a[3],b[1]+b[3])-Math.max(a[1],b[1]));
 return area/(a[2]*a[3]+b[2]*b[3]-area || 1);
}
// Offline review aid only: proposes stableId joins for objects without one; never used to build trials.
export function suggestJoins(clip,{minIoU=.25}={}) {
 const chains=[];
 const best=(candidates,score)=>{
  const ranked=candidates.map(item=>({item,overlap:score(item)})).sort((a,b)=>b.overlap-a.overlap);
  return ranked[0]?.overlap>=minIoU && (!ranked[1] || ranked[0].overlap>ranked[1].overlap) ? ranked[0] : null;
 };
 for(const segment of sortedSegments(clip)) {
  const objects=segment.objects.filter(o=>o.stableId===undefined).map(object=>{
   const regions=[...object.regions].sort((a,b)=>a.start-b.start);
   return {object,label:labelKey(object.label),first:regions[0]?.box,last:regions.at(-1)?.box};
  });
  const matches=objects.map(o=>{
   const match=best(chains.filter(c=>c.label===o.label),c=>iou(c.box,o.first));
   return match && best(objects.filter(x=>x.label===o.label),x=>iou(match.item.box,x.first))?.item===o ? match : null;
  });
  objects.forEach((o,i)=>{
   let chain=matches[i]?.item;
   if(chain) chain.overlaps.push(matches[i].overlap); else {chain={label:o.label,sources:[],overlaps:[]};chains.push(chain);}
   chain.sources.push({segment:segment.id,id:o.object.id});chain.box=o.last;
  });
 }
 return chains.filter(c=>c.sources.length>1).map(({label,sources,overlaps})=>({clipId:clip.id,label,sources,overlaps}));
}
export function generateTrials(annotation,options={}) {
 const config={...defaults,...options}, trials=[];
 if(config.absentShare<0 || config.absentShare>=1) throw Error('absentShare must be >=0 and <1');
 validateAnnotation(annotation);
 for(const clip of annotation.clips) {
  const objects=mergeObjects(clip), generic=new Set(config.genericLabels.map(labelKey));
  const share=o=>o.visibility.reduce((total,[s,e])=>total+e-s,0)/clip.duration;
  const present=objects.filter(o=>o.visibility.length && !generic.has(o.label) && o.visibility[0][0]>=config.minOnset && share(o)<=config.maxVisibleShare);
  const base={clipId:clip.id,media:clip.media,duration:clip.duration,annotationVersion:annotation.version,approximate:clip.approximate ?? false};
  present.forEach(o=>trials.push({...base,id:`${clip.id}:${o.id}`,label:o.label,present:true,target:o}));
  const absent=[...new Set((clip.absentLabels || []).map(labelKey))].filter(l=>!generic.has(l) && !objects.some(o=>o.label===l));
  const count=Math.round(present.length*config.absentShare/(1-config.absentShare));
  if(count && !absent.length) throw Error(`No plausible absent labels for ${clip.id}`);
  for(let i=0;i<count;i++) trials.push({...base,id:`${clip.id}:absent:${i}`,label:absent[i%absent.length],present:false,target:null});
 }
 return trials;
}
function seededShuffle(items,seed) {
 let state=seed>>>0;
 const random=()=>{state=(state+0x6D2B79F5)>>>0;let t=state;t=Math.imul(t^t>>>15,t|1);t^=t+Math.imul(t^t>>>7,t|61);return ((t^t>>>14)>>>0)/4294967296;};
 const result=[...items];
 for(let i=result.length-1;i>0;i--) {const j=Math.floor(random()*(i+1));[result[i],result[j]]=[result[j],result[i]];}
 return result;
}
export function planSession(trials,seed) {
 if(!Number.isSafeInteger(seed)) throw Error('seed must be an integer');
 const held=[trials.find(t=>t.present),trials.find(t=>!t.present)].filter(Boolean);
 return {
  seed,
  practice:held.map(t=>({...t,practice:true})),
  main:seededShuffle(trials.filter(t=>!held.includes(t)),seed).map(t=>({...t,practice:false})),
 };
}
const visible=(object,time)=>Number.isFinite(time) && object.visibility.some(([s,e])=>time>=s && time<e);
export function score(trial,response,tolerance=defaults.tolerance) {
 if(response.kind==='timeout' || response.kind==='media_error') return {correct:false,unscorable:true,reason:response.kind};
 if(!trial.present) return {correct:response.kind==='absent',falseAlarm:response.kind==='present',rtFromFirstVisibilityMs:null,clickCorrect:null};
 const target=trial.target, click=response.click;
 const keyVisible=visible(target,response.keyTime);
 const clickCorrect=!!click && visible(target,click.time) && target.regions.some(r=>{
  if(click.time<r.start || click.time>=r.end) return false;
  const [x,y,w,h]=r.box;
  return click.x>=x-tolerance && click.x<=x+w+tolerance && click.y>=y-tolerance && click.y<=y+h+tolerance;
 });
 return {correct:response.kind==='present' && keyVisible && clickCorrect,keyVisible,clickCorrect,rtFromFirstVisibilityMs:Number.isFinite(response.keyTime)?Math.round((response.keyTime-target.visibility[0][0])*1000):null};
}
