"""Score event boundary pilot exports.

    python3 -m analysis.event_boundary --export /private/export \\
        --key /private/build/key.csv --bonus-usd 0.80 --out /private/results

The pilot asks one question: when the pixel-based cut detector proposes a
transition, do people judge that moment to be an event boundary, compared with
clips where it proposes none? Reads a dbdeploy export directory, Experiment
Factory result JSON, or a directory of session records (the local demo's
--save-dir), and the build's private key.csv, which says which trial IDs hold a
proposed cut. Writes CSV tables, report.md and the completion bonus list into a
new or empty --out folder. Standard library only.
"""
import argparse
import csv
import hashlib
import json
import platform
import statistics
from collections import defaultdict
from pathlib import Path

from .__main__ import write_csv
from .loader import boolean, decode, input_files, number, timestamp
from .scoring import wilson

METHOD_VERSION = 'event-boundary-analysis-v2'
REPOSITORY = Path(__file__).resolve().parents[1]
RESPONSES = ('boundary', 'no_boundary')
# Trial sources in report order: proposed cuts, then clips with no proposed cut.
SOURCES = ('pixel_cut', 'foil')
# Key fields copied into the judgement and trial tables.
TRIAL_FIELDS = ('source', 'block', 'video', 'candidate_frame', 'candidate_time', 'cut_offset_s',
                'clip_start', 'clip_end')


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
    return dict(participant=hashlib.sha256(('event-boundary:' + str(identity)).encode()).hexdigest()[:20],
                pid=pid, snapshot=index + 1, trials=trials, finished=finished, ended_early=ended,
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
            rows.append(record)
    return rows


def majority(k, n):
    if not n:
        return None
    return 'boundary' if k > n / 2 else 'no_boundary' if k < n / 2 else 'tie'


def trial_rows(trials, rows):
    """Per proposed cut or no-cut clip in the key: the proportion judging a
    boundary with a 95% Wilson interval, and the majority answer."""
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
    """Per source: the share of judged trials a majority judges to be boundaries, with a 95% interval."""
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


def bonus_eligible(session):
    """The completion bonus goes to every session that finished."""
    return session['finished'] and not session['ended_early'] and not session['freed']


def participant_rows(chosen, groups, include_partial):
    out = []
    for participant, session in sorted(chosen.items()):
        clips = [r for r in session['trials'] if r.get('trial_id') == 'boundary_judgement']
        practice = [r for r in clips if r.get('trial_role') == 'practice']
        attention = [r for r in clips if r.get('trial_role') == 'attention_check']

        def correct(items):
            return sum(r.get('response') == r.get('expected_response') for r in items if r.get('response') in RESPONSES)
        start, end = timestamp(session['started_at']), timestamp(session['finished_at'])
        elapsed = max([number(r.get('time_elapsed')) or 0 for r in session['trials']] or [0]) / 1000
        out.append(dict(
            participant=participant, list_id=next((r.get('list_id') for r in session['trials'] if r.get('list_id')), None),
            export_snapshots=len(groups[participant]), finished=session['finished'], ended_early=session['ended_early'],
            freed=session['freed'], exclusion_reason=session_reason(session, include_partial),
            practice_total=len(practice), practice_correct=correct(practice),
            practice_accuracy=correct(practice) / len(practice) if practice else None,
            attention_total=len(attention), attention_correct=correct(attention),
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


def report(sources, trials, people, rows, include_partial, bonuses, amount):
    included = [p for p in people if not p['exclusion_reason']]
    reasons = defaultdict(int)
    for row in rows:
        if row['exclusion_reason']:
            reasons[row['exclusion_reason']] += 1
    lines = ['# Event boundary pilot results', '',
             'Question: when the pixel-based cut detector proposes a transition, do people judge that moment to be '
             'an event boundary, compared with clips where it proposes none?', '',
             f'Participants exported: {len(people)}; included: {len(included)}'
             f'{" (partial sessions admitted)" if include_partial else ""}. '
             f'Main judgements included: {sum(r["included"] for r in rows)} of {len(rows)}'
             + (f' (excluded: {", ".join(f"{k} {v}" for k, v in sorted(reasons.items()))})' if reasons else '') + '.', '',
             '## Share of clips a majority judges to be a boundary', '',
             '| Clips | Judged | Judgements | Majority "boundary" (95% CI) |', '|---|---|---|---|']
    names = {'pixel_cut': 'Proposed cuts', 'foil': 'No proposed cut'}
    for s in sources:
        lines.append(f"| {names[s['source']]} | {s['trials_judged']}/{s['trials']} | {s['judgements']} | "
                     f"{s['majority_boundary_trials']} = {fmt(s['majority_boundary_proportion'])} "
                     f"({fmt(s['ci_low'])}–{fmt(s['ci_high'])}) |")
    lines += ['', 'Ties count as not boundary. Per-clip proportions with 95% Wilson intervals are in trials.csv.', '',
              '## Participants', '', '| Measure | Value |', '|---|---|']
    practice = [p['practice_accuracy'] for p in included if p['practice_accuracy'] is not None]
    lines += [f'| Mean practice accuracy | {fmt(statistics.fmean(practice) if practice else None)} |',
              f'| All attention checks correct | {sum(bool(p["attention_total"]) and p["attention_correct"] == p["attention_total"] for p in included)} of {len(included)} |',
              f'| Participants with a timed-out clip | {sum(p["timed_out_clips"] > 0 for p in included)} |',
              f'| Median completion (s) | {fmt(statistics.median([p["completion_seconds"] for p in included if p["completion_seconds"]]) if any(p["completion_seconds"] for p in included) else None, 0)} |',
              '', 'Practice accuracy and attention checks are reported, never used to exclude anyone automatically. '
              'Sessions that ended for inactivity, were freed, or (by default) did not finish are excluded; '
              'timed-out, unplayed or failed clips are excluded trial by trial.', '',
              '## Completion bonus', '',
              f'{sum(p["bonus_eligible"] for p in people)} of {len(people)} participants finished. bonus.csv holds '
              f'{len(bonuses)} lines (`PROLIFIC_PID,{amount:.2f}`) for Prolific\'s bulk bonus.', '']
    return '\n'.join(lines)


def run(export, key, out, bonus_usd, include_partial=False):
    if not bonus_usd > 0:
        raise SystemExit('The completion bonus must be a positive amount in US dollars.')
    out = Path(out)
    if out.resolve().is_relative_to(REPOSITORY):
        raise SystemExit(f'{out} is inside the repository; write results to a private folder outside it.')
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f'{out} is not empty')
    trial_key, build_id = load_key(key)
    out.mkdir(parents=True, exist_ok=True)
    sessions = read_sessions(export)
    chosen, groups = select(sessions)
    rows = judgements(chosen, trial_key, build_id, include_partial)
    trials = trial_rows(trial_key, rows)
    sources = source_rows(trials)
    people = participant_rows(chosen, groups, include_partial)
    bonuses = bonus_lines(chosen, people, bonus_usd)
    write_csv(out / 'judgements.csv', rows, ('participant',))
    write_csv(out / 'trials.csv', trials, ('trial_id',))
    write_csv(out / 'sources.csv', sources)
    write_csv(out / 'participants.csv', people, ('participant',))
    (out / 'bonus.csv').write_text(''.join(line + '\n' for line in bonuses))
    (out / 'report.md').write_text(report(sources, trials, people, rows, include_partial, bonuses, bonus_usd))
    hashes = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in input_files(export)}
    hashes['key'] = hashlib.sha256(Path(key).read_bytes()).hexdigest()
    (out / 'provenance.json').write_text(json.dumps(dict(
        method=METHOD_VERSION, python=platform.python_version(), include_partial=include_partial,
        build_id=build_id, bonus_usd=bonus_usd, input_sha256=hashes), indent=1))
    return dict(rows=rows, trials=trials, sources=sources, participants=people, bonus=bonuses)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--export', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--key', required=True, type=Path, help="the build's private key.csv")
    parser.add_argument('--bonus-usd', required=True, type=float,
                        help='completion bonus per finished participant, as promised in the study')
    parser.add_argument('--include-partial', action='store_true', help='also score valid trials of unfinished sessions')
    args = parser.parse_args(argv)
    run(args.export, args.key, args.out, args.bonus_usd, args.include_partial)
    print((args.out / 'report.md').read_text())


if __name__ == '__main__':
    main()
