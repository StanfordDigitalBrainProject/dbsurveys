'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {spawnSync} = require('node:child_process');
const os = require('node:os');
const api = require('../video_rating_pilot/pool.js');
const {buildLists, readGroups, parseGroupCounts} = require('../scripts/build-lists.js');
const {buildStudyPool, parseCSV, pipelineGroup} = require('../scripts/build-study-pool.js');
const dir = path.join(__dirname, '..', 'video_rating_pilot');
const preview = JSON.parse(fs.readFileSync(path.join(dir, 'pool.json')));
const fixed = JSON.parse(fs.readFileSync(path.join(dir, 'lists.json')));
const clone = value => structuredClone(value);
const studyDir = path.join(dir, 'study');
const study = JSON.parse(fs.readFileSync(path.join(studyDir, 'pool.json')));
const studyLists = JSON.parse(fs.readFileSync(path.join(studyDir, 'lists.json')));
function poolWith(id, count) {
  const pool = clone(preview);
  pool.pool_id = id;
  pool.clips = pool.clips.filter(c => pool.practice_ids.includes(c.clip_id));
  for (let i = 0; i < count; i++) {
    pool.clips.push({clip_id:'clip-'+i,source_id:'source-'+i,channel_id:'channel-'+i%12,video_url:'clip-'+i+'.mp4',duration:12});
  }
  return pool;
}
// The design's mix: 2 of A, 5 of B, 7 of C, 2 of D from groups of 19, 109, 150 and 30.
const sizes = {A:19, B:109, C:150, D:30}, mix = {A:2, B:5, C:7, D:2};
function groupedPool() {
  const pool = poolWith('grouped-fixture', Object.values(sizes).reduce((a, b) => a + b, 0));
  const groups = new Map();
  let i = 0;
  for (const [g, n] of Object.entries(sizes)) for (let k = 0; k < n; k++) groups.set('clip-' + i++, g);
  return {pool, groups};
}

test('lists give every participant the fixed group mix and use clips evenly within each group', () => {
  const {pool, groups} = groupedPool();
  const bundle = buildLists(pool, {seed:'proof', listCount:100, groups, groupCounts:mix});
  assert.equal(bundle.main_count, 16);
  assert.equal(bundle.lists.length, 100);
  assert.ok(!('strata' in bundle) && !JSON.stringify(bundle).includes('"A"'), 'the bundle does not record groups');
  const uses = new Map();
  for (const list of bundle.lists) {
    const tally = {};
    for (const id of list.clip_ids) { tally[groups.get(id)] = (tally[groups.get(id)] || 0) + 1; uses.set(id, (uses.get(id) || 0) + 1); }
    assert.deepEqual(tally, mix);
    const byId = new Map(pool.clips.map(c => [c.clip_id, c]));
    assert.equal(new Set(list.clip_ids.map(id => byId.get(id).source_id)).size, 16);
  }
  for (const [g, n] of Object.entries(sizes)) {
    const counts = [...groups].filter(([, x]) => x === g).map(([id]) => uses.get(id) || 0);
    assert.ok(Math.max(...counts) - Math.min(...counts) <= 1, `group ${g} uses ${Math.min(...counts)}-${Math.max(...counts)}`);
    assert.equal(counts.reduce((a, b) => a + b, 0), 100 * mix[g]);
  }
  assert.deepEqual(bundle, buildLists(pool, {seed:'proof', listCount:100, groups, groupCounts:mix}));
  assert.notDeepEqual(bundle, buildLists(pool, {seed:'other', listCount:100, groups, groupCounts:mix}));
  const order = bundle.lists.map(l => l.clip_ids.map(id => groups.get(id)).join(''));
  assert.ok(new Set(order).size > 50, 'clip order within a set is shuffled, not grouped');
});

test('grouped builds fail loudly on unknown, missing or undersized groups', () => {
  const {pool, groups} = groupedPool();
  const missing = new Map(groups); missing.delete('clip-0');
  assert.throws(() => buildLists(pool, {groups:missing, groupCounts:mix}), /no group/);
  const stray = new Map(groups); stray.set('practice-caption', 'A');
  assert.throws(() => buildLists(pool, {groups:stray, groupCounts:mix}), /not a main clip/);
  assert.throws(() => buildLists(pool, {groups, groupCounts:{A:2, B:5, C:7}}), /no count/);
  assert.throws(() => buildLists(pool, {groups, groupCounts:{...mix, D:31}}), /group D/);
  assert.deepEqual(parseGroupCounts('A=2,B=5,C=7,D=2'), mix);
  assert.deepEqual([...readGroups('clip_id,group\nx,A\ny,B\n')], [['x','A'],['y','B']]);
});

test('ungrouped lists use distinct sources and spread clips across lists', () => {
  const pool = poolWith('ungrouped', 120);
  const bundle = buildLists(pool, {seed:'proof', listCount:4, mainCount:24});
  const byId = new Map(pool.clips.map(c => [c.clip_id, c]));
  for (const list of bundle.lists) {
    assert.equal(new Set(list.clip_ids.map(id => byId.get(id).source_id)).size, 24);
    assert.ok(list.clip_ids.every(id => !pool.practice_ids.includes(id)));
  }
  assert.equal(new Set(bundle.lists.flatMap(l => l.clip_ids)).size, 96, 'prefer clips other lists have not used');
});

