'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const study = require('../event_boundary_pilot/study.js');

const dir = path.join(__dirname, '..', 'event_boundary_pilot');
const manifest = JSON.parse(fs.readFileSync(path.join(dir, 'fixture', 'manifest.json')));
const bundle = JSON.parse(fs.readFileSync(path.join(dir, 'fixture', 'lists.json')));
const config = JSON.parse(fs.readFileSync(path.join(dir, 'config.json')))[0];
const clone = value => structuredClone(value);
const manifestURL = 'https://media.example/study/manifest.json';

function runtime({search = '', efVars, studyBase} = {}) {
  const added = {}, written = [];
  const data = {addProperties: p => Object.assign(added, p), write: d => written.push(d),
    addDataToLastTrial: d => Object.assign(written[written.length - 1], d),
    get: () => ({filter: ({trial_id}) => ({last: () => ({values: () => trial_id === 'boundary_judgement' ? [added.lastTrial] : []})})})};
  const context = vm.createContext({URL, URLSearchParams, Map, Set, fetch, structuredClone,
    jsPsychModule: {ParameterType: {FUNCTION: 'function', STRING: 'string', FLOAT: 'float', BOOL: 'bool'}},
    document: {currentScript: {src: 'https://deploy.example/exp/stimuli.js'}},
    window: {location: {search}, innerWidth: 1280, innerHeight: 800, matchMedia: () => ({matches: true}), efVars,
      eventBoundaryPilotStudyBase: studyBase},
    jsPsych: {data}, jsPsychInstructions: 'instructions', jsPsychHtmlButtonResponse: 'buttons', jsPsychCallFunction: 'call'});
  for (const file of config.run.filter(f => f.endsWith('.js') && !f.startsWith('static/'))) {
    vm.runInContext(fs.readFileSync(path.join(dir, file), 'utf8'), context, {filename: file});
  }
  return {context, added, written};
}

function timeline(options = {}) {
  const {context, added, written} = runtime(options);
  const nodes = Array.from(context.eventBoundaryPilotTimeline(manifest, bundle,
    new URLSearchParams(options.search || ''), manifestURL));
  return {context, added, written, nodes, flat: nodes.flatMap(n => n.timeline || [n])};
}

test('the deploy config loads every experiment file in order, and the default study is the hosted build', () => {
  assert.equal(config.exp_id, 'event_boundary_pilot');
  assert.equal(config.time, 13);
  for (const file of config.run.filter(f => !f.startsWith('static/'))) assert.ok(fs.existsSync(path.join(dir, file)), file);
  assert.ok(config.run.indexOf('consent.js') < config.run.indexOf('experiment.js'));
  const {context} = runtime();
  assert.equal(context.eventBoundaryPilotSettings.study_base,
    'https://storage.googleapis.com/dbp-survey-media-b50153f8/event_boundary_pilot/b5a2191546280d05/');
  assert.equal(runtime({studyBase: '/study/'}).context.eventBoundaryPilotSettings.study_base, '/study/');
  assert.equal(typeof context.event_boundary_pilot_init, 'function');
  context.event_boundary_pilot_init();
  assert.equal(context.event_boundary_pilot_experiment.length, 1);
});

test('manifest and lists are validated before anything is shown', () => {
  assert.equal(study.validateManifest(manifest, manifestURL), manifest);
  assert.equal(study.validateLists(manifest, bundle), bundle);
  for (const mutate of [m => { m.format_version = 2; }, m => { delete m.build_id; },
    m => { m.trials[1].trial_id = m.trials[0].trial_id; }, m => { delete m.trials[0].video_url; },
    m => { m.practice = m.practice.slice(0, 1); },
    m => { m.attention_checks = []; }, m => { delete m.practice[0].feedback; },
    m => { m.examples[0].expected_response = 'maybe'; },
    m => { m.trials[0].video_url = 'https://u:p@example.org/a.mp4'; },
    m => { m.trials[0].video_url = 'clip.mp4?token=x'; }, m => { m.base_url = 'file:///tmp/'; }]) {
    const m = clone(manifest); mutate(m);
    assert.throws(() => study.validateManifest(m, manifestURL));
  }
  for (const mutate of [b => { b.study_id = 'stale'; }, b => { b.lists[0].trial_ids.push('missing'); },
    b => { b.lists[0].trial_ids.push(b.lists[0].trial_ids[0]); }, b => { b.lists[1].list_id = b.lists[0].list_id; },
    b => { b.lists[0].trial_ids.push(manifest.practice[0].trial_id); }]) {
    const b = clone(bundle); mutate(b);
    assert.throws(() => study.validateLists(manifest, b));
  }
});

