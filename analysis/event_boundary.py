"""Score event boundary pilot exports.

    python3 -m analysis.event_boundary --export /private/export \\
        --key /private/build/key.csv --out /private/results

Reads a dbdeploy export directory, Experiment Factory result JSON, or a
directory of session records (the local demo's --save-dir), and the build's
private key.csv, which gives each trial ID's source, video and cut properties.
Writes CSV tables, report.md and the completion bonus list into a new or empty
--out folder. Standard library only.
"""
import argparse
import csv
import hashlib
import json
import math
import platform
import statistics
from collections import defaultdict
from pathlib import Path

from .__main__ import write_csv
from .loader import boolean, decode, input_files, number, timestamp
from .scoring import wilson

METHOD_VERSION = 'event-boundary-analysis-v1'
RESPONSES = ('boundary', 'no_boundary')
# Trial sources in report order; any other source in the key follows them.
SOURCES = ('pixel_cut', 'foil')
# Properties whose relation to boundary judgements is summarized.
PROPERTIES = ('time_since_previous_cut', 'time_to_next_cut', 'segment_before', 'segment_after',
              'nearest_cut_distance', 'cuts_in_window', 'video_cut_count', 'cut_offset_s', 'candidate_time')
# Key fields copied into the judgement and trial tables.
TRIAL_FIELDS = ('source', 'block', 'video', 'candidate_frame', 'candidate_time', 'context_seconds', 'clip_start',
                'clip_end', 'fps', 'video_has_cuts', 'cut_index') + PROPERTIES[:-1]
# The completion bonus goes to finished sessions with at least this share of
# attention checks answered correctly (3 of 4 in the pilot).
BONUS_ATTENTION_SHARE = 0.75


def load_key(path):
    """The build's key.csv: {trial_id: row}."""
    with open(path, newline='', encoding='utf-8') as handle:
        rows = list(csv.DictReader(handle))
    if not rows or not {'trial_id', 'source'} <= set(rows[0]):
        raise ValueError(f'{path} is not an event boundary trial key (trial_id, source, ...)')
    return {row['trial_id']: row for row in rows}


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


def trial_reason(row, key):
    if not row.get('clip_id'):
        return 'missing_clip_id'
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


def judgements(chosen, key, include_partial):
    """Every main-trial row of the selected snapshots, joined to the key, with
    inclusion and reasons."""
    rows = []
    for participant, session in sorted(chosen.items()):
        reason = session_reason(session, include_partial)
        seen = set()
        for index, row in enumerate(session['trials']):
            if row.get('trial_id') != 'boundary_judgement' or row.get('trial_role') != 'main':
                continue
            invalid = trial_reason(row, key)
            exclusion = reason or invalid
            if not exclusion and row['clip_id'] in seen:
                exclusion = 'repeated_clip'
            if not exclusion:
                seen.add(row['clip_id'])
            record = dict(participant=participant, snapshot=session['snapshot'], row_index=index,
                          clip_id=row.get('clip_id'), list_id=row.get('list_id'), list_position=row.get('list_position'),
                          response=row.get('response'), rt_ms=number(row.get('rt')),
                          included=not exclusion, exclusion_reason=exclusion, trial_exclusion_reason=invalid)
            record.update({k: key.get(row.get('clip_id'), {}).get(k) for k in TRIAL_FIELDS})
            rows.append(record)
    return rows


def pairwise(k, n):
    return (k * (k - 1) + (n - k) * (n - k - 1)) / (n * (n - 1)) if n >= 2 else None


def trial_rows(trials, rows):
    """Per candidate or foil in the key: boundary proportion, interval, majority and agreement."""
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
                        ci_low=low, ci_high=high,
                        majority='boundary' if n and k > n / 2 else 'no_boundary' if n and k < n / 2 else ('tie' if n else None),
                        pairwise_agreement=pairwise(k, n), low_coverage=n < 3))
    return out


def kappa(rows):
    """Fleiss-type kappa for unequal rater counts, over trials judged at least twice."""
    rated = [r for r in rows if r['judgements'] >= 2]
    if not rated:
        return None, None, 0
    observed = statistics.fmean(r['pairwise_agreement'] for r in rated)
    p = sum(r['boundary_n'] for r in rated) / sum(r['judgements'] for r in rated)
    expected = p * p + (1 - p) * (1 - p)
    return observed, (observed - expected) / (1 - expected) if expected < 1 else None, len(rated)


def present_sources(trials):
    found = {t['source'] for t in trials if t['source']}
    return [s for s in SOURCES if s in found] + sorted(found - set(SOURCES))