test('preview is reproducible, one source per list, and cannot silently shrink a full study', () => {
  assert.deepEqual(api.validatePool(preview,'https://example.org/pool.json'),preview);
  assert.deepEqual(fixed,buildLists(preview,{seed:'pilot-v1'}));
  assert.throws(()=>buildLists(preview,{mainCount:18}),/Not enough distinct sources/);
  for(const list of fixed.lists) {
    const mains = list.clip_ids.map(id=>preview.clips.find(c=>c.clip_id===id));
    assert.equal(mains.length,16);
    assert.ok(mains.every(c=>!preview.practice_ids.includes(c.clip_id)));
    assert.equal(new Set(mains.map(c=>c.source_id)).size,16);
    assert.ok(mains.every(c=>c.license==='CC BY'));
  }
  for(const clip of preview.clips) assert.ok(fs.statSync(path.join(dir,clip.video_url)).size>0);
  for(const frame of preview.example_frames) assert.ok(fs.statSync(path.join(dir,frame.image_url)).size>0);
});

test('PID assignment is repeatable and distributes participants; preview uses randomness', () => {
  const first = api.chooseList(fixed,'person-a');
  assert.equal(api.chooseList(fixed,'person-a'),first);
  assert.equal(new Set(Array.from({length:200},(_,i)=>api.chooseList(fixed,'person-'+i).list_id)).size,8);
  assert.equal(api.chooseList(fixed,null,()=>0),fixed.lists[0]);
  assert.equal(api.chooseList(fixed,null,()=>0.99),fixed.lists[7]);
});

test('manifest rejects labels, missing fields, duplicate clips, incomplete practice and credentialed URLs', () => {
  const firstPractice=p=>p.clips.find(c=>c.clip_id===p.practice_ids[0]);
  const firstMain=p=>p.clips.find(c=>!p.practice_ids.includes(c.clip_id));
  for (const mutate of [p=>delete p.clips[0].channel_id,p=>p.clips.push(p.clips[0]),
    p=>p.clips[0].duration=0,
    p=>firstMain(p).predicted_labels={captions:true},p=>firstMain(p).group='A',p=>firstMain(p).caption_present=true,
    p=>firstMain(p).expected_presence=firstPractice(p).expected_presence,
    p=>p.clips[0].video_url='https://u:p@example.org/v.mp4',
    p=>p.clips[0].video_url='https://example.org/v.mp4?token=secret',
    p=>p.base_url='file:///tmp/',
    p=>p.practice_ids=['missing'],p=>p.practice_ids=[],p=>p.practice_ids=[p.practice_ids[0],p.practice_ids[0]],
    p=>delete firstPractice(p).expected_presence.scene_text,p=>delete firstPractice(p).feedback.logos,
    p=>delete p.example_frames,p=>p.example_frames[0].image_url='https://u:p@example.org/f.jpg']) {
    const pool=clone(preview);mutate(pool);assert.throws(()=>api.validatePool(pool,'https://example.org/pool.json'));
  }
  assert.equal(api.mediaURL('v.mp4','https://cdn.example/clips/'),'https://cdn.example/clips/v.mp4');
});

