"""Event boundary trial builder and scoring, on synthetic media and records only."""
import csv
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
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
        cls.manifest, cls.bundle, cls.report, cls.key = trials.build(
            cls.inputs, cls.out, synthetic.SELECTION, judges=2, per_list=2, seed='test', size=(320, 180), crf=35, jobs=4)
        cls.by_id = {t['trial_id']: t for t in cls.key}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_proposed_cut_is_a_candidate_or_a_counted_skip(self):
        report = self.report
        self.assertEqual(report['proposed_cuts'], 9)
        self.assertEqual(report['candidates'], 5)
        self.assertEqual(report['skipped'], {'cut_near_video_edge': 1, 'video_too_short': 1,
                                             'reserved_footage': 1, 'duplicate_footage': 1})
        found = {(t['video'], t['candidate_time']) for t in self.key if t['source'] == 'pixel_cut'}
        # v02 runs at 30 fps: frame 90 is 3.0 s, not 1.5 s as at 60 fps.
        self.assertEqual(found, {('v01', 2.0), ('v01', 5.0), ('v02', 3.0), ('v03', 4.0), ('v07', 6.8)})
        skipped = {(s['video'], s['candidate_time'], s['reason']) for s in report['skipped_candidates']}
        self.assertIn(('v51', 1.0, 'duplicate_footage'), skipped, 'the alias repeats v01 at 5.0 s')
        self.assertIn(('v09', 3.0, 'reserved_footage'), skipped, 'practice footage never enters the lists')
        self.assertIn(('v03', 0.6, 'cut_near_video_edge'), skipped, 'within 1 s of the start')
        self.assertIn(('v10', 1.2, 'video_too_short'), skipped, 'a 2.5 s video cannot hold a 3 s clip')

    def test_a_cut_near_the_end_shifts_its_clip_inside_the_video(self):
        v07 = next(t for t in self.key if t['video'] == 'v07' and t['source'] == 'pixel_cut')
        # v07 lasts 8.0 s with a cut at 6.8 s: the 3 s clip runs 5.0-8.0 s, the cut 1.8 s in.
        self.assertEqual((v07['clip_start'], v07['clip_end'], v07['cut_offset_s']), (5.0, 8.0, 1.8))
        v01 = next(t for t in self.key if t['video'] == 'v01' and t['candidate_time'] == 2.0)
        self.assertEqual((v01['clip_start'], v01['clip_end'], v01['cut_offset_s']), (0.5, 3.5, 1.5))
        self.assertEqual(self.report['candidates_with_shifted_clip'], 1)

    def test_trials_record_the_required_fields_and_cut_properties(self):
        for trial in self.key:
            for field in ('block', 'video', 'candidate_time', 'candidate_frame', 'source', 'context_seconds',
                          'cut_offset_s'):
                self.assertIsNotNone(trial[field], field)
            self.assertAlmostEqual(trial['clip_end'] - trial['clip_start'], 3.0, places=3)
            self.assertGreaterEqual(trial['cut_offset_s'], 1.0)
            self.assertLessEqual(trial['cut_offset_s'], 2.0)
        first = next(t for t in self.key if t['video'] == 'v01' and t['candidate_time'] == 5.0)
        self.assertEqual((first['time_since_previous_cut'], first['segment_before'], first['segment_after']), (3.0, 3.0, 3.0))
        self.assertIsNone(first['time_to_next_cut'])
        self.assertEqual(first['cut_index'], 2)
        with open(self.out / 'key.csv', newline='') as handle:
            self.assertEqual([row['trial_id'] for row in csv.DictReader(handle)], [t['trial_id'] for t in self.key])

    def test_served_files_hold_only_what_the_browser_needs(self):
        served = self.out / 'study'
        self.assertEqual(sorted(p.name for p in served.iterdir()), ['clips', 'lists.json', 'manifest.json'])
        manifest = json.loads((served / 'manifest.json').read_text())
        self.assertEqual(manifest, self.manifest)
        self.assertEqual([t['trial_id'] for t in manifest['trials']], [t['trial_id'] for t in self.key])
        for trial in manifest['trials']:
            self.assertEqual(sorted(trial), ['trial_id', 'video_url'])
            self.assertEqual(trial['video_url'], f'clips/{trial["trial_id"]}.mp4', 'served names reveal nothing')
        allowed = {'trial_id', 'video_url', 'expected_response', 'caption', 'feedback'}
        for kind in ('examples', 'practice', 'attention_checks'):
            for clip in manifest[kind]:
                self.assertLessEqual(set(clip), allowed, kind)
        self.assertEqual(self.report['selected_clips']['practice'][0]['segments'],
                         synthetic.SELECTION['practice'][0]['segments'], 'the selection stays in the private report')
        self.assertNotIn('9001', (served / 'manifest.json').read_text() + (served / 'lists.json').read_text())

    def test_foils_match_candidates_and_stay_clear_of_cuts_and_edges(self):
        foils = [t for t in self.key if t['source'] == 'foil']
        self.assertEqual(len(foils), 5)
        self.assertTrue(any(f['video_has_cuts'] for f in foils) and any(not f['video_has_cuts'] for f in foils))
        for foil in foils:
            self.assertGreaterEqual(foil['nearest_cut_distance'] or 99, 1.5)
            self.assertGreaterEqual(foil['clip_start'], 0)
            self.assertLessEqual(foil['clip_end'], foil['video_duration'] + 1e-6)
            self.assertEqual(foil['cuts_in_window'], 0)
            self.assertEqual(foil['cut_offset_s'], 1.5, 'foils stay centred')
            self.assertNotIn(foil['video'], ('v08', 'v09', 'v51'), 'no reserved or duplicate footage')

    def test_lists_judge_every_trial_the_set_number_of_times(self):
        lists = self.bundle['lists']
        self.assertEqual(len(lists), 5)  # 5 candidates x 2 judges / 2 per list
        counts = {}
        for item in lists:
            ids = item['trial_ids']
            self.assertEqual(len(ids), len(set(ids)))
            self.assertEqual(len([i for i in ids if i.startswith('attention')]), 2)
            sources = [self.by_id[i]['source'] for i in ids if i in self.by_id]
            self.assertEqual(sources.count('pixel_cut'), sources.count('foil'))
            for i in ids:
                counts[i] = counts.get(i, 0) + 1
        self.assertTrue(all(counts[t['trial_id']] == 2 for t in self.key))

    def test_clips_are_letterboxed_h264_with_audio_and_hold_the_cut_at_its_offset(self):
        served = self.out / 'study'
        for trial in self.manifest['trials'] + self.manifest['practice'] + self.manifest['attention_checks']:
            path = served / trial['video_url']
            info = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
                                              'stream=codec_type,codec_name,width,height', '-of', 'json', str(path)],
                                             check=True, capture_output=True, text=True).stdout)
            kinds = {s['codec_type']: s for s in info['streams']}
            self.assertEqual((kinds['video']['codec_name'], kinds['video']['width'], kinds['video']['height']), ('h264', 320, 180))
            self.assertEqual(kinds['audio']['codec_name'], 'aac', 'silent videos get a silent track')
            self.assertEqual(path.read_bytes()[4:8], b'ftyp')
            self.assertLess(path.read_bytes().find(b'moov'), path.read_bytes().find(b'mdat'), 'faststart')
        for trial in self.key:
            changes = gray_changes(served / f'clips/{trial["trial_id"]}.mp4')
            if trial['source'] == 'pixel_cut':
                peak = (changes.index(max(changes)) + 1) / trial['fps']
                self.assertAlmostEqual(peak, trial['cut_offset_s'], delta=0.05)
            else:
                self.assertLess(max(changes), 0.2, 'no cut inside a foil')

    def test_same_seed_same_trials_and_lists(self):
        with tempfile.TemporaryDirectory() as other:
            manifest, bundle, _, key = trials.build(self.inputs, Path(other) / 'b', synthetic.SELECTION, judges=2,
                                                    per_list=2, seed='test', media=False)
        self.assertEqual(manifest['trials'], self.manifest['trials'])
        self.assertEqual(key, self.key)
        self.assertEqual(bundle, self.bundle)
        with tempfile.TemporaryDirectory() as other:
            _, changed, _, _ = trials.build(self.inputs, Path(other) / 'b', synthetic.SELECTION, judges=2,
                                            per_list=2, seed='other', media=False)
        self.assertNotEqual(changed['lists'], self.bundle['lists'])

    def test_context_is_one_setting_of_at_least_one_second(self):
        with tempfile.TemporaryDirectory() as other:
            _, _, report, key = trials.build(self.inputs, Path(other) / 'b', synthetic.SELECTION, context=1.0,
                                             judges=2, per_list=2, seed='test', media=False)
        self.assertEqual(report['candidates'], 6, 'a 2 s clip fits the 2.5 s video v10')
        self.assertTrue(all(t['context_seconds'] == 1.0 and abs(t['clip_end'] - t['clip_start'] - 2.0) < 1e-3
                            for t in key))
        with tempfile.TemporaryDirectory() as other, self.assertRaises(SystemExit):
            trials.build(self.inputs, Path(other) / 'b', synthetic.SELECTION, context=0.8, media=False)

    def extra_build(self):
        folder = tempfile.mkdtemp(dir=self.tmp.name)
        extra = synthetic.write_extra(Path(folder) / 'extra.jsonl')
        return trials.build(self.inputs, Path(folder) / 'b', synthetic.SELECTION, judges=2, per_list=2,
                            seed='test', media=False, extra=extra)

    def test_extra_proposals_keep_foils_away_and_never_become_trials(self):
        _, _, report, key = self.extra_build()
        self.assertEqual({t['source'] for t in key}, {'pixel_cut', 'foil'})
        self.assertEqual(report['candidates'], 5)
        self.assertEqual(report['extra_proposals'], 6)
        alias_block, alias_video, block, video, offset = synthetic.ALIAS
        rates = {(b, v): rate for b, v, rate, _, _ in synthetic.VIDEOS}
        proposals = {}
        for b, v, frame, _ in synthetic.EXTRA:
            if (b, v) == (alias_block, alias_video):
                proposals.setdefault((block, video), []).append(frame / rates[(block, video)] + offset)
            else:
                proposals.setdefault((b, v), []).append(frame / rates[(b, v)])
        foils = [t for t in key if t['source'] == 'foil']
        self.assertEqual(len(foils), 5)
        for foil in foils:
            for t in proposals.get((foil['block'], foil['video']), []):
                self.assertGreaterEqual(abs(foil['candidate_time'] - t), 1.5, foil)
        self.assertGreaterEqual(report['nearest_foil_to_proposal'], 1.5)

    def test_extra_file_is_checked(self):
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


