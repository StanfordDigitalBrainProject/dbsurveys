"""Run with python3 -m analysis --export PATH --label-key PATH --out DIRECTORY."""
import argparse
import csv
import hashlib
import json
import platform
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from .loader import input_files, load_export
from .scoring import MAPPINGS, analyze, load_key
from .viewing import COLUMNS, SOUND_COLUMNS, viewing_summary

# Empty tables still have useful headers.
EMPTY_HEADERS = {
    'answers': ['participant','snapshot','row_index','clip_id','exp_stage','included','exclusion_reason',
                'trial_exclusion_reason','list_id','list_position','finished','video_timeout_step',
                'media_error','played_through','rt_ms','video_duration','video_width','video_height',
                'boxes','captions','other_text','logos','scene_text','captions_distraction',
                'other_text_distraction','logos_distraction',*COLUMNS,*SOUND_COLUMNS],
    'scores_uninterrupted': ['label'],
    'boxes': ['participant','clip_id','category','box_index','valid','exclusion_reason',
              'x','y','width','height','video_time','center_x','center_y','area'],
    'agreement': ['clip_id','group','label','pipeline','rater_n','yes_n','no_n','unknown_n',
                  'human_yes_proportion','human_yes_ci_low','human_yes_ci_high','human_majority',
                  'majority_status','raw_agreement_proportion','pairwise_agreement','low_coverage','in_label_key'],
    'unmatched_clips': ['clip_id','answer_n'],
    'coverage': ['clip_id','group','rater_n','low_coverage'],
}


def write_csv(path, rows, empty_headers=()):
    with path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]) if rows else empty_headers)
        writer.writeheader()
        for row in rows:
            writer.writerow({k:json.dumps(v, sort_keys=True) if isinstance(v,(dict,list)) else v
                             for k,v in row.items()})


def percent(value):
    return 'NA' if value is None else f'{100*value:.1f}%'


def estimate(row, name, denominator):
    if row[name+'_rate'] is None:
        return 'NA'
    return (f"{row[name+'_count']}/{row[denominator]} ({percent(row[name+'_rate'])}; "
            f"95% CI {percent(row[name+'_ci_low'])}–{percent(row[name+'_ci_high'])})")