test('committed study files are prediction-free, carry one media address and give 100 sets of 16', () => {
  api.validatePool(study,'https://example.org/study/pool.json');
  api.validateLists(study,studyLists);
  assert.match(study.base_url,/^https:\/\/storage\.googleapis\.com\/[a-z0-9-]+\/$/,'one absolute media address');
  assert.equal(studyLists.lists.length,100);assert.equal(studyLists.main_count,16);
  assert.equal(study.practice_ids.length,5);
  const text=JSON.stringify(study)+JSON.stringify(studyLists);
  for (const word of ['predicted','_present','"group"','website_']) assert.ok(!text.includes(word),word);
  const urls=[...study.clips.map(c=>c.video_url),...study.example_frames.map(f=>f.image_url)];
  assert.ok(urls.every(u=>!/^[a-z]+:|^\//i.test(u)),'every media path is relative to base_url');
  assert.ok(study.clips.every(c=>c.video_url==='clips/'+c.clip_id+'.mp4'),'served file names are clip IDs only');
  assert.deepEqual(new Set(study.example_frames.map(f=>f.id)),new Set(['captions','other_text','logos','logos_text','scene_text']));
  const practiceFile=JSON.parse(fs.readFileSync(path.join(studyDir,'practice.json')));
  assert.deepEqual(study.practice_ids,practiceFile.practice.map(p=>p.clip_id));
  assert.equal(new Set(studyLists.lists.flatMap(l=>l.clip_ids)).size,study.clips.length-5,'every main clip is used');
});

test('study pool builder groups by pipeline label, keeps labels private and adds website-flagged clips', () => {
  const row=(id,labels)=>({clip_id:id,source_id:'s-'+id,channel_id:'ch',duration:'12.5',processing_status:'complete',method:'m',
    ...Object.fromEntries(['caption_present','watermark_present','other_added_text_present','added_text_present','added_logo_present',
      'any_added_overlay_present','scene_text_present','scene_logo_present'].map(k=>[k,String(labels.includes(k))]))});
  const pipeline=[row('a',['caption_present','any_added_overlay_present']),row('b',['watermark_present','any_added_overlay_present']),
    row('c',['scene_text_present']),row('p',['other_added_text_present','any_added_overlay_present']),
    {...row('e',[]),processing_status:'error'}];
  const website=['a','b','c','p','d'].map(id=>({clip_id:id,on_screen_text_present:String(id==='b'),added_text_or_watermark_present:String(id==='d')}));
  const answers={captions:false,other_text:true,logos:false,scene_text:false};
  const practice={status:'confirmed',practice:[{clip_id:'p',expected_presence:answers,feedback:Object.fromEntries(Object.keys(answers).map(k=>[k,'why']))}],
    example_frames:[{id:'captions',clip_id:'a',time:1,image_url:'frames/example-1.jpg',caption:'c'}]};
  const out=buildStudyPool({pipeline,extra:[{clip_id:'d',source_id:'s-d',channel_id:'ch2',duration:'11'}],website,practice,
    poolId:'study',baseURL:'https://media.example/'});
  assert.deepEqual(out.groups.map(g=>g.clip_id+g.group),['aA','bB','cC','dD']);
  assert.deepEqual(out.manifest.clips.map(c=>c.clip_id),['a','b','c','d','p'],'failed clips are excluded');
  assert.ok(!/true|false/.test(JSON.stringify(out.manifest.clips.filter(c=>c.clip_id!=='p'))),'no labels in served main clips');
  assert.deepEqual(out.manifest.example_frames,[{id:'captions',image_url:'frames/example-1.jpg',caption:'c'}]);
  const key=new Map(out.key.map(k=>[k.clip_id,k]));
  assert.equal(key.get('a').caption_present,true);assert.equal(key.get('p').group,'practice');
  assert.equal(key.get('b').website_on_screen_text_present,true);assert.equal(key.get('d').website_added_text_or_watermark_present,true);
  assert.equal(key.get('d').caption_present,undefined,'group D has no pipeline labels');
  assert.throws(()=>buildStudyPool({pipeline,extra:[{clip_id:'d',source_id:'s-a',channel_id:'x',duration:'11'}],website,practice,poolId:'s',baseURL:'https://m.example/'}),/shares a source/);
  assert.throws(()=>pipelineGroup(row('x',['any_added_overlay_present'])),/without a category/);
  assert.deepEqual(parseCSV('a,b\n"x, ""y""",2\n'),[{a:'x, "y"',b:'2'}]);
});

test('runtime rejects stale lists, unknown clips, duplicate sources and practice clips in lists', () => {
  for(const mutate of [b=>b.pool_id='stale',b=>b.lists[0].clip_ids[0]='missing',
    b=>b.lists[0].clip_ids[0]=preview.practice_ids[0],
    b=>b.lists[0].clip_ids[1]=b.lists[0].clip_ids[0],b=>b.lists[0].clip_ids.pop(),
    b=>b.lists[1].list_id=b.lists[0].list_id]) {
    const bundle=clone(fixed);mutate(bundle);assert.throws(()=>api.validateLists(preview,bundle));
  }
});

function runtime(search='') {
  const added={};
  const context=vm.createContext({URL,URLSearchParams,Map,Set,fetch,jsPsychModule:{ParameterType:{FUNCTION:'function'}},
    document:{currentScript:{src:'https://example.org/assets/stimuli.js'}},
    window:{location:{search},innerWidth:1280,innerHeight:720,matchMedia:()=>({matches:true})},
    jsPsych:{data:{addProperties:p=>Object.assign(added,p),get:()=>({filter:({trial_id})=>({last:()=>({values:()=>trial_id==='video_rating'?[added.lastTrial]:[]})})})}},
    jsPsychInstructions:'instructions',jsPsychHtmlButtonResponse:'buttons',jsPsychCallFunction:'call',jsPsychVideoRating:'video'});
  for(const file of ['stimuli.js','pool.js','helpers.js','consent.js','experiment.js']) vm.runInContext(fs.readFileSync(path.join(dir,file),'utf8'),context);
  assert.equal(context.videoRatingPilotSettings.manifest,'study/pool.json','deploy loads the study manifest');
  // Tests run the CC BY fixture, whose relative media paths resolve from this folder.
  context.videoRatingPilotSettings={manifest:'pool.json',lists:'lists.json'};
  return {context,added};
}

test('timeline records identifiers, assignment, set position and practice outcomes without labels', () => {
  const {context,added}=runtime('?PROLIFIC_PID=preferred&PROLIFIC_ID=legacy&STUDY_ID=s&SESSION_ID=x');
  const timeline=context.videoRatingPilotTimeline(preview,fixed,new URLSearchParams(context.window.location.search));
  assert.equal(added.PROLIFIC_PID,'preferred');assert.equal(added.STUDY_ID,'s');assert.equal(added.SESSION_ID,'x');
  assert.equal(added.list_id,api.chooseList(fixed,'preferred').list_id);
  const videos=Array.from(timeline).filter(t=>t.type==='video');
  const practices=videos.filter(t=>t.data.exp_stage==='practice');
  assert.deepEqual(practices.map(t=>t.data.clip_id),preview.practice_ids);
  const mains=videos.filter(t=>t.data.exp_stage==='test');
  assert.deepEqual(mains.map(t=>t.data.clip_id),api.chooseList(fixed,'preferred').clip_ids);
  assert.deepEqual(mains.map(t=>t.data.list_position),mains.map((_,i)=>i+1));
  assert.ok(videos.every(t=>!('predicted_labels' in t.data)),'trial data carries no predictions');
  const practice=practices[0], data={presence:{...practice.data.expected_presence},media_error:null};
  practice.on_finish(data);assert.equal(data.practice_correct,true);
  assert.deepEqual({...data.practice_question_correct},{captions:true,other_text:true,logos:true,scene_text:true});
  const wrong={presence:{...practice.data.expected_presence,scene_text:!practice.data.expected_presence.scene_text},media_error:null};
  practice.on_finish(wrong);assert.equal(wrong.practice_correct,false);assert.equal(wrong.practice_question_correct.scene_text,false);
  const failed={presence:{},media_error:'error'};practice.on_finish(failed);assert.equal(failed.practice_correct,null);
  const idle={presence:{captions:null,other_text:null,logos:null,scene_text:null},media_error:null,video_timeout_step:'ready'};
  practice.on_finish(idle);assert.equal(idle.practice_correct,null,'a Play timeout is not scored as wrong');
  assert.deepEqual({...idle.practice_question_correct},{captions:null,other_text:null,logos:null,scene_text:null});
  const expected=practice.data.expected_presence;
  const partial={presence:{captions:expected.captions,other_text:!expected.other_text,logos:null,scene_text:null},media_error:null,video_timeout_step:'presence'};
  practice.on_finish(partial);assert.equal(partial.practice_correct,null);
  assert.deepEqual({...partial.practice_question_correct},{captions:true,other_text:false,logos:null,scene_text:null});
  const late={presence:{...expected},media_error:null,video_timeout_step:'annotation_captions'};
  practice.on_finish(late);assert.equal(late.practice_correct,null,'a timed-out practice is never scored correct');
  assert.deepEqual({...late.practice_question_correct},{captions:true,other_text:true,logos:true,scene_text:true});
  const main=mains[0], result={presence:{}};main.on_finish(result);
  assert.equal(result.practice_correct,undefined);assert.equal(main.data.expected_presence,null);
  assert.equal(main.video_url,'https://example.org/assets/'+preview.clips.find(c=>c.clip_id===main.data.clip_id).video_url);
  context.video_rating_pilot_init();assert.equal(context.video_rating_pilot_experiment.length,1);
});

test('instructions define each category with an example frame, and practice feedback explains every question', () => {
  const {context,added}=runtime();
  const ready={...clone(study),base_url:'https://media.example/survey/'};
  const timeline=Array.from(context.videoRatingPilotTimeline(ready,studyLists,new URLSearchParams())).flatMap(n=>n.timeline || [n]);
  const pages=timeline.find(t=>t.type==='instructions').pages;
  const all=pages.join(' ');
  assert.match(all,/Press <strong>Space<\/strong> as soon as you notice captions or subtitles[^<]*Do not press Space for other added text or logos/);
  assert.match(all,/Press <strong>D<\/strong> whenever something is distracting or inappropriate/);
  assert.match(all,/16 short videos after 5 practice videos\. Allow about 12 minutes/);
  for (const [title,frames,words] of [['Captions or subtitles',1,/writes out or translates speech or sounds.*Titles and name labels are <strong>not<\/strong> captions/],
    ['Other added text',1,/titles, title cards, name labels/],
    ['Logos or watermarks',2,/graphic logo or emblem.*channel name or @handle written as text.*stock-footage watermark/],
    ['Writing in the scene does not count as added',1,/clothing, products, signs or storefronts.*Ignore arrows, circles/]]) {
    const page=pages.find(p=>p.includes('<h2>'+title+'</h2>'));
    assert.ok(page,title);assert.match(page,words);
    const images=[...page.matchAll(/<img src="([^"]+)"/g)].map(m=>m[1]);
    assert.equal(images.length,frames,title);
    assert.ok(images.every(u=>u.startsWith('https://media.example/survey/frames/')),'example frames come from the media address');
  }
  const videos=timeline.filter(t=>t.type==='video');
  const practices=videos.filter(t=>t.data.exp_stage==='practice');
  assert.equal(practices.length,5);
  assert.match(practices[0].prompt,/press Space as soon as captions appear/);
  assert.match(practices[1].prompt,/press Space only for captions/);assert.match(practices[1].prompt,/press D once/);
  assert.ok(practices.slice(2).every(t=>/answer as you will/.test(t.prompt)));
  assert.ok(videos.filter(t=>t.data.exp_stage==='test').every(t=>!('prompt' in t)),'main clips use the plugin default prompt');
  assert.ok(!timeline.some(t=>t.data && t.data.trial_id==='credits'),'unattributed study clips need no credits pages');
  const feedback=timeline.filter(t=>t.data && t.data.trial_id==='practice_feedback');
  assert.equal(feedback.length,5);
  const clip=ready.clips.find(c=>c.clip_id===ready.practice_ids[0]);
  added.lastTrial={media_error:null,practice_correct:false,presence:{...clip.expected_presence,logos:!clip.expected_presence.logos},notice_times:[1.23,2.5],distracting_times:[]};
  const one=feedback[0].stimulus();
  for (const label of ['Captions or subtitles','Other added text','Logos or watermarks','Writing in the scene']) assert.ok(one.includes(label),label);
  for (const why of Object.values(clip.feedback)) assert.ok(one.includes(context.videoRatingPilot.escape(why)),why);
  assert.match(one,/Some answers differ/);assert.equal((one.match(/class="wrong"/g)||[]).length,1);
  assert.doesNotMatch(one,/<table/);assert.match(one,/✓ Match/);assert.match(one,/✗ Mismatch/);
  assert.equal((one.match(/You answered:/g)||[]).length,4);assert.equal((one.match(/Correct answer:/g)||[]).length,4);
  assert.match(one,/Space was recorded 2 times, first at 1\.2 s\. In the videos, press Space as soon as you notice captions or subtitles/);
  assert.doesNotMatch(one,/D press|D was/);
  const second=ready.clips.find(c=>c.clip_id===ready.practice_ids[1]);
  added.lastTrial={media_error:null,practice_correct:true,presence:second.expected_presence,notice_times:[],distracting_times:[0.5]};
  const two=feedback[1].stimulus();
  assert.match(two,/All four answers were correct/);
  assert.match(two,/No Space press was recorded\. This example has no captions.*D was recorded 1 time, first at 0\.5 s/);
  added.lastTrial={media_error:'media_error_4',presence:{},notice_times:[],distracting_times:[]};
  assert.match(feedback[2].stimulus(),/Playback failed.*not scored/);
});

test('deploy group_index selects the set in turn, then the Prolific ID hash, then random', () => {
  const {context,added}=runtime('?PROLIFIC_PID=person&STUDY_ID=s&SESSION_ID=x');
  context.window.efVars={group_index:103};
  context.videoRatingPilotTimeline(study,studyLists,new URLSearchParams(context.window.location.search));
  assert.equal(added.assignment_mode,'deploy_group_index');assert.equal(added.group_index,103);
  assert.equal(added.list_id,studyLists.lists[3].list_id);assert.equal(added.PROLIFIC_PID,'person');
  for (const value of [0,'7',99]) assert.equal(api.assignList(studyLists,{groupIndex:value}).list,studyLists.lists[Number(value)%100]);
  const seen=new Set(Array.from({length:100},(_,i)=>api.assignList(studyLists,{groupIndex:i+1}).list.list_id));
  assert.equal(seen.size,100,'100 consecutive participants get 100 different sets');
  for (const bad of [-1,1.5,'x','',null,undefined,'3a']) {
    const a=api.assignList(studyLists,{groupIndex:bad,pid:'person'});
    assert.equal(a.mode,'participant_hash');assert.equal(a.list,api.chooseList(studyLists,'person'));assert.equal(a.group_index,null);
  }
  const {context:bare,added:none}=runtime('');
  bare.videoRatingPilotTimeline(study,studyLists,new URLSearchParams(''));
  assert.equal(none.assignment_mode,'preview_random');assert.equal(none.PROLIFIC_PID,null);assert.equal(none.STUDY_ID,null);
});

test('consent comes first, renders the protocol 79011 text word for word, and the deploy config loads it', () => {
  const {context}=runtime();
  const timeline=Array.from(context.videoRatingPilotTimeline(preview,fixed,new URLSearchParams()));
  assert.equal(timeline[0].type,context.jsPsychVideoRatingConsent);
  const raw=context.videoRatingPilotConsentText, html=context.videoRatingPilotConsentHTML(raw);
  const text=html.replace(/<br>/g,'\n').replace(/<\/p><p>/g,'\n\n').replace(/<[^>]+>/g,'')
    .replace(/&amp;/g,'&').replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&quot;/g,'"').replace(/&#39;/g,"'");
  const words=t=>t.split(/\s+/).filter(Boolean);
  assert.deepEqual(words(text),words(raw),'every word, in order');
  for (const phrase of ['between 18-50 years of age','Dr. Russell Poldrack','irbnonmed@stanford.edu','CERTIFICATE OF CONFIDENTIALITY:']) assert.ok(raw.includes(phrase),phrase);
  assert.match(html,/<strong>DESCRIPTION:<\/strong>/);
  const config=JSON.parse(fs.readFileSync(path.join(dir,'config.json')))[0];
  assert.ok(config.run.indexOf('consent.js')>=0 && config.run.indexOf('consent.js')<config.run.indexOf('experiment.js'));
  assert.equal(config.time,12);
});

test('no participant-visible page outside the consent text mentions pay', () => {
  const {context,added}=runtime('?PROLIFIC_PID=person');
  const timeline=Array.from(context.videoRatingPilotTimeline(study,studyLists,new URLSearchParams('?PROLIFIC_PID=person'))).flatMap(n=>n.timeline || [n]);
  const shown=[];
  for (const lastTrial of [{media_error:null,practice_correct:false,presence:{captions:true},notice_times:[1],distracting_times:[2]},
    {media_error:null,practice_correct:true,presence:{},notice_times:[],distracting_times:[]},
    {media_error:'media_error_4',presence:{},notice_times:[],distracting_times:[]}]) {
    added.lastTrial=lastTrial;
    for (const node of timeline.slice(1)) {
      shown.push(...(node.pages||[]),...(node.choices||[]),node.prompt||'',node.heading||'');
      shown.push(typeof node.stimulus==='function'?node.stimulus():node.stimulus||'');
    }
  }
  const text=shown.join(' ');
  for (const page of ['Video Rating Pilot','While each video plays','Practice feedback','Playback failed','Practice complete']) assert.ok(text.includes(page),page);
  const pay=/\$\s*\d|\bpa(y|id)\b|bonus|compensat/i;
  assert.ok(pay.test('You will be paid $2.40 for this study.'),'the check rejects a stated amount');
  assert.doesNotMatch(text,pay,'the survey itself states no pay');
});

test('the CC BY fixture keeps credits pages for attributed clips', () => {
  const {context}=runtime();
  const timeline=Array.from(context.videoRatingPilotTimeline(preview,fixed,new URLSearchParams()));
  const pages=timeline.filter(t=>t.data && t.data.trial_id==='credits');
  assert.equal(pages.length,Math.ceil(16/3));
  assert.match(pages[0].stimulus,/CC BY/);
});

test('legacy deploy identifier remains supported and small/coarse devices are blocked', () => {
  const {context,added}=runtime('?PROLIFIC_ID=legacy');
  context.videoRatingPilotTimeline(preview,fixed,new URLSearchParams('?PROLIFIC_ID=legacy'));
  assert.equal(added.PROLIFIC_PID,'legacy');assert.equal(context.videoRatingPilot.desktop(),true);
  context.window.innerWidth=390;assert.equal(context.videoRatingPilot.desktop(),false);
  context.window.innerWidth=1280;context.window.matchMedia=()=>({matches:false});assert.equal(context.videoRatingPilot.desktop(),false);
  context.window.matchMedia=()=>({matches:true});
  for(const [w,h,ok] of [[1366,640,true],[1280,590,true],[1000,520,true],[999,700,false],[1280,519,false]]) {
    Object.assign(context.window,{innerWidth:w,innerHeight:h});assert.equal(context.videoRatingPilot.desktop(),ok,`${w}x${h}`);
  }
  assert.deepEqual(JSON.parse(JSON.stringify(context.videoRatingPilot.rectangle({x:.8,y:.9},{x:.2,y:.3}))),
    {x:.2,y:.3,width:.6000000000000001,height:.6000000000000001});
});

test('CLI writes a consumer-valid bundle and fails explicitly for insufficient sources', () => {
  const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'video-rating-list-test-'));
  try {
    const out=path.join(tmp,'lists.json');const script=path.join(dir,'../scripts/build-lists.js');
    const run=spawnSync(process.execPath,[script,path.join(dir,'pool.json'),out,'--seed','cli']);
    assert.equal(run.status,0,run.stderr.toString());
    assert.equal(api.validateLists(preview,JSON.parse(fs.readFileSync(out))).main_count,16);
    const smaller=spawnSync(process.execPath,[script,path.join(dir,'pool.json'),out,'--main-count','10']);
    assert.equal(smaller.status,0,smaller.stderr.toString());
    assert.equal(api.validateLists(preview,JSON.parse(fs.readFileSync(out))).main_count,10);
    const fail=spawnSync(process.execPath,[script,path.join(dir,'pool.json'),out,'--main-count','18']);
    assert.equal(fail.status,1);assert.match(fail.stderr.toString(),/distinct sources/);
  } finally {fs.rmSync(tmp,{recursive:true,force:true});}
});