def row(clip, response, role='main', **changes):
    value = dict(trial_id='boundary_judgement', trial_role=role, exp_stage='practice' if role == 'practice' else 'main',
                 clip_id=clip, response=response, rt=800, timed_out=False, played_fully=True, media_error=None,
                 list_id='list-01', time_elapsed=500000, expected_response=None if role == 'main' else 'boundary')
    value.update(changes)
    return value


def session(name, rows, **changes):
    value = dict(session=name, finished=True, trialdata=rows + [dict(trial_id='end')],
                 started_at='2026-01-01T00:00:00Z', finished_at='2026-01-01T00:10:00Z', freed_reason=None)
    value.update(changes)
    return value


def key(**sources):
    """Key rows: clip id -> source, or a dict of fields including source."""
    return [dict(trial_id=clip, **(value if isinstance(value, dict) else dict(source=value)))
            for clip, value in sources.items()]


class ScoringTest(unittest.TestCase):
    def run_scoring(self, sessions, trial_key, **options):
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp) / 'export.json'
            export.write_text(json.dumps(sessions))
            path = Path(tmp) / 'key.csv'
            fields = list(dict.fromkeys(f for item in trial_key for f in item))
            with open(path, 'w', newline='') as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerows(trial_key)
            result = scoring.run(export, path, Path(tmp) / 'out', **options)
            result['report'] = (Path(tmp) / 'out' / 'report.md').read_text()
            result['bonus_file'] = (Path(tmp) / 'out' / 'bonus.csv').read_text()
        return result

    def test_candidate_proportions_intervals_and_agreement(self):
        people = []
        for i in range(5):
            people.append(session(f'p{i}', [
                row('c1', 'boundary'),
                row('c2', 'boundary' if i < 3 else 'no_boundary'),
                row('f1', 'no_boundary' if i else 'boundary'),
                row('a1', 'boundary', role='attention_check'),
                row('p1', 'no_boundary' if i == 4 else 'boundary', role='practice')]))
        result = self.run_scoring(people, key(c1='pixel_cut', c2='pixel_cut', f1='foil', c9='pixel_cut'))
        by_id = {t['trial_id']: t for t in result['trials']}
        self.assertEqual((by_id['c1']['boundary_n'], by_id['c1']['judgements']), (5, 5))
        self.assertAlmostEqual(by_id['c2']['boundary_proportion'], 0.6)
        low, high = scoring.wilson(3, 5)
        self.assertAlmostEqual(by_id['c2']['ci_low'], low)
        self.assertAlmostEqual(by_id['c2']['pairwise_agreement'], (3 * 2 + 2 * 1) / 20)
        self.assertEqual(by_id['c9']['judgements'], 0, 'unjudged key trials stay visible')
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

    def test_the_key_supplies_source_and_unknown_clips_are_excluded(self):
        result = self.run_scoring([session('a', [row('c1', 'boundary'), row('zz', 'boundary')])],
                                  key(c1=dict(source='pixel_cut', video='v01', cut_offset_s='1.8')))
        by_clip = {r['clip_id']: r for r in result['rows']}
        self.assertEqual((by_clip['c1']['source'], by_clip['c1']['video'], by_clip['c1']['included']),
                         ('pixel_cut', 'v01', True))
        self.assertEqual(by_clip['zz']['exclusion_reason'], 'not_in_key')
        self.assertEqual([t['trial_id'] for t in result['trials']], ['c1'])

    def test_exclusions_never_turn_missing_answers_into_no(self):
        rows = [row('c1', None, timed_out=True), row('c2', 'boundary', played_fully=False),
                row('c3', None, media_error='media_error_4'), row('c4', 'boundary'),
                row('c4', 'no_boundary')]
        trial_key = key(c1='pixel_cut', c2='pixel_cut', c3='pixel_cut', c4='pixel_cut')
        result = self.run_scoring([session('a', rows), session('b', [], finished=False,
                                                                trialdata=[row('c4', 'no_boundary')]),
                                   session('c', [row('c4', 'boundary'),
                                                 dict(trial_id='inactivity_end', ended_early=True)])], trial_key)
        reasons = [r['exclusion_reason'] for r in result['rows']]
        self.assertEqual(reasons.count('timed_out'), 1)
        self.assertEqual(reasons.count('not_played_fully'), 1)
        self.assertEqual(reasons.count('media_error'), 1)
        self.assertEqual(reasons.count('repeated_clip'), 1)
        self.assertEqual(reasons.count('unfinished_session'), 1)
        self.assertEqual(reasons.count('ended_early_session'), 1)
        c4 = next(t for t in result['trials'] if t['trial_id'] == 'c4')
        self.assertEqual((c4['boundary_n'], c4['judgements']), (1, 1), 'only the first valid answer of finished sessions')
        partial = self.run_scoring([session('b', [], finished=False, trialdata=[row('c4', 'no_boundary')])],
                                   key(c4='pixel_cut'), include_partial=True)
        self.assertEqual(partial['trials'][0]['judgements'], 1)

    def test_snapshot_choice_and_participant_quality(self):
        early = session('x', [row('c1', 'boundary')], finished_at='2026-01-01T00:05:00Z')
        late = session('x', [row('c1', 'no_boundary')], finished_at='2026-01-01T00:09:00Z')
        result = self.run_scoring([late, early], key(c1='pixel_cut'))
        self.assertEqual(result['trials'][0]['boundary_n'], 1, 'the earliest final snapshot counts')
        self.assertEqual(result['participants'][0]['export_snapshots'], 2)
        self.assertEqual(result['participants'][0]['completion_seconds'], 300)
        with self.assertRaises(ValueError):
            self.run_scoring([dict(finished=True, trialdata=[row('c1', 'boundary')])], key(c1='pixel_cut'))

    def test_dprime_and_property_relations(self):
        rows = [row(f'c{i}', 'boundary' if i % 4 else 'no_boundary') for i in range(12)]
        rows += [row(f'f{i}', 'no_boundary') for i in range(12)]
        trial_key = key(**{f'c{i}': dict(source='pixel_cut', time_since_previous_cut=float(i)) for i in range(12)},
                        **{f'f{i}': 'foil' for i in range(12)})
        result = self.run_scoring([session('p', rows)], trial_key)
        person = result['participants'][0]
        self.assertAlmostEqual(person['candidate_boundary_rate'], 0.75)
        # Hautus (1995) log-linear correction: z(9.5 / 13) - z(0.5 / 13) = 0.6151 - (-1.7688).
        self.assertAlmostEqual(person['dprime'], 2.3839, places=3)
        props = [p for p in result['properties'] if p['property'] == 'time_since_previous_cut' and p['source'] == 'pixel_cut']
        self.assertEqual(sum(p['trials'] for p in props), 12)
        self.assertAlmostEqual(scoring.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(scoring.spearman([1, 2, 3, 4], [4, 3, 2, 1]), -1.0)
        self.assertIsNone(scoring.spearman([1, 2], [1, 2]))

    def test_completion_bonus_goes_to_finished_sessions_with_three_of_four_attention_checks(self):
        def person(name, correct, **changes):
            checks = [row(f'a{n}', 'boundary' if n < correct else 'no_boundary', role='attention_check')
                      for n in range(4)]
            rows = [dict(r, PROLIFIC_PID=f'PID-{name}', completion_bonus_usd=0.8) for r in [row('c1', 'boundary')] + checks]
            return session(name, rows, **changes)
        people = [person('all', 4), person('three', 3), person('two', 2),
                  person('unfinished', 4, finished=False, trialdata=[row('c1', 'boundary', PROLIFIC_PID='PID-unfinished',
                                                                         completion_bonus_usd=0.8)])]
        result = self.run_scoring(people, key(c1='pixel_cut'))
        self.assertEqual(sorted(result['bonus_file'].splitlines()), ['PID-all,0.80', 'PID-three,0.80'])
        self.assertEqual(sum(p['bonus_eligible'] for p in result['participants']), 2)
        self.assertIn('Completion bonus', result['report'])


class DemoServerTest(unittest.TestCase):
    def test_saves_only_server_issued_session_names_inside_the_save_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            build, saves = Path(tmp) / 'build', Path(tmp) / 'saves' / 'inner'
            shutil.copytree(ROOT / 'event_boundary_pilot' / 'fixture', build / 'study')
            server = subprocess.Popen([sys.executable, str(ROOT / 'scripts' / 'serve_event_boundary_demo.py'),
                                       '--build', str(build), '--save-dir', str(saves), '--port', '0'],
                                      stdout=subprocess.PIPE, text=True)
            try:
                address = server.stdout.readline().strip()

                def post(name):
                    request = urllib.request.Request(address + 'demo-save', method='POST',
                                                     data=json.dumps({'session': name, 'finished': False}).encode(),
                                                     headers={'Content-Type': 'application/json'})
                    try:
                        with urllib.request.urlopen(request) as response:
                            return response.status
                    except urllib.error.HTTPError as error:
                        error.close()
                        return error.code
                self.assertEqual(post('../escaped'), 400)
                self.assertEqual(post('demo-0123456789ab'), 204)
            finally:
                server.terminate()
                server.wait()
                server.stdout.close()
            self.assertEqual(sorted(p.relative_to(tmp).as_posix() for p in Path(tmp).rglob('*.json')
                                    if 'study' not in p.parts),
                             ['saves/inner/demo-0123456789ab.progress.json'])


class FixtureTest(unittest.TestCase):
    def test_committed_fixture_is_synthetic_and_complete(self):
        fixture = ROOT / 'event_boundary_pilot' / 'fixture'
        manifest = json.loads((fixture / 'manifest.json').read_text())
        bundle = json.loads((fixture / 'lists.json').read_text())
        self.assertEqual(manifest['study_id'], bundle['study_id'])
        self.assertTrue(all(sorted(t) == ['trial_id', 'video_url'] for t in manifest['trials']), 'no answer key served')
        clips = manifest['trials'] + manifest['practice'] + manifest['examples'] + manifest['attention_checks']
        self.assertEqual({p.name for p in (fixture / 'clips').iterdir()}, {Path(c['video_url']).name for c in clips})
        self.assertEqual(sorted(p.name for p in fixture.iterdir()), ['clips', 'lists.json', 'manifest.json'])


if __name__ == '__main__':
    unittest.main()
