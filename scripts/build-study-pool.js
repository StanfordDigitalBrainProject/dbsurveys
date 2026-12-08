#!/usr/bin/env node
'use strict';
/* Builds the prediction-free study manifest from the classification pipeline's
   CSV, extra website-flagged clips and the practice definitions. Labels go only
   to the private outputs (--groups, --key), never to the manifest. */
const fs = require('node:fs');
const poolAPI = require('../video_rating_pilot/pool.js');

const PIPELINE_LABELS = ['caption_present', 'watermark_present', 'other_added_text_present', 'added_text_present',
  'added_logo_present', 'any_added_overlay_present', 'scene_text_present', 'scene_logo_present'];
const WEBSITE_FIELDS = ['on_screen_text_present', 'added_text_or_watermark_present'];

/* Minimal RFC 4180 reader: quoted fields may contain commas, quotes and newlines. */
function parseCSV(text) {
  const rows = [];
  let row = [], field = '', quoted = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"' && text[i + 1] === '"') { field += '"'; i++; }
      else if (ch === '"') quoted = false;
      else field += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === ',') { row.push(field); field = ''; }
    else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && text[i + 1] === '\n') i++;
      row.push(field); rows.push(row); row = []; field = '';
    } else field += ch;
  }
  if (field || row.length) { row.push(field); rows.push(row); }
  const [header, ...body] = rows.filter(r => r.length > 1 || r[0]);
  return body.map(r => Object.fromEntries(header.map((h, i) => [h, r[i]])));
}
const csvCell = value => /[",\n]/.test(String(value)) ? '"' + String(value).replace(/"/g, '""') + '"' : String(value);
const toCSV = (columns, rows) => [columns.join(','), ...rows.map(r => columns.map(c => csvCell(r[c] ?? '')).join(','))].join('\n') + '\n';
const flag = value => {
  if (value === 'true') return true;
  if (value === 'false') return false;
  throw new Error('Expected true or false, got ' + JSON.stringify(value));
};

/* A: captions; B: logo, watermark or other added text without captions; C: nothing added. */
function pipelineGroup(row) {
  const has = key => flag(row[key]);
  if (has('caption_present')) return 'A';
  if (has('watermark_present') || has('added_logo_present') || has('other_added_text_present')) return 'B';
  if (!has('any_added_overlay_present')) return 'C';
  throw new Error('Clip flags an overlay without a category: ' + row.clip_id);
}

function buildStudyPool({pipeline, extra, website, practice, poolId, baseURL}) {
  const complete = pipeline.filter(r => r.processing_status === 'complete');
  const web = new Map(website.map(r => [r.clip_id, r]));
  const practiceIds = practice.practice.map(p => p.clip_id);
  const byId = new Map(complete.map(r => [r.clip_id, r]));
  for (const id of practiceIds) if (!byId.has(id)) throw new Error('Practice clip is not a complete pipeline clip: ' + id);
  const sources = new Set(pipeline.map(r => r.source_id));
  const clips = [], key = [], groups = [];
  const served = r => ({clip_id: r.clip_id, source_id: r.source_id, channel_id: r.channel_id,
    duration: Number(r.duration), video_url: 'clips/' + r.clip_id + '.mp4'});
  const websiteFields = id => {
    const w = web.get(id);
    if (!w) throw new Error('Missing website fields for ' + id);
    return Object.fromEntries(WEBSITE_FIELDS.map(f => ['website_' + f, flag(w[f])]));
  };
  for (const r of complete) {
    const isPractice = practiceIds.includes(r.clip_id);
    const group = isPractice ? 'practice' : pipelineGroup(r);
    const clip = served(r);
    if (isPractice) {
      const p = practice.practice.find(x => x.clip_id === r.clip_id);
      clip.expected_presence = p.expected_presence; clip.feedback = p.feedback;
    } else groups.push({clip_id: r.clip_id, group});
    clips.push(clip);
    key.push({clip_id: r.clip_id, group, source_id: r.source_id, channel_id: r.channel_id, video_url: clip.video_url,
      ...Object.fromEntries(PIPELINE_LABELS.map(l => [l, flag(r[l])])), pipeline_method: r.method, ...websiteFields(r.clip_id)});
  }
  for (const r of extra) {
    if (sources.has(r.source_id)) throw new Error('Extra clip shares a source with the pipeline pool: ' + r.clip_id);
    sources.add(r.source_id);
    const clip = served(r);
    clips.push(clip); groups.push({clip_id: r.clip_id, group: 'D'});
    key.push({clip_id: r.clip_id, group: 'D', source_id: r.source_id, channel_id: r.channel_id, video_url: clip.video_url,
      ...websiteFields(r.clip_id)});
  }
  clips.sort((a, b) => a.clip_id < b.clip_id ? -1 : 1);
  const manifest = {pool_id: poolId, base_url: baseURL, practice_status: practice.status, practice_ids: practiceIds,
    example_frames: practice.example_frames.map(({id, image_url, caption}) => ({id, image_url, caption})), clips};
  poolAPI.validatePool(manifest, 'https://manifest.example/pool.json');
  return {manifest, groups: groups.sort((a, b) => a.clip_id < b.clip_id ? -1 : 1), key};
}

if (require.main === module) {
  try {
    const args = process.argv.slice(2), opts = {};
    const names = {'--pipeline': 'pipeline', '--extra': 'extra', '--website': 'website', '--practice': 'practice',
      '--pool-id': 'poolId', '--base-url': 'baseURL', '--manifest': 'manifest', '--groups': 'groups', '--key': 'key'};
    for (let i = 0; i < args.length; i += 2) {
      if (!names[args[i]] || args[i + 1] === undefined) throw new Error('Unknown or incomplete option: ' + args[i]);
      opts[names[args[i]]] = args[i + 1];
    }
    const missing = Object.values(names).filter(n => !opts[n]);
    if (missing.length) throw new Error('Missing options: ' + missing.join(', '));
    const read = path => fs.readFileSync(path, 'utf8');
    const out = buildStudyPool({pipeline: parseCSV(read(opts.pipeline)), extra: parseCSV(read(opts.extra)),
      website: parseCSV(read(opts.website)), practice: JSON.parse(read(opts.practice)), poolId: opts.poolId, baseURL: opts.baseURL});
    fs.writeFileSync(opts.manifest, JSON.stringify(out.manifest, null, 2) + '\n');
    fs.writeFileSync(opts.groups, toCSV(['clip_id', 'group'], out.groups));
    fs.writeFileSync(opts.key, toCSV(['clip_id', 'group', 'source_id', 'channel_id', 'video_url', ...PIPELINE_LABELS,
      'pipeline_method', ...WEBSITE_FIELDS.map(f => 'website_' + f)], out.key));
  } catch (error) { console.error(error.message); process.exitCode = 1; }
}
module.exports = {buildStudyPool, parseCSV, pipelineGroup};
