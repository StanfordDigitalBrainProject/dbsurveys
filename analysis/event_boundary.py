"""Score event boundary pilot exports.

    python3 -m analysis.event_boundary --export /private/export \\
        --key /private/build/key.csv [--bonus-usd 0.80] --out /private/results

The pilot asks one question: when the pixel-based cut detector proposes a
transition in a short movie clip, do people judge that an event boundary
occurred, compared with clips where it proposes none? The answer it supports is
a window-level association in these sampled three-second clips under these
instructions. A yes can refer to anything in the clip, so it says nothing about
agreement at the exact proposed moment, detector accuracy, recall, specificity
or how often boundaries occur in movies.

Primary measure: each clip's share of valid judgements that say "Event
boundary", averaged with equal weight over the clips of each kind, then the
proposed-transition mean minus the no-proposal mean in percentage points. Its
95% interval comes from resampling whole participants within each list
(RESAMPLES draws from RESAMPLE_SEED). Leave-one-video-out shifts and three
prespecified robustness checks follow. The share of clips with a strict yes
majority, with Wilson intervals, is kept as a secondary measure. A descriptive
comparison repeats the primary difference without interrupted viewings.

Reads a dbdeploy export directory, Experiment Factory result JSON, or a
directory of session records (the local demo's --save-dir), and the build's
private key.csv, which says which trial IDs hold a proposed transition, which
source footage each clip shows and how many proposals fall inside it. Writes
CSV tables, report.md and the completion bonus list into a new or empty --out
folder. A dbdeploy export names people by session pseudonym, so it gets no bonus
list: the operator pays with `dbdeploy bonus prepare` and `dbdeploy bonus pay`.
Standard library only.
"""
import argparse
import csv
import hashlib
import json
import platform
import random
import statistics
from collections import defaultdict
from pathlib import Path

from .__main__ import write_csv
from .loader import boolean, decode, input_files, number, timestamp, viewing
from .scoring import wilson
from .viewing import recorded, uninterrupted, viewing_summary

METHOD_VERSION = 'event-boundary-analysis-v5'
REPOSITORY = Path(__file__).resolve().parents[1]
RESPONSES = ('boundary', 'no_boundary')
# Trial sources in report order: proposed transitions, then clips with no proposal.
SOURCES = ('pixel_cut', 'foil')
NAMES = {'pixel_cut': 'Proposed transition', 'foil': 'No proposal'}
# The participant-resampling interval: fixed draws, so a rerun gives the same interval.
RESAMPLES = 2000
RESAMPLE_SEED = 'event-boundary-resample-v1'
# The primary contrast and the three prespecified robustness checks, in report order.
ANALYSES = (
    ('primary', 'All clips'),
    ('single_proposal', 'Proposal clips holding exactly one proposed transition, against all no-proposal clips'),
    ('without_largest_video', 'Without the source video that supplies the most proposal clips'),
    ('shared_videos', 'Within source videos that supply both kinds of clip, averaged within each video first'),
)
# Key fields copied into the judgement and trial tables.
TRIAL_FIELDS = ('source', 'block', 'video', 'footage', 'proposals_in_window', 'candidate_frame', 'candidate_time',
                'cut_offset_s', 'clip_start', 'clip_end')


def load_key(path):
    """The build's key.csv: ({trial_id: row}, build_id). Every row names the same build."""
    with open(path, newline='', encoding='utf-8') as handle:
        rows = list(csv.DictReader(handle))
    if not rows or not {'trial_id', 'source', 'build_id'} <= set(rows[0]):
        raise ValueError(f'{path} is not an event boundary trial key (trial_id, source, build_id, ...)')
    builds = {row['build_id'] for row in rows}
    if len(builds) != 1 or not next(iter(builds)):
        raise ValueError(f'{path} mixes builds or lacks a build_id')
    return {row['trial_id']: row for row in rows}, builds.pop()


