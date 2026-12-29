"""Clip-level scoring. No pipeline boxes or independent logo/watermark judgements exist."""
import csv
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass

from .loader import ANNOTATED, boolean, number
from .viewing import recorded, uninterrupted


@dataclass(frozen=True)
class Mapping:
    label: str
    predictions: tuple
    questions: tuple = ()
    mode: str = 'union'
    false_alarms_only: bool = False
    reason: str = ''


# The sole mapping table. Union means logical OR, not a vote across categories.
# Text branding is included in the logos question, but its text/graphic form is not recorded.
MAPPINGS = (
    Mapping('caption_present', ('caption_present',), ('captions',)),
    Mapping('other_added_text_present', ('other_added_text_present',), ('other_text',)),
    Mapping('scene_text_present', ('scene_text_present',), ('scene_text',)),
    Mapping('watermark_present_or_added_logo_present', ('watermark_present','added_logo_present'), ('logos',)),
    Mapping('any_added_overlay_present', ('any_added_overlay_present',), ('captions','other_text','logos')),
    Mapping('website_added_text_or_watermark_present', ('website_added_text_or_watermark_present',),
            ('captions','other_text','logos'), false_alarms_only=True),
    Mapping('website_on_screen_text_present', ('website_on_screen_text_present',),
            ('captions','other_text','scene_text'), mode='website_text', false_alarms_only=True),
    Mapping('added_text_present', ('added_text_present',), mode='unscored',
            reason='The logos answer combines textual branding and graphic logos. The exact union of added text cannot be reconstructed.'),
    Mapping('scene_logo_present', ('scene_logo_present',), mode='unscored',
            reason='The scene-writing question does not ask whether a physical logo is present.'),
)
LABEL_COLUMNS = tuple(column for mapping in MAPPINGS for column in mapping.predictions)


def union(values):
    values = list(values)
    if any(v is True for v in values):
        return True
    return False if values and all(v is False for v in values) else None


def human_answer(answer, mapping):
    result = union(answer.get(q) for q in mapping.questions)
    if mapping.mode == 'website_text' and result is False and answer.get('logos') is not False:
        return None  # a logo-only Yes may be a graphic or textual branding
    return result


