#!/usr/bin/env python3
"""Build event boundary pilot trials from pixel-cut proposals.

Reads `<inputs>/cuts/**/<block>.json` (one file per block, with `cut_frames`
per video) and `<inputs>/videos/**/<block>/<video>.mp4`, plus a private
selection file naming the practice, example and attention-check clips. Writes
the served study into `<out>/study/` (`manifest.json`, `lists.json`, `clips/`,
holding only neutral trial IDs, clip addresses and the practice and
attention-check answers) and, beside it, the private `key.csv` (each trial's
source, video, proposal time and clip, by trial ID) and `build-report.json`.
Only `study/` goes to the study address; the scoring script reads `key.csv`.
The manifest and every key row carry the same `build_id`, so scoring can refuse
judgements made against another build. Every clip is written without sound.

Two seeds drive the build. The public `--seed` (recorded in `lists.json`) fixes
which no-proposal windows are sampled. A separate private ID seed, read from
`--id-seed-file` and never committed, fixes the trial IDs and the composition
and order of the lists. Each clip's lists are drawn at random, never as a fixed
run, so the public code, the public seed and the served files cannot tell which
trial IDs hold a proposed transition.

Proposal frames are indices into each video's own frames, so a proposal's time
is `frame / fps` at that video's frame rate. Requires ffmpeg and ffprobe.
Standard library only.
"""
import argparse
import concurrent.futures
import csv
import hashlib
import json
import math
import os
import random
import shutil
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

FORMAT_VERSION = 1
REPOSITORY = Path(__file__).resolve().parents[1]
RESPONSES = ('boundary', 'no_boundary')
# A foil window must be this far (seconds) from every pixel cut and from both
# clip edges; never less than the context, so a foil clip never holds a cut.
FOIL_MARGIN = 1.5
# A candidate's cut must be at least this far (seconds) from both ends of its clip.
EDGE_MARGIN = 1.0
# The private key: everything about a trial except what the browser needs.
# `footage` names the source video whose footage the clip shows (an excerpt maps
# to its source), and `proposals_in_window` counts the proposed transitions
# inside the clip; the scorer's robustness checks use both.
KEY_FIELDS = (
    'trial_id', 'source', 'block', 'video', 'candidate_frame', 'candidate_time',
    'context_seconds', 'clip_start', 'clip_end', 'cut_offset_s', 'fps', 'video_duration',
    'footage', 'proposals_in_window')


def probe(path):
    """Frame rate, timing and stream facts for one video."""
    out = subprocess.run(
        ['ffprobe', '-v', 'error', '-show_entries',
         'stream=codec_type,r_frame_rate,width,height,start_time,duration:format=start_time,duration',
         '-of', 'json', str(path)], check=True, capture_output=True, text=True).stdout
    info = json.loads(out)
    video = next(s for s in info['streams'] if s['codec_type'] == 'video')
    fmt = info.get('format', {})
    duration = float(video.get('duration') or fmt['duration'])
    return dict(fps=float(Fraction(video['r_frame_rate'])), duration=duration,
                width=int(video['width']), height=int(video['height']),
                offset=float(video.get('start_time') or 0) - float(fmt.get('start_time') or 0),
                has_audio=any(s['codec_type'] == 'audio' for s in info['streams']))


def read_cuts(inputs):
    """Returns {(block, video): {'cut_frames': [...], 'num_cuts': n, 'path': Path}}."""
    inputs = Path(inputs)
    videos, paths = {}, {}
    for mp4 in sorted((inputs / 'videos').rglob('*.mp4')):
        paths[(mp4.parent.name, mp4.stem)] = mp4
    files = sorted((inputs / 'cuts').rglob('*.json'))
    if not files:
        raise SystemExit(f'No cut proposal files under {inputs / "cuts"}')
    params = None
    for file in files:
        data = json.loads(file.read_text())
        block = str(data['block'])
        params = params or dict(preset=data.get('preset'), **data.get('params', {}))
        for entry in data['videos']:
            key = (block, str(entry['video']))
            if key not in paths:
                raise SystemExit(f'No video file for block {key[0]} video {key[1]}')
            frames = sorted(int(f) for f in entry['cut_frames'])
            videos[key] = dict(cut_frames=frames, num_cuts=entry.get('num_cuts'), path=paths[key])
    return videos, params