def read_sessions(path):
    sessions = []
    for file in input_files(path):
        if file.suffix == '.jsonl':
            values = [json.loads(line) for line in file.read_text().splitlines() if line.strip()]
        else:
            value = json.loads(file.read_text())
            values = value if isinstance(value, list) else value.get('results', [value]) if isinstance(value, dict) else None
        if not isinstance(values, list) or any(not isinstance(v, dict) for v in values):
            raise ValueError(f'{file.name} must contain session objects')
        for record in values:
            sessions.append(normalize(record, len(sessions)))
    if not sessions:
        raise ValueError('Export contains no sessions')
    return sessions


def normalize(record, index):
    payload = decode(record.get('data', record))
    trials = decode(payload.get('trialdata', []))
    if not isinstance(trials, list) or any(not isinstance(r, dict) for r in trials):
        raise ValueError('trialdata must be a list of trial objects')
    pid = record.get('PROLIFIC_PID') or payload.get('PROLIFIC_PID') or next(
        (r.get('PROLIFIC_PID') for r in trials if r.get('PROLIFIC_PID')), None)
    identity = record.get('session') or pid
    if not identity:
        raise ValueError('Session lacks a session pseudonym or PROLIFIC_PID; cannot deduplicate')
    finished = boolean(record.get('finished'))
    if finished is None:
        finished = record.get('status', payload.get('status')) in ('finished', 'completed') or any(
            r.get('trial_id') == 'end' for r in trials)
    ended = boolean(record.get('ended_early')) is True or any(
        boolean(r.get('ended_early')) is True or r.get('trial_id') == 'inactivity_end' or bool(r.get('early_end_reason'))
        for r in trials)
    order = next((t for t in (timestamp(record.get('finished_at')), timestamp(record.get('save_received_at')),
                              timestamp(record.get('dateTime', payload.get('dateTime')))) if t is not None), float(index))
    # dbdeploy writes the session pseudonym wherever a Prolific ID was recorded.
    pseudonymous = bool(record.get('session')) and pid in (None, record.get('session'))
    return dict(participant=hashlib.sha256(('event-boundary:' + str(identity)).encode()).hexdigest()[:20],
                pid=None if pseudonymous else pid, pseudonymous=pseudonymous, snapshot=index + 1, trials=trials,
                finished=finished, ended_early=ended,
                freed=bool(record.get('freed_reason')), order=order, started_at=record.get('started_at'),
                finished_at=record.get('finished_at'))


def select(sessions):
    """Per participant: the earliest final snapshot, else the latest progress snapshot."""
    groups = defaultdict(list)
    for s in sessions:
        groups[s['participant']].append(s)
    chosen = {}
    for participant, items in groups.items():
        finals = [s for s in items if s['finished']]
        chosen[participant] = (min(finals, key=lambda s: (s['order'], s['snapshot'])) if finals
                               else max(items, key=lambda s: (s['order'], s['snapshot'])))
    return chosen, groups


def session_reason(session, include_partial):
    if session['freed']:
        return 'freed_session'
    if session['ended_early']:
        return 'ended_early_session'
    if not session['finished'] and not include_partial:
        return 'unfinished_session'
    return ''


def trial_reason(row, key, build_id):
    if not row.get('clip_id'):
        return 'missing_clip_id'
    if row.get('build_id') != build_id:
        return 'wrong_build'
    if row['clip_id'] not in key:
        return 'not_in_key'
    if boolean(row.get('timed_out')) is True:
        return 'timed_out'
    if row.get('media_error'):
        return 'media_error'
    if boolean(row.get('played_fully')) is not True:
        return 'not_played_fully'
    if row.get('response') not in RESPONSES:
        return 'no_response'
    return ''


