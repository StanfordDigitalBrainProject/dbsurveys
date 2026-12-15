import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {mergeObjects, generateTrials, score, suggestJoins, validateAnnotation, planSession} from './core.mjs';
const region = (start,end,box=[.2,.2,.2,.2]) => ({start,end,box});
const obj = (id,label,start,end,box,stableId) => ({id,label,...(stableId && {stableId}),visibility:[[start,end]],regions:[region(start,end,box)]});
// Knife is reviewed as one identity across the cut, visible [1,3) of a 4 s clip; bowl is on screen throughout.
const clip = {id:'c',media:'c.mp4',duration:4,segments:[
 {id:'a',start:0,end:2,objects:[obj('1','Knife',1,2,undefined,'knife'),obj('2','bowl',0,2,undefined,'bowl')]},
 {id:'b',start:2,end:4,objects:[obj('9','knife',2,3,[.8,.8,.1,.1],'knife'),obj('8','bowl',2,4,undefined,'bowl')]},
],absentLabels:['spoon','bowl']};
const unreviewed = () => {
 const c=structuredClone(clip);
 for(const segment of c.segments) for(const object of segment.objects) delete object.stableId;
 return c;
};
const single = (visibility,duration=10) => ({clips:[{id:'s',media:'s.mp4',duration,absentLabels:['spoon'],segments:[{id:'w',start:0,end:duration,objects:[{id:'1',label:'cup',visibility,regions:visibility.map(([s,e])=>region(s,e))}]}]}]});
test('stable IDs join across displaced views and union visibility',()=>{
 const objects=mergeObjects(clip);
 assert.equal(objects.length,2);
 assert.deepEqual(objects[0].sources,[{segment:'a',id:'1'},{segment:'b',id:'9'}]);
 assert.deepEqual(objects[0].visibility,[[1,3]]);
 assert.deepEqual(objects[1].visibility,[[0,4]]);
});
test('without stable IDs, same-label overlapping objects across a cut stay separate targets',()=>{
 assert.equal(mergeObjects(unreviewed()).length,4);
});
test('suggestJoins proposes a unique overlapping same-label join and nothing else',()=>{
 const suggestions=suggestJoins(unreviewed());
 assert.deepEqual(suggestions,[{clipId:'c',label:'bowl',sources:[{segment:'a',id:'2'},{segment:'b',id:'8'}],overlaps:[1]}]);
 const tie=unreviewed(); tie.segments[0].objects.push(obj('3','bowl',0,2));
 assert.deepEqual(suggestJoins(tie).filter(s=>s.label==='bowl'),[]);
 assert.deepEqual(suggestJoins(clip),[]);
});
test('suggestJoins proposes only mutual best matches, whatever the list order',()=>{
 const c=unreviewed(); c.segments[1].objects.splice(1,0,obj('7','bowl',2,4,[.25,.25,.2,.2]));
 assert.deepEqual(suggestJoins(c),[{clipId:'c',label:'bowl',sources:[{segment:'a',id:'2'},{segment:'b',id:'8'}],overlaps:[1]}]);
});
test('generator skips always-visible and generic targets and uses truly absent labels',()=>{
 const trials=generateTrials({clips:[clip]}, {absentShare:.5});
 assert.deepEqual(trials.map(t=>[t.label,t.present]),[['knife',true],['spoon',false]]);
 assert.equal(generateTrials({clips:[clip]}, {genericLabels:['knife'],absentShare:0}).length,0);
});
test('targets with an early onset or near-complete coverage are skipped, with configurable limits',()=>{
 const count=(visibility,options={})=>generateTrials(single(visibility),{absentShare:0,...options}).length;
 assert.equal(count([[0,3],[3.1,10]]),0);
 assert.equal(count([[0.2,4]]),0);
 assert.equal(count([[0.6,4]]),1);
 assert.equal(count([[0.5,10]]),0);
 assert.equal(count([[0.5,9.4]]),1);
 assert.equal(count([[0.5,9.6]]),0);
 assert.equal(count([[1,9]]),1);
 assert.equal(count([[0.5,10]],{maxVisibleShare:1}),1);
 assert.equal(count([[0.2,4]],{minOnset:0}),1);
});
test('score uses key visibility, first onset, click time and spatial tolerance',()=>{
 const trial=generateTrials({clips:[clip]},{absentShare:0})[0];
 assert.equal(score(trial,{kind:'present',keyTime:1.4,click:{time:1.4,x:.41,y:.3}}).correct,true);
 assert.equal(score(trial,{kind:'present',keyTime:3.5,click:{time:3.5,x:.85,y:.85}}).correct,false);
 assert.equal(score(trial,{kind:'present',keyTime:1.4,click:{time:1.4,x:.8,y:.3}}).correct,false);
 assert.equal(score(trial,{kind:'present',keyTime:2.2,click:{time:2.2,x:.85,y:.85}}).correct,true);
 assert.equal(score(trial,{kind:'present',keyTime:2.2,click:{time:2.2,x:.85,y:.85}}).rtFromFirstVisibilityMs,1200);
 assert.equal(score(trial,{kind:'timeout'}).correct,false);
});
test('absent response and false alarms',()=>{
 const trial=generateTrials({clips:[clip]},{absentShare:.5})[1]; assert.equal(score(trial,{kind:'absent'}).correct,true); assert.equal(score(trial,{kind:'present',keyTime:.2}).correct,false);
});
test('validator accepts the bundled demo and the fixture',async()=>{
 validateAnnotation(JSON.parse(await readFile(new URL('./demo.json',import.meta.url),'utf8')));
 validateAnnotation({clips:[clip]});
});
test('validator rejects each broken annotation invariant with a clear message',()=>{
 const broken=(edit,pattern)=>{
  const c=structuredClone(clip); edit(c);
  assert.throws(()=>validateAnnotation({clips:[c]}),pattern);
  assert.throws(()=>generateTrials({clips:[c]}),pattern);
 };
 broken(c=>{c.segments[1].objects[1].visibility=[[0,2]];c.segments[1].objects[1].regions=[region(0,2)];},/segment b object 8: visibility \[0,2\] lies outside segment \[2,4\]; times must be absolute/);
 broken(c=>{c.segments[1].objects[1].regions=[region(2,3)];},/segment b object 8: visibility \[2,4\] is not covered by regions/);
 broken(c=>{c.segments[0].objects[0].regions[0].box=[.9,.2,.2,.2];},/segment a object 1: box \[0.9,0.2,0.2,0.2\] must be/);
 broken(c=>{c.segments[0].objects[0].regions[0].box=[.2,.2,0,.2];},/box .* positive size/);
 broken(c=>{c.segments[1].start=2.5;},/segment b: starts at 2.5, expected 2; segments must cover the clip without gaps or overlap/);
 broken(c=>{c.segments[1].start=1.5;},/segment b: starts at 1.5, expected 2/);
 broken(c=>{c.duration=5;},/clip c: segments end at 4, expected duration 5/);
 broken(c=>{c.segments[1].id='a';},/clip c segment a: segment IDs must be unique within a clip/);
 broken(c=>{delete c.media;},/clip c: media must be a nonempty URL string/);
 assert.throws(()=>validateAnnotation({clips:[clip,clip]}),/clip c: clip IDs must be unique/);
 broken(c=>{c.segments[0].objects[1].id='1';},/segment a object 1: track IDs must be unique within a segment/);
 broken(c=>{c.segments[1].objects[0].label='spoon';},/segment b object 9: stableId "knife" has labels "knife" and "spoon"/);
 broken(c=>{c.segments[1].objects.push(obj('7','knife',2,3,undefined,'knife'));},/segment b object 7: stableId "knife" appears more than once in the segment/);
});
test('practice items are held out of a seeded, reproducible main block',()=>{
 const trials=Array.from({length:12},(_,i)=>({id:`t${i}`,present:i<9}));
 const session=planSession(trials,42);
 assert.deepEqual(session.practice.map(t=>[t.id,t.practice]),[['t0',true],['t9',true]]);
 const mainIds=session.main.map(t=>t.id);
 assert.deepEqual([...mainIds].sort(),trials.map(t=>t.id).filter(id=>!['t0','t9'].includes(id)).sort());
 assert.ok(session.main.every(t=>t.practice===false));
 assert.deepEqual(planSession(trials,42).main.map(t=>t.id),mainIds);
 const orders=new Set([1,2,3,4,5].map(seed=>planSession(trials,seed).main.map(t=>t.id).join()));
 assert.ok(orders.size>1);
 assert.equal(session.seed,42);
 assert.throws(()=>planSession(trials,Number('x')),/seed must be an integer/);
});
test('a demo with only one present and one absent trial becomes practice-only',()=>{
 const session=planSession(generateTrials({clips:[clip]},{absentShare:.5}),7);
 assert.equal(session.practice.length,2);
 assert.deepEqual(session.main,[]);
});