def source_rows(trials):
    out = []
    for source in present_sources(trials) + ['all']:
        rows = [t for t in trials if source == 'all' or t['source'] == source]
        judged = [t for t in rows if t['judgements']]
        k, n = sum(t['boundary_n'] for t in judged), sum(t['judgements'] for t in judged)
        majority = sum(t['majority'] == 'boundary' for t in judged)
        low, high = wilson(k, n)
        mlow, mhigh = wilson(majority, len(judged))
        observed, fleiss, rated = kappa(rows)
        out.append(dict(source=source, trials=len(rows), trials_judged=len(judged), judgements=n, boundary_n=k,
                        pooled_boundary_proportion=k / n if n else None, pooled_ci_low=low, pooled_ci_high=high,
                        mean_trial_proportion=statistics.fmean(t['boundary_proportion'] for t in judged) if judged else None,
                        majority_boundary_trials=majority,
                        majority_boundary_proportion=majority / len(judged) if judged else None,
                        majority_ci_low=mlow, majority_ci_high=mhigh,
                        trials_with_2plus=rated, mean_pairwise_agreement=observed, fleiss_kappa=fleiss))
    return out


def ranks(values):
    order = sorted(range(len(values)), key=lambda i: values[i])
    result = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for m in range(i, j + 1):
            result[order[m]] = (i + j) / 2 + 1
        i = j + 1
    return result