def judgements(chosen, key, build_id, include_partial):
    """Every main-trial row of the selected snapshots, joined to the key, with
    inclusion and reasons."""
    rows = []
    for participant, session in sorted(chosen.items()):
        reason = session_reason(session, include_partial)
        seen = set()
        for index, row in enumerate(session['trials']):
            if row.get('trial_id') != 'boundary_judgement' or row.get('trial_role') != 'main':
                continue
            invalid = trial_reason(row, key, build_id)
            exclusion = reason or invalid
            if not exclusion and row['clip_id'] in seen:
                exclusion = 'repeated_clip'
            if not exclusion:
                seen.add(row['clip_id'])
            trial = key.get(row.get('clip_id'), {}) if invalid != 'wrong_build' else {}
            record = dict(participant=participant, snapshot=session['snapshot'], row_index=index,
                          clip_id=row.get('clip_id'), build_id=row.get('build_id'), list_id=row.get('list_id'),
                          list_position=row.get('list_position'), response=row.get('response'),
                          rt_ms=number(row.get('rt')), included=not exclusion, exclusion_reason=exclusion,
                          trial_exclusion_reason=invalid)
            record.update({k: trial.get(k) for k in TRIAL_FIELDS})
            record.update(viewing(row))
            rows.append(record)
    return rows


def majority(k, n):
    if not n:
        return None
    return 'boundary' if k > n / 2 else 'no_boundary' if k < n / 2 else 'tie'


def trial_rows(trials, rows):
    """Per clip in the key: the proportion judging a boundary with a 95% Wilson
    interval, and the majority answer."""
    counts = defaultdict(lambda: [0, 0])
    for row in rows:
        if row['included']:
            counts[row['clip_id']][0] += row['response'] == 'boundary'
            counts[row['clip_id']][1] += 1
    out = []
    for trial_id, trial in sorted(trials.items()):
        k, n = counts[trial_id]
        low, high = wilson(k, n)
        out.append(dict(trial_id=trial_id, **{f: trial.get(f) for f in TRIAL_FIELDS},
                        judgements=n, boundary_n=k, boundary_proportion=k / n if n else None,
                        ci_low=low, ci_high=high, majority=majority(k, n)))
    return out


def source_rows(trials):
    """Secondary measure, per source: the share of judged clips a strict majority
    calls a boundary, with a 95% Wilson interval. Ties count as not boundary."""
    out = []
    for source in SOURCES:
        rows = [t for t in trials if t['source'] == source]
        judged = [t for t in rows if t['judgements']]
        count = sum(t['majority'] == 'boundary' for t in judged)
        low, high = wilson(count, len(judged))
        out.append(dict(source=source, trials=len(rows), trials_judged=len(judged),
                        judgements=sum(t['judgements'] for t in judged), majority_boundary_trials=count,
                        majority_boundary_proportion=count / len(judged) if judged else None,
                        ci_low=low, ci_high=high))
    return out


def footage(trial):
    """The source video a clip shows; keys without `footage` fall back to block/video."""
    return trial.get('footage') or f"{trial.get('block')}/{trial.get('video')}"


def proposals(trial):
    value = number(trial.get('proposals_in_window'))
    return None if value is None else int(value)


def mean(values):
    values = list(values)
    return statistics.fmean(values) if values else None


def difference(means):
    if means['pixel_cut'] is None or means['foil'] is None:
        return None
    return 100 * (means['pixel_cut'] - means['foil'])


