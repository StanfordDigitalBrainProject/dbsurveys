#!/usr/bin/env python3
"""Build event boundary pilot trials from pixel-cut proposals.

Reads `<inputs>/cuts/**/<block>.json` (one file per block, with `cut_frames`
per video) and `<inputs>/videos/**/<block>/<video>.mp4`, plus a private
selection file naming the practice, example and attention-check clips. Writes
the served study (`manifest.json`, `lists.json`, `clips/`) and a private
`build-report.json` and `trials.csv` into the output folder.

Cut frames are indices into each video's own frames, so a cut's time is
`frame / fps` at that video's frame rate. Requires ffmpeg and ffprobe.
Standard library only.

`--extra-candidates` reads a second proposal file (JSON lines from other
signals). Foils always keep clear of those times too. With `--include-extra`
the extra proposals also become trials, tagged `semantic_peak` or
`visual_peak`; without it the study holds pixel cuts and foils only.
"""
import argparse
import concurrent.futures
import csv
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
RESPONSES = ('boundary', 'no_boundary')
# A foil window must be this far (seconds) from every proposed cut and from both
# clip edges; never less than the context, so a foil clip never holds a cut.
FOIL_MARGIN = 1.5
TRIAL_FIELDS = (
    'trial_id', 'video_url', 'source', 'block', 'video', 'candidate_frame', 'candidate_time',
    'context_seconds', 'clip_start', 'clip_end', 'fps', 'video_duration', 'video_has_cuts',
    'video_cut_count', 'cut_index', 'time_since_previous_cut', 'time_to_next_cut',
    'segment_before', 'segment_after', 'nearest_cut_distance', 'cuts_in_window', 'proposal_id', 'proposal_score')
# Extra proposal signals and the trial source each one becomes.
EXTRA_SOURCES = {'semantic': 'semantic_peak', 'visual': 'visual_peak'}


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