def report(answers, participants, snapshots, tables, include_partial):
    included = [a for a in answers if a['included']]
    people = sum(p['included_trials']>0 for p in participants)
    coverage = tables['coverage']
    def score_table(rows):
        return ['| Label | Confirmation | False alarms | Misses |', '| --- | --- | --- | --- |'] + [
            f"| {row['label']} | {estimate(row,'confirmation','pipeline_yes_n')} | "
            f"{estimate(row,'false_alarm','pipeline_yes_n')} | {estimate(row,'miss','pipeline_no_n')} |" for row in rows]
    lines = ['# Overlay validation results', '',
        f'{len(included)} included answers from {people} participants; {len(participants)} participants '
        f'and {len(snapshots)} exported snapshots audited.', '',
        '## Inclusion', '',
        f"Partial sessions: {'included when otherwise eligible' if include_partial else 'excluded (primary analysis)'}. "
        'Freed and inactivity/early-ended sessions are excluded. The first final snapshot per person is used; '
        'without a final save, the latest progress snapshot is used. Within that snapshot, the first eligible '
        'test answer per clip is retained. Practice never contributes to label scores. '
        'A timeout, media error, incomplete four-question answer or incomplete playback excludes that trial. '
        'Poor practice accuracy and one or two timeouts do not exclude other valid trials.', '',
        'Session exclusions (selected snapshots): '+str(dict(Counter(p['exclusion_reason'] for p in participants
            if p['exclusion_reason'])))+'.',
        'Trial audit exclusions (including superseded snapshots): '+str(dict(Counter(a['exclusion_reason']
            for a in answers if not a['included'])))+'.', '',
        '## Coverage and accuracy', '',
        f'{sum(c["rater_n"]>0 for c in coverage)}/{len(coverage)} label-key clips received eligible answers; '
        f'{sum(c["rater_n"]==0 for c in coverage)} have none and '
        f'{sum(c["rater_n"]<3 for c in coverage)} have fewer than three raters (including unrated clips). '
        f'{len(tables["unmatched_clips"])} answered clips are absent from the label key and excluded from accuracy scores.', '',
        'Each clip has equal weight. A strict majority of all eligible participants for that clip decides Yes or No. '
        'Ties, unrated clips and unresolved answers are omitted from accuracy denominators. One rater can decide '
        'a clip; inspect coverage.csv and agreement.csv before interpreting sparse clips. '
        'For website on-screen text, a logo-only Yes is unknown: it might be text branding or a graphic. '
        'Unknowns count toward the majority threshold, so they cannot silently turn into a No or be dropped to break a tie.', '',
        'False alarm = human-majority No among pipeline Yes clips (1 − confirmation). '
        'Miss = human-majority Yes among pipeline No clips. These are prediction-conditioned error rates, '
        'not the conventional human-conditioned false-positive/false-negative rates. '
        'Website blanks and negatives are not used to estimate misses.', '',
        *score_table(tables['scores'])]
    lines += ['', 'Intervals are two-sided 95% Wilson score intervals with clips as the accuracy unit. '
        'They are descriptive model-based intervals for rated clips: shared raters and source/channel dependence '
        'are not modeled, and neither the selected clip pool nor missing coverage supports a dataset-wide prevalence estimate. '
        'agreement.csv reports raw Yes proportions (with Wilson intervals), majority-side agreement, and pairwise '
        'agreement per clip and label. Proportions use determinate answers; unknown_n makes the denominator visible. '
        'Unequal ratings per clip are not pooled into a participant-weighted accuracy estimate.', '',
        '## Interrupted viewings (descriptive comparison)', '', *viewing_summary(answers), '']
    if tables['scores_uninterrupted']:
        lines += ['The same scores without the answers after an interrupted viewing. The scores above keep every '
                  'eligible answer and remain the result; this comparison replaces nothing.', '',
                  *score_table(tables['scores_uninterrupted']), '']
    lines += ['## Agreement', '']
    for mapping in MAPPINGS:
        if mapping.mode == 'unscored':
            continue
        comparable = [r['pairwise_agreement'] for r in tables['agreement']
                      if r['label']==mapping.label and r['pairwise_agreement'] is not None]
        summary = percent(median(comparable)) if comparable else 'NA'
        lines.append(f'- {mapping.label}: median within-clip pairwise agreement {summary} '
                     f'({len(comparable)} clips with at least two determinate answers).')
    lines += ['', '## Distraction and boxes', '',
        'Distraction is summarized only for Yes answers with a valid 1–5 rating. Absence has no rating '
        'and is never assigned zero. These are ordinal ratings; medians and the full category histogram '
        'are in ratings.csv alongside descriptive means. Scene writing has no distraction rating or boxes.', '']
    for row in tables['ratings']:
        if row['scope']=='all_clips':
            lines.append(f"- {row['category']}: n={row['n']}, median={row['median'] if row['median'] is not None else 'NA'}, "
                         f"mean={row['mean'] if row['mean'] is not None else 'NA'}, "
                         f"missing among Yes={row['missing_rating_n']}.")
    lines += ['', f"{len(tables['boxes'])} drawn boxes; {sum(not b['valid'] for b in tables['boxes'])} invalid "
        'boxes excluded from geometry summaries. boxes.csv has normalized picture coordinates (top-left origin, '
        'no letterbox bars), centers, area fractions and video times in seconds. box_summary.csv describes '
        'centroid position, median area and counts by vertical third, by category and clip and overall. '
        'Boxes are examples chosen on potentially different frames; summaries weight boxes equally, '
        'not participants, and are not an exhaustive spatial map. There are no pipeline boxes to validate.', '']
    for row in tables['box_summary']:
        if row['scope']=='all_clips':
            lines.append(f"- {row['category']}: {row['box_n']} valid boxes; centroid counts "
                         f"top/middle/bottom={row['top_third_n']}/{row['middle_third_n']}/{row['bottom_third_n']}.")
    times = [p['completion_time_seconds'] for p in participants if p['completion_time_seconds'] is not None]
    practice = [p['practice_question_accuracy'] for p in participants if p['practice_question_accuracy'] is not None]
    lines += ['', '## Participant quality', '',
        f'Median recorded completion time: {median(times) if times else "NA"} seconds '
        f'({len(times)} sessions with timing). Server wall time is preferred; jsPsych elapsed time is the fallback '
        'and can reset on reload. Unfinished sessions have no completion time. '
        f'Median per-person practice-question accuracy: {percent(median(practice)) if practice else "NA"}. '
        'participants.csv includes scored practice denominators, all-question trial accuracy, observed and '
        'recorded timeout counts, count mismatches, media errors, page loads and included-trial counts. '
        'These indicators support review; they are not additional exclusion thresholds.', '', '## Unscored labels', '']
    lines += [f"- {row['label']}: {row['reason']}" for row in tables['unscored_labels']]
    lines += ['- watermark_present and added_logo_present are scored only as their combined OR; '
              'the combined score is not evidence for either individual label.', '',
              'All CSVs and this report contain private study answers and/or clip identifiers. Keep the results '
              'folder outside the public repository. See analysis/README.md for the full method and input contract.', '']
    return '\n'.join(lines)


def run(export, label_key, out, include_partial=False):
    out = Path(out)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError('Output must be a new or empty directory')
    answers, participants, snapshots = load_export(export, include_partial)
    key = load_key(label_key)
    tables = analyze(answers,key)
    tables.update(answers=answers, participants=participants, snapshots=snapshots)
    provenance = dict(analysis_version=2, created_at=datetime.now(timezone.utc).isoformat(),
        python=platform.python_version(), include_partial=include_partial,
        inputs=[dict(input_number=i+1, sha256=hashlib.sha256(p.read_bytes()).hexdigest())
                for i,p in enumerate(input_files(export))],
        label_key_sha256=hashlib.sha256(Path(label_key).read_bytes()).hexdigest(),
        mappings=[dict(label=m.label,predictions=m.predictions,questions=m.questions,mode=m.mode,
                       false_alarms_only=m.false_alarms_only,reason=m.reason) for m in MAPPINGS])
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        write_csv(out/(name+'.csv'), rows, EMPTY_HEADERS.get(name,()))
    (out/'report.md').write_text(report(answers,participants,snapshots,tables,include_partial), encoding='utf-8')
    (out/'provenance.json').write_text(json.dumps(provenance,indent=2)+'\n',encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--export', required=True, type=Path)
    parser.add_argument('--label-key', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--include-partial', action='store_true',
                        help='Sensitivity analysis: admit valid trials from unfinished, non-ended sessions')
    args = parser.parse_args()
    try:
        run(args.export,args.label_key,args.out,args.include_partial)
    except (ValueError, OSError) as error:
        parser.exit(2, f'Analysis failed: {error}\n')
    print('Wrote analysis tables, report.md and provenance.json.')


if __name__ == '__main__':
    main()
