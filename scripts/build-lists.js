#!/usr/bin/env node
'use strict';
const fs = require('node:fs');
const poolAPI = require('../video_rating_pilot/pool.js');

/* Builds fixed participant lists with a fixed number of clips per group.
   groups maps clip_id -> group name and stays private: the bundle records
   only clip IDs, so the served files never reveal which clip is in which group. */
function buildLists(pool, {seed = 'pilot-v1', listCount = 8, mainCount = 16, groups = null, groupCounts = null} = {}) {
  poolAPI.validatePool(pool, 'https://manifest.example/pool.json');
  const mains = poolAPI.mainClips(pool);
  if (!groups) {
    groups = new Map(mains.map(c => [c.clip_id, 'all']));
    groupCounts = {all: mainCount};
  }
  if (!groupCounts || !Object.keys(groupCounts).length) throw new Error('Provide per-group counts with the group file.');
  const counts = Object.entries(groupCounts);
  if (!Number.isInteger(listCount) || listCount < 1 || counts.some(([, n]) => !Number.isInteger(n) || n < 1)) {
    throw new Error('Counts must be positive integers.');
  }
  const mainIds = new Set(mains.map(c => c.clip_id));
  for (const id of groups.keys()) if (!mainIds.has(id)) throw new Error('Grouped clip is not a main clip: ' + id);
  const members = new Map(counts.map(([g]) => [g, []]));
  for (const clip of mains) {
    const g = groups.get(clip.clip_id);
    if (g === undefined) throw new Error('Main clip has no group: ' + clip.clip_id);
    if (!members.has(g)) throw new Error('Group has no count: ' + g);
    members.get(g).push(clip);
  }
  for (const [g, n] of counts) {
    if (new Set(members.get(g).map(c => c.source_id)).size < n) {
      throw new Error(`Not enough distinct sources in group ${g}; lower its count explicitly for a limited pool.`);
    }
  }
  const total = counts.reduce((sum, [, n]) => sum + n, 0);
  const rng = poolAPI.random(seed), uses = new Map();
  const count = (map, key) => map.get(key) || 0;
  const inc = (map, key) => map.set(key, count(map, key) + 1);
  // Interleave groups so earlier slots never exhaust a source another group needs.
  const slots = [];
  for (let round = 0; slots.length < total; round++) for (const [g, n] of counts) if (round < n) slots.push(g);
  const lists = [];
  for (let index = 0; index < listCount; index++) {
    const chosen = [], sources = new Set(), channels = new Map();
    for (const g of slots) {
      // Least-used clip within its group first, so each is used about equally
      // often; then spread channels within the list; seeded random ties.
      const candidates = members.get(g).filter(c => !sources.has(c.source_id)).map(c => ({c, tie: rng()}));
      if (!candidates.length) throw new Error(`Group ${g} ran out of distinct sources for list ${index + 1}.`);
      const score = c => [count(uses, c.clip_id), count(channels, c.channel_id)];
      candidates.sort((a, b) => {
        const sa = score(a.c), sb = score(b.c);
        for (let i = 0; i < sa.length; i++) if (sa[i] !== sb[i]) return sa[i] - sb[i];
        return a.tie - b.tie;
      });
      const clip = candidates[0].c;
      chosen.push(clip); sources.add(clip.source_id); inc(channels, clip.channel_id); inc(uses, clip.clip_id);
    }
    const shuffled = chosen.map(c => ({c, tie: rng()})).sort((a, b) => a.tie - b.tie).map(({c}) => c.clip_id);
    lists.push({list_id: `${pool.pool_id}-${seed}-${index + 1}`, clip_ids: shuffled});
  }
  return poolAPI.validateLists(pool, {pool_id: pool.pool_id, seed: String(seed), main_count: total, lists});
}

/* Reads a clip_id,group CSV (header required) into a Map. */
function readGroups(text) {
  const [header, ...rows] = text.trim().split(/\r?\n/).map(line => line.split(','));
  const clip = header.indexOf('clip_id'), group = header.indexOf('group');
  if (clip < 0 || group < 0) throw new Error('Group file needs clip_id and group columns.');
  const groups = new Map();
  for (const row of rows) {
    if (groups.has(row[clip])) throw new Error('Duplicate clip in group file: ' + row[clip]);
    groups.set(row[clip], row[group]);
  }
  return groups;
}

/* Parses "A=2,B=5" into {A: 2, B: 5}. */
function parseGroupCounts(text) {
  return Object.fromEntries(text.split(',').map(part => {
    const [g, n] = part.split('=');
    if (!g || n === undefined) throw new Error('Use --group-counts A=2,B=5,...');
    return [g.trim(), Number(n)];
  }));
}

if (require.main === module) {
  try {
    const args = process.argv.slice(2);
    const [input, output] = args;
    const usage = 'Usage: node scripts/build-lists.js pool.json lists.json [--seed text] [--list-count 8] ' +
      '[--main-count 16 | --groups groups.csv --group-counts A=2,B=5,...]';
    if (!input || !output || args.length % 2 !== 0) throw new Error(usage);
    const options = {};
    for (let i = 2; i < args.length; i += 2) {
      const flag = args[i], value = args[i + 1];
      if (flag === '--seed') options.seed = value;
      else if (flag === '--list-count') options.listCount = Number(value);
      else if (flag === '--main-count') options.mainCount = Number(value);
      else if (flag === '--groups') options.groups = readGroups(fs.readFileSync(value, 'utf8'));
      else if (flag === '--group-counts') options.groupCounts = parseGroupCounts(value);
      else throw new Error('Unknown option: ' + flag);
    }
    if (!options.groups !== !options.groupCounts) throw new Error('--groups and --group-counts go together.');
    if (options.groups && options.mainCount !== undefined) throw new Error('--main-count is the sum of --group-counts; omit it.');
    fs.writeFileSync(output, JSON.stringify(buildLists(JSON.parse(fs.readFileSync(input, 'utf8')), options), null, 2) + '\n');
  } catch (error) { console.error(error.message); process.exitCode = 1; }
}
module.exports = {buildLists, readGroups, parseGroupCounts};