def all_cut_times(videos, aliases):
    """Every pixel cut per video, with alias cuts mapped onto their source
    footage (alias t is source t + offset)."""
    times = {key: cut_times(entry) for key, entry in videos.items()}
    for alias, (source, offset) in aliases.items():
        times[source] = times[source] + [t + offset for t in times[alias]]
    return {key: sorted(values) for key, values in times.items()}


def key_name(key):
    return f'{key[0]}/{key[1]}'


def parse_key(text):
    block, video = text.split('/')
    return block, video


def cut_times(entry):
    return [frame / entry['fps'] for frame in entry['cut_frames']]


def footage_map(selection):
    """Alias video -> (source video, offset): the alias shows source time t + offset."""
    aliases = {}
    for item in selection.get('same_footage', []):
        aliases[parse_key(item['video'])] = (parse_key(item['source']), float(item['offset']))
    return aliases


def reserved_videos(selection, aliases):
    """Videos (and every video sharing their footage) held out of the main lists."""
    used = {parse_key(seg['video']) for item in selection_items(selection) for seg in item['segments']}
    held = set(used)
    for alias, (source, _) in aliases.items():
        if alias in used or source in used:
            held |= {alias, source}
    return used, held


def selection_items(selection):
    for kind in ('examples', 'practice', 'attention_checks'):
        for item in selection.get(kind, []):
            yield item


def window(t, start, length):
    """Clip fields for a clip of `length` seconds from `start` holding time t."""
    return dict(clip_start=round(start, 4), clip_end=round(start + length, 4), cut_offset_s=round(t - start, 4))


def candidates(videos, context, aliases, held):
    """Every proposed transition with its clip, or the reason it was skipped. A clip
    lasts 2 x context and is centred on the cut, shifted to stay inside the
    video when the cut is near an edge; the cut stays EDGE_MARGIN from both ends."""
    kept, skipped = [], []
    length = 2 * context
    for key, entry in sorted(videos.items()):
        duration = entry['duration']
        for frame in entry['cut_frames']:
            t = frame / entry['fps']
            record = dict(source='pixel_cut', block=key[0], video=key[1], candidate_frame=frame,
                          candidate_time=round(t, 4))
            reason = None
            if key in held:
                reason = 'reserved_footage'
            elif key in aliases:
                source, offset = aliases[key]
                tolerance = 2.5 / videos[source]['fps']
                if any(abs(t + offset - c) <= tolerance for c in cut_times(videos[source])):
                    reason = 'duplicate_footage'
            if reason is None and duration < length - 1e-6:
                reason = 'video_too_short'
            if reason is None and not EDGE_MARGIN - 1e-6 <= t <= duration - EDGE_MARGIN + 1e-6:
                reason = 'cut_near_video_edge'
            if reason:
                skipped.append(dict(record, reason=reason))
                continue
            record.update(window(t, min(max(t - context, 0.0), duration - length), length))
            kept.append(record)
    return kept, skipped


def foil_intervals(entry, margin, times):
    """Open ranges of centre times at least `margin` from every time in `times`
    and from both clip edges."""
    lo, hi = margin, entry['duration'] - margin
    if hi <= lo:
        return []
    ranges = [(lo, hi)]
    for c in times:
        ranges = [part for a, b in ranges for part in ((a, min(b, c - margin)), (max(a, c + margin), b))
                  if part[1] - part[0] > 1e-6]
    return ranges