test('letterbox geometry normalizes to the video picture, excluding bars', () => {
  const {context}=runtime();
  const rect=(w,h)=>JSON.parse(JSON.stringify(context.videoRatingPilot.pictureRect(w,h,480,270)));
  assert.deepEqual(rect(1920,1080),{x:0,y:0,width:480,height:270});
  assert.deepEqual(rect(1080,1920),{x:164.0625,y:0,width:151.875,height:270});
  assert.deepEqual(rect(1000,1000),{x:105,y:0,width:270,height:270});
  assert.deepEqual(rect(2400,1000),{x:0,y:35,width:480,height:200});
});

test('session frame is one 16:9 size chosen from the viewport, never below the minimum', () => {
  const {context}=runtime();
  const frame=(w,h)=>context.videoRatingPilot.frameWidth(w,h);
  assert.equal(frame(1000,520),480);
  for(const [w,h] of [[1366,640],[1280,690],[1280,590],[1920,970]]) assert.equal(frame(w,h),656,`${w}x${h}`);
  assert.equal(frame(1300,560),592);assert.equal(frame(1100,520),528);
  for(let w=1000;w<=2560;w+=37) for(let h=520;h<=1440;h+=29) {
    const width=frame(w,h);
    assert.ok(width>=480 && width<=656 && width%16===0,`${w}x${h}: ${width}`);
    assert.ok(width===480 || (width<=w-520 && width*9/16<=h-220),`${w}x${h}: ${width} exceeds the window`);
  }
});


