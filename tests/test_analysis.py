"""Entirely synthetic records; no dataset identifiers or participant data."""
import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from analysis.loader import load_export
from analysis.scoring import analyze, load_key, wilson


def trial(clip='synthetic-clip', stage='test', **changes):
    row = dict(trial_id='video_rating', exp_stage=stage, clip_id=clip,
               presence=dict(captions=True, other_text=False, logos=False, scene_text=False),
               distraction=dict(captions=2), boxes=[dict(category='captions', x=.1, y=.7,
               width=.8, height=.1, video_time=2, rating=2)], played_through=True,
               media_error=None, video_timeout_step=None, rt=20000, time_elapsed=30000,
               video_duration=10, list_position=1)
    row.update(changes)
    return row


def session(name='synthetic-person', rows=None, **changes):
    record = dict(session=name, finished=True, trialdata=rows if rows is not None else [trial()],
                  started_at='2026-01-01T00:00:00Z', finished_at='2026-01-01T00:01:00Z',
                  freed_reason=None, page_loads=1, list_index=0)
    record.update(changes)
    return record


def key(clip='synthetic-clip', **changes):
    row = dict(clip_id=clip, caption_present=True, other_added_text_present=False,
               watermark_present=False, added_logo_present=False, added_text_present=True,
               any_added_overlay_present=True, scene_text_present=False, scene_logo_present=False,
               website_on_screen_text_present=True, website_added_text_or_watermark_present=True)
    row.update(changes)
    return row


class AnalysisCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def load(self, records, include_partial=False):
        path = self.root / 'results.jsonl'
        path.write_text(''.join(json.dumps(r)+'\n' for r in records))
        return load_export(path, include_partial=include_partial)