def foils(videos, count, context, aliases, held, rng, times):
    """`count` windows away from every pixel cut (`times`, per video). Each pass
    takes one window per video, alternating between videos with and without
    cuts. Aliases are skipped: their footage is already in their source video."""
    margin = max(FOIL_MARGIN, context)
    pools = {True: [], False: []}
    for key, entry in sorted(videos.items()):
        if key in held or key in aliases:
            continue
        # A frame step inside each range keeps the snapped frame eligible.
        step = 1 / entry['fps']
        ranges = [(a + step, b - step) for a, b in foil_intervals(entry, margin, times[key])
                  if b - a > 2 * step]
        if ranges:
            pools[bool(entry['cut_frames'])].append((key, ranges))
    for pool in pools.values():
        rng.shuffle(pool)
    order = []
    for pair in zip(pools[True], pools[False]):
        order.extend(pair)
    shorter = min(len(pools[True]), len(pools[False]))
    order += pools[True][shorter:] + pools[False][shorter:]
    chosen, used = [], {}
    while len(chosen) < count:
        progress = False
        for key, ranges in order:
            if len(chosen) >= count:
                break
            free = ranges  # later passes keep clear of this video's earlier foils
            for t in used.get(key, []):
                free = [p for a, b in free for p in ((a, min(b, t - 2 * context)), (max(a, t + 2 * context), b))
                        if p[1] - p[0] > 1e-6]
            if not free:
                continue
            entry = videos[key]
            pick = rng.uniform(0, sum(b - a for a, b in free))
            for a, b in free:
                t = a + pick
                if pick <= b - a:
                    break
                pick -= b - a
            frame = round(t * entry['fps'])
            t = frame / entry['fps']
            used.setdefault(key, []).append(t)
            record = dict(source='foil', block=key[0], video=key[1], candidate_frame=frame,
                          candidate_time=round(t, 4), cut_index=None)
            record.update(window(t, t - context, 2 * context))
            chosen.append(record)
            progress = True
        if not progress:
            raise SystemExit(f'Only {len(chosen)} foil windows fit; {count} are needed.')
    return chosen


def proposals_in_window(trial, aliases, times, videos):
    """Proposed transitions inside the clip's half-open window [clip_start,
    clip_end), counted on the source footage so an excerpt's repeat counts once."""
    key = (trial['block'], trial['video'])
    source, offset = aliases.get(key, (key, 0.0))
    start, end = trial['clip_start'] + offset, trial['clip_end'] + offset
    tolerance = 2.5 / videos[source]['fps']
    inside = []
    for t in times[source]:
        if start - 1e-6 <= t < end - 1e-6 and not any(abs(t - u) <= tolerance for u in inside):
            inside.append(t)
    return len(inside), key_name(source)