test('step timer counts elapsed wall time, excludes paused media time, and expires once', () => {
  let now=0, tick, expired=0;const shown=[];
  const context=vm.createContext({Date:{now:()=>now},setInterval:fn=>{tick=fn;return 1;},clearInterval:()=>{}});
  vm.runInContext(fs.readFileSync(path.join(dir,'helpers.js'),'utf8'),context);
  const timer=context.videoRatingPilotTimer(60,n=>shown.push(n),()=>expired++);
  timer.resume();now=15000;tick();assert.equal(shown.at(-1),45);
  timer.pause();now=315000;tick();assert.equal(expired,0);
  timer.resume();now=359999;tick();assert.equal(shown.at(-1),1);
  now=360000;tick();tick();timer.resume();assert.equal(expired,1);
  const stopped=context.videoRatingPilotTimer(30,()=>{},()=>expired++);
  stopped.resume();stopped.stop();now+=90000;tick();assert.equal(expired,1);
});

test('session records three timed-out videos across stages and holds the timeline without completion', () => {
  const {context,added}=runtime();let synced=0,finished=0;const records=[];
  context.jsPsych.data.write=d=>records.push(d);context.jsPsych.data.addDataToLastTrial=d=>Object.assign(records.at(-1),d);context.jsPsych.finishTrial=()=>finished++;
  context.window.dataSync=()=>synced++;
  const session=context.videoRatingPilotSession(context.jsPsych);
  session.video({video_timeout_step:null});assert.equal(added.timed_out_video_count,0);
  session.video({video_timeout_step:'ready'});session.video({video_timeout_step:'presence'});
  assert.equal(added.timed_out_video_count,2);assert.equal(added.ended_early,false);
  session.video({video_timeout_step:'annotation_logos'});
  assert.equal(added.timed_out_video_count,3);assert.equal(added.ended_early,true);
  assert.equal(added.early_end_reason,'video_timeout_limit');
  const display={innerHTML:''};session.end(display,added.early_end_reason);
  assert.equal(synced,1);assert.equal(finished,0);assert.match(display.innerHTML,/return.*Prolific/);
  assert.equal(records.at(-1).trial_id,'inactivity_end');assert.equal(records.at(-1).early_end_reason,'video_timeout_limit');
  session.end(display,'instructions_timeout');assert.equal(synced,1,'ending is idempotent');
});