def load_key(path):
    with open(path, newline='', encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        if not set(('clip_id',)+LABEL_COLUMNS).issubset(reader.fieldnames or ()):
            raise ValueError('Label key lacks clip_id or required label columns; see analysis/README.md')
        result = {}
        for row in reader:
            clip = row['clip_id'].strip()
            if not clip or clip in result:
                raise ValueError('Label key contains an empty or duplicate clip_id')
            # Only necessary columns survive; never carry URLs, source IDs or channel IDs forward.
            result[clip] = dict(clip_id=clip, group=row.get('group'),
                               **{column:boolean(row[column]) for column in LABEL_COLUMNS})
    return result


def wilson(k, n):
    """Two-sided 95% Wilson score interval, z = normal(0.975). Empty denominators stay missing."""
    if not n:
        return None, None
    z = 1.959963984540054
    p, z2 = k/n, z*z
    center = (p+z2/(2*n))/(1+z2/n)
    half = z*math.sqrt(p*(1-p)/n+z2/(4*n*n))/(1+z2/n)
    return max(0,center-half), min(1,center+half)


def rate_columns(name, k, n):
    low, high = wilson(k,n)
    return {name+'_count':k, name+'_rate':k/n if n else None,
            name+'_ci_low':low, name+'_ci_high':high}


def agreement_rows(answers, key):
    by_clip = defaultdict(list)
    for answer in answers:
        if answer['included']:
            by_clip[answer['clip_id']].append(answer)
    rows = []
    for clip in sorted(set(key) | set(by_clip)):
        for mapping in MAPPINGS:
            if mapping.mode == 'unscored':
                continue
            values = [human_answer(a,mapping) for a in by_clip[clip]]
            yes, no, unknown = values.count(True), values.count(False), values.count(None)
            n, known = len(values), yes+no
            majority = True if yes > n/2 else (False if no > n/2 else None)
            low, high = wilson(yes,known)
            pair_n = known*(known-1)/2
            rows.append(dict(clip_id=clip, group=key.get(clip,{}).get('group'), label=mapping.label,
                pipeline=union(key.get(clip,{}).get(c) for c in mapping.predictions),
                rater_n=n, yes_n=yes, no_n=no, unknown_n=unknown,
                human_yes_proportion=yes/known if known else None,
                human_yes_ci_low=low, human_yes_ci_high=high, human_majority=majority,
                majority_status=('no_ratings' if not n else 'unknown' if unknown and majority is None
                                 else 'tie' if majority is None else 'decided'),
                raw_agreement_proportion=max(yes,no)/known if known else None,
                pairwise_agreement=(yes*(yes-1)+no*(no-1))/(2*pair_n) if pair_n else None,
                low_coverage=n<3, in_label_key=clip in key))
    return rows


def score_rows(agreement):
    rows = []
    for mapping in MAPPINGS:
        if mapping.mode == 'unscored':
            continue
        clips = [r for r in agreement if r['label']==mapping.label and r['in_label_key']]
        resolved = [r for r in clips if r['human_majority'] is not None and r['pipeline'] is not None]
        positive = [r for r in resolved if r['pipeline'] is True]
        negative = [r for r in resolved if r['pipeline'] is False]
        tp = sum(r['human_majority'] is True for r in positive)
        fp = len(positive)-tp
        fn = sum(r['human_majority'] is True for r in negative)
        result = dict(label=mapping.label, false_alarms_only=mapping.false_alarms_only,
            key_clips=len(clips), rated_clips=sum(r['rater_n']>0 for r in clips),
            unresolved_clips=sum(r['rater_n']>0 and r['human_majority'] is None for r in clips),
            unobserved_clips=sum(r['rater_n']==0 for r in clips),
            unknown_prediction_clips=sum(r['pipeline'] is None for r in clips),
            pipeline_yes_n=len(positive), pipeline_no_n=None if mapping.false_alarms_only else len(negative),
            **rate_columns('confirmation',tp,len(positive)),
            **rate_columns('false_alarm',fp,len(positive)))
        # These are conditional on pipeline Yes/No, not conventional human-conditioned FPR/FNR.
        if mapping.false_alarms_only:
            result.update({name:None for name in ('miss_count','miss_rate','miss_ci_low','miss_ci_high')})
        else:
            result.update(rate_columns('miss',fn,len(negative)))
        rows.append(result)
    return rows


def distribution(values):
    return dict(n=len(values), mean=statistics.mean(values) if values else None,
                median=statistics.median(values) if values else None,
                **{'rating_'+str(i)+'_n':values.count(i) for i in range(1,6)})


def rating_rows(answers):
    rows = []
    clips = sorted({a['clip_id'] for a in answers})
    for clip in [None]+clips:
        sample = [a for a in answers if clip is None or a['clip_id']==clip]
        for category in ANNOTATED:
            present = [a for a in sample if a[category] is True]
            values = [a[category+'_distraction'] for a in present if a[category+'_distraction'] is not None]
            rows.append(dict(scope='all_clips' if clip is None else 'clip', clip_id=clip, category=category,
                             present_n=len(present), missing_rating_n=len(present)-len(values), **distribution(values)))
    return rows


def box_rows(answers):
    rows = []
    for answer in answers:
        for index, box in enumerate(answer['boxes']):
            if not isinstance(box,dict):
                box = {}
            fields = {k:number(box.get(k)) for k in ('x','y','width','height','video_time')}
            category = box.get('category')
            x,y,w,h,t = (fields[k] for k in ('x','y','width','height','video_time'))
            reason = ''
            if category not in ANNOTATED or answer.get(category) is not True:
                reason = 'invalid_category_or_absent'
            elif any(v is None for v in fields.values()):
                reason = 'missing_or_nonfinite_coordinate'
            elif min(x,y,t)<0 or min(w,h)<=0 or x+w>1+1e-9 or y+h>1+1e-9:
                reason = 'out_of_bounds'
            elif answer['video_duration'] is not None and t>answer['video_duration']+.1:
                reason = 'time_out_of_bounds'
            rows.append(dict(participant=answer['participant'], clip_id=answer['clip_id'],
                category=category, box_index=index, valid=not bool(reason), exclusion_reason=reason,
                **fields, center_x=x+w/2 if not reason else None, center_y=y+h/2 if not reason else None,
                area=w*h if not reason else None))
    return rows


def box_summary_rows(boxes):
    rows = []
    valid = [b for b in boxes if b['valid']]
    for clip in [None]+sorted({b['clip_id'] for b in boxes}):
        for category in ANNOTATED:
            sample = [b for b in valid if b['category']==category and (clip is None or b['clip_id']==clip)]
            rows.append(dict(scope='all_clips' if clip is None else 'clip', clip_id=clip, category=category,
                box_n=len(sample), participant_n=len({b['participant'] for b in sample}),
                mean_center_x=statistics.mean(b['center_x'] for b in sample) if sample else None,
                mean_center_y=statistics.mean(b['center_y'] for b in sample) if sample else None,
                median_area=statistics.median(b['area'] for b in sample) if sample else None,
                median_video_time=statistics.median(b['video_time'] for b in sample) if sample else None,
                top_third_n=sum(b['center_y']<1/3 for b in sample),
                middle_third_n=sum(1/3<=b['center_y']<2/3 for b in sample),
                bottom_third_n=sum(b['center_y']>=2/3 for b in sample)))
    return rows


def analyze(answers, key):
    included = [a for a in answers if a['included']]
    agreement = agreement_rows(answers,key)
    boxes = box_rows(included)
    counts = Counter(a['clip_id'] for a in included)
    # Descriptive only: the same scores without answers after an interrupted viewing.
    comparison = score_rows(agreement_rows(uninterrupted(answers),key)) if recorded(answers) else []
    return dict(scores=score_rows(agreement), scores_uninterrupted=comparison, agreement=agreement, ratings=rating_rows(included),
        boxes=boxes, box_summary=box_summary_rows(boxes),
        unscored_labels=[dict(label=m.label, reason=m.reason) for m in MAPPINGS if m.mode=='unscored'],
        unmatched_clips=[dict(clip_id=clip, answer_n=counts[clip]) for clip in sorted(set(counts)-set(key))],
        coverage=[dict(clip_id=clip, group=key[clip].get('group'), rater_n=counts[clip],
                       low_coverage=counts[clip]<3) for clip in sorted(key)])