def deal(ids, judges, list_count, rng):
    """Each id goes to `judges` different lists; list sizes differ by at most one.
    Lists are drawn at random in proportion to the room each has left, taking
    every list whose room equals the ids still to deal, so no fixed pattern of
    lists marks which ids were dealt together."""
    if judges > list_count:
        raise SystemExit('Lists per trial (--judges) cannot exceed the number of lists.')
    order = list(ids)
    rng.shuffle(order)
    total = len(order) * judges
    room = [total // list_count + (i < total % list_count) for i in range(list_count)]
    rng.shuffle(room)
    lists = [[] for _ in range(list_count)]
    for left, trial in zip(range(len(order), 0, -1), order):
        chosen = [i for i in range(list_count) if room[i] == left]
        while len(chosen) < judges:
            open_lists = [i for i in range(list_count) if room[i] and i not in chosen]
            chosen.append(rng.choices(open_lists, weights=[room[i] for i in open_lists])[0])
        for i in chosen:
            room[i] -= 1
            lists[i].append(trial)
    return lists


def arrange(trials, video_of, rng, tries=500):
    """Seeded random order; avoids two clips of one video in a row when possible."""
    best = None
    for _ in range(tries):
        order = list(trials)
        rng.shuffle(order)
        repeats = sum(video_of[a] == video_of[b] for a, b in zip(order, order[1:]))
        if best is None or repeats < best[0]:
            best = (repeats, order)
        if repeats == 0:
            break
    return best[1]


def build_lists(main, attention_ids, judges, per_list, seed):
    """Fixed lists: every candidate and every foil on `judges` lists, about half
    candidates per list, attention checks spread evenly through each list.
    Dealing and ordering treat candidates and foils apart, so `seed` must
    include the private ID seed: with a public seed alone, the order of a list
    would show which of its clips are candidates."""
    rng = random.Random(f'{seed}:lists')
    cands = [t['trial_id'] for t in main if t['source'] != 'foil']
    foil_ids = [t['trial_id'] for t in main if t['source'] == 'foil']
    if not cands:
        raise SystemExit('No candidate fits its window; nothing to judge.')
    list_count = max(judges, math.ceil(len(cands) * judges / per_list))
    video_of = {t['trial_id']: (t['block'], t['video']) for t in main}
    video_of.update({a: ('attention', a) for a in attention_ids})
    c_lists = deal(cands, judges, list_count, rng)
    f_lists = deal(foil_ids, judges, list_count, rng)
    # Pair the largest candidate share with the smallest foil share.
    f_lists.sort(key=len)
    c_order = sorted(range(list_count), key=lambda i: -len(c_lists[i]))
    pairs = [(c_lists[index], f_lists[rank]) for rank, index in enumerate(c_order)]
    rng.shuffle(pairs)
    lists = []
    for c_list, f_list in pairs:
        trials = arrange(c_list + f_list, video_of, rng)
        checks = list(attention_ids)
        rng.shuffle(checks)
        total = len(trials) + len(checks)
        for n, check in enumerate(checks):
            trials.insert(round((n + 1) * total / (len(checks) + 1)), check)
        lists.append(trials)
    return [dict(list_id=f'list-{i + 1:02d}', trial_ids=t) for i, t in enumerate(lists)], list_count


FILTER_VIDEO = ('scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,'
                'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps={fps},format=yuv420p,'
                'trim=duration={d},setpts=PTS-STARTPTS')


def encode(segments, out, size, crf):
    """One silent H.264 faststart MP4 from one or more (path, info, start,
    duration) segments, letterboxed to `size`. Sound is dropped from every clip:
    the task is visual, and only some source videos have sound."""
    width, height = size
    fps = segments[0][1]['fps']
    command, graph, labels = ['ffmpeg', '-v', 'error', '-y'], [], []
    for i, (path, info, start, duration) in enumerate(segments):
        command += ['-ss', f'{max(0.0, start + info["offset"]):.4f}', '-t', f'{duration + 0.5:.4f}', '-i', str(path)]
        graph.append(f'[{i}:v:0]' + FILTER_VIDEO.format(w=width, h=height, fps=fps, d=f'{duration:.4f}') + f'[v{i}]')
        labels.append(f'[v{i}]')
    graph.append(''.join(labels) + f'concat=n={len(segments)}:v=1:a=0[v]')
    command += ['-filter_complex', ';'.join(graph), '-map', '[v]', '-an',
                '-c:v', 'libx264', '-profile:v', 'high', '-preset', 'slow', '-crf', str(crf),
                '-movflags', '+faststart', str(out)]
    subprocess.run(command, check=True)


def clip_duration(path):
    out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of',
                          'default=nw=1:nk=1', str(path)], check=True, capture_output=True, text=True)
    return float(out.stdout)


