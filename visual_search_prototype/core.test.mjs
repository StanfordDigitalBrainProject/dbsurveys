import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mergeObjects, generateTrials, score} from './core.mjs';
const region = (start,end,box=[.2,.2,.2,.2]) => ({start,end,box});
const obj = (id,label,start,end,box) => ({id,label,visibility:[[start,end]],regions:[region(start,end,box)]});
const clip = {id:'c',duration:4,segments:[{id:'a',start:0,end:2,objects:[obj('1','Knife',0,1),obj('2','bowl',0,2)]},{id:'b',start:2,end:4,objects:[obj('9','knife',2,3),obj('8','bowl',2,4)]}],absentLabels:['spoon','bowl']};
test('cut IDs merge by normalized label and overlap, union visibility',()=>{
 const objects=mergeObjects(clip); assert.equal(objects.length,2); assert.equal(objects[0].sources.length,2); assert.deepEqual(objects[1].visibility,[[0,4]]);
});
test('distinct same-label objects do not collapse within a segment',()=>{
 const c=structuredClone(clip); c.segments[1].objects.push(obj('10','knife',2,3,[.8,.8,.1,.1])); assert.equal(mergeObjects(c).length,3);
});
test('explicit identity joins across displaced views',()=>{
 const c=structuredClone(clip); c.segments[0].objects[0].stableId='knife'; c.segments[1].objects[0].stableId='knife'; c.segments[1].objects[0].regions[0].box=[.8,.8,.1,.1]; assert.equal(mergeObjects(c).length,2);
});
test('generator filters continuous visibility and generic labels, uses truly absent labels',()=>{
 const trials=generateTrials({clips:[clip]}, {absentShare:.5}); assert.equal(trials.length,2); assert.equal(trials[0].label,'knife'); assert.equal(trials[1].label,'spoon'); assert.equal(trials[1].present,false);
 assert.equal(generateTrials({clips:[clip]}, {genericLabels:['knife'],absentShare:0}).length,0);
});
test('score uses key visibility, first onset, click time and spatial tolerance',()=>{
 const trial=generateTrials({clips:[clip]},{absentShare:0})[0];
 assert.equal(score(trial,{kind:'present',keyTime:.4,click:{time:.4,x:.41,y:.3}}).correct,true);
 assert.equal(score(trial,{kind:'present',keyTime:1.5,click:{time:1.5,x:.3,y:.3}}).correct,false);
 assert.equal(score(trial,{kind:'present',keyTime:.4,click:{time:.4,x:.8,y:.3}}).correct,false);
 assert.equal(score(trial,{kind:'present',keyTime:2.2,click:{time:2.2,x:.3,y:.3}}).rtFromFirstVisibilityMs,2200);
 assert.equal(score(trial,{kind:'timeout'}).correct,false);
});
test('absent response and false alarms',()=>{
 const trial=generateTrials({clips:[clip]},{absentShare:.5})[1]; assert.equal(score(trial,{kind:'absent'}).correct,true); assert.equal(score(trial,{kind:'present',keyTime:.2}).correct,false);
});