test('the fixture judges each trial twice, with every attention check in each list, and serves no answer key', () => {
  const counts = {};
  for (const trial of manifest.trials) assert.deepEqual(Object.keys(trial).sort(), ['trial_id', 'video_url']);
  for (const list of bundle.lists) {
    for (const check of manifest.attention_checks) assert.ok(list.trial_ids.includes(check.trial_id));
    for (const id of list.trial_ids) counts[id] = (counts[id] || 0) + 1;
  }
  for (const trial of manifest.trials) assert.equal(counts[trial.trial_id], bundle.judges_per_trial);
});

test('group_index picks the list in turn, then the Prolific ID hash, then a random preview list', () => {
  for (const [value, index] of [[0, 0], [3, 1], ['4', 0]]) {
    const a = study.assignList(bundle, {groupIndex: value});
    assert.equal(a.list, bundle.lists[index]); assert.equal(a.mode, 'deploy_group_index');
  }
  for (const bad of [-1, 1.5, 'x', '', null, undefined]) {
    const a = study.assignList(bundle, {groupIndex: bad, pid: 'person'});
    assert.equal(a.mode, 'participant_hash'); assert.equal(a.list, bundle.lists[study.hash('person') % 2]);
  }
  assert.equal(study.assignList(bundle, {rng: () => 0.99}).list, bundle.lists[1]);
  const {added} = timeline({search: '?PROLIFIC_PID=pp&STUDY_ID=s&SESSION_ID=x', efVars: {group_index: 5}});
  assert.equal(added.list_id, bundle.lists[1].list_id);
  assert.equal(added.assignment_mode, 'deploy_group_index');
  assert.equal(added.PROLIFIC_PID, 'pp'); assert.equal(added.STUDY_ID, 's');
  assert.equal(added.list_length, bundle.lists[1].trial_ids.length);
  assert.equal(added.build_id, manifest.build_id, 'every row names the build its clip IDs belong to');
  assert.ok(!('allow_replay' in added), 'each clip plays once; there is no replay setting');
});

test('instructions define an event boundary, describe camera views neutrally, and show the two examples before practice', () => {
  const {flat} = timeline();
  assert.equal(flat[0].data.trial_id, 'consent');
  const pages = flat.find(n => n.type === 'instructions').pages.join(' ');
  assert.match(pages, /one natural and meaningful unit of activity ends and another begins/);
  assert.match(pages, /There are no right or wrong answers\. Use your own judgment/);
  assert.doesNotMatch(pages, /Apart from the practice/, 'practice is not presented as having right answers');
  assert.match(pages, /A change of camera view can happen within the same activity or at the start of a new one/);
  assert.doesNotMatch(pages, /not automatically/);
  assert.match(pages, /Allow about 13 minutes/);
  assert.match(pages, /Steps are timed; if the study is left idle, it ends and cannot be completed/);
  const examples = flat.filter(n => n.data && n.data.trial_id === 'example');
  assert.equal(examples.length, manifest.examples.length);
  manifest.examples.forEach((clip, i) => {
    assert.ok(examples[i].stimulus.includes('https://media.example/study/' + clip.video_url), 'media from the study address');
    assert.ok(examples[i].stimulus.includes(clip.caption.slice(0, 30)));
  });
  const how = flat.find(n => n.data && n.data.trial_id === 'how_to_answer').stimulus;
  assert.match(how, /<kbd>F<\/kbd>.*Event boundary.*<kbd>J<\/kbd>.*No event boundary/s);
  const order = flat.map(n => n.data && (n.data.trial_id === 'boundary_judgement' ? n.data.trial_role : n.data.trial_id)).filter(Boolean);
  assert.ok(order.indexOf('how_to_answer') < order.indexOf('practice'));
  assert.ok(order.lastIndexOf('example') < order.indexOf('how_to_answer'));
});