def selected_clip(item, kind, videos, index):
    """Served record and encoding segments for one hand-picked clip."""
    if item.get('expected') not in RESPONSES:
        raise SystemExit(f'{kind} item {item.get("id")} needs expected "boundary" or "no_boundary"')
    segments, total = [], 0.0
    for seg in item['segments']:
        key = parse_key(seg['video'])
        if key not in videos:
            raise SystemExit(f'{kind} item {item.get("id")} names unknown video {seg["video"]}')
        start, end = float(seg['start']), float(seg['end'])
        if not 0 <= start < end <= videos[key]['duration'] + 1e-6:
            raise SystemExit(f'{kind} item {item.get("id")} segment is outside {seg["video"]}')
        segments.append((videos[key]['path'], videos[key], start, end - start))
        total += end - start
    prefix = {'examples': 'example', 'practice': 'practice', 'attention_checks': 'attention'}[kind]
    trial_id = f'{prefix}-{index + 1}'
    record = dict(trial_id=trial_id, video_url=f'clips/{trial_id}.mp4', expected_response=item['expected'])
    text_field = {'examples': 'caption', 'practice': 'feedback'}.get(kind)
    if text_field:
        if not str(item.get(text_field, '')).strip():
            raise SystemExit(f'{kind} item {item.get("id")} needs {text_field}')
        record[text_field] = item[text_field]
    private = dict(trial_id=trial_id, selection_id=item.get('id'), segments=[dict(seg) for seg in item['segments']],
                   clip_duration=round(total, 4))
    return record, private, segments


