"""Decode exports, select one snapshot, and retain an explicit trial audit trail."""
import ast
import hashlib
import json
import math
from datetime import datetime
from pathlib import Path

QUESTIONS = ('captions', 'other_text', 'logos', 'scene_text')
ANNOTATED = QUESTIONS[:3]
# What counts as an interrupted viewing, in report order.
INTERRUPTIONS = (('hidden', 'page hidden'), ('speed', 'speed changed'), ('retried', 'retried after an error'))


def boolean(value):
    """Missing is unknown, never a negative answer."""
    if isinstance(value, str):
        value = value.strip()
    if value is None or value == '':
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        if value.strip().lower() in ('true', 'yes', '1'):
            return True
        if value.strip().lower() in ('false', 'no', '0'):
            return False
    raise ValueError('Invalid boolean value in export or label key')


def number(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def decode(value):
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        try:
            return ast.literal_eval(value)
        except (ValueError, SyntaxError):
            raise ValueError('Cannot decode export JSON/Python literal') from None


def timestamp(value):
    if not value:
        return None
    if isinstance(value, (int, float)):
        return value / 1000  # browser dateTime is milliseconds
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            return None
        return parsed.timestamp()
    except ValueError:
        return None


def input_files(path):
    path = Path(path)
    if not path.is_dir():
        return [path]
    if (path / 'manifest.json').exists() or (path / 'results.jsonl').exists():
        manifest = path / 'manifest.json'
        if manifest.exists() and json.loads(manifest.read_text()).get('format') != 1:
            raise ValueError('Unsupported dbdeploy export version')
        return [p for p in (path/'results.jsonl', path/'unfinished.jsonl') if p.exists()]
    # Never recurse into restricted/ or read raw participant linkage.
    return sorted(path.glob('*.json')) + sorted(path.glob('*.jsonl'))


def read_records(path):
    records = []
    for file in input_files(path):
        if file.suffix == '.jsonl':
            values = [json.loads(line) for line in file.read_text().splitlines() if line.strip()]
        else:
            value = json.loads(file.read_text())
            if not isinstance(value, (list, dict)):
                raise ValueError('Export must contain session objects')
            values = value if isinstance(value, list) else value.get('results', [value])
        if not isinstance(values, list) or any(not isinstance(v, dict) for v in values):
            raise ValueError('Export must contain session objects')
        for record in values:
            records.append(normalize(record, len(records)))
    if not records:
        raise ValueError('Export contains no sessions')
    return records


def normalize(record, index):
    payload = decode(record.get('data', record))
    if not isinstance(payload, dict):
        raise ValueError('Session data must be an object')
    trials = decode(payload.get('trialdata', []))
    if not isinstance(trials, list) or any(not isinstance(r, dict) for r in trials):
        raise ValueError('trialdata must be a list of trial objects')
    for row in trials:
        for field in ('presence', 'distraction', 'expected_presence', 'practice_question_correct'):
            if row.get(field) is not None:
                row[field] = decode(row[field])
                if not isinstance(row[field], dict):
                    raise ValueError('Trial response fields must be objects')
        if row.get('boxes') is not None:
            row['boxes'] = decode(row['boxes'])
            if not isinstance(row['boxes'], list):
                raise ValueError('Trial boxes must be a list')
    # EF result row IDs identify uploads, not people. Use the recorded stable PID.
    identity = record.get('session') or record.get('PROLIFIC_PID') or payload.get('PROLIFIC_PID')
    if not identity:
        identity = next((r.get('PROLIFIC_PID') for r in trials if r.get('PROLIFIC_PID')), None)
    if not identity:
        raise ValueError('Session lacks a stable session pseudonym or PROLIFIC_PID; cannot deduplicate')
    participant = hashlib.sha256(('overlay-validation:'+str(identity)).encode()).hexdigest()[:20]
    finished = boolean(record.get('finished'))
    if finished is None:
        status = record.get('status', payload.get('status'))
        finished = status in ('finished', 'completed') or any(r.get('trial_id') in ('end', 'finish') for r in trials)
    ended = any(boolean(r.get('ended_early')) is True or r.get('trial_id') == 'inactivity_end'
                or bool(r.get('early_end_reason')) for r in trials)
    ended = ended or boolean(record.get('ended_early')) is True
    order = next((t for t in (timestamp(record.get('finished_at')), timestamp(record.get('save_received_at')),
        timestamp(record.get('dateTime', payload.get('dateTime')))) if t is not None), float(index))
    return dict(participant=participant, snapshot=index+1, trials=trials, finished=finished,
                ended_early=ended, freed=bool(record.get('freed_reason')), order=order,
                started_at=record.get('started_at'), finished_at=record.get('finished_at'),
                save_received_at=record.get('save_received_at'), page_loads=record.get('page_loads'),
                list_index=record.get('list_index'))


def viewing(row, sound=False):
    """One clip row's viewing record. `interruptions` is None when nothing was recorded."""
    flags = None
    if row.get('retry_count') is not None:
        found = dict(hidden=(number(row.get('hidden_count')) or 0) > 0 or (number(row.get('hidden_ms')) or 0) > 0,
                     speed=boolean(row.get('playback_rate_changed')) is True,
                     retried=(number(row.get('retry_count')) or 0) > 0)
        flags = [name for name, _ in INTERRUPTIONS if found[name]]
    out = dict(hidden_ms=number(row.get('hidden_ms')), hidden_count=number(row.get('hidden_count')),
               hidden_clip_seconds=number(row.get('hidden_clip_seconds')),
               window_unfocused=boolean(row.get('window_unfocused')), playback_rates=decode(row.get('playback_rates')),
               playback_rate_changed=boolean(row.get('playback_rate_changed')),
               retry_count=number(row.get('retry_count')), earlier_errors=decode(row.get('earlier_errors')),
               interruptions=flags)
    out.update({name: number(row.get(name)) for name in (
        'window_width_at_start', 'window_height_at_start', 'smallest_window_width', 'smallest_window_height',
        'pixel_ratio_at_start')}, pixel_ratio_changed=boolean(row.get('pixel_ratio_changed')))
    if sound:
        out.update(muted_at_start=boolean(row.get('muted_at_start')), volume_at_start=number(row.get('volume_at_start')),
                   sound_changed=boolean(row.get('sound_changed')))
    return out


def trial_reason(row):
    if row.get('exp_stage') == 'practice':
        return 'practice'
    if row.get('exp_stage') != 'test':
        return 'unknown_stage'
    if not row.get('clip_id'):
        return 'missing_clip_id'
    if row.get('video_timeout_step'):
        return 'video_timeout'
    if row.get('media_error'):
        return 'media_error'
    if boolean(row.get('played_through')) is not True:
        return 'not_played_through'
    if any(boolean((row.get('presence') or {}).get(q)) is None for q in QUESTIONS):
        return 'incomplete_presence'
    return ''


def session_reason(record, include_partial):
    if record['freed']:
        return 'freed_session'
    if record['ended_early']:
        return 'ended_early_session'
    if not record['finished'] and not include_partial:
        return 'unfinished_session'
    return ''


def quality(record, answers, snapshots):
    videos = [r for r in record['trials'] if r.get('trial_id') == 'video_rating']
    practice = [r for r in videos if r.get('exp_stage') == 'practice']
    correct_questions, correct_trials = [], []
    for row in practice:
        if row.get('video_timeout_step') or row.get('media_error') or boolean(row.get('played_through')) is not True:
            continue
        observed, expected = row.get('presence') or {}, row.get('expected_presence') or {}
        scored = row.get('practice_question_correct') or {}
        values = []
        for q in QUESTIONS:
            actual, target = boolean(observed.get(q)), boolean(expected.get(q))
            value = actual == target if actual is not None and target is not None else boolean(scored.get(q))
            if value is not None:
                correct_questions.append(value)
            values.append(value)
        if all(v is not None for v in values):
            correct_trials.append(all(values))
    observed_timeouts = sum(bool(r.get('video_timeout_step')) for r in videos)
    recorded_timeouts = max([number(r.get('timed_out_video_count')) or 0 for r in record['trials']] or [0])
    elapsed = max([number(r.get('time_elapsed')) or 0 for r in record['trials']] or [0])/1000
    start, end = timestamp(record['started_at']), timestamp(record['finished_at'])
    wall = end-start if record['finished'] and start is not None and end is not None and end >= start else None
    completion = wall if wall is not None else (elapsed if record['finished'] and elapsed else None)
    return dict(participant=record['participant'], selected_snapshot=record['snapshot'],
        export_snapshots=snapshots, finished=record['finished'], ended_early=record['ended_early'],
        freed=record['freed'], page_loads=record['page_loads'], list_index=record['list_index'],
        observed_test_trials=sum(r.get('exp_stage') == 'test' for r in videos),
        included_trials=sum(r['included'] for r in answers), practice_trials=len(practice),
        practice_scored_trials=len(correct_trials), practice_scored_questions=len(correct_questions),
        practice_question_accuracy=sum(correct_questions)/len(correct_questions) if correct_questions else None,
        practice_trial_accuracy=sum(correct_trials)/len(correct_trials) if correct_trials else None,
        observed_video_timeouts=observed_timeouts, timed_out_video_count=max(observed_timeouts, recorded_timeouts),
        timeout_count_mismatch=recorded_timeouts != observed_timeouts,
        media_error_trials=sum(bool(r.get('media_error')) for r in videos),
        completion_time_seconds=completion,
        completion_time_source='server_wall' if wall is not None else ('jspsych_elapsed' if completion is not None else None),
        observed_elapsed_seconds=elapsed or None)


def load_export(path, include_partial=False):
    """Return answer audit, participant quality, and snapshot audit as plain records."""
    records = read_records(path)
    by_person = {}
    for record in records:
        by_person.setdefault(record['participant'], []).append(record)
    selected = {}
    for participant, candidates in by_person.items():
        finals = [r for r in candidates if r['finished']]
        selected[participant] = min(finals, key=lambda r:(r['order'],r['snapshot'])) if finals else max(
            candidates, key=lambda r:(r['order'],r['snapshot']))
    answers, people, snapshot_audit = [], [], []
    for record in records:
        chosen = selected[record['participant']] is record
        reason = 'superseded_snapshot' if not chosen else session_reason(record, include_partial)
        snapshot_audit.append(dict(participant=record['participant'], snapshot=record['snapshot'],
            selected=chosen, finished=record['finished'], ended_early=record['ended_early'],
            freed=record['freed'], exclusion_reason=reason))
        seen = set()
        for index, row in enumerate(record['trials']):
            if row.get('trial_id') != 'video_rating':
                continue
            invalid = trial_reason(row)
            exclusion = reason or invalid
            if not exclusion and row['clip_id'] in seen:
                exclusion = 'repeated_clip'
            if not exclusion:
                seen.add(row['clip_id'])
            answer = dict(participant=record['participant'], snapshot=record['snapshot'], row_index=index,
                clip_id=row.get('clip_id'), exp_stage=row.get('exp_stage'), included=not bool(exclusion),
                exclusion_reason=exclusion, trial_exclusion_reason=invalid,
                list_id=row.get('list_id'), list_position=row.get('list_position'),
                finished=record['finished'], video_timeout_step=row.get('video_timeout_step'),
                media_error=bool(row.get('media_error')), played_through=boolean(row.get('played_through')),
                rt_ms=number(row.get('rt')), video_duration=number(row.get('video_duration')),
                video_width=number(row.get('video_width')), video_height=number(row.get('video_height')),
                boxes=row.get('boxes') or [])
            for q in QUESTIONS:
                answer[q] = boolean((row.get('presence') or {}).get(q))
            for q in ANNOTATED:
                rating = number((row.get('distraction') or {}).get(q))
                answer[q+'_distraction'] = rating if rating in (1,2,3,4,5) and answer[q] is True else None
            answer.update(viewing(row, sound=True))
            answers.append(answer)
    for participant, record in selected.items():
        person_answers = [r for r in answers if r['participant'] == participant and r['snapshot'] == record['snapshot']]
        person = quality(record, person_answers, len(by_person[participant]))
        person['exclusion_reason'] = session_reason(record, include_partial)
        people.append(person)
    return answers, people, snapshot_audit