test('practice has feedback after each clip; the main list follows with a halfway break and a save after each clip but the last', () => {
  const {nodes, flat, added} = timeline({efVars: {group_index: 0}});
  const clips = flat.filter(n => n.data && n.data.trial_id === 'boundary_judgement');
  const practice = clips.filter(n => n.data.trial_role === 'practice');
  assert.deepEqual(practice.map(n => n.data.clip_id), manifest.practice.map(p => p.trial_id));
  assert.ok(practice.every(n => n.progress === null && n.heading.startsWith('Practice ')));
  const main = clips.filter(n => n.data.exp_stage === 'main');
  assert.deepEqual(main.map(n => n.data.clip_id), bundle.lists[0].trial_ids);
  assert.deepEqual(main.map(n => n.data.list_position), main.map((_, i) => i + 1));
  assert.ok(main.every(n => /^Clip \d+ of \d+$/.test(n.heading)));
  const feedback = nodes.filter(n => n.timeline && n.timeline[0].data && n.timeline[0].data.trial_id === 'practice_feedback');
  assert.equal(feedback.length, manifest.practice.length);
  const breakIndex = flat.findIndex(n => n.data && n.data.trial_id === 'break');
  const firstMain = flat.indexOf(main[0]);
  assert.equal(flat.slice(firstMain, breakIndex).filter(n => main.includes(n)).length, Math.floor(main.length / 2));
  const saves = nodes.filter(n => n.data && n.data.trial_id === 'save');
  assert.equal(saves.length, practice.length + main.length, 'a save after consent and after every clip but the last');
  assert.equal(nodes[1], saves[0], 'the first save directly follows consent');
  for (const clip of clips) {
    const at = nodes.indexOf(clip);
    assert.ok(nodes[at + 1].conditional_function, 'a third timed-out clip ends the session before the save');
    if (clip === clips[clips.length - 1]) continue;
    assert.ok(saves.includes(nodes[at + 2]), 'practice clips are saved before their feedback');
  }
  const trial = main.find(n => n.data.trial_role === 'main');
  const source = manifest.trials.find(t => t.trial_id === trial.data.clip_id);
  assert.equal(trial.video_url, 'https://media.example/study/' + source.video_url);
  const checks = main.filter(n => n.data.trial_role === 'attention_check');
  assert.equal(checks.length, manifest.attention_checks.length);
  assert.ok(checks.every(n => n.data.expected_response && !('source' in n.data)), 'attention checks are recorded apart');
  assert.equal(flat[flat.length - 1].data.trial_id, 'end');
  assert.equal(flat[flat.length - 1].type, 'call', 'the study ends by itself, with no last button');
  assert.deepEqual(nodes.slice(nodes.indexOf(main[main.length - 1]) + 2), [nodes[nodes.length - 1]],
    'only the end follows the last clip, so no progress save can overtake the final one');
  assert.equal(added.study_id, manifest.study_id);
});