class Design:
    """Which clips each analysis compares, fixed from the key before any answer is read."""

    def __init__(self, key):
        self.key = key
        self.by_source = {s: sorted(t for t, row in key.items() if row['source'] == s) for s in SOURCES}
        counts = defaultdict(int)
        for trial_id in self.by_source['pixel_cut']:
            counts[footage(key[trial_id])] += 1
        # Ties go to the first name, so the choice never depends on the answers.
        self.largest_video = min(counts, key=lambda v: (-counts[v], v)) if counts else None
        self.largest_video_clips = counts.get(self.largest_video, 0)
        kinds = defaultdict(lambda: {s: [] for s in SOURCES})
        for source, ids in self.by_source.items():
            for trial_id in ids:
                kinds[footage(key[trial_id])][source].append(trial_id)
        self.shared = {v: k for v, k in sorted(kinds.items()) if all(k[s] for s in SOURCES)}
        self.has_proposal_counts = all(proposals(key[t]) is not None for t in self.by_source['pixel_cut'])

    def clips(self, analysis):
        """{source: clip ids} for a pooled analysis, or None when the key cannot support it."""
        if analysis == 'primary':
            return self.by_source
        if analysis == 'single_proposal':
            if not self.has_proposal_counts:
                return None
            return dict(self.by_source, pixel_cut=[t for t in self.by_source['pixel_cut']
                                                   if proposals(self.key[t]) == 1])
        if analysis == 'without_largest_video':
            return {s: [t for t in ids if footage(self.key[t]) != self.largest_video]
                    for s, ids in self.by_source.items()}
        raise ValueError(analysis)

    def contributing(self, fractions):
        """{video: {source: judged clip ids}} for the shared videos with a judged clip of both kinds.

        Only these videos enter the within-shared-videos estimate, so its coverage counts use them too."""
        out = {}
        for video, groups in self.shared.items():
            judged = {s: [t for t in groups[s] if t in fractions] for s in SOURCES}
            if all(judged[s] for s in SOURCES):
                out[video] = judged
        return out

    def contrast(self, analysis, fractions):
        """(means by source, difference in percentage points) from per-clip yes fractions."""
        if analysis == 'shared_videos':
            per_video = {s: [] for s in SOURCES}
            for groups in self.contributing(fractions).values():
                for s in SOURCES:
                    per_video[s].append(mean(fractions[t] for t in groups[s]))
            means = {s: mean(per_video[s]) for s in SOURCES}
            return means, difference(means)
        clips = self.clips(analysis)
        if clips is None:
            return {s: None for s in SOURCES}, None
        means = {s: mean(fractions[t] for t in ids if t in fractions) for s, ids in clips.items()}
        return means, difference(means)


def votes_by_participant(rows):
    """{participant: (list_id, {clip_id: 1 or 0})} from included judgements."""
    people = {}
    for row in rows:
        if row['included']:
            list_id, votes = people.setdefault(row['participant'], (row.get('list_id'), {}))
            votes[row['clip_id']] = int(row['response'] == 'boundary')
    return people


def fractions_from(people, members):
    counts = defaultdict(lambda: [0, 0])
    for person in members:
        for clip, yes in people[person][1].items():
            counts[clip][0] += yes
            counts[clip][1] += 1
    return {clip: k / n for clip, (k, n) in counts.items()}


def percentile(values, q):
    """Linear-interpolated percentile of a sorted list."""
    if not values:
        return None
    position = q * (len(values) - 1)
    low = int(position)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (position - low)


def resample(design, people, resamples=RESAMPLES, seed=RESAMPLE_SEED):
    """{analysis: sorted differences} from resampling whole participants, with
    replacement, within each list, so each list keeps its size and every
    participant's answers stay together."""
    rng = random.Random(seed)
    lists = defaultdict(list)
    for person, (list_id, _) in sorted(people.items()):
        lists[list_id or ''].append(person)
    draws = {name: [] for name, _ in ANALYSES}
    for _ in range(resamples if people else 0):
        members = [rng.choice(group) for _, group in sorted(lists.items()) for _ in group]
        fractions = fractions_from(people, members)
        for name, _ in ANALYSES:
            value = design.contrast(name, fractions)[1]
            if value is not None:
                draws[name].append(value)
    return {name: sorted(values) for name, values in draws.items()}


def contrast_rows(design, trials, people, resamples=RESAMPLES):
    """The primary contrast and the robustness checks, each with a 95% participant-resampling interval."""
    fractions = {t['trial_id']: t['boundary_proportion'] for t in trials if t['judgements']}
    draws = resample(design, people, resamples)
    out = []
    for name, description in ANALYSES:
        means, diff = design.contrast(name, fractions)
        if name == 'shared_videos':
            # Every key clip of the videos that entered the estimate, judged or not.
            contributing = design.contributing(fractions)
            clips = {s: [t for video in contributing for t in design.shared[video][s]] for s in SOURCES}
        else:
            clips = design.clips(name) or {s: [] for s in SOURCES}
        values = draws[name]
        out.append(dict(
            analysis=name, description=description,
            proposal_mean=means['pixel_cut'], no_proposal_mean=means['foil'], difference_pp=diff,
            ci_low_pp=percentile(values, 0.025), ci_high_pp=percentile(values, 0.975),
            proposal_clips=len(clips['pixel_cut']),
            proposal_clips_judged=sum(t in fractions for t in clips['pixel_cut']),
            no_proposal_clips=len(clips['foil']), no_proposal_clips_judged=sum(t in fractions for t in clips['foil']),
            proposal_judgements=sum(t['judgements'] for t in trials if t['trial_id'] in set(clips['pixel_cut'])),
            no_proposal_judgements=sum(t['judgements'] for t in trials if t['trial_id'] in set(clips['foil'])),
            videos=len(contributing) if name == 'shared_videos' else None,
            videos_eligible=len(design.shared) if name == 'shared_videos' else None,
            dropped_video=design.largest_video if name == 'without_largest_video' else None,
            resamples=resamples if people else 0, resamples_defined=len(values)))
    return out