class AnalysisTests(AnalysisCase):
    def test_dbdeploy_directory_reads_unfinished_not_restricted(self):
        (self.root/'manifest.json').write_text('{"format":1}')
        (self.root/'results.jsonl').write_text(json.dumps(session())+'\n')
        (self.root/'unfinished.jsonl').write_text(json.dumps(session('partial', finished=False,
                                                                  finished_at=None))+'\n')
        (self.root/'restricted').mkdir()
        (self.root/'restricted'/'secret.json').write_text('INVALID')
        answers, people, snapshots = load_export(self.root)
        self.assertEqual(sum(r['included'] for r in answers), 1)
        self.assertEqual(len(people), 2)
        self.assertEqual(len(snapshots), 2)
        self.assertEqual(answers[1]['exclusion_reason'], 'unfinished_session')
        self.assertEqual(people[0]['completion_time_seconds'], 60)

    def test_ef_python_repr_is_parsed_without_eval_and_ids_not_exported(self):
        row = trial(PROLIFIC_PID='synthetic-private-identity')
        path = self.root/'ef.json'
        path.write_text(json.dumps([dict(status='finished', data=repr(dict(trialdata=json.dumps([row]))))]))
        answers, people, _ = load_export(path)
        self.assertTrue(answers[0]['included'])
        self.assertNotIn('synthetic-private-identity', json.dumps([answers, people]))
        path.write_text(json.dumps(dict(data="__import__('os').system('false')")))
        with self.assertRaises(ValueError):
            load_export(path)

    def test_all_trial_and_session_exclusions(self):
        cases = [('practice', trial(stage='practice')),
                 ('video_timeout', trial(video_timeout_step='annotation_captions')),
                 ('media_error', trial(media_error='failed')),
                 ('not_played_through', trial(played_through=False)),
                 ('incomplete_presence', trial(presence={'captions':True})),
                 ('missing_clip_id', trial(clip=None)),
                 ('unknown_stage', trial(stage='unexpected'))]
        for reason, row in cases:
            with self.subTest(reason=reason):
                answers, _, _ = self.load([session(rows=[row])])
                self.assertEqual(answers[0]['exclusion_reason'], reason)
        for changes, reason in [({'freed_reason':'RETURNED'}, 'freed_session'),
                                ({'finished':False}, 'unfinished_session'),
                                ({'rows':[trial(ended_early=True)]}, 'ended_early_session'),
                                ({'rows':[trial(), {'trial_id':'inactivity_end'}]}, 'ended_early_session')]:
            with self.subTest(reason=reason):
                answers, _, _ = self.load([session(**changes)])
                self.assertEqual(answers[0]['exclusion_reason'], reason)
        # Opting into partials never opts into inactivity or freed sessions.
        answers, _, _ = self.load([session(finished=False)], include_partial=True)
        self.assertTrue(answers[0]['included'])
        answers, _, _ = self.load([session(finished=False, rows=[trial(ended_early=True)])], True)
        self.assertFalse(answers[0]['included'])

    def test_repeats_first_final_snapshot_first_valid_trial(self):
        a = trial(video_timeout_step='ready')
        b = trial()
        c = trial(presence=dict(captions=False, other_text=False, logos=False, scene_text=False))
        answers, people, snapshots = self.load([
            session(finished=False, rows=[b]), session(rows=[a, b, c]),
            session(rows=[c], finished_at='2026-01-01T00:02:00Z')])
        self.assertEqual([r['included'] for r in answers], [False, False, True, False, False])
        self.assertEqual(answers[0]['exclusion_reason'], 'superseded_snapshot')
        self.assertEqual(answers[3]['exclusion_reason'], 'repeated_clip')
        self.assertEqual(sum(s['selected'] for s in snapshots), 1)
        self.assertEqual(people[0]['export_snapshots'], 3)

    def test_latest_progress_and_empty_session(self):
        answers, people, _ = self.load([session(finished=False, rows=[]),
            session(finished=False, rows=[trial()]), session('empty', finished=False, rows=[])], True)
        self.assertTrue(answers[0]['included'])
        self.assertEqual(len(people), 2)
        self.assertEqual(next(p for p in people if p['observed_test_trials']==0)['included_trials'], 0)

    def test_practice_accuracy_and_timeout_count_do_not_exclude_person(self):
        practice = trial(stage='practice', expected_presence=dict(captions=False, other_text=False,
            logos=False, scene_text=False))
        answers, people, _ = self.load([session(rows=[practice, trial(timed_out_video_count=2)])])
        self.assertEqual(people[0]['practice_question_accuracy'], .75)
        self.assertEqual(people[0]['practice_trial_accuracy'], 0)
        self.assertEqual(people[0]['timed_out_video_count'], 2)
        self.assertTrue(answers[1]['included'])

    def test_majorities_ties_counts_and_raw_agreement(self):
        records = [session('person-'+str(i), rows=[trial(presence=dict(captions=v,
            other_text=False, logos=False, scene_text=False))]) for i,v in enumerate([True,False,False])]
        answers, _, _ = self.load(records)
        tables = analyze(answers, {'synthetic-clip':key(), 'unrated':key('unrated')})
        score = next(r for r in tables['scores'] if r['label']=='caption_present')
        self.assertEqual((score['false_alarm_count'], score['pipeline_yes_n']), (1,1))
        self.assertEqual(score['false_alarm_rate'], 1)
        agreement = next(r for r in tables['agreement'] if r['label']=='caption_present' and r['clip_id']=='synthetic-clip')
        self.assertAlmostEqual(agreement['human_yes_proportion'], 1/3)
        self.assertAlmostEqual(agreement['pairwise_agreement'], 1/3)
        self.assertFalse(agreement['human_majority'])
        tie = analyze(answers[:2], {'synthetic-clip':key()})
        tied = next(r for r in tie['scores'] if r['label']=='caption_present')
        self.assertEqual(tied['unresolved_clips'], 1)
        self.assertIsNone(tied['false_alarm_rate'])

    def test_misses_union_and_website_blanks(self):
        answers, _, _ = self.load([session(rows=[trial()])])
        tables = analyze(answers, {'synthetic-clip':key(caption_present=False,
            any_added_overlay_present=False, website_on_screen_text_present=None)})
        scores = {r['label']:r for r in tables['scores']}
        self.assertEqual(scores['caption_present']['miss_count'], 1)
        self.assertEqual(scores['caption_present']['miss_rate'], 1)
        self.assertIsNone(scores['website_on_screen_text_present']['miss_rate'])
        self.assertEqual(scores['website_on_screen_text_present']['pipeline_yes_n'], 0)
        self.assertEqual(scores['any_added_overlay_present']['miss_count'], 1)
        unscored = {r['label'] for r in tables['unscored_labels']}
        self.assertEqual(unscored, {'added_text_present','scene_logo_present'})
        self.assertNotIn('watermark_present', scores)
        self.assertIn('watermark_present_or_added_logo_present', scores)

    def test_logo_only_website_text_unknown_and_combined_logo_positive(self):
        answers, _, _ = self.load([session(rows=[trial(presence=dict(captions=False,
            other_text=False, logos=True, scene_text=False), distraction={'logos':3}, boxes=[])])])
        tables = analyze(answers, {'synthetic-clip':key(watermark_present=True)})
        agreement = {r['label']:r for r in tables['agreement']}
        self.assertTrue(agreement['watermark_present_or_added_logo_present']['human_majority'])
        self.assertIsNone(agreement['website_on_screen_text_present']['human_majority'])
        self.assertEqual(agreement['website_on_screen_text_present']['unknown_n'], 1)

    def test_ratings_boxes_and_unmatched_ids(self):
        answers, _, _ = self.load([session()])
        tables = analyze(answers, {})
        self.assertEqual(tables['ratings'][0]['mean'], 2)
        self.assertEqual(tables['boxes'][0]['center_y'], .75)
        self.assertAlmostEqual(tables['boxes'][0]['area'], .08)
        self.assertEqual(tables['unmatched_clips'][0]['clip_id'], 'synthetic-clip')
        self.assertEqual(tables['box_summary'][0]['box_n'], 1)

    def test_wilson_zero_one_and_empty(self):
        self.assertEqual(wilson(0, 0), (None,None))
        self.assertAlmostEqual(wilson(0,10)[1], .2775328, places=6)
        self.assertAlmostEqual(wilson(10,10)[0], .7224672, places=6)

    def test_key_validation_and_cli_artifacts(self):
        path = self.root/'key.csv'
        row = key()
        with path.open('w') as f:
            w=csv.DictWriter(f, fieldnames=row); w.writeheader(); w.writerow(row)
        self.assertTrue(load_key(path)['synthetic-clip']['caption_present'])
        self.load([session()])
        out=self.root/'output'
        result=subprocess.run([sys.executable, '-m','analysis', '--export',str(self.root/'results.jsonl'),
            '--label-key',str(path),'--out',str(out)], capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('Unscored', (out/'report.md').read_text())
        self.assertTrue((out/'answers.csv').exists())
        self.assertTrue((out/'participants.csv').exists())
        self.assertTrue((out/'provenance.json').exists())
        # A second run must not mix results with old files.
        again=subprocess.run([sys.executable,'-m','analysis','--export',str(self.root/'results.jsonl'),
            '--label-key',str(path),'--out',str(out)],capture_output=True,text=True)
        self.assertNotEqual(again.returncode,0)
        with path.open('a') as f:
            csv.DictWriter(f, fieldnames=row).writerow(row)
        with self.assertRaises(ValueError):
            load_key(path)


class ViewingTests(AnalysisCase):
    seen = dict(hidden_ms=0, hidden_count=0, hidden_clip_seconds=0, window_unfocused=False, playback_rates=[1],
                playback_rate_changed=False, muted_at_start=False, volume_at_start=1, sound_changed=False,
                retry_count=0, earlier_errors=[], window_width_at_start=1280, window_height_at_start=800,
                smallest_window_width=1280, smallest_window_height=800, pixel_ratio_at_start=2, pixel_ratio_changed=False)

    def score(self, rows, name):
        records = [session(f'person-{i}', rows=[r]) for i, r in enumerate(rows)]
        self.load(records)
        path = self.root/'key.csv'
        with path.open('w') as f:
            writer = csv.DictWriter(f, fieldnames=key()); writer.writeheader(); writer.writerow(key())
        from analysis.__main__ import run
        run(self.root/'results.jsonl', path, self.root/name)
        return {p.name: p.read_text() for p in (self.root/name).iterdir()}

    def test_interrupted_answers_are_counted_and_still_scored(self):
        no = dict(captions=False, other_text=False, logos=False, scene_text=False)
        changes = [dict(muted_at_start=True, smallest_window_height=500, pixel_ratio_changed=True), dict(presence=no, distraction={}, boxes=[], hidden_ms=5, hidden_count=1),
                   dict(presence=no, distraction={}, boxes=[], retry_count=1, earlier_errors=['media_error_2'])]
        new = self.score([trial(**{**self.seen, **c}) for c in changes], 'new')
        old = self.score([trial(**{k: v for k, v in c.items() if k not in self.seen}) for c in changes], 'old')
        for name in ('scores.csv', 'agreement.csv', 'coverage.csv', 'ratings.csv', 'boxes.csv', 'box_summary.csv'):
            self.assertEqual(new[name], old[name], name)
        self.assertIn('caption_present,False,1,1,0,0,0,1,0,0,', new['scores.csv'], 'all three answers say No')
        self.assertIn('2 of 3 included answers', new['report.md'])
        self.assertIn('muted or at zero volume at the start of 1 viewings', new['report.md'])
        self.assertIn('smaller than at the start of the clip in 1 of 3 viewings, and the display scale (zoom) changed in 1', new['report.md'])
        audit = [r for r in csv.DictReader(new['answers.csv'].splitlines()) if r['smallest_window_height'] == '500.0']
        self.assertEqual([(r['pixel_ratio_changed'], r['interruptions']) for r in audit], [('True', '[]')])
        self.assertIn('interruptions are unknown', old['report.md'])

    def test_report_without_included_answers_does_not_blame_the_export(self):
        files = self.score([trial(**self.seen, ended_early=True, early_end_reason='video_timeout_limit')], 'ended')
        audit = list(csv.DictReader(files['answers.csv'].splitlines()))
        self.assertEqual([(r['included'], r['interruptions']) for r in audit], [('False', '[]')])
        self.assertIn('No answers were included', files['report.md'])
        self.assertNotIn('older than that record', files['report.md'])


class EdgeCaseTests(AnalysisCase):
    def test_every_timeout_phase_is_excluded(self):
        for phase in ('ready','presence','annotation_captions','annotation_other_text','annotation_logos'):
            with self.subTest(phase=phase):
                answers, _, _ = self.load([session(rows=[trial(video_timeout_step=phase)])])
                self.assertEqual(answers[0]['trial_exclusion_reason'], 'video_timeout')
                self.assertFalse(answers[0]['included'])

    def test_union_before_voting_and_unknown_prediction(self):
        records=[]
        for i,category in enumerate(('captions','other_text','logos')):
            records.append(session('person-'+str(i), rows=[trial(presence={q:q==category for q in
                ('captions','other_text','logos','scene_text')})]))
        answers, _, _ = self.load(records)
        tables=analyze(answers, {'synthetic-clip':key(any_added_overlay_present=False,
            watermark_present=None,added_logo_present=False)})
        score={r['label']:r for r in tables['scores']}
        self.assertEqual(score['any_added_overlay_present']['miss_count'],1)
        self.assertEqual(score['caption_present']['false_alarm_count'],1)
        self.assertEqual(score['watermark_present_or_added_logo_present']['unknown_prediction_clips'],1)
        self.assertEqual(score['watermark_present_or_added_logo_present']['pipeline_yes_n'],0)

    def test_website_unknown_cannot_be_dropped_to_manufacture_majority(self):
        all_no=dict(captions=False,other_text=False,logos=False,scene_text=False)
        records=[session('negative', rows=[trial(presence=all_no)]),
                 session('ambiguous', rows=[trial(presence={**all_no,'logos':True})])]
        answers,_,_=self.load(records)
        tables=analyze(answers, {'synthetic-clip':key()})
        row=next(r for r in tables['agreement'] if r['label']=='website_on_screen_text_present')
        self.assertEqual((row['no_n'],row['unknown_n']),(1,1))
        self.assertIsNone(row['human_majority'])
        self.assertEqual(row['human_yes_proportion'],0)
        score=next(r for r in tables['scores'] if r['label']==row['label'])
        self.assertIsNone(score['false_alarm_rate'])

    def test_box_validation_paths_and_rating_missingness(self):
        valid=dict(category='captions',x=.1,y=.7,width=.8,height=.1,video_time=2)
        invalid=[{**valid,'category':'scene_text'}, {**valid,'x':None},
                 {**valid,'width':-.1}, {**valid,'x':.9}, {**valid,'video_time':20}, 'bad']
        answers,_,_=self.load([session(rows=[trial(boxes=invalid+[valid], distraction={'captions':6})])])
        tables=analyze(answers, {'synthetic-clip':key()})
        self.assertEqual([r['exclusion_reason'] for r in tables['boxes']],
            ['invalid_category_or_absent','missing_or_nonfinite_coordinate','out_of_bounds',
             'out_of_bounds','time_out_of_bounds','invalid_category_or_absent',''])
        self.assertEqual(tables['ratings'][0]['missing_rating_n'],1)
        self.assertEqual(tables['ratings'][0]['n'],0)
        self.assertTrue(answers[0]['included'])
        self.assertEqual(tables['box_summary'][0]['box_n'],1)

    def test_timing_practice_unknowns_and_recorded_practice_fallback(self):
        practice=trial(stage='practice',expected_presence=None,
            practice_question_correct=dict(captions=True,other_text=True,logos=True,scene_text=False))
        practice_timeout=trial(stage='practice',video_timeout_step='presence',practice_correct=True)
        answers,people,_=self.load([session(rows=[practice,practice_timeout,trial()],
                                           started_at=None,finished_at=None)])
        self.assertEqual(people[0]['practice_question_accuracy'],.75)
        self.assertEqual(people[0]['practice_scored_trials'],1)
        self.assertEqual(people[0]['completion_time_seconds'],30)
        self.assertEqual(people[0]['completion_time_source'],'jspsych_elapsed')
        _,people,_=self.load([session(finished=False,finished_at=None)],True)
        self.assertIsNone(people[0]['completion_time_seconds'])

    def test_ef_end_marker_serialized_objects_and_required_identity(self):
        row=trial(PROLIFIC_PID='synthetic-person',presence=json.dumps(dict(captions=True,
            other_text=False,logos=False,scene_text=False)),boxes='[]',distraction='{"captions": 3}')
        path=self.root/'ef.json'
        path.write_text(json.dumps({'results':[{'data':repr({'trialdata':json.dumps([row,{'trial_id':'end'}])})}]}))
        answers,_,_=load_export(path)
        self.assertTrue(answers[0]['included'])
        self.assertEqual(answers[0]['captions_distraction'],3)
        path.write_text(json.dumps({'data':{'trialdata':[trial()]}}))
        with self.assertRaisesRegex(ValueError,'stable'):
            load_export(path)

    def test_key_and_input_validation(self):
        path=self.root/'key.csv'
        path.write_text('clip_id\nsynthetic-clip\n')
        with self.assertRaisesRegex(ValueError,'required'):
            load_key(path)
        row=key(caption_present='maybe')
        with path.open('w') as f:
            writer=csv.DictWriter(f,fieldnames=row); writer.writeheader(); writer.writerow(row)
        with self.assertRaisesRegex(ValueError,'boolean'):
            load_key(path)
        (self.root/'manifest.json').write_text('{"format":2}')
        with self.assertRaisesRegex(ValueError,'version'):
            load_export(self.root)

    def test_empty_unfinished_export_still_writes_all_headers(self):
        self.load([session(rows=[],finished=False,finished_at=None)])
        path=self.root/'key.csv'
        row=key()
        with path.open('w') as f:
            writer=csv.DictWriter(f,fieldnames=row);writer.writeheader();writer.writerow(row)
        from analysis.__main__ import run
        out=self.root/'empty-results'
        run(self.root/'results.jsonl',path,out)
        self.assertIn('participant,', (out/'answers.csv').read_text())
        self.assertIn('participant,', (out/'boxes.csv').read_text())
        with (out/'scores.csv').open() as stream:
            scores=list(csv.DictReader(stream))
        self.assertTrue(all(r['false_alarm_rate']=='' for r in scores))


if __name__ == '__main__':
    unittest.main()