def build(inputs, out, selection, context=1.5, judges=5, per_list=35, seed='event-boundary-v1',
          study_id='event-boundary-pilot-v1', size=(1280, 720), crf=23, media=True, jobs=None, id_seed=None):
    out = Path(out)
    if not id_seed or not str(id_seed).strip():
        raise SystemExit('A private ID seed is required (--id-seed-file).')
    if str(id_seed) == str(seed):
        raise SystemExit('The private ID seed must differ from the public seed.')
    if out.resolve().is_relative_to(REPOSITORY):
        raise SystemExit(f'{out} is inside the repository; build into a private folder outside it.')
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f'{out} is not empty; choose a new folder.')
    if context < EDGE_MARGIN:
        raise SystemExit(f'Context must be at least {EDGE_MARGIN} s, the distance kept between a cut and a clip edge.')
    videos, params = read_cuts(inputs)
    for key, entry in videos.items():
        entry.update(probe(entry['path']))
    aliases = footage_map(selection)
    for alias, (source, _) in aliases.items():
        if alias not in videos or source not in videos:
            raise SystemExit(f'same_footage names an unknown video: {key_name(alias)}')
    used, held = reserved_videos(selection, aliases)
    kept, skipped = candidates(videos, context, aliases, held)
    rng = random.Random(f'{seed}:foils')
    excluded = all_cut_times(videos, aliases)
    foil_records = foils(videos, len(kept), context, aliases, held, rng, excluded)
    main = kept + foil_records
    # Trial IDs come from the private seed alone: shuffling with the public seed
    # would let anyone holding the code and lists.json recover each ID's source.
    random.Random(f'{id_seed}:ids').shuffle(main)
    width = max(2, len(str(len(main))))
    for number, trial in enumerate(main, 1):
        entry = videos[(trial['block'], trial['video'])]
        trial['proposals_in_window'], trial['footage'] = proposals_in_window(trial, aliases, excluded, videos)
        trial['trial_id'] = f't{number:0{width}d}'
        trial['video_url'] = f'clips/{trial["trial_id"]}.mp4'
        trial['context_seconds'] = context
        trial['fps'] = round(entry['fps'], 4)
        trial['video_duration'] = round(entry['duration'], 4)
    main.sort(key=lambda t: t['trial_id'])
    key_rows = [{field: trial.get(field) for field in KEY_FIELDS} for trial in main]
    build_id = hashlib.sha256(json.dumps([study_id, key_rows], sort_keys=True).encode()).hexdigest()[:16]
    for row in key_rows:
        row['build_id'] = build_id
    picked = {kind: [] for kind in ('examples', 'practice', 'attention_checks')}
    selected = {kind: [] for kind in picked}
    jobs_list = []
    for kind in picked:
        for index, item in enumerate(selection.get(kind, [])):
            record, private, segments = selected_clip(item, kind, videos, index)
            picked[kind].append(record)
            selected[kind].append(private)
            jobs_list.append((segments, record['video_url']))
    if len(picked['practice']) < 2 or not picked['attention_checks']:
        raise SystemExit('The selection needs practice items and attention checks.')
    for trial in main:
        entry = videos[(trial['block'], trial['video'])]
        jobs_list.append(([(entry['path'], entry, trial['clip_start'], 2 * context)], trial['video_url']))
    served = [dict(trial_id=trial['trial_id'], video_url=trial['video_url']) for trial in main]
    lists, list_count = build_lists(main, [a['trial_id'] for a in picked['attention_checks']], judges, per_list,
                                    f'{seed}:{id_seed}')
    served_dir = out / 'study'
    served_dir.mkdir(parents=True)
    sizes = {}
    if media:
        (served_dir / 'clips').mkdir()
        with concurrent.futures.ThreadPoolExecutor(jobs or max(1, (os.cpu_count() or 2) // 2)) as pool:
            futures = {pool.submit(encode, segs, served_dir / url, size, crf): url for segs, url in jobs_list}
            for future in concurrent.futures.as_completed(futures):
                future.result()
        for segs, url in jobs_list:
            path = served_dir / url
            sizes[url] = path.stat().st_size
            seconds = clip_duration(path)
            expected = sum(seg[3] for seg in segs)
            if abs(seconds - expected) > 0.15:
                raise SystemExit(f'{url} lasts {seconds:.2f} s, expected {expected:.2f} s')
    manifest = dict(format_version=FORMAT_VERSION, study_id=study_id, build_id=build_id, base_url='./',
                    context_seconds=context,
                    clip_size=f'{size[0]}x{size[1]}', examples=picked['examples'], practice=picked['practice'],
                    attention_checks=picked['attention_checks'], trials=served)
    bundle = dict(study_id=study_id, seed=seed, judges_per_trial=judges, lists=lists)
    write_json(served_dir / 'manifest.json', manifest)
    write_json(served_dir / 'lists.json', bundle)
    with open(out / 'key.csv', 'w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=KEY_FIELDS + ('build_id',))
        writer.writeheader()
        writer.writerows(key_rows)
    reasons = {}
    for item in skipped:
        reasons[item['reason']] = reasons.get(item['reason'], 0) + 1
    by_source = {}
    for trial in main:
        by_source[trial['source']] = by_source.get(trial['source'], 0) + 1
    lengths = [len(l['trial_ids']) for l in lists]
    report = dict(
        study_id=study_id, build_id=build_id, seed=seed,
        id_seed_sha256=hashlib.sha256(str(id_seed).encode()).hexdigest(),
        context_seconds=context, judges_per_trial=judges,
        candidates_per_list_target=per_list, detector=params,
        videos=len(videos), videos_with_cuts=sum(bool(v['cut_frames']) for v in videos.values()),
        proposed_cuts=sum(len(v['cut_frames']) for v in videos.values()),
        reported_num_cuts=sum(v['num_cuts'] or 0 for v in videos.values()),
        num_cuts_mismatches=[dict(video=key_name(k), num_cuts=v['num_cuts'], cut_frames=v['cut_frames'])
                             for k, v in sorted(videos.items()) if v['num_cuts'] is not None
                             and v['num_cuts'] != len(v['cut_frames'])],
        frame_rates=sorted({round(v['fps'], 3) for v in videos.values()}),
        videos_without_audio=[key_name(k) for k, v in sorted(videos.items()) if not v['has_audio']],
        candidates=len(kept), candidates_with_shifted_clip=sum(c['cut_offset_s'] != context for c in kept),
        candidates_by_proposals_in_window={str(n): sum(c['proposals_in_window'] == n for c in kept)
                                           for n in sorted({c['proposals_in_window'] for c in kept})},
        foils=len(foil_records), trials_by_source=by_source,
        nearest_foil_to_cut=round(min((abs(f['candidate_time'] - t) for f in foil_records
                                       for t in excluded[(f['block'], f['video'])]), default=math.inf), 4)
        if any(excluded[(f['block'], f['video'])] for f in foil_records) else None,
        foils_from_videos_with_cuts=sum(bool(videos[(f['block'], f['video'])]['cut_frames']) for f in foil_records),
        skipped=reasons, skipped_candidates=skipped,
        reserved_videos=sorted(key_name(k) for k in used),
        held_out_videos=sorted(key_name(k) for k in held),
        lists=len(lists), list_lengths=[min(lengths), max(lengths)],
        attention_checks_per_list=len(picked['attention_checks']), selected_clips=selected,
        clip_bytes=dict(total=sum(sizes.values()), main_min=min((sizes[t['video_url']] for t in main), default=None),
                        main_max=max((sizes[t['video_url']] for t in main), default=None),
                        main_mean=round(sum(sizes[t['video_url']] for t in main) / len(main)) if sizes else None)
        if sizes else None)
    write_json(out / 'build-report.json', report)
    return manifest, bundle, report, key_rows


def write_json(path, value):
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False) + '\n')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('inputs', type=Path, help='folder holding cuts/ and videos/')
    parser.add_argument('out', type=Path, help='new or empty output folder; upload only its study/ folder')
    parser.add_argument('--selection', type=Path, required=True,
                        help='private JSON naming practice, example and attention-check clips')
    parser.add_argument('--context', type=float, default=1.5,
                        help='half the clip length in seconds, at least 1.0 (default 1.5: 3 s clips)')
    parser.add_argument('--judges', type=int, default=5,
                        help='lists each trial appears on (default 5); judgements per trial are this times '
                             'the participants completing each list')
    parser.add_argument('--candidates-per-list', type=int, default=35,
                        help='most candidates per list; the list count rounds up, so lists may hold fewer; '
                             'foils match it (default 35)')
    parser.add_argument('--seed', default='event-boundary-v1',
                        help='public seed for sampling no-proposal windows, recorded in lists.json')
    parser.add_argument('--id-seed-file', type=Path, required=True,
                        help='private file holding the seed for trial IDs and lists; never commit it')
    parser.add_argument('--study-id', default='event-boundary-pilot-v1')
    parser.add_argument('--size', default='1280x720', help='output frame size (default 1280x720)')
    parser.add_argument('--crf', type=int, default=23)
    parser.add_argument('--jobs', type=int, help='parallel encodes (default: half the CPUs)')
    parser.add_argument('--no-media', action='store_true', help='write manifest and lists only')
    args = parser.parse_args(argv)
    for tool in ('ffmpeg', 'ffprobe'):
        if not shutil.which(tool):
            raise SystemExit(f'{tool} is required')
    width, height = (int(n) for n in args.size.lower().split('x'))
    id_seed = args.id_seed_file.read_text().strip()
    _, _, report, _ = build(args.inputs, args.out, json.loads(args.selection.read_text()), context=args.context,
                            judges=args.judges, per_list=args.candidates_per_list, seed=args.seed,
                            study_id=args.study_id, size=(width, height), crf=args.crf,
                            media=not args.no_media, jobs=args.jobs, id_seed=id_seed)
    summary = {k: report[k] for k in ('build_id', 'proposed_cuts', 'trials_by_source', 'skipped',
                                      'candidates_with_shifted_clip', 'lists', 'list_lengths',
                                      'nearest_foil_to_cut')}
    print(json.dumps(summary))


if __name__ == '__main__':
    sys.exit(main())