// Real event targets stand in for the page and its video, on a clock the test moves.
function watching(context) {
  let now = 0;
  const video = Object.assign(new EventTarget(), {playbackRate: 1, currentTime: 0, muted: false, volume: 1, duration: 3, readyState: 4,
    style: {}, load() {}, pause() {}, play: () => Promise.resolve()});
  Object.assign(context, {performance: {now: () => now}, setInterval: () => 1, clearInterval: () => {},
    document: Object.assign(new EventTarget(), {hidden: false, focused: true, hasFocus() {return this.focused;}})});
  const listeners = new EventTarget();
  for (const name of ['addEventListener', 'removeEventListener', 'dispatchEvent']) context.window[name] = listeners[name].bind(listeners);
  Object.assign(context.window, {innerWidth: 1280, innerHeight: 800, devicePixelRatio: 2});
  return {video, at: ms => {now = ms;}, fire: name => video.dispatchEvent(new Event(name)),
    hide(hidden) {context.document.hidden = hidden; context.document.dispatchEvent(new Event('visibilitychange'));},
    blur: () => listeners.dispatchEvent(new Event('blur')),
    resize(innerWidth, innerHeight, devicePixelRatio = 2) {
      Object.assign(context.window, {innerWidth, innerHeight, devicePixelRatio}); listeners.dispatchEvent(new Event('resize'));},
    speed(rate) {video.playbackRate = rate; video.dispatchEvent(new Event('ratechange'));}};
}
const plain = value => JSON.parse(JSON.stringify(value));

