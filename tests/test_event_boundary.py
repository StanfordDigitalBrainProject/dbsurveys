"""Event boundary trial builder and scoring, on synthetic media and records only."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from analysis import event_boundary as scoring
from tests import event_boundary_synthetic as synthetic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import event_boundary_trials as trials  # noqa: E402

HAVE_FFMPEG = bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))


def gray_changes(path, width=32, height=18):
    """Fraction of strongly changed pixels between consecutive frames."""
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vf', f'scale={width}:{height},format=gray',
                          '-f', 'rawvideo', '-'], check=True, capture_output=True).stdout
    size = width * height
    frames = [raw[i:i + size] for i in range(0, len(raw), size)]
    return [sum(abs(a - b) > 40 for a, b in zip(x, y)) / size for x, y in zip(frames, frames[1:])]


@unittest.skipUnless(HAVE_FFMPEG, 'ffmpeg and ffprobe are required')
class BuilderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.inputs = synthetic.make_inputs(Path(cls.tmp.name) / 'inputs')
        cls.out = Path(cls.tmp.name) / 'build'
        cls.manifest, cls.bundle, cls.report = trials.build(
            cls.inputs, cls.out, synthetic.SELECTION, judges=2, per_list=2, seed='test', size=(320, 180), crf=35, jobs=4)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_proposed_cut_is_a_candidate_or_a_counted_skip(self):
        report = self.report
        self.assertEqual(report['proposed_cuts'], 8)
        self.assertEqual(report['candidates'], 4)
        self.assertEqual(report['skipped'], {'window_outside_clip': 2, 'reserved_footage': 1, 'duplicate_footage': 1})
        found = {(t['video'], t['candidate_time']) for t in self.manifest['trials'] if t['source'] == 'pixel_cut'}
        # v02 runs at 30 fps: frame 90 is 3.0 s, not 1.5 s as at 60 fps.
        self.assertEqual(found, {('v01', 2.0), ('v01', 5.0), ('v02', 3.0), ('v03', 4.0)})
        skipped = {(s['video'], s['reason']) for s in report['skipped_candidates']}
        self.assertIn(('v51', 'duplicate_footage'), skipped, 'the alias repeats v01 at 5.0 s')
        self.assertIn(('v09', 'reserved_footage'), skipped, 'practice footage never enters the lists')

    def test_trials_record_the_required_fields_and_cut_properties(self):
        for trial in self.manifest['trials']:
            for field in ('block', 'video', 'candidate_time', 'candidate_frame', 'source', 'context_seconds'):
                self.assertIsNotNone(trial[field], field)
            self.assertAlmostEqual(trial['clip_end'] - trial['clip_start'], 3.0, places=3)
            self.assertEqual(trial['video_url'], f'clips/{trial["trial_id"]}.mp4', 'served names reveal nothing')
        first = next(t for t in self.manifest['trials'] if t['video'] == 'v01' and t['candidate_time'] == 5.0)
        self.assertEqual((first['time_since_previous_cut'], first['segment_before'], first['segment_after']), (3.0, 3.0, 3.0))
        self.assertIsNone(first['time_to_next_cut'])
        self.assertEqual(first['cut_index'], 2)

    def test_foils_match_candidates_and_stay_clear_of_cuts_and_edges(self):
        foils = [t for t in self.manifest['trials'] if t['source'] == 'foil']
        self.assertEqual(len(foils), 4)
        self.assertTrue(any(f['video_has_cuts'] for f in foils) and any(not f['video_has_cuts'] for f in foils))
        for foil in foils:
            self.assertGreaterEqual(foil['nearest_cut_distance'] or 99, 1.5)
            self.assertGreaterEqual(foil['clip_start'], 0)
            self.assertLessEqual(foil['clip_end'], foil['video_duration'] + 1e-6)
            self.assertEqual(foil['cuts_in_window'], 0)
            self.assertNotIn(foil['video'], ('v08', 'v09', 'v51'), 'no reserved or duplicate footage')

    def test_lists_judge_every_trial_the_set_number_of_times(self):
        lists = self.bundle['lists']
        self.assertEqual(len(lists), 4)  # 4 candidates x 2 judges / 2 per list
        counts = {}
        for item in lists:
            ids = item['trial_ids']
            self.assertEqual(len(ids), len(set(ids)))
            self.assertEqual([i for i in ids if i.startswith('attention')].__len__(), 2)
            sources = [next(t['source'] for t in self.manifest['trials'] if t['trial_id'] == i)
                       for i in ids if i.startswith('t')]
            self.assertEqual(sources.count('pixel_cut'), sources.count('foil'))
            for i in ids:
                counts[i] = counts.get(i, 0) + 1
        self.assertTrue(all(counts[t['trial_id']] == 2 for t in self.manifest['trials']))

    def test_clips_are_letterboxed_h264_with_audio_and_centred_on_the_cut(self):
        for trial in self.manifest['trials'] + self.manifest['practice'] + self.manifest['attention_checks']:
            path = self.out / trial['video_url']
            info = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
                                              'stream=codec_type,codec_name,width,height', '-of', 'json', str(path)],
                                             check=True, capture_output=True, text=True).stdout)
            kinds = {s['codec_type']: s for s in info['streams']}
            self.assertEqual((kinds['video']['codec_name'], kinds['video']['width'], kinds['video']['height']), ('h264', 320, 180))
            self.assertEqual(kinds['audio']['codec_name'], 'aac', 'silent videos get a silent track')
            self.assertEqual(path.read_bytes()[4:8], b'ftyp')
            self.assertLess(path.read_bytes().find(b'moov'), path.read_bytes().find(b'mdat'), 'faststart')
        for trial in self.manifest['trials']:
            changes = gray_changes(self.out / trial['video_url'])
            if trial['source'] == 'pixel_cut':
                peak = (changes.index(max(changes)) + 1) / trial['fps']
                self.assertAlmostEqual(peak, trial['context_seconds'], delta=0.05)
            else:
                self.assertLess(max(changes), 0.2, 'no cut inside a foil')

    def test_same_seed_same_trials_and_lists(self):
        with tempfile.TemporaryDirectory() as other:
            manifest, bundle, _ = trials.build(self.inputs, Path(other) / 'b', synthetic.SELECTION, judges=2,
                                               per_list=2, seed='test', media=False)
        self.assertEqual(manifest['trials'], self.manifest['trials'])
        self.assertEqual(bundle, self.bundle)
        with tempfile.TemporaryDirectory() as other:
            _, changed, _ = trials.build(self.inputs, Path(other) / 'b', synthetic.SELECTION, judges=2,
                                         per_list=2, seed='other', media=False)
        self.assertNotEqual(changed['lists'], self.bundle['lists'])

    def test_context_is_one_setting(self):
        with tempfile.TemporaryDirectory() as other:
            manifest, _, report = trials.build(self.inputs, Path(other) / 'b', synthetic.SELECTION, context=1.0,
                                               judges=2, per_list=2, seed='test', media=False)
        self.assertEqual(report['candidates'], 5, 'v07 at 6.8 s of 8.0 s fits a 1 s window')
        self.assertTrue(all(t['context_seconds'] == 1.0 and abs(t['clip_end'] - t['clip_start'] - 2.0) < 1e-3
                            for t in manifest['trials']))

    def extra_build(self, **options):
        folder = tempfile.mkdtemp(dir=self.tmp.name)
        extra = synthetic.write_extra(Path(folder) / 'extra.jsonl')
        return trials.build(self.inputs, Path(folder) / 'b', synthetic.SELECTION, judges=2, per_list=2,
                            seed='test', media=False, extra=extra, **options)

    def assert_foils_clear_of_extra(self, manifest):
        alias_block, alias_video, block, video, offset = synthetic.ALIAS
        proposals = {}
        for b, v, frame, _ in synthetic.EXTRA:
            fps = next(rate for vb, vv, rate, _, _ in synthetic.VIDEOS if (vb, vv) == ((b, v) if v != alias_video
                                                                                      else (block, video)))
            t = frame / fps + (offset if (b, v) == (alias_block, alias_video) else 0)
            proposals.setdefault((block, video) if v == alias_video else (b, v), []).append(t)
        foils = [t for t in manifest['trials'] if t['source'] == 'foil']
        for foil in foils:
            for t in proposals.get((foil['block'], foil['video']), []):
                self.assertGreaterEqual(abs(foil['candidate_time'] - t), 1.5, foil)
        return foils

    def test_extra_proposals_keep_foils_away_but_stay_out_by_default(self):
        manifest, bundle, report = self.extra_build()
        self.assertEqual({t['source'] for t in manifest['trials']}, {'pixel_cut', 'foil'})
        self.assertEqual(report['candidates'], 4)
        self.assertEqual(report['extra_proposals'], 6)
        self.assertFalse(report['extra_included'])
        self.assertEqual(len(self.assert_foils_clear_of_extra(manifest)), 4)
        self.assertGreaterEqual(report['nearest_foil_to_proposal'], 1.5)

    def test_included_extra_proposals_are_tagged_by_source(self):
        manifest, bundle, report = self.extra_build(include_extra=True)
        extra = [t for t in manifest['trials'] if t['source'] in ('semantic_peak', 'visual_peak')]
        self.assertEqual(sorted((t['video'], t['source'], t['candidate_time']) for t in extra),
                         [('v01', 'semantic_peak', 6.0), ('v04', 'semantic_peak', 4.0), ('v05', 'visual_peak', 2.0)])
        self.assertTrue(all(t['proposal_id'] and t['proposal_score'] is not None and t['cut_index'] is None
                            for t in extra))
        v01 = next(t for t in extra if t['video'] == 'v01')
        self.assertEqual((v01['nearest_cut_distance'], v01['time_since_previous_cut']), (1.0, 1.0),
                         'properties describe the pixel cuts')
        self.assertEqual(report['skipped'], {'window_outside_clip': 3, 'reserved_footage': 2, 'duplicate_footage': 2})
        self.assertEqual(report['trials_by_source'], {'pixel_cut': 4, 'semantic_peak': 2, 'visual_peak': 1, 'foil': 7})
        self.assertEqual(len(self.assert_foils_clear_of_extra(manifest)), 7)
        for item in bundle['lists']:
            sources = [next(t['source'] for t in manifest['trials'] if t['trial_id'] == i)
                       for i in item['trial_ids'] if i.startswith('t')]
            self.assertLessEqual(abs(sources.count('foil') * 2 - len(sources)), 1)
        def cuts(m):
            return sorted((t['video'], t['candidate_frame']) for t in m['trials'] if t['source'] == 'pixel_cut')
        self.assertEqual(cuts(manifest), cuts(self.manifest), 'the pixel cuts are unchanged')

    def test_extra_file_is_checked(self):
        with self.assertRaises(SystemExit):
            trials.build(self.inputs, Path(self.tmp.name) / 'none', synthetic.SELECTION, media=False,
                         include_extra=True)
        folder = Path(tempfile.mkdtemp(dir=self.tmp.name))
        (folder / 'bad.jsonl').write_text(json.dumps({'block': '9001', 'video': 'v04', 'frame': 100,
                                                      'time_s': 2.0, 'signal': 'semantic'}) + '\n')
        with self.assertRaises(SystemExit):
            trials.build(self.inputs, folder / 'b', synthetic.SELECTION, media=False, extra=folder / 'bad.jsonl')

    def test_refuses_a_used_folder_and_an_incomplete_selection(self):
        with self.assertRaises(SystemExit):
            trials.build(self.inputs, self.out, synthetic.SELECTION, media=False)
        bad = json.loads(json.dumps(synthetic.SELECTION))
        bad['practice'][0]['expected'] = 'maybe'
        with tempfile.TemporaryDirectory() as other, self.assertRaises(SystemExit):
            trials.build(self.inputs, Path(other) / 'b', bad, media=False)
        bad = json.loads(json.dumps(synthetic.SELECTION))
        bad['examples'][0]['segments'][0]['end'] = 99
        with tempfile.TemporaryDirectory() as other, self.assertRaises(SystemExit):
            trials.build(self.inputs, Path(other) / 'b', bad, media=False)


class ListDealingTest(unittest.TestCase):
    def test_balanced_lists_for_the_pilot_numbers(self):
        main = [dict(trial_id=f'c{i}', source='pixel_cut', block='b', video=f'v{i % 30}') for i in range(42)]
        main += [dict(trial_id=f'f{i}', source='foil', block='b', video=f'w{i}') for i in range(42)]
        lists, count = trials.build_lists(main, ['attention-1', 'attention-2', 'attention-3', 'attention-4'], 5, 28, 's')
        self.assertEqual(count, 8)
        sizes = sorted(len(l['trial_ids']) for l in lists)
        self.assertEqual((sizes[0], sizes[-1]), (56, 57))
        for l in lists:
            ids = l['trial_ids']
            positions = [ids.index(f'attention-{n}') for n in range(1, 5)]
            self.assertTrue(all(b - a >= 8 for a, b in zip(sorted(positions), sorted(positions)[1:])), positions)
        main78 = [dict(trial_id=f'c{i}', source='pixel_cut', block='b', video=f'v{i}') for i in range(78)]
        main78 += [dict(trial_id=f'f{i}', source='foil', block='b', video=f'w{i}') for i in range(78)]
        self.assertEqual(trials.build_lists(main78, ['attention-1'], 5, 28, 's')[1], 14)
        # The default target of 35 candidates per list: 6 lists of 74 clips, or 12 lists for 78 candidates.
        lists, count = trials.build_lists(main, ['attention-1', 'attention-2', 'attention-3', 'attention-4'], 5, 35, 's')
        self.assertEqual((count, {len(l['trial_ids']) for l in lists}), (6, {74}))
        self.assertEqual(trials.build_lists(main78, ['attention-1'], 5, 35, 's')[1], 12)


def row(clip, source, response, role='main', **changes):
    value = dict(trial_id='boundary_judgement', trial_role=role, exp_stage='practice' if role == 'practice' else 'main',
                 clip_id=clip, source=source if role == 'main' else None, response=response, rt=800,
                 timed_out=False, played_fully=True, media_error=None, list_id='list-01', time_elapsed=500000,
                 expected_response=None if role == 'main' else 'boundary', candidate_time=2.0,
                 time_since_previous_cut=None if source == 'foil' else 2.0, segment_after=1.0, cuts_in_window=1)
    value.update(changes)
    return value


def session(name, rows, **changes):
    value = dict(session=name, finished=True, trialdata=rows + [dict(trial_id='end')],
                 started_at='2026-01-01T00:00:00Z', finished_at='2026-01-01T00:10:00Z', freed_reason=None)
    value.update(changes)
    return value


class ScoringTest(unittest.TestCase):
    def run_scoring(self, sessions, manifest=None, **options):
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp) / 'export.json'
            export.write_text(json.dumps(sessions))
            path = None
            if manifest:
                path = Path(tmp) / 'manifest.json'
                path.write_text(json.dumps(manifest))
            result = scoring.run(export, Path(tmp) / 'out', path, **options)
            result['report'] = (Path(tmp) / 'out' / 'report.md').read_text()
        return result

    def test_candidate_proportions_intervals_and_agreement(self):
        people = []
        for i in range(5):
            people.append(session(f'p{i}', [
                row('c1', 'pixel_cut', 'boundary'),
                row('c2', 'pixel_cut', 'boundary' if i < 3 else 'no_boundary'),
                row('f1', 'foil', 'no_boundary' if i else 'boundary'),
                row('a1', None, 'boundary', role='attention_check'),
                row('p1', None, 'no_boundary' if i == 4 else 'boundary', role='practice')]))
        manifest = dict(trials=[dict(trial_id='c1', source='pixel_cut'), dict(trial_id='c2', source='pixel_cut'),
                                dict(trial_id='f1', source='foil'), dict(trial_id='c9', source='pixel_cut')])
        result = self.run_scoring(people, manifest)
        by_id = {t['trial_id']: t for t in result['trials']}
        self.assertEqual((by_id['c1']['boundary_n'], by_id['c1']['judgements']), (5, 5))
        self.assertAlmostEqual(by_id['c2']['boundary_proportion'], 0.6)
        low, high = scoring.wilson(3, 5)
        self.assertAlmostEqual(by_id['c2']['ci_low'], low)
        self.assertAlmostEqual(by_id['c2']['pairwise_agreement'], (3 * 2 + 2 * 1) / 20)
        self.assertEqual(by_id['c9']['judgements'], 0, 'unjudged manifest trials stay visible')
        self.assertIsNone(by_id['c9']['boundary_proportion'])
        sources = {s['source']: s for s in result['sources']}
        self.assertAlmostEqual(sources['pixel_cut']['pooled_boundary_proportion'], 0.8)
        self.assertAlmostEqual(sources['foil']['pooled_boundary_proportion'], 0.2)
        self.assertEqual(sources['pixel_cut']['majority_boundary_trials'], 2)
        self.assertIsNotNone(sources['all']['fleiss_kappa'])
        people_rows = {p['participant']: p for p in result['participants']}
        self.assertEqual(len(people_rows), 5)
        self.assertTrue(all(p['attention_all_correct'] for p in result['participants']))
        self.assertEqual(sorted(p['practice_accuracy'] for p in result['participants']), [0, 1, 1, 1, 1])
        self.assertIn('Boundary judgements by source', result['report'])

    def test_exclusions_never_turn_missing_answers_into_no(self):
        rows = [row('c1', 'pixel_cut', None, timed_out=True), row('c2', 'pixel_cut', 'boundary', played_fully=False),
                row('c3', 'pixel_cut', None, media_error='media_error_4'), row('c4', 'pixel_cut', 'boundary'),
                row('c4', 'pixel_cut', 'no_boundary')]
        result = self.run_scoring([session('a', rows), session('b', [row('c4', 'pixel_cut', 'no_boundary')], finished=False,
                                                                trialdata=[row('c4', 'pixel_cut', 'no_boundary')]),
                                   session('c', [row('c4', 'pixel_cut', 'boundary'),
                                                 dict(trial_id='inactivity_end', ended_early=True)])])
        reasons = [r['exclusion_reason'] for r in result['rows']]
        self.assertEqual(reasons.count('timed_out'), 1)
        self.assertEqual(reasons.count('not_played_fully'), 1)
        self.assertEqual(reasons.count('media_error'), 1)
        self.assertEqual(reasons.count('repeated_clip'), 1)
        self.assertEqual(reasons.count('unfinished_session'), 1)
        self.assertEqual(reasons.count('ended_early_session'), 1)
        c4 = next(t for t in result['trials'] if t['trial_id'] == 'c4')
        self.assertEqual((c4['boundary_n'], c4['judgements']), (1, 1), 'only the first valid answer of finished sessions')
        partial = self.run_scoring([session('b', [], finished=False, trialdata=[row('c4', 'pixel_cut', 'no_boundary')])],
                                   include_partial=True)
        self.assertEqual(partial['trials'][0]['judgements'], 1)

    def test_snapshot_choice_and_participant_quality(self):
        early = session('x', [row('c1', 'pixel_cut', 'boundary')], finished_at='2026-01-01T00:05:00Z')
        late = session('x', [row('c1', 'pixel_cut', 'no_boundary')], finished_at='2026-01-01T00:09:00Z')
        result = self.run_scoring([late, early])
        self.assertEqual(result['trials'][0]['boundary_n'], 1, 'the earliest final snapshot counts')
        self.assertEqual(result['participants'][0]['export_snapshots'], 2)
        self.assertEqual(result['participants'][0]['completion_seconds'], 300)
        with self.assertRaises(ValueError):
            self.run_scoring([dict(finished=True, trialdata=[row('c1', 'pixel_cut', 'boundary')])])

    def test_dprime_and_property_relations(self):
        rows = [row(f'c{i}', 'pixel_cut', 'boundary' if i % 4 else 'no_boundary', time_since_previous_cut=float(i))
                for i in range(12)] + [row(f'f{i}', 'foil', 'no_boundary') for i in range(12)]
        result = self.run_scoring([session('p', rows)])
        person = result['participants'][0]
        self.assertAlmostEqual(person['candidate_boundary_rate'], 0.75)
        self.assertAlmostEqual(person['dprime'], scoring.dprime(9, 12, 0, 12))
        self.assertGreater(person['dprime'], 1)
        props = [p for p in result['properties'] if p['property'] == 'time_since_previous_cut' and p['source'] == 'pixel_cut']
        self.assertEqual(sum(p['trials'] for p in props), 12)
        self.assertAlmostEqual(scoring.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(scoring.spearman([1, 2, 3, 4], [4, 3, 2, 1]), -1.0)
        self.assertIsNone(scoring.spearman([1, 2], [1, 2]))


    def test_extra_proposal_sources_get_their_own_rows(self):
        people = [session(f'p{i}', [row('c1', 'pixel_cut', 'boundary'), row('s1', 'semantic_peak', 'boundary' if i else 'no_boundary'),
                                     row('f1', 'foil', 'no_boundary')]) for i in range(4)]
        result = self.run_scoring(people)
        self.assertEqual([s['source'] for s in result['sources']], ['pixel_cut', 'semantic_peak', 'foil', 'all'])
        semantic = next(s for s in result['sources'] if s['source'] == 'semantic_peak')
        self.assertAlmostEqual(semantic['pooled_boundary_proportion'], 0.75)
        self.assertIn('semantic_peak', {p['source'] for p in result['properties']})
        self.assertIn('| semantic_peak |', result['report'])


class FixtureTest(unittest.TestCase):
    def test_committed_fixture_is_synthetic_and_complete(self):
        fixture = ROOT / 'event_boundary_pilot' / 'fixture'
        manifest = json.loads((fixture / 'manifest.json').read_text())
        bundle = json.loads((fixture / 'lists.json').read_text())
        self.assertEqual(manifest['study_id'], bundle['study_id'])
        self.assertTrue(all(t['block'] in ('9001', '9002') for t in manifest['trials']), 'synthetic blocks only')
        clips = manifest['trials'] + manifest['practice'] + manifest['examples'] + manifest['attention_checks']
        self.assertEqual({p.name for p in (fixture / 'clips').iterdir()}, {Path(c['video_url']).name for c in clips})
        self.assertEqual(sorted(p.name for p in fixture.iterdir()), ['clips', 'lists.json', 'manifest.json'])


if __name__ == '__main__':
    unittest.main()