def spearman(xs, ys):
    if len(xs) < 3:
        return None
    rx, ry = ranks(xs), ranks(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    sx = math.sqrt(sum((x - mx) ** 2 for x in rx))
    sy = math.sqrt(sum((y - my) ** 2 for y in ry))
    return sum((x - mx) * (y - my) for x, y in zip(rx, ry)) / (sx * sy) if sx and sy else None


def property_rows(trials):
    """Spearman correlation of each property with the boundary proportion, and
    pooled proportions in thirds of its range, or per value for counts and
    properties with four values or fewer, plus 'none' where it is absent."""
    out = []
    for source in present_sources(trials):
        judged = [t for t in trials if t['source'] == source and t['judgements']]
        for prop in PROPERTIES:
            present = [t for t in judged if number(t.get(prop)) is not None]
            values = sorted(number(t[prop]) for t in present)
            rho = spearman([number(t[prop]) for t in present], [t['boundary_proportion'] for t in present])
            if source == 'pixel_cut' and prop == 'nearest_cut_distance':
                continue  # always 0 for a candidate
            bins, distinct = [], sorted(set(values))
            if 0 < len(distinct) <= 4:
                bins = [(f'={v:g}', [t for t in present if number(t[prop]) == v]) for v in distinct]
            elif values and all(v == int(v) for v in values):
                # Counts: one bin per value, the fourth and above together.
                bins = [(f'={v:g}', [t for t in present if number(t[prop]) == v]) for v in distinct[:3]]
                bins.append((f'>={distinct[3]:g}', [t for t in present if number(t[prop]) >= distinct[3]]))
            elif values:
                cuts = [values[len(values) // 3], values[2 * len(values) // 3]]
                for name, test in (('low', lambda v: v < cuts[0]), ('middle', lambda v: cuts[0] <= v < cuts[1]),
                                   ('high', lambda v: v >= cuts[1])):
                    bins.append((name, [t for t in present if test(number(t[prop]))]))
            bins.append(('none', [t for t in judged if number(t.get(prop)) is None]))
            for name, members in bins:
                if not members:
                    continue
                k, n = sum(t['boundary_n'] for t in members), sum(t['judgements'] for t in members)
                low, high = wilson(k, n)
                vals = [number(t.get(prop)) for t in members if number(t.get(prop)) is not None]
                out.append(dict(source=source, property=prop, spearman_rho=rho, rho_trials=len(present), bin=name,
                                bin_min=min(vals) if vals else None, bin_max=max(vals) if vals else None,
                                trials=len(members), judgements=n, boundary_n=k,
                                boundary_proportion=k / n if n else None, ci_low=low, ci_high=high))
    return out


def dprime(hits, h_n, fas, f_n):
    """Log-linear corrected d' (Hautus, 1995); missing without both trial types."""
    if not h_n or not f_n:
        return None
    nd = statistics.NormalDist()
    return nd.inv_cdf((hits + 0.5) / (h_n + 1)) - nd.inv_cdf((fas + 0.5) / (f_n + 1))


def participant_rows(chosen, groups, rows, include_partial):
    out = []
    for participant, session in sorted(chosen.items()):
        clips = [r for r in session['trials'] if r.get('trial_id') == 'boundary_judgement']
        practice = [r for r in clips if r.get('trial_role') == 'practice']
        attention = [r for r in clips if r.get('trial_role') == 'attention_check']
        main = [r for r in clips if r.get('trial_role') == 'main']
        mine = [r for r in rows if r['participant'] == participant and r['included']]
        hits = [r for r in mine if r['source'] == 'pixel_cut']
        fas = [r for r in mine if r['source'] == 'foil']
        h = sum(r['response'] == 'boundary' for r in hits)
        f = sum(r['response'] == 'boundary' for r in fas)

        def correct(items):
            return sum(r.get('response') == r.get('expected_response') for r in items if r.get('response') in RESPONSES)
        start, end = timestamp(session['started_at']), timestamp(session['finished_at'])
        elapsed = max([number(r.get('time_elapsed')) or 0 for r in session['trials']] or [0]) / 1000
        rts = [r['rt_ms'] for r in mine if r['rt_ms'] is not None]
        out.append(dict(
            participant=participant, list_id=next((r.get('list_id') for r in session['trials'] if r.get('list_id')), None),
            export_snapshots=len(groups[participant]), finished=session['finished'], ended_early=session['ended_early'],
            freed=session['freed'], exclusion_reason=session_reason(session, include_partial),
            practice_total=len(practice), practice_correct=correct(practice),
            practice_accuracy=correct(practice) / len(practice) if practice else None,
            attention_total=len(attention), attention_correct=correct(attention),
            attention_all_correct=bool(attention) and correct(attention) == len(attention),
            main_trials=len(main), included_main=len(mine),
            timed_out_clips=sum(boolean(r.get('timed_out')) is True for r in clips),
            media_errors=sum(bool(r.get('media_error')) for r in clips),
            not_played_fully=sum(boolean(r.get('played_fully')) is not True and not r.get('media_error') for r in clips),
            candidate_boundary_rate=h / len(hits) if hits else None, foil_boundary_rate=f / len(fas) if fas else None,
            dprime=dprime(h, len(hits), f, len(fas)), median_rt_ms=statistics.median(rts) if rts else None,
            bonus_eligible=bonus_eligible(session, len(attention), correct(attention)),
            completion_bonus_usd=next((number(r['completion_bonus_usd']) for r in session['trials']
                                       if number(r.get('completion_bonus_usd')) is not None), None),
            completion_seconds=(end - start) if session['finished'] and start is not None and end is not None and end >= start
            else (elapsed if session['finished'] and elapsed else None)))
    return out


def bonus_eligible(session, attention_total, attention_correct):
    """Finished, and at least BONUS_ATTENTION_SHARE of the attention checks correct."""
    return (session['finished'] and not session['ended_early'] and not session['freed'] and attention_total > 0
            and attention_correct >= BONUS_ATTENTION_SHARE * attention_total)


def bonus_lines(chosen, people):
    """Prolific bulk bonus lines, `PROLIFIC_PID,amount`, for eligible participants."""
    lines = []
    for person in people:
        pid = chosen[person['participant']]['pid']
        if person['bonus_eligible'] and pid and person['completion_bonus_usd'] is not None:
            lines.append(f'{pid},{person["completion_bonus_usd"]:.2f}')
    return lines


def fmt(value, digits=2):
    if value is None:
        return 'NA'
    return f'{value:.{digits}f}' if isinstance(value, float) else str(value)


def report(sources, trials, properties, people, rows, include_partial, bonuses):
    included = [p for p in people if not p['exclusion_reason']]
    lines = ['# Event boundary pilot results', '',
             f'Participants exported: {len(people)}; included: {len(included)}'
             f'{" (partial sessions admitted)" if include_partial else ""}. '
             f'Main judgements included: {sum(r["included"] for r in rows)} of {len(rows)}.', '',
             '## Boundary judgements by source', '',
             '| Source | Trials judged | Judgements | Pooled "boundary" (95% CI) | Mean per trial | Majority boundary (95% CI) | Pairwise agreement | Kappa |',
             '|---|---|---|---|---|---|---|---|']
    for s in sources:
        lines.append(f"| {s['source']} | {s['trials_judged']}/{s['trials']} | {s['judgements']} | "
                     f"{fmt(s['pooled_boundary_proportion'])} ({fmt(s['pooled_ci_low'])}–{fmt(s['pooled_ci_high'])}) | "
                     f"{fmt(s['mean_trial_proportion'])} | {s['majority_boundary_trials']} = {fmt(s['majority_boundary_proportion'])} "
                     f"({fmt(s['majority_ci_low'])}–{fmt(s['majority_ci_high'])}) | {fmt(s['mean_pairwise_agreement'])} | {fmt(s['fleiss_kappa'])} |")
    lines += ['', 'Pooled intervals treat judgements as independent; repeated raters and clips are not modelled. '
              'Majority intervals have one observation per trial. Ties count as not boundary.', '',
              '## Cut properties (candidates)', '',
              'Proportion judging a boundary by thirds of each property (low, middle, high), or by value.', '',
              '| Property | Spearman rho | Trials | Proportion "boundary" by bin (trials) |', '|---|---|---|---|']
    for prop in PROPERTIES:
        sub = [p for p in properties if p['source'] == 'pixel_cut' and p['property'] == prop]
        if not sub:
            continue
        cells = '; '.join(f"{p['bin']}: {fmt(p['boundary_proportion'])} ({p['trials']})" for p in sub)
        lines.append(f"| {prop} | {fmt(sub[0]['spearman_rho'])} | {sub[0]['rho_trials']} | {cells} |")
    lines += ['', '## Participant quality', '', '| Measure | Value |', '|---|---|']
    def mean(key):
        values = [p[key] for p in included if p[key] is not None]
        return statistics.fmean(values) if values else None
    lines += [f'| Mean practice accuracy | {fmt(mean("practice_accuracy"))} |',
              f'| All attention checks correct | {sum(p["attention_all_correct"] for p in included)} of {len(included)} |',
              f'| Participants with a timed-out clip | {sum(p["timed_out_clips"] > 0 for p in included)} |',
              f'| Mean candidate "boundary" rate | {fmt(mean("candidate_boundary_rate"))} |',
              f'| Mean foil "boundary" rate | {fmt(mean("foil_boundary_rate"))} |',
              f'| Mean d\u2032 | {fmt(mean("dprime"))} |',
              f'| Median completion (s) | {fmt(statistics.median([p["completion_seconds"] for p in included if p["completion_seconds"]]) if any(p["completion_seconds"] for p in included) else None, 0)} |',
              '', 'Practice accuracy and attention checks are reported, never used to exclude anyone automatically. '
              'Sessions that ended for inactivity, were freed, or (by default) did not finish are excluded; '
              'timed-out, unplayed or failed clips are excluded trial by trial.', '']
    low = [t for t in trials if t['source'] == 'pixel_cut' and t['judgements'] and t['majority'] != 'boundary']
    lines += [f'Candidates without a boundary majority: {len(low)}. See trials.csv.', '',
              '## Completion bonus', '',
              f'{sum(p["bonus_eligible"] for p in people)} of {len(people)} participants finished with at least '
              f'{BONUS_ATTENTION_SHARE:.0%} of attention checks correct. bonus.csv holds {len(bonuses)} lines '
              '(`PROLIFIC_PID,amount`) for Prolific\'s bulk bonus.', '']
    return '\n'.join(lines)


def run(export, key, out, include_partial=False):
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f'{out} is not empty')
    out.mkdir(parents=True, exist_ok=True)
    trial_key = load_key(key)
    sessions = read_sessions(export)
    chosen, groups = select(sessions)
    rows = judgements(chosen, trial_key, include_partial)
    trials = trial_rows(trial_key, rows)
    sources = source_rows(trials)
    properties = property_rows(trials)
    people = participant_rows(chosen, groups, rows, include_partial)
    bonuses = bonus_lines(chosen, people)
    write_csv(out / 'judgements.csv', rows, ('participant',))
    write_csv(out / 'trials.csv', trials, ('trial_id',))
    write_csv(out / 'sources.csv', sources)
    write_csv(out / 'properties.csv', properties, ('source',))
    write_csv(out / 'participants.csv', people, ('participant',))
    (out / 'bonus.csv').write_text(''.join(line + '\n' for line in bonuses))
    (out / 'report.md').write_text(report(sources, trials, properties, people, rows, include_partial, bonuses))
    hashes = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in input_files(export)}
    hashes['key'] = hashlib.sha256(Path(key).read_bytes()).hexdigest()
    (out / 'provenance.json').write_text(json.dumps(dict(
        method=METHOD_VERSION, python=platform.python_version(), include_partial=include_partial,
        input_sha256=hashes), indent=1))
    return dict(rows=rows, trials=trials, sources=sources, properties=properties, participants=people,
                bonus=bonuses)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--export', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--key', required=True, type=Path, help="the build's private key.csv")
    parser.add_argument('--include-partial', action='store_true', help='also score valid trials of unfinished sessions')
    args = parser.parse_args(argv)
    run(args.export, args.key, args.out, args.include_partial)
    print((args.out / 'report.md').read_text())


if __name__ == '__main__':
    main()
