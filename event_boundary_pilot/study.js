/* Study manifest and list contract, shared by the browser and the Node tests.
   The manifest and lists come from the study address, not this repository. */
(function (root) {
  'use strict';
  var responses = ['boundary', 'no_boundary'];
  // pixel_cut and foil make the pilot; semantic_peak and visual_peak come from the optional second proposal file.
  var sources = ['pixel_cut', 'semantic_peak', 'visual_peak', 'foil'];
  // Fields copied from each main trial into the participant's data.
  var trialFields = ['trial_id', 'source', 'block', 'video', 'candidate_frame', 'candidate_time',
    'context_seconds', 'clip_start', 'clip_end', 'fps', 'video_duration', 'video_has_cuts', 'video_cut_count',
    'cut_index', 'time_since_previous_cut', 'time_to_next_cut', 'segment_before', 'segment_after',
    'nearest_cut_distance', 'cuts_in_window', 'proposal_id', 'proposal_score'];
  function hash(value) {
    var h = 2166136261;
    for (var i = 0; i < value.length; i++) h = Math.imul(h ^ value.charCodeAt(i), 16777619);
    return h >>> 0;
  }
  function mediaURL(path, base) {
    var url = new URL(path, base);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) {
      throw new Error('Use public HTTP(S) addresses without credentials, query strings or fragments.');
    }
    return url.href;
  }
  function text(value) { return typeof value === 'string' && value.trim() !== ''; }
  function checkClip(clip, label, base, ids) {
    if (!clip || !text(clip.trial_id)) throw new Error(label + ' is missing trial_id');
    if (ids.has(clip.trial_id)) throw new Error('Duplicate trial_id ' + clip.trial_id);
    ids.add(clip.trial_id);
    if (!text(clip.video_url)) throw new Error(clip.trial_id + ' is missing video_url');
    mediaURL(clip.video_url, base);
  }
  function validateManifest(manifest, manifestURL) {
    if (!manifest || manifest.format_version !== 1 || !text(manifest.study_id) || !text(manifest.base_url)) {
      throw new Error('Not an event boundary study manifest (format_version 1).');
    }
    var base = mediaURL(manifest.base_url, manifestURL), ids = new Set();
    if (!(manifest.context_seconds > 0)) throw new Error('Invalid context_seconds.');
    ['examples', 'practice', 'attention_checks', 'trials'].forEach(function (key) {
      if (!Array.isArray(manifest[key])) throw new Error('Manifest is missing ' + key);
    });
    if (manifest.practice.length < 2 || !manifest.attention_checks.length || !manifest.trials.length) {
      throw new Error('Manifest needs practice clips, attention checks and trials.');
    }
    manifest.examples.forEach(function (clip) {
      checkClip(clip, 'Example', base, ids);
      if (responses.indexOf(clip.expected_response) < 0 || !text(clip.caption)) throw new Error(clip.trial_id + ' needs expected_response and caption');
    });
    manifest.practice.forEach(function (clip) {
      checkClip(clip, 'Practice clip', base, ids);
      if (responses.indexOf(clip.expected_response) < 0 || !text(clip.feedback)) throw new Error(clip.trial_id + ' needs expected_response and feedback');
    });
    manifest.attention_checks.forEach(function (clip) {
      checkClip(clip, 'Attention check', base, ids);
      if (responses.indexOf(clip.expected_response) < 0) throw new Error(clip.trial_id + ' needs expected_response');
    });
    manifest.trials.forEach(function (trial) {
      checkClip(trial, 'Trial', base, ids);
      if (sources.indexOf(trial.source) < 0) throw new Error(trial.trial_id + ' has unknown source ' + trial.source);
      if (!text(trial.block) || !text(trial.video) || !Number.isFinite(trial.candidate_time) ||
        !Number.isInteger(trial.candidate_frame) || !(trial.context_seconds > 0)) {
        throw new Error(trial.trial_id + ' is missing block, video, candidate time, frame or context');
      }
    });
    return manifest;
  }
  /* Lists name main trials and attention checks; practice and examples are shared by all. */
  function validateLists(manifest, bundle) {
    if (!bundle || bundle.study_id !== manifest.study_id || !Array.isArray(bundle.lists) || !bundle.lists.length) {
      throw new Error('Lists do not match the study manifest.');
    }
    var allowed = new Set(manifest.trials.concat(manifest.attention_checks).map(function (t) { return t.trial_id; }));
    var listIds = new Set();
    bundle.lists.forEach(function (list) {
      if (!text(list.list_id) || listIds.has(list.list_id)) throw new Error('Duplicate or missing list_id.');
      listIds.add(list.list_id);
      if (!Array.isArray(list.trial_ids) || !list.trial_ids.length) throw new Error(list.list_id + ' is empty.');
      var seen = new Set();
      list.trial_ids.forEach(function (id) {
        if (!allowed.has(id) || seen.has(id)) throw new Error(list.list_id + ' has an unknown or repeated trial: ' + id);
        seen.add(id);
      });
    });
    return bundle;
  }
  function groupIndex(value) {
    if (typeof value === 'string' && /^\d+$/.test(value.trim())) value = Number(value);
    return Number.isInteger(value) && value >= 0 ? value : null;
  }
  /* Same rule as video_rating_pilot: the host's group_index picks the list in
     turn; otherwise a hash of the Prolific ID; otherwise a random preview list. */
  function assignList(bundle, options) {
    options = options || {};
    var index = groupIndex(options.groupIndex), n = bundle.lists.length;
    if (index !== null) return {list: bundle.lists[index % n], mode: 'deploy_group_index', group_index: index};
    if (options.pid) return {list: bundle.lists[hash(options.pid) % n], mode: 'participant_hash', group_index: null};
    return {list: bundle.lists[Math.floor((options.rng || Math.random)() * n)], mode: 'preview_random', group_index: null};
  }
  function trialData(trial) {
    var data = {};
    trialFields.forEach(function (key) { data[key] = trial[key] === undefined ? null : trial[key]; });
    return data;
  }
  var api = {responses: responses, sources: sources, trialFields: trialFields, hash: hash, mediaURL: mediaURL,
    validateManifest: validateManifest, validateLists: validateLists, assignList: assignList, trialData: trialData};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.eventBoundaryStudy = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