def without_interrupted(design, key, rows, resamples=RESAMPLES):
    """The primary contrast once more without judgements after an interrupted viewing; descriptive only.
    Empty when no included judgement records how its clip was watched."""
    if not recorded(rows):
        return []
    kept = uninterrupted(rows)
    row = contrast_rows(design, trial_rows(key, kept), votes_by_participant(kept), resamples)[0]
    return [dict(row, analysis='without_interrupted_viewings',
                 description='Descriptive comparison: the primary analysis without interrupted viewings',
                 judgements_removed=sum(r['included'] for r in rows) - len(kept))]


def leave_one_video_out(design, trials):
    """The primary difference recomputed without each source video in turn, and its shift."""
    fractions = {t['trial_id']: t['boundary_proportion'] for t in trials if t['judgements']}
    full = design.contrast('primary', fractions)[1]
    videos = defaultdict(lambda: {s: 0 for s in SOURCES})
    for source, ids in design.by_source.items():
        for trial_id in ids:
            videos[footage(design.key[trial_id])][source] += 1
    out = []
    for video, counts in sorted(videos.items()):
        means = {s: mean(fractions[t] for t in ids if t in fractions and footage(design.key[t]) != video)
                 for s, ids in design.by_source.items()}
        without = difference(means)
        out.append(dict(footage=video, proposal_clips=counts['pixel_cut'], no_proposal_clips=counts['foil'],
                        difference_pp_without=without,
                        shift_pp=None if without is None or full is None else without - full))
    return out


def coverage_rows(rows):
    """Included and excluded main judgements and participants by list and kind of clip."""
    groups = defaultdict(lambda: dict(participants=set(), judgements_included=0, judgements_excluded=0))
    for row in rows:
        if row.get('source') not in SOURCES:
            continue
        group = groups[(row.get('list_id') or '', row['source'])]
        group['participants'].add(row['participant'])
        group['judgements_included' if row['included'] else 'judgements_excluded'] += 1
    return [dict(list_id=list_id, source=source, participants=len(g['participants']),
                 judgements_included=g['judgements_included'], judgements_excluded=g['judgements_excluded'])
            for (list_id, source), g in sorted(groups.items())]


def bonus_eligible(session):
    """The completion bonus goes to every session that finished."""
    return session['finished'] and not session['ended_early'] and not session['freed']


def participant_rows(chosen, groups, include_partial):
    out = []
    for participant, session in sorted(chosen.items()):
        clips = [r for r in session['trials'] if r.get('trial_id') == 'boundary_judgement']
        practice = [r for r in clips if r.get('trial_role') == 'practice']
        attention = [r for r in clips if r.get('trial_role') == 'attention_check']
        # Exports from before the examples recorded this leave it unknown.
        examples = [boolean(r.get('played_fully')) for r in session['trials'] if r.get('trial_id') == 'example']

        def matching(items):
            """Answers that match the intended answer; descriptive, never a grade."""
            return sum(r.get('response') == r.get('expected_response') for r in items if r.get('response') in RESPONSES)
        start, end = timestamp(session['started_at']), timestamp(session['finished_at'])
        elapsed = max([number(r.get('time_elapsed')) or 0 for r in session['trials']] or [0]) / 1000
        out.append(dict(
            participant=participant, list_id=next((r.get('list_id') for r in session['trials'] if r.get('list_id')), None),
            export_snapshots=len(groups[participant]), finished=session['finished'], ended_early=session['ended_early'],
            freed=session['freed'], exclusion_reason=session_reason(session, include_partial),
            practice_total=len(practice), practice_matching=matching(practice),
            practice_agreement=matching(practice) / len(practice) if practice else None,
            attention_total=len(attention), attention_matching=matching(attention),
            examples_not_played_fully=None if None in examples or not examples else examples.count(False),
            timed_out_clips=sum(boolean(r.get('timed_out')) is True for r in clips),
            completion_seconds=(end - start) if session['finished'] and start is not None and end is not None and end >= start
            else (elapsed if session['finished'] and elapsed else None),
            bonus_eligible=bonus_eligible(session)))
    return out


