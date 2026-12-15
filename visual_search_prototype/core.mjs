// Pure functions shared by browser task and offline scoring. Times are seconds.
export const defaults = {genericLabels:['object','food piece','person','container'], absentShare:.25, tolerance:.025, mergeIoU:.25};
const labelKey = label => label.trim().toLowerCase();
export function union(intervals) {
 const result=[];
 for(const [start,end] of [...intervals].sort((a,b)=>a[0]-b[0])) {
  const last=result.at(-1);
  if(last && start<=last[1]) last[1]=Math.max(last[1],end); else result.push([start,end]);
 }
 return result;
}
function iou(a,b) {
 if(!a || !b) return 0;
 const area=Math.max(0,Math.min(a[0]+a[2],b[0]+b[2])-Math.max(a[0],b[0]))*Math.max(0,Math.min(a[1]+a[3],b[1]+b[3])-Math.max(a[1],b[1]));
 return area/(a[2]*a[3]+b[2]*b[3]-area || 1);
}
export function mergeObjects(clip, options={}) {
 const config={...defaults,...options}, merged=[];
 for(const segment of [...clip.segments].sort((a,b)=>a.start-b.start)) {
  const used=new Set();
  for(const object of segment.objects) {
   const label=labelKey(object.label);
   const candidates=merged.filter(m=>!used.has(m) && m.label===label && !m.sources.some(s=>s.segment===segment.id));
   let match=object.stableId ? candidates.find(m=>m.stableId===object.stableId) : null;
   if(!object.stableId) {
    const ranked=candidates.filter(m=>!m.stableId).map(m=>({m,overlap:iou(m.regions.at(-1)?.box,object.regions[0]?.box)})).sort((a,b)=>b.overlap-a.overlap);
    if(ranked[0]?.overlap>=config.mergeIoU && (!ranked[1] || ranked[0].overlap>ranked[1].overlap)) match=ranked[0].m;
   }
   if(!match) {match={id:object.stableId || `${segment.id}:${object.id}`,stableId:object.stableId,label,visibility:[],regions:[],sources:[]};merged.push(match);}
   used.add(match);match.sources.push({segment:segment.id,id:object.id});
   match.visibility=union([...match.visibility,...object.visibility]);
   match.regions.push(...structuredClone(object.regions));match.regions.sort((a,b)=>a.start-b.start);
  }
 }
 return merged;
}
export function generateTrials(annotation,options={}) {
 const config={...defaults,...options}, trials=[];
 if(config.absentShare<0 || config.absentShare>=1) throw Error('absentShare must be >=0 and <1');
 for(const clip of annotation.clips) {
  const objects=mergeObjects(clip,config), generic=new Set(config.genericLabels.map(labelKey));
  const present=objects.filter(o=>o.visibility.length && !generic.has(o.label) && !(o.visibility.length===1 && o.visibility[0][0]<=0 && o.visibility[0][1]>=clip.duration));
  const base={clipId:clip.id,media:clip.media,duration:clip.duration,annotationVersion:annotation.version,approximate:clip.approximate ?? false};
  present.forEach(o=>trials.push({...base,id:`${clip.id}:${o.id}`,label:o.label,present:true,target:o}));
  const absent=[...new Set((clip.absentLabels || []).map(labelKey))].filter(l=>!generic.has(l) && !objects.some(o=>o.label===l));
  const count=Math.round(present.length*config.absentShare/(1-config.absentShare));
  if(count && !absent.length) throw Error(`No plausible absent labels for ${clip.id}`);
  for(let i=0;i<count;i++) trials.push({...base,id:`${clip.id}:absent:${i}`,label:absent[i%absent.length],present:false,target:null});
 }
 return trials;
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