test('data are saved after consent and after every clip but the last, whose answers the final save holds', () => {
  const {context}=runtime();let synced=0;context.window.dataSync=()=>synced++;
  const nodes=Array.from(context.videoRatingPilotTimeline(study,studyLists,new URLSearchParams()));
  const clips=nodes.filter(n=>n.type==='video'), calls=nodes.filter(n=>n.type==='call');
  assert.equal(clips.length,21);
  assert.equal(calls[0],nodes[1],'the first save directly follows consent');
  for(const clip of clips) {
    const at=nodes.indexOf(clip);
    assert.ok(nodes[at+1].conditional_function,'a third timed-out video ends the session before the save');
    if(clip===clips.at(-1)) continue;
    assert.ok(calls.includes(nodes[at+2]),'practice clips are saved before their feedback');
  }
  for(const call of calls) call.func();
  assert.equal(synced,21,'consent, 5 practice clips and 15 test clips; the host adds the final save');
  const end=nodes.at(-1);
  assert.equal(end.data.trial_id,'end');assert.equal(end.type,'call','no button to press');
  assert.deepEqual(nodes.slice(nodes.indexOf(clips.at(-1))+2),[end],'only the end follows the last clip, so no progress save can overtake the final one');
  assert.equal(context.videoRatingPilotLimits.finish,undefined);
});