def bonus_lines(chosen, people, amount):
    """Prolific bulk bonus lines, `PROLIFIC_PID,amount`, for eligible participants."""
    return [f'{chosen[p["participant"]]["pid"]},{amount:.2f}' for p in people
            if p['bonus_eligible'] and chosen[p['participant']]['pid']]


def fmt(value, digits=2):
    if value is None:
        return 'NA'
    return f'{value:.{digits}f}' if isinstance(value, float) else str(value)


def pct(value, digits=1):
    return 'NA' if value is None else f'{100 * value:.{digits}f}%'


def pp(value, digits=1):
    return 'NA' if value is None else f'{value:+.{digits}f}'


def report(contrasts, comparison, shifts, coverage, sources, trials, people, rows, include_partial, bonuses, amount):
    included = [p for p in people if not p['exclusion_reason']]
    reasons = defaultdict(int)
    for row in rows:
        if row['exclusion_reason']:
            reasons[row['exclusion_reason']] += 1
    lines = ['# Event boundary pilot results', '',
             'Question: when the pixel-based cut detector proposes a transition in a short movie clip, do people '
             'judge that an event boundary occurred, compared with clips where it proposes none?', '',
             'Scope: a window-level association between detector proposals and boundary judgements in these sampled '
             'three-second clips under these instructions. A yes can refer to anything in the clip, so this is not '
             'agreement at the exact proposed moment, detector accuracy, recall, specificity, or how often boundaries '
             'occur in movies.', '',
             f'Participants exported: {len(people)}; included: {len(included)}'
             f'{" (partial sessions admitted)" if include_partial else ""}. '
             f'Main judgements included: {sum(r["included"] for r in rows)} of {len(rows)}'
             + (f' (excluded: {", ".join(f"{k} {v}" for k, v in sorted(reasons.items()))})' if reasons else '') + '.', '']
    primary = contrasts[0]
    lines += ['## Primary: difference in yes rates', '',
              'Each clip\'s share of valid judgements saying "Event boundary", averaged with equal weight over the '
              'clips of each kind; proposed transition minus no proposal, in percentage points. The 95% interval '
              f'resamples whole participants within each list ({primary["resamples"]} draws, fixed seed) and is '
              'conditional on these clips; with few participants per list it is approximate.', '',
              '| Analysis | Proposed transition | No proposal | Difference (pp) | 95% interval (pp) | Clips judged |',
              '|---|---|---|---|---|---|']
    for c in contrasts:
        label = c['description'] + (
            f' ({c["videos"]} of {c["videos_eligible"]} videos contributed)' if c['videos'] is not None else '') + (
            f' (drops {c["dropped_video"]})' if c['dropped_video'] else '')
        lines.append(f"| {'**Primary.** ' if c['analysis'] == 'primary' else ''}{label} | {pct(c['proposal_mean'])} | "
                     f"{pct(c['no_proposal_mean'])} | {pp(c['difference_pp'])} | "
                     f"{pp(c['ci_low_pp'])} to {pp(c['ci_high_pp'])} | "
                     f"{c['proposal_clips_judged']}/{c['proposal_clips']} and "
                     f"{c['no_proposal_clips_judged']}/{c['no_proposal_clips']} |")
    unjudged = [t['trial_id'] for t in trials if not t['judgements']]
    lines += ['', 'The three rows after the primary one are the prespecified robustness checks. '
              'Clips nobody judged validly stay missing, never zero'
              + (f'; {len(unjudged)} clip(s) have no valid judgement.' if unjudged else '; every clip was judged.'), '']
    lines += ['## Interrupted viewings (descriptive comparison)', '', *viewing_summary(rows), '']
    for c in comparison:
        lines += [f'Without the {c["judgements_removed"]} judgements after an interrupted viewing, the difference is '
                  f'{pp(c["difference_pp"])} pp (95% interval {pp(c["ci_low_pp"])} to {pp(c["ci_high_pp"])}; proposed transition '
                  f'{pct(c["proposal_mean"])}, no proposal {pct(c["no_proposal_mean"])}), against '
                  f'{pp(primary["difference_pp"])} pp in the primary analysis. The primary analysis keeps every valid '
                  'judgement; this comparison replaces nothing.', '']
    defined = [s for s in shifts if s['shift_pp'] is not None]
    lines += ['## Leave one video out', '']
    if defined:
        low, high = min(defined, key=lambda s: s['shift_pp']), max(defined, key=lambda s: s['shift_pp'])
        lines += [f'Dropping one source video at a time moves the primary difference by {pp(low["shift_pp"])} '
                  f'({low["footage"]}) to {pp(high["shift_pp"])} ({high["footage"]}) percentage points, '
                  f'across {len(defined)} videos. Every shift is in leave_one_video_out.csv.', '']
    else:
        lines += ['Not estimable from these judgements.', '']
    lines += ['## Valid judgements by list', '', '| List | Kind | Participants | Included | Excluded |', '|---|---|---|---|---|']
    lines += [f"| {c['list_id'] or 'NA'} | {NAMES[c['source']]} | {c['participants']} | {c['judgements_included']} | "
              f"{c['judgements_excluded']} |" for c in coverage]
    lines += ['', '## Secondary: share of clips a majority calls a boundary', '',
              '| Clips | Judged | Judgements | Majority "boundary" (95% CI) |', '|---|---|---|---|']
    for s in sources:
        lines.append(f"| {NAMES[s['source']]} | {s['trials_judged']}/{s['trials']} | {s['judgements']} | "
                     f"{s['majority_boundary_trials']} = {fmt(s['majority_boundary_proportion'])} "
                     f"({fmt(s['ci_low'])}–{fmt(s['ci_high'])}) |")
    lines += ['', 'Ties count as not boundary. The Wilson interval treats clips as independent, which shared viewers, '
              'videos and footage do not justify. Per-clip proportions with 95% Wilson intervals are in trials.csv.', '',
              '## Participants', '', '| Measure | Value |', '|---|---|']
    practice = [p['practice_agreement'] for p in included if p['practice_agreement'] is not None]
    lines += [f'| Mean practice answers matching ours | {fmt(statistics.fmean(practice) if practice else None)} |',
              f'| All control items matching the intended answer | {sum(bool(p["attention_total"]) and p["attention_matching"] == p["attention_total"] for p in included)} of {len(included)} |',
              f'| Participants with an example clip that failed or did not play to its end | {sum((p["examples_not_played_fully"] or 0) > 0 for p in included)} of {sum(p["examples_not_played_fully"] is not None for p in included)} recorded |',
              f'| Participants with a timed-out clip | {sum(p["timed_out_clips"] > 0 for p in included)} |',
              f'| Median completion (s) | {fmt(statistics.median([p["completion_seconds"] for p in included if p["completion_seconds"]]) if any(p["completion_seconds"] for p in included) else None, 0)} |',
              '', 'Practice answers and the four control items (called attention checks in the data) are descriptive. '
              'They are never used to exclude a participant, reject a submission or reduce pay. Both yes control '
              'items are obvious splices, so answering yes to every cut matches all four. '
              'Sessions that ended for inactivity, were freed, or (by default) did not finish are excluded; '
              'timed-out, unplayed or failed clips are excluded trial by trial.', '',
              '## Completion bonus', '']
    finished = f'{sum(p["bonus_eligible"] for p in people)} of {len(people)} participants finished.'
    if bonuses is None:
        lines += [f'{finished} This export names participants by session pseudonym, not Prolific ID, so no '
                  'bonus.csv is written. After approving submissions, the operator pays the completion '
                  'bonus with `dbdeploy bonus prepare` and then `dbdeploy bonus pay`.', '']
    else:
        lines += [f'{finished} bonus.csv holds {len(bonuses)} lines (`PROLIFIC_PID,{amount:.2f}`) for '
                  'Prolific\'s bulk bonus.', '']
    return '\n'.join(lines)