test('practice and check answers are compared with the intended answer for description; three timed-out clips end the session', () => {
  const {nodes, flat, added} = timeline({efVars: {group_index: 0}});
  const clips = flat.filter(n => n.data && n.data.trial_id === 'boundary_judgement');
  const practice = clips[0], expected = practice.data.expected_response;
  const right = {...practice.data, response: expected, timed_out: false};
  practice.on_finish(right); assert.equal(right.matches_expected, true); assert.ok(!('correct' in right));
  const wrong = {...practice.data, response: expected === 'boundary' ? 'no_boundary' : 'boundary', timed_out: false};
  practice.on_finish(wrong); assert.equal(wrong.matches_expected, false);
  const main = clips.find(n => n.data.trial_role === 'main');
  const answered = {...main.data, response: 'boundary', timed_out: false};
  main.on_finish(answered); assert.equal(answered.matches_expected, undefined, 'main trials have no intended answer');
  const gate = nodes.find(n => n.conditional_function && n.timeline[0].end);
  assert.equal(gate.conditional_function(), false);
  for (let i = 0; i < 3; i++) {
    const idle = {...main.data, response: null, timed_out: true, timeout_step: 'response'};
    main.on_finish(idle);
    assert.equal(idle.matches_expected, undefined);
    assert.equal(idle.timed_out_clip_count, i + 1);
  }
  assert.equal(gate.conditional_function(), true);
  assert.equal(added.early_end_reason, 'clip_timeout_limit');
  const end = flat[flat.length - 1], row = {};
  end.on_finish(row);
  assert.deepEqual({...row}, {practice_total: 2, practice_matching_count: 1, attention_total: 0, attention_matching_count: 0});
});

test('practice feedback shows both answers and our reason without grading, including timeouts and failed playback', () => {
  const {nodes, added, context} = timeline();
  const screens = nodes.filter(n => n.timeline && n.timeline[0].data && n.timeline[0].data.trial_id === 'practice_feedback');
  const clip = manifest.practice[0], page = screens[0].timeline[0];
  const label = {boundary: 'Event boundary', no_boundary: 'No event boundary'};
  const other = clip.expected_response === 'boundary' ? 'no_boundary' : 'boundary';
  const verdicts = /correct|wrong|not quite|right answer|✓|✗/i;
  added.lastTrial = {response: clip.expected_response, matches_expected: true, media_error: null};
  assert.ok(page.stimulus().includes('You answered: <strong>' + label[clip.expected_response] + '</strong>'));
  assert.ok(page.stimulus().includes('Our answer: <strong>' + label[clip.expected_response] + '</strong>'));
  assert.ok(page.stimulus().includes(context.eventBoundaryPilot.escape(clip.feedback)));
  assert.doesNotMatch(page.stimulus(), verdicts);
  added.lastTrial = {response: other, matches_expected: false, media_error: null};
  assert.ok(page.stimulus().includes('You answered: <strong>' + label[other] + '</strong>'));
  assert.doesNotMatch(page.stimulus(), verdicts);
  added.lastTrial = {response: null, matches_expected: null, media_error: null};
  assert.match(page.stimulus(), /No answer was recorded in time/);
  added.lastTrial = {response: null, media_error: 'media_error_4'};
  assert.match(page.stimulus(), /could not play/);
});

test('every clip plays muted, and captions and feedback describe the clip without a camera-cut rule', () => {
  const {flat, context} = timeline();
  for (const example of flat.filter(n => n.data && n.data.trial_id === 'example')) assert.match(example.stimulus, /<video[^>]* muted/);
  const elements = {};
  const display = {innerHTML: '', querySelectorAll: () => [],
    querySelector: s => elements[s] || (elements[s] = {style: {}, dataset: {}, addEventListener() {}, pause() {}, load() {}})};
  context.document.addEventListener = context.document.removeEventListener = () => {};
  context.performance = {now: () => 0};
  new context.jsPsychBoundaryJudgement({finishTrial() {}}).trial(display,
    {video_url: manifest.trials[0].video_url, source: null, heading: 'Clip', progress: null});
  const tag = display.innerHTML.match(/<video\b([^>]*)>/);
  assert.ok(tag, 'the trial renders a video element');
  const attributes = tag[1].trim().split(/\s+/).map(a => a.split('=')[0]);
  assert.ok(attributes.includes('muted') || elements.video.muted === true, 'the trial video is muted');
  assert.equal(elements.video.src, manifest.trials[0].video_url);
  for (const clip of manifest.examples.concat(manifest.practice)) {
    assert.doesNotMatch(clip.caption || clip.feedback, /camera|cut alone|not an event boundary/i);
  }
});