test('an idle consent page ends at ten minutes without recording, saving or finishing anything', () => {
  const {context,added}=runtime();let now=0,tick,synced=0,finished=0;const written=[];
  const element=()=>({dataset:{},setAttribute(){},appendChild(){}});const section=element();
  const display={innerHTML:'',querySelector:s=>s==='.video-rating-pilot'?section:null};
  Object.assign(context,{Date:{now:()=>now},setInterval:fn=>{tick=fn;return 1;},clearInterval:()=>{},
    MutationObserver:class{observe(){}disconnect(){}}});
  context.document.createElement=element;context.window.dataSync=()=>synced++;
  Object.assign(context.jsPsych,{getDisplayElement:()=>display,finishTrial:()=>finished++});
  context.jsPsych.data.write=d=>written.push(d);
  const consent=context.videoRatingPilotTimeline(study,studyLists,new URLSearchParams())[0], before={...added};
  consent.on_load();now=599900;tick();assert.equal(display.innerHTML,'');
  now=600000;tick();assert.match(display.innerHTML,/Study ended for inactivity/);
  now=1300000;tick();
  assert.deepEqual([synced,finished,written],[0,0,[]]);assert.deepEqual(added,before);
});

function openVideo() {
  const {context}=runtime(), page=watching(context), elements={video:page.video}, results=[];
  vm.runInContext(fs.readFileSync(path.join(dir,'plugin-video-rating.js'),'utf8'),context);
  const element=()=>({style:{},classList:{add(){},remove(){}},reset(){},focus(){},hidden:false});
  const display={innerHTML:'',querySelector:s=>s.includes(':checked')?null:elements[s]||(elements[s]=element())};
  new context.jsPsychVideoRating({finishTrial:data=>results.push(plain(data))}).trial(display,{video_url:'clip.mp4',heading:'Video',prompt:'Watch'});
  return {...page,results,click:s=>elements[s].onclick()};
}

test('a video row records hidden time, speed, sound and the error before a successful retry', async () => {
  const clip=openVideo();
  clip.video.error={code:2};clip.fire('error');clip.click('.retry');clip.video.error=null;
  clip.video.volume=.5;clip.fire('volumechange');
  clip.click('.play');clip.fire('playing');
  clip.at(100);clip.hide(true);clip.video.currentTime=.25;clip.at(350);clip.hide(false);
  clip.speed(2);clip.video.muted=true;clip.fire('volumechange');clip.blur();
  clip.fire('ended');clip.resize(1000,900,2.5);clip.resize(1280,520);clip.at(900);clip.hide(true);clip.at(1500);
  clip.video.error={code:3};clip.fire('error');clip.click('.skip');
  const [row]=clip.results;
  assert.deepEqual({hidden_ms:row.hidden_ms,hidden_count:row.hidden_count,hidden_clip_seconds:row.hidden_clip_seconds,window_unfocused:row.window_unfocused,
    playback_rates:row.playback_rates,playback_rate_changed:row.playback_rate_changed,muted_at_start:row.muted_at_start,
    volume_at_start:row.volume_at_start,sound_changed:row.sound_changed,retry_count:row.retry_count,earlier_errors:row.earlier_errors},
  {hidden_ms:250,hidden_count:1,hidden_clip_seconds:.25,window_unfocused:true,playback_rates:[1,2],playback_rate_changed:true,muted_at_start:false,
    volume_at_start:.5,sound_changed:true,retry_count:1,earlier_errors:['media_error_2']});
  assert.equal(row.media_error,'media_error_3');assert.equal(row.played_through,true);
  assert.deepEqual([row.window_width_at_start,row.window_height_at_start,row.smallest_window_width,row.smallest_window_height,
    row.pixel_ratio_at_start,row.pixel_ratio_changed],[1280,800,1000,520,2,true],'size is followed while the questions are open');
});

test('a video that is never played claims nothing about how it was watched', () => {
  const clip=openVideo();
  clip.video.error={code:4};clip.fire('error');clip.click('.skip');
  const [row]=clip.results;
  for(const field of ['hidden_ms','hidden_count','hidden_clip_seconds','window_unfocused','playback_rates','playback_rate_changed','muted_at_start','volume_at_start','sound_changed',
    'window_width_at_start','window_height_at_start','smallest_window_width','smallest_window_height','pixel_ratio_at_start','pixel_ratio_changed'])
    assert.equal(row[field],null,field);
  assert.equal(row.retry_count,0);assert.deepEqual(row.earlier_errors,[]);
});