def run(export, key, out, bonus_usd=None, include_partial=False, resamples=RESAMPLES):
    """Scores `export` into `out`. A dbdeploy export gets no bonus.csv: its sessions carry
    pseudonyms, and the operator pays the bonus with dbdeploy's own commands. An export
    that carries Prolific IDs needs `bonus_usd`."""
    out = Path(out)
    if out.resolve().is_relative_to(REPOSITORY):
        raise SystemExit(f'{out} is inside the repository; write results to a private folder outside it.')
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f'{out} is not empty')
    trial_key, build_id = load_key(key)
    sessions = read_sessions(export)
    pseudonymous = any(s['pseudonymous'] for s in sessions)
    if not pseudonymous and not (bonus_usd or 0) > 0:
        raise SystemExit('The completion bonus must be a positive amount in US dollars.')
    out.mkdir(parents=True, exist_ok=True)
    chosen, groups = select(sessions)
    rows = judgements(chosen, trial_key, build_id, include_partial)
    trials = trial_rows(trial_key, rows)
    sources = source_rows(trials)
    design = Design(trial_key)
    contrasts = contrast_rows(design, trials, votes_by_participant(rows), resamples)
    comparison = without_interrupted(design, trial_key, rows, resamples)
    shifts = leave_one_video_out(design, trials)
    coverage = coverage_rows(rows)
    people = participant_rows(chosen, groups, include_partial)
    bonuses = None if pseudonymous else bonus_lines(chosen, people, bonus_usd)
    write_csv(out / 'judgements.csv', rows, ('participant',))
    write_csv(out / 'trials.csv', trials, ('trial_id',))
    write_csv(out / 'contrast.csv', contrasts)
    write_csv(out / 'uninterrupted.csv', comparison, ('analysis',))
    write_csv(out / 'leave_one_video_out.csv', shifts, ('footage',))
    write_csv(out / 'coverage.csv', coverage, ('list_id',))
    write_csv(out / 'sources.csv', sources)
    write_csv(out / 'participants.csv', people, ('participant',))
    if bonuses is not None:
        (out / 'bonus.csv').write_text(''.join(line + '\n' for line in bonuses))
    (out / 'report.md').write_text(report(contrasts, comparison, shifts, coverage, sources, trials, people, rows,
                                          include_partial, bonuses, bonus_usd))
    hashes = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in input_files(export)}
    hashes['key'] = hashlib.sha256(Path(key).read_bytes()).hexdigest()
    (out / 'provenance.json').write_text(json.dumps(dict(
        method=METHOD_VERSION, python=platform.python_version(), include_partial=include_partial,
        build_id=build_id, bonus_usd=None if pseudonymous else bonus_usd, resamples=resamples,
        resample_seed=RESAMPLE_SEED,
        input_sha256=hashes), indent=1))
    return dict(rows=rows, trials=trials, sources=sources, contrasts=contrasts, comparison=comparison, shifts=shifts, coverage=coverage,
                participants=people, bonus=bonuses)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--export', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--key', required=True, type=Path, help="the build's private key.csv")
    parser.add_argument('--bonus-usd', type=float,
                        help='completion bonus per finished participant, as promised in the study; '
                             'not used for a dbdeploy export')
    parser.add_argument('--include-partial', action='store_true', help='also score valid trials of unfinished sessions')
    args = parser.parse_args(argv)
    run(args.export, args.key, args.out, args.bonus_usd, args.include_partial)
    print((args.out / 'report.md').read_text())


if __name__ == '__main__':
    main()