test('the large frame fits the window', () => {
  const {context} = runtime();
  const width = context.eventBoundaryPilot.frameWidth;
  assert.equal(width(1000, 520), 512);
  assert.equal(width(1920, 1080), 1280);
  assert.equal(width(1366, 640), 720);
  assert.equal(width(1000, 300), 480, 'never below 480 px');
  assert.ok([[1000, 520], [1366, 640], [1920, 1080]].every(([w, h]) => width(w, h) <= w - 64 && width(w, h) * 9 / 16 <= h - 230 || width(w, h) === 480));
});

test('the configured completion bonus is promised in the instructions', () => {
  const {context, added} = runtime();
  assert.equal(context.eventBoundaryPilotSettings.completion_bonus_usd, 0.8);
  context.eventBoundaryPilotSettings.completion_bonus_usd = 1.25;
  added.lastTrial = {response: 'boundary', matches_expected: true, media_error: null};
  const flat = Array.from(context.eventBoundaryPilotTimeline(manifest, bundle, new URLSearchParams(''), manifestURL))
    .flatMap(n => n.timeline || [n]);
  const screens = flat.slice(1).flatMap(n => [...(n.pages || []),
    typeof n.stimulus === 'function' ? n.stimulus() : n.stimulus || '']);
  const promise = 'you will receive a bonus of $1.25 for completing all clips';
  const instructions = flat.find(n => n.type === 'instructions').pages;
  assert.ok(instructions[0].includes(promise));
  assert.deepEqual(screens.filter(text => /\$|bonus|\bpa(y|id)\b|reward/i.test(text)), [instructions[0]]);
});

test('consent comes first and renders the protocol 79011 text word for word', () => {
  const {context} = runtime();
  const raw = context.eventBoundaryPilotConsentText;
  const original = fs.readFileSync(path.join(__dirname, '..', 'video_rating_pilot', 'consent.js'), 'utf8');
  assert.ok(original.includes(raw.trim()), 'identical to the video_rating_pilot protocol text');
  const html = context.eventBoundaryConsentHTML(raw);
  const text = html.replace(/<br>/g, '\n').replace(/<\/p><p>/g, '\n\n').replace(/<[^>]+>/g, '')
    .replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'");
  const words = t => t.split(/\s+/).filter(Boolean);
  assert.deepEqual(words(text), words(raw));
});