def read_extra(path, videos):
    """Second proposal file (JSON lines with block, video, frame, time_s, signal,
    id, score). Returns {(block, video): [proposal, ...]} sorted by time."""
    extra = {}
    for number, line in enumerate(Path(path).read_text().splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        key = (str(row['block']), str(row['video']))
        if key not in videos:
            raise SystemExit(f'{path}:{number} names unknown video {key_name(key)}')
        if row.get('signal') not in EXTRA_SOURCES:
            raise SystemExit(f'{path}:{number} has unknown signal {row.get("signal")!r}')
        extra.setdefault(key, []).append(dict(
            frame=int(row['frame']), time_s=float(row['time_s']), source=EXTRA_SOURCES[row['signal']],
            id=str(row.get('id') or f'{key_name(key)}/{row["signal"]}/{row["frame"]}'), score=row.get('score')))
    for items in extra.values():
        items.sort(key=lambda item: item['frame'])
    return extra


def check_extra(extra, videos):
    """Each extra frame must match its stated time within one frame at the video's rate."""
    for key, items in extra.items():
        fps = videos[key]['fps']
        for item in items:
            if abs(item['frame'] / fps - item['time_s']) > 1 / fps + 1e-6:
                raise SystemExit(f'{item["id"]}: frame {item["frame"]} at {fps:.3f} fps does not match '
                                 f'time {item["time_s"]:.3f} s')


def proposal_times(videos, extra, aliases):
    """Every proposed time per video, pixel cuts and extra proposals alike, with
    alias proposals mapped onto their source footage (alias t is source t + offset)."""
    times = {key: cut_times(entry) + [p['frame'] / entry['fps'] for p in extra.get(key, [])]
             for key, entry in videos.items()}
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


def describe(entry, t, context, times):
    """Cut properties at time t; `times` are the video's proposed cut times."""
    before = [c for c in times if c < t - 1e-6]
    after = [c for c in times if c > t + 1e-6]
    previous = before[-1] if before else None
    following = after[0] if after else None
    return dict(
        video_has_cuts=bool(times), video_cut_count=len(times),
        time_since_previous_cut=round(t - previous, 4) if previous is not None else None,
        time_to_next_cut=round(following - t, 4) if following is not None else None,
        segment_before=round(t - (previous if previous is not None else 0.0), 4),
        segment_after=round((following if following is not None else entry['duration']) - t, 4),
        nearest_cut_distance=round(min((abs(c - t) for c in times), default=math.inf), 4)
        if times else None,
        cuts_in_window=sum(1 for c in times if abs(c - t) <= context + 1e-6))


def candidates(videos, context, aliases, held, extra=None):
    """Every proposed cut, and every extra proposal when `extra` is given, with
    its window or the reason it was skipped. Properties describe the pixel cuts."""
    kept, skipped = [], []
    extra = extra or {}
    for key, entry in sorted(videos.items()):
        times = cut_times(entry)
        proposals = [(dict(source='pixel_cut', cut_index=index + 1), frame)
                     for index, frame in enumerate(entry['cut_frames'])]
        proposals += [(dict(source=p['source'], cut_index=None, proposal_id=p['id'], proposal_score=p['score']),
                       p['frame']) for p in extra.get(key, [])]
        for fields, frame in proposals:
            t = frame / entry['fps']
            record = dict(block=key[0], video=key[1], candidate_frame=frame, candidate_time=round(t, 4), **fields)
            reason = None
            if key in held:
                reason = 'reserved_footage'
            elif key in aliases:
                # The same moment proposed by the same signal in the source video.
                source, offset = aliases[key]
                if fields['source'] == 'pixel_cut':
                    source_times = cut_times(videos[source])
                else:
                    source_times = [p['frame'] / videos[source]['fps'] for p in extra.get(source, [])
                                    if p['source'] == fields['source']]
                tolerance = 2.5 / videos[source]['fps']
                if any(abs(t + offset - c) <= tolerance for c in source_times):
                    reason = 'duplicate_footage'
            if reason is None and (t - context < 0 or t + context > entry['duration'] + 1e-6):
                reason = 'window_outside_clip'
            if reason:
                skipped.append(dict(record, reason=reason))
                continue
            record.update(describe(entry, t, context, times))
            kept.append(record)
    return kept, skipped


def foil_intervals(entry, margin, times=None):
    """Open ranges of centre times at least `margin` from every proposed time
    (default: the video's pixel cuts) and from both clip edges."""
    lo, hi = margin, entry['duration'] - margin
    if hi <= lo:
        return []
    ranges = [(lo, hi)]
    for c in cut_times(entry) if times is None else times:
        ranges = [part for a, b in ranges for part in ((a, min(b, c - margin)), (max(a, c + margin), b))
                  if part[1] - part[0] > 1e-6]
    return ranges


def foils(videos, count, context, aliases, held, rng, times=None):
    """`count` windows away from every proposed time (`times`, per video; default
    the pixel cuts). Each pass takes one window per video, alternating between
    videos with and without cuts. Aliases are skipped: their footage is already
    in their source video."""
    margin = max(FOIL_MARGIN, context)
    times = times or {key: cut_times(entry) for key, entry in videos.items()}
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
            record.update(describe(entry, t, context, cut_times(entry)))
            chosen.append(record)
            progress = True
        if not progress:
            raise SystemExit(f'Only {len(chosen)} foil windows fit; {count} are needed.')
    return chosen


def deal(ids, judges, list_count, rng):
    """Each id goes to `judges` different lists; list sizes differ by at most one."""
    if judges > list_count:
        raise SystemExit('Judges per trial cannot exceed the number of lists.')
    order = list(ids)
    rng.shuffle(order)
    lists = [[] for _ in range(list_count)]
    slot = 0
    for trial in order:
        for _ in range(judges):
            lists[slot % list_count].append(trial)
            slot += 1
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
    """Fixed lists: every candidate and every foil judged `judges` times, about
    half candidates per list, attention checks spread evenly through each list."""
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
    lists = []
    for rank, index in enumerate(c_order):
        trials = arrange(c_lists[index] + f_lists[rank], video_of, rng)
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
    """One H.264/AAC faststart MP4 from one or more (path, info, start, duration)
    segments, letterboxed to `size`. Videos without audio get silence."""
    width, height = size
    fps = segments[0][1]['fps']
    command, graph, labels = ['ffmpeg', '-v', 'error', '-y'], [], []
    for i, (path, info, start, duration) in enumerate(segments):
        command += ['-ss', f'{max(0.0, start + info["offset"]):.4f}', '-t', f'{duration + 0.5:.4f}', '-i', str(path)]
        graph.append(f'[{i}:v:0]' + FILTER_VIDEO.format(w=width, h=height, fps=fps, d=f'{duration:.4f}') + f'[v{i}]')
        if info['has_audio']:
            graph.append(f'[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo,apad,'
                         f'atrim=duration={duration:.4f},asetpts=PTS-STARTPTS[a{i}]')
        else:
            graph.append(f'anullsrc=r=48000:cl=stereo,atrim=duration={duration:.4f}[a{i}]')
        labels.append(f'[v{i}][a{i}]')
    graph.append(''.join(labels) + f'concat=n={len(segments)}:v=1:a=1[v][a]')
    command += ['-filter_complex', ';'.join(graph), '-map', '[v]', '-map', '[a]',
                '-c:v', 'libx264', '-profile:v', 'high', '-preset', 'slow', '-crf', str(crf),
                '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', str(out)]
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
    record = dict(trial_id=trial_id, video_url=f'clips/{trial_id}.mp4', expected_response=item['expected'],
                  segments=[dict(seg) for seg in item['segments']], clip_duration=round(total, 4))
    text_field = {'examples': 'caption', 'practice': 'feedback'}.get(kind)
    if text_field:
        if not str(item.get(text_field, '')).strip():
            raise SystemExit(f'{kind} item {item.get("id")} needs {text_field}')
        record[text_field] = item[text_field]
    return record, segments


def build(inputs, out, selection, context=1.5, judges=5, per_list=35, seed='event-boundary-v1',
          study_id='event-boundary-pilot-v1', size=(1280, 720), crf=23, media=True, jobs=None,
          extra=None, include_extra=False):
    """`extra` is an optional second proposal file. Its times always keep foils
    away; they become trials only with `include_extra`."""
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f'{out} is not empty; choose a new folder.')
    if context <= 0:
        raise SystemExit('Context must be positive.')
    videos, params = read_cuts(inputs)
    for key, entry in videos.items():
        entry.update(probe(entry['path']))
    aliases = footage_map(selection)
    for alias, (source, _) in aliases.items():
        if alias not in videos or source not in videos:
            raise SystemExit(f'same_footage names an unknown video: {key_name(alias)}')
    if include_extra and not extra:
        raise SystemExit('Including extra proposals needs an extra proposal file.')
    extra_proposals = read_extra(extra, videos) if extra else {}
    check_extra(extra_proposals, videos)
    used, held = reserved_videos(selection, aliases)
    kept, skipped = candidates(videos, context, aliases, held, extra_proposals if include_extra else None)
    rng = random.Random(f'{seed}:foils')
    excluded = proposal_times(videos, extra_proposals, aliases)
    foil_records = foils(videos, len(kept), context, aliases, held, rng, excluded)
    main = kept + foil_records
    random.Random(f'{seed}:ids').shuffle(main)
    width = max(2, len(str(len(main))))
    for number, trial in enumerate(main, 1):
        entry = videos[(trial['block'], trial['video'])]
        trial['trial_id'] = f't{number:0{width}d}'
        trial['video_url'] = f'clips/{trial["trial_id"]}.mp4'
        trial['context_seconds'] = context
        trial['clip_start'] = round(trial['candidate_time'] - context, 4)
        trial['clip_end'] = round(trial['candidate_time'] + context, 4)
        trial['fps'] = round(entry['fps'], 4)
        trial['video_duration'] = round(entry['duration'], 4)
    main = [{field: trial.get(field) for field in TRIAL_FIELDS} for trial in sorted(main, key=lambda t: t['trial_id'])]
    picked = {kind: [] for kind in ('examples', 'practice', 'attention_checks')}
    jobs_list = []
    for kind in picked:
        for index, item in enumerate(selection.get(kind, [])):
            record, segments = selected_clip(item, kind, videos, index)
            picked[kind].append(record)
            jobs_list.append((segments, record['video_url']))
    if len(picked['practice']) < 2 or not picked['attention_checks']:
        raise SystemExit('The selection needs practice items and attention checks.')
    for trial in main:
        entry = videos[(trial['block'], trial['video'])]
        jobs_list.append(([(entry['path'], entry, trial['clip_start'], 2 * context)], trial['video_url']))
    lists, list_count = build_lists(main, [a['trial_id'] for a in picked['attention_checks']], judges, per_list, seed)
    out.mkdir(parents=True, exist_ok=True)
    sizes = {}
    if media:
        (out / 'clips').mkdir()
        with concurrent.futures.ThreadPoolExecutor(jobs or max(1, (os.cpu_count() or 2) // 2)) as pool:
            futures = {pool.submit(encode, segs, out / url, size, crf): url for segs, url in jobs_list}
            for future in concurrent.futures.as_completed(futures):
                future.result()
        for segs, url in jobs_list:
            path = out / url
            sizes[url] = path.stat().st_size
            seconds = clip_duration(path)
            expected = sum(seg[3] for seg in segs)
            if abs(seconds - expected) > 0.15:
                raise SystemExit(f'{url} lasts {seconds:.2f} s, expected {expected:.2f} s')
    manifest = dict(format_version=FORMAT_VERSION, study_id=study_id, base_url='./', context_seconds=context,
                    clip_size=f'{size[0]}x{size[1]}', examples=picked['examples'], practice=picked['practice'],
                    attention_checks=picked['attention_checks'], trials=main)
    bundle = dict(study_id=study_id, seed=seed, judges_per_trial=judges, lists=lists)
    write_json(out / 'manifest.json', manifest)
    write_json(out / 'lists.json', bundle)
    with open(out / 'trials.csv', 'w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=TRIAL_FIELDS)
        writer.writeheader()
        writer.writerows(main)
    reasons = {}
    for item in skipped:
        reasons[item['reason']] = reasons.get(item['reason'], 0) + 1
    by_source = {}
    for trial in main:
        by_source[trial['source']] = by_source.get(trial['source'], 0) + 1
    lengths = [len(l['trial_ids']) for l in lists]
    report = dict(
        study_id=study_id, seed=seed, context_seconds=context, judges_per_trial=judges,
        candidates_per_list_target=per_list, detector=params,
        videos=len(videos), videos_with_cuts=sum(bool(v['cut_frames']) for v in videos.values()),
        proposed_cuts=sum(len(v['cut_frames']) for v in videos.values()),
        reported_num_cuts=sum(v['num_cuts'] or 0 for v in videos.values()),
        num_cuts_mismatches=[dict(video=key_name(k), num_cuts=v['num_cuts'], cut_frames=v['cut_frames'])
                             for k, v in sorted(videos.items()) if v['num_cuts'] is not None
                             and v['num_cuts'] != len(v['cut_frames'])],
        frame_rates=sorted({round(v['fps'], 3) for v in videos.values()}),
        videos_without_audio=[key_name(k) for k, v in sorted(videos.items()) if not v['has_audio']],
        extra_file=Path(extra).name if extra else None,
        extra_proposals=sum(len(v) for v in extra_proposals.values()), extra_included=bool(include_extra),
        candidates=len(kept), foils=len(foil_records), trials_by_source=by_source,
        nearest_foil_to_proposal=round(min((abs(f['candidate_time'] - t) for f in foil_records
                                            for t in excluded[(f['block'], f['video'])]), default=math.inf), 4)
        if any(excluded[(f['block'], f['video'])] for f in foil_records) else None,
        foils_from_videos_with_cuts=sum(f['video_has_cuts'] for f in foil_records),
        skipped=reasons, skipped_candidates=skipped,
        reserved_videos=sorted(key_name(k) for k in used),
        held_out_videos=sorted(key_name(k) for k in held),
        lists=len(lists), list_lengths=[min(lengths), max(lengths)],
        attention_checks_per_list=len(picked['attention_checks']),
        clip_bytes=dict(total=sum(sizes.values()), main_min=min((sizes[t['video_url']] for t in main), default=None),
                        main_max=max((sizes[t['video_url']] for t in main), default=None),
                        main_mean=round(sum(sizes[t['video_url']] for t in main) / len(main)) if sizes else None)
        if sizes else None)
    write_json(out / 'build-report.json', report)
    return manifest, bundle, report


def write_json(path, value):
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False) + '\n')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('inputs', type=Path, help='folder holding cuts/ and videos/')
    parser.add_argument('out', type=Path, help='new or empty output folder')
    parser.add_argument('--selection', type=Path, required=True,
                        help='private JSON naming practice, example and attention-check clips')
    parser.add_argument('--context', type=float, default=1.5, help='seconds shown on each side (default 1.5)')
    parser.add_argument('--judges', type=int, default=5, help='participants judging each trial (default 5)')
    parser.add_argument('--candidates-per-list', type=int, default=35,
                        help='target candidates per list; foils match it (default 35, about 10 minutes)')
    parser.add_argument('--seed', default='event-boundary-v1')
    parser.add_argument('--study-id', default='event-boundary-pilot-v1')
    parser.add_argument('--size', default='1280x720', help='output frame size (default 1280x720)')
    parser.add_argument('--crf', type=int, default=23)
    parser.add_argument('--jobs', type=int, help='parallel encodes (default: half the CPUs)')
    parser.add_argument('--no-media', action='store_true', help='write manifest and lists only')
    parser.add_argument('--extra-candidates', type=Path,
                        help='second proposal file (JSON lines); its times always keep foils away')
    parser.add_argument('--include-extra', action='store_true',
                        help='also judge the extra proposals, tagged semantic_peak or visual_peak')
    args = parser.parse_args(argv)
    for tool in ('ffmpeg', 'ffprobe'):
        if not shutil.which(tool):
            raise SystemExit(f'{tool} is required')
    width, height = (int(n) for n in args.size.lower().split('x'))
    _, _, report = build(args.inputs, args.out, json.loads(args.selection.read_text()), context=args.context,
                         judges=args.judges, per_list=args.candidates_per_list, seed=args.seed,
                         study_id=args.study_id, size=(width, height), crf=args.crf,
                         media=not args.no_media, jobs=args.jobs, extra=args.extra_candidates,
                         include_extra=args.include_extra)
    summary = {k: report[k] for k in ('proposed_cuts', 'extra_proposals', 'trials_by_source', 'skipped', 'lists',
                                      'list_lengths', 'nearest_foil_to_proposal')}
    print(json.dumps(summary))


if __name__ == '__main__':
    sys.exit(main())