// Opens the timeline's own consent node on a display just large enough for that
// page. at(seconds) moves the clock to that long after the page opened.
function openConsent() {
  const {context, added, written, nodes} = timeline();
  const ticks = new Set(), calls = {synced: 0, finished: []};
  let now = 0, html = '', elements = {};
  const element = () => ({dataset: {}, setAttribute() {}, addEventListener() {}, appendChild(child) {this.child = child;}});
  const display = {
    get innerHTML() {return html;},
    set innerHTML(value) {html = value; elements = {};},
    querySelector(selector) {
      const [, attribute, name] = /^(?:\.|input\[(name)=")([\w-]+)/.exec(selector);
      const present = new RegExp(`${attribute || 'class'}="(?:[^"]* )?${name}[" ]`).test(html);
      return present ? elements[selector] || (elements[selector] = element()) : null;
    }
  };
  Object.assign(context, {Date: class extends Date {static now() {return now;}}, performance: {now: () => now},
    setInterval: tick => {ticks.add(tick); return tick;}, clearInterval: tick => ticks.delete(tick),
    MutationObserver: class {observe() {} disconnect() {}}});
  context.document.createElement = element;
  context.window.dataSync = () => calls.synced++;
  const node = nodes[0];
  Object.assign(context.jsPsych, {getDisplayElement: () => display,
    finishTrial: data => {calls.finished.push(data); node.on_finish(data);}});
  new node.type(context.jsPsych).trial(display);
  node.on_load();
  return {display, added, written, calls, warning: display.querySelector('.event-boundary').child,
    at(seconds) {now = seconds * 1000; for (const tick of [...ticks]) tick();}};
}

test('an idle consent page warns in its last 30 seconds and ends at ten minutes, recording and syncing nothing', () => {
  const {display, added, written, calls, warning, at} = openConsent();
  const page = display.innerHTML, before = {...added};
  at(569); assert.equal(warning.hidden, true);
  at(571); assert.equal(warning.hidden, false); assert.match(warning.textContent, /^29 s left/);
  at(599.9); assert.equal(display.innerHTML, page, 'still open just before 600 s');
  at(600); assert.match(display.innerHTML, /Study ended for inactivity/);
  assert.doesNotMatch(display.innerHTML, /<button/, 'no way on to the study');
  at(1300);
  assert.deepEqual(calls, {synced: 0, finished: []});
  assert.deepEqual(written, []);
  assert.deepEqual(added, before);
});

test('a reader who agrees just before ten minutes starts the study and is not timed out afterwards', () => {
  const {display, added, calls, at} = openConsent();
  at(599);
  for (const name of ['age', 'agree']) {
    const box = display.querySelector(`input[name="${name}"]`);
    box.checked = true; box.onchange();
  }
  display.querySelector('.consent-accept').onclick();
  assert.equal(calls.finished.length, 1);
  assert.equal(calls.finished[0].consent_given, true);
  assert.equal(added.consent_given, true);
  at(1300); assert.doesNotMatch(display.innerHTML, /inactivity/);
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
const steady = {window_width_at_start: 1280, window_height_at_start: 800, smallest_window_width: 1280, smallest_window_height: 800,
  pixel_ratio_at_start: 2, pixel_ratio_changed: false};
const unknownSize = Object.fromEntries(Object.keys(steady).map(field => [field, null]));

test('the viewing record counts hidden time, lost focus and speed only while the clip plays', () => {
  const {context} = runtime(), page = watching(context);
  const viewing = context.eventBoundaryViewing(page.video);
  page.hide(true); page.at(500); page.hide(false); page.blur(); page.speed(2); page.speed(1);
  assert.deepEqual(plain(viewing.data()), {hidden_ms: null, hidden_count: null, hidden_clip_seconds: null, window_unfocused: null,
    playback_rates: null, playback_rate_changed: null, ...unknownSize, retry_count: 0, earlier_errors: []}, 'nothing is claimed before play');
  page.at(1000); viewing.start();
  const quiet = {hidden_ms: 0, hidden_count: 0, hidden_clip_seconds: 0, window_unfocused: false, playback_rates: [1], playback_rate_changed: false,
    ...steady, retry_count: 0, earlier_errors: []};
  assert.deepEqual(plain(viewing.data()), quiet);
  page.at(1200); page.video.currentTime = 0.2; page.hide(true); page.at(1900.4); page.hide(false); // paused by the browser
  page.speed(1.5); page.speed(1); page.blur();
  page.at(2500); page.video.currentTime = 1; page.hide(true); viewing.start(); page.at(2800); page.video.currentTime = 1.3; viewing.stop();
  page.at(9000); page.hide(false); page.speed(3);
  assert.deepEqual(plain(viewing.data()), {...quiet, hidden_ms: 1000, hidden_count: 2, hidden_clip_seconds: 0.3, window_unfocused: true,
    playback_rates: [1, 1.5, 1], playback_rate_changed: true}, 'after the clip nothing more is counted');
});

test('a clip that starts in a hidden, unfocused or sped-up page says so', () => {
  const {context} = runtime(), page = watching(context);
  Object.assign(context.document, {hidden: true, focused: false}); page.video.playbackRate = 2;
  const viewing = context.eventBoundaryViewing(page.video);
  viewing.start(); page.at(3000); page.video.currentTime = 3; viewing.stop();
  assert.deepEqual(plain(viewing.data()), {hidden_ms: 3000, hidden_count: 1, hidden_clip_seconds: 3, window_unfocused: true,
    playback_rates: [2], playback_rate_changed: true, ...steady, retry_count: 0, earlier_errors: []});
});

test('the window size is followed from the start of the clip until its row is finished', () => {
  const {context} = runtime(), page = watching(context), viewing = context.eventBoundaryViewing(page.video);
  const size = () => Object.fromEntries(Object.keys(steady).map(field => [field, plain(viewing.data())[field]]));
  page.resize(700, 500); assert.deepEqual(size(), unknownSize, 'nothing is claimed before play');
  page.resize(1280, 800); viewing.start(); assert.deepEqual(size(), steady);
  page.resize(900, 850); page.resize(1400, 600); viewing.stop();
  assert.deepEqual(size(), {...steady, smallest_window_width: 900, smallest_window_height: 600}, 'each side has its own minimum');
  page.resize(640, 400, 4); page.resize(1280, 800); viewing.start(); viewing.end();
  const last = {...steady, smallest_window_width: 640, smallest_window_height: 400, pixel_ratio_changed: true};
  assert.deepEqual(size(), last, 'answering and retries count, and a zoom that was undone stays recorded');
  page.resize(300, 300, 1); assert.deepEqual(size(), last, 'the next screen does not');
});

function openClip() {
  const {context} = runtime(), page = watching(context), elements = {'video': page.video}, results = [];
  const display = {innerHTML: '', querySelectorAll: () => [],
    querySelector: s => elements[s] || (elements[s] = {style: {}, dataset: {}})};
  new context.jsPsychBoundaryJudgement({finishTrial: data => results.push(plain(data))}).trial(display,
    {video_url: 'clip.mp4', source: null, heading: 'Clip', progress: null});
  const key = () => context.document.dispatchEvent(Object.assign(new Event('keydown', {cancelable: true}), {code: 'KeyF'}));
  return {...page, results, key, click: s => elements[s].onclick()};
}

test('a retried clip keeps its earlier errors beside a clean media_error, with every existing column intact', () => {
  const clip = openClip();
  clip.video.error = {code: 2}; clip.fire('error'); clip.click('.retry');
  clip.video.error = null; clip.fire('canplay'); clip.fire('playing');
  clip.at(100); clip.hide(true); clip.video.currentTime = 0.25; clip.at(400); clip.hide(false);
  clip.fire('ended'); clip.resize(1000, 520, 2.5); clip.at(900); clip.hide(true); clip.key();
  assert.deepEqual(clip.results, [{response: 'boundary', response_method: 'key', rt: 500, timed_out: false, timeout_step: null,
    played_fully: true, media_error: null, playback_start_delay_ms: 0, stall_ms: 0, clip_seconds: 3, trial_duration_ms: 900,
    hidden_ms: 300, hidden_count: 1, hidden_clip_seconds: 0.25, window_unfocused: false, playback_rates: [1], playback_rate_changed: false,
    ...steady, smallest_window_width: 1000, smallest_window_height: 520, pixel_ratio_changed: true, retry_count: 1, earlier_errors: ['media_error_2']}]);
});

test('a clip skipped after a failed retry keeps both errors and claims nothing about play', () => {
  const clip = openClip();
  clip.video.error = {code: 2}; clip.fire('error'); clip.click('.retry');
  clip.video.error = {code: 4}; clip.fire('error'); clip.click('.skip');
  const [row] = clip.results;
  assert.deepEqual([row.media_error, row.earlier_errors, row.retry_count, row.hidden_ms, row.playback_rates],
    ['media_error_4', ['media_error_2'], 1, null, null]);
});

test('each worked example records whether it failed and whether it played to its end', () => {
  for (const [name, expected] of [['ended', {played_fully: true, media_error: null}],
    ['error', {played_fully: false, media_error: 'media_error_4'}], [null, {played_fully: false, media_error: null}]]) {
    const {context, flat} = timeline(), page = watching(context), elements = {video: page.video};
    context.MutationObserver = class {observe() {} disconnect() {}};
    context.jsPsych.getDisplayElement = () => ({querySelector: s => s === '.event-boundary' || s === '.consent-decline' ? null :
      elements[s] || (elements[s] = {})});
    const example = flat.find(n => n.data && n.data.trial_id === 'example'), row = {};
    page.video.error = {code: 4};
    example.on_load();
    if (name) page.fire(name);
    example.on_finish(row);
    assert.deepEqual(plain(row), expected);
  }
});
