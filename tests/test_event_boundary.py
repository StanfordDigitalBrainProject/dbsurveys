"""Event boundary trial builder and scoring, on synthetic media and records only."""
import contextlib
import csv
import io
import json
import math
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
            cls.inputs, cls.out, synthetic.SELECTION, judges=2, per_list=2, seed='test', size=(320, 180), crf=35, jobs=4,
            id_seed=synthetic.ID_SEED)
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

    def test_the_key_records_the_cut_time_and_clip_for_one_build(self):
        with open(self.out / 'key.csv', newline='') as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(list(rows[0]), ['trial_id', 'source', 'block', 'video', 'candidate_frame', 'candidate_time',
                                         'context_seconds', 'clip_start', 'clip_end', 'cut_offset_s', 'fps',
                                         'video_duration', 'footage', 'proposals_in_window', 'build_id'])
        self.assertEqual([row['trial_id'] for row in rows], [t['trial_id'] for t in self.key])
        self.assertEqual({row['build_id'] for row in rows}, {self.manifest['build_id']})
        for trial in self.key:
            self.assertEqual(trial['proposals_in_window'], 1 if trial['source'] == 'pixel_cut' else 0, trial)
            self.assertEqual(trial['footage'], f"{trial['block']}/{trial['video']}")
            self.assertAlmostEqual(trial['clip_end'] - trial['clip_start'], 3.0, places=3)
            self.assertGreaterEqual(trial['cut_offset_s'], 1.0)
            self.assertLessEqual(trial['cut_offset_s'], 2.0)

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
        self.assertEqual(sorted(k for k in manifest if not isinstance(manifest[k], list)),
                         ['base_url', 'build_id', 'clip_size', 'context_seconds', 'format_version', 'study_id'])

    def test_foils_match_candidates_and_stay_clear_of_cuts_and_edges(self):
        cuts = {}
        for block, video, _, shots, _ in synthetic.VIDEOS:
            cuts[(block, video)] = [sum(shots[:i + 1]) for i in range(len(shots) - 1)]
        foils = [t for t in self.key if t['source'] == 'foil']
        self.assertEqual(len(foils), 5)
        with_cuts = [bool(cuts[(f['block'], f['video'])]) for f in foils]
        self.assertTrue(any(with_cuts) and not all(with_cuts))
        for foil in foils:
            for cut in cuts[(foil['block'], foil['video'])]:
                self.assertGreaterEqual(abs(foil['candidate_time'] - cut), 1.5, foil)
            self.assertGreaterEqual(foil['clip_start'], 0)
            self.assertLessEqual(foil['clip_end'], foil['video_duration'] + 1e-6)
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

    def test_clips_are_silent_letterboxed_h264_and_hold_the_cut_at_its_offset(self):
        served = self.out / 'study'
        for trial in self.manifest['trials'] + self.manifest['practice'] + self.manifest['attention_checks']:
            path = served / trial['video_url']
            info = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
                                              'stream=codec_type,codec_name,width,height', '-of', 'json', str(path)],
                                             check=True, capture_output=True, text=True).stdout)
            kinds = {s['codec_type']: s for s in info['streams']}
            self.assertEqual((kinds['video']['codec_name'], kinds['video']['width'], kinds['video']['height']), ('h264', 320, 180))
            self.assertNotIn('audio', kinds, 'every clip is muted, whatever its source had')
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
                                                    per_list=2, seed='test', media=False, id_seed=synthetic.ID_SEED)
        self.assertEqual(manifest['trials'], self.manifest['trials'])
        self.assertEqual(manifest['build_id'], self.manifest['build_id'])
        self.assertEqual(key, self.key)
        self.assertEqual(bundle, self.bundle)
        with tempfile.TemporaryDirectory() as other:
            changed_manifest, changed, _, _ = trials.build(self.inputs, Path(other) / 'b', synthetic.SELECTION,
                                                           judges=2, per_list=2, seed='other', media=False,
                                                           id_seed=synthetic.ID_SEED)
        self.assertNotEqual(changed['lists'], self.bundle['lists'])
        self.assertNotEqual(changed_manifest['build_id'], self.manifest['build_id'], 'another build, another id')

    def test_the_public_seed_cannot_reveal_which_ids_hold_a_proposal(self):
        def labels(key):
            return {t['trial_id']: t['source'] for t in key}
        with tempfile.TemporaryDirectory() as other:
            manifest, bundle, _, key = trials.build(self.inputs, Path(other) / 'b', synthetic.SELECTION, judges=2,
                                                    per_list=2, seed='test', media=False, id_seed='another-secret')
        self.assertEqual(manifest['trials'], self.manifest['trials'], 'served trials look the same')
        self.assertEqual(bundle['seed'], self.bundle['seed'])
        self.assertNotEqual(labels(key), labels(self.key), 'the private seed alone moves the labels')
        self.assertNotEqual(bundle['lists'], self.bundle['lists'], 'and the lists')
        # The old leak: proposals first, then foils, shuffled with the public seed.
        guess = [dict(source='pixel_cut')] * self.report['candidates'] + [dict(source='foil')] * self.report['foils']
        trials.random.Random('test:ids').shuffle(guess)
        self.assertNotEqual({f't{n:02d}': g['source'] for n, g in enumerate(guess, 1)}, labels(self.key))
        # Lists built from the public seed alone do not match the served ones.
        public, _ = trials.build_lists(self.key, [a['trial_id'] for a in self.manifest['attention_checks']], 2, 2, 'test')
        self.assertNotEqual(public, self.bundle['lists'])
        for missing in (None, '', '  ', 'test'):
            with tempfile.TemporaryDirectory() as other, self.assertRaises(SystemExit):
                trials.build(self.inputs, Path(other) / 'b', synthetic.SELECTION, seed='test', media=False,
                             id_seed=missing)
        self.assertNotIn(synthetic.ID_SEED, json.dumps(self.report), 'only a fingerprint of the private seed')

    def test_context_is_one_setting_of_at_least_one_second(self):
        with tempfile.TemporaryDirectory() as other:
            _, _, report, key = trials.build(self.inputs, Path(other) / 'b', synthetic.SELECTION, context=1.0,
                                             judges=2, per_list=2, seed='test', media=False,
                                             id_seed=synthetic.ID_SEED)
        self.assertEqual(report['candidates'], 6, 'a 2 s clip fits the 2.5 s video v10')
        self.assertTrue(all(t['context_seconds'] == 1.0 and abs(t['clip_end'] - t['clip_start'] - 2.0) < 1e-3
                            for t in key))
        with tempfile.TemporaryDirectory() as other, self.assertRaises(SystemExit):
            trials.build(self.inputs, Path(other) / 'b', synthetic.SELECTION, context=0.8, media=False,
                         id_seed=synthetic.ID_SEED)

    def test_refuses_a_used_folder_and_an_incomplete_selection(self):
        with self.assertRaises(SystemExit):
            trials.build(self.inputs, self.out, synthetic.SELECTION, media=False, id_seed=synthetic.ID_SEED)
        bad = json.loads(json.dumps(synthetic.SELECTION))
        bad['practice'][0]['expected'] = 'maybe'
        with tempfile.TemporaryDirectory() as other, self.assertRaises(SystemExit):
            trials.build(self.inputs, Path(other) / 'b', bad, media=False, id_seed=synthetic.ID_SEED)
        bad = json.loads(json.dumps(synthetic.SELECTION))
        bad['examples'][0]['segments'][0]['end'] = 99
        with tempfile.TemporaryDirectory() as other, self.assertRaises(SystemExit):
            trials.build(self.inputs, Path(other) / 'b', bad, media=False, id_seed=synthetic.ID_SEED)


class ProposalCountTest(unittest.TestCase):
    def test_proposals_inside_the_window_are_counted_once_on_the_source_footage(self):
        videos = {('b', 'v'): dict(fps=25.0), ('b', 'x'): dict(fps=25.0)}
        # x shows v from 4.0 s on; v's 5.0 s proposal reappears in x at 1.0 s.
        aliases = {('b', 'x'): (('b', 'v'), 4.0)}
        times = {('b', 'v'): [2.0, 3.4, 5.0, 5.02], ('b', 'x'): [1.0]}
        count = trials.proposals_in_window
        self.assertEqual(count(dict(block='b', video='v', clip_start=0.5, clip_end=3.5), aliases, times, videos),
                         (2, 'b/v'))
        self.assertEqual(count(dict(block='b', video='v', clip_start=3.5, clip_end=6.5), aliases, times, videos),
                         (1, 'b/v'), 'two proposals a frame apart are one, and 3.4 s is outside [3.5, 6.5)')
        self.assertEqual(count(dict(block='b', video='x', clip_start=0.0, clip_end=3.0), aliases, times, videos),
                         (1, 'b/v'), 'an excerpt counts on its source footage')
        self.assertEqual(count(dict(block='b', video='v', clip_start=2.0, clip_end=2.0), aliases, times, videos)[0], 0)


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

    def test_which_lists_a_clip_sits_on_does_not_reveal_its_source(self):
        # Equal numbers of each kind, so with no leak every set of lists holds
        # both kinds equally often across private seeds (a chi-square near its
        # degrees of freedom). Dealing each kind in fixed runs gave runs that
        # held 7 of one kind for every 6 of the other, whatever the seed.
        main = [dict(trial_id=f'c{i}', source='pixel_cut', block='b', video=f'v{i}') for i in range(52)]
        main += [dict(trial_id=f'f{i}', source='foil', block='b', video=f'w{i}') for i in range(52)]
        source = {t['trial_id']: t['source'] for t in main}
        counts = {}
        for seed in range(100):
            lists, count = trials.build_lists(main, ['attention-1'], 5, 35, f'private-{seed}')
            self.assertEqual(count, 8)
            self.assertEqual({len(l['trial_ids']) for l in lists}, {66}, '65 research clips and the check per list')
            member = {}
            for l in lists:
                for trial_id in l['trial_ids']:
                    member.setdefault(trial_id, set()).add(l['list_id'])
            for trial_id, kind in source.items():
                self.assertEqual(len(member[trial_id]), 5)
                cell = counts.setdefault(frozenset(member[trial_id]), {'pixel_cut': 0, 'foil': 0})
                cell[kind] += 1
        chi2 = sum((c['pixel_cut'] - c['foil']) ** 2 / (c['pixel_cut'] + c['foil']) for c in counts.values())
        df = len(counts) - 1
        self.assertGreater(len(counts), 8, 'no fixed runs of lists')
        self.assertLess(chi2, df + 4 * math.sqrt(2 * df), (chi2, df))


def row(clip, response, role='main', **changes):
    value = dict(trial_id='boundary_judgement', trial_role=role, exp_stage='practice' if role == 'practice' else 'main',
                 clip_id=clip, response=response, rt=800, timed_out=False, played_fully=True, media_error=None,
                 list_id='list-01', time_elapsed=500000, expected_response=None if role == 'main' else 'boundary',
                 build_id='B1')
    value.update(changes)
    return value


def session(name, rows, **changes):
    value = dict(session=name, finished=True, trialdata=rows + [dict(trial_id='end')],
                 started_at='2026-01-01T00:00:00Z', finished_at='2026-01-01T00:10:00Z', freed_reason=None)
    value.update(changes)
    return value


def key(**sources):
    """Key rows: clip id -> source, or a dict of fields including source."""
    return [dict(trial_id=clip, build_id='B1', **(value if isinstance(value, dict) else dict(source=value)))
            for clip, value in sources.items()]


class ScoringTest(unittest.TestCase):
    def run_scoring(self, sessions, trial_key, bonus_usd=0.8, **options):
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp) / 'export.json'
            export.write_text(json.dumps(sessions))
            path = Path(tmp) / 'key.csv'
            fields = list(dict.fromkeys(f for item in trial_key for f in item))
            with open(path, 'w', newline='') as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerows(trial_key)
            options.setdefault('resamples', 200)
            result = scoring.run(export, path, Path(tmp) / 'out', bonus_usd, **options)
            result['report'] = (Path(tmp) / 'out' / 'report.md').read_text()
            bonus = Path(tmp) / 'out' / 'bonus.csv'
            result['bonus_file'] = bonus.read_text() if bonus.exists() else None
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
        # Wilson (1927) 95% interval for 3 of 5: 0.2307 to 0.8824.
        self.assertAlmostEqual(by_id['c2']['ci_low'], 0.2307, places=3)
        self.assertAlmostEqual(by_id['c2']['ci_high'], 0.8824, places=3)
        self.assertEqual((by_id['c2']['majority'], by_id['f1']['majority']), ('boundary', 'no_boundary'))
        self.assertEqual(by_id['c9']['judgements'], 0, 'unjudged key trials stay visible')
        self.assertIsNone(by_id['c9']['boundary_proportion'])
        sources = {s['source']: s for s in result['sources']}
        self.assertEqual(list(sources), ['pixel_cut', 'foil'])
        self.assertEqual((sources['pixel_cut']['majority_boundary_trials'], sources['pixel_cut']['trials_judged'],
                          sources['pixel_cut']['trials']), (2, 2, 3))
        self.assertEqual(sources['foil']['majority_boundary_proportion'], 0)
        people_rows = {p['participant']: p for p in result['participants']}
        self.assertEqual(len(people_rows), 5)
        self.assertTrue(all(p['attention_matching'] == p['attention_total'] == 1 for p in result['participants']))
        self.assertEqual(sorted(p['practice_agreement'] for p in result['participants']), [0, 1, 1, 1, 1])
        self.assertIn('Secondary: share of clips a majority calls a boundary', result['report'])
        self.assertIn('never used to exclude a participant, reject a submission or reduce pay', result['report'])

    def test_primary_difference_weights_clips_equally_and_resamples_participants_within_lists(self):
        # Two lists. Proposal clip c1 is seen by everyone and c2 only by list-01;
        # no-proposal clip f1 by everyone. Clip fractions: c1 4/4, c2 1/2, f1 1/4.
        votes = {'p0': ('list-01', 'boundary', 'boundary', 'boundary'),
                 'p1': ('list-01', 'boundary', 'no_boundary', 'no_boundary'),
                 'p2': ('list-02', 'boundary', None, 'no_boundary'),
                 'p3': ('list-02', 'boundary', None, 'no_boundary')}
        people = []
        for name, (list_id, c1, c2, f1) in votes.items():
            rows = [row('c1', c1, list_id=list_id), row('f1', f1, list_id=list_id)]
            if c2:
                rows.append(row('c2', c2, list_id=list_id))
            people.append(session(name, rows))
        trial_key = key(c1=dict(source='pixel_cut', footage='b/v1', proposals_in_window='1'),
                        c2=dict(source='pixel_cut', footage='b/v2', proposals_in_window='3'),
                        f1=dict(source='foil', footage='b/v2', proposals_in_window='0'),
                        f9=dict(source='foil', footage='b/v3', proposals_in_window='0'))
        result = self.run_scoring(people, trial_key)
        by = {c['analysis']: c for c in result['contrasts']}
        primary = by['primary']
        # Equal clip weights: (1 + 0.5) / 2 = 0.75 against 0.25, not the pooled 5/6 against 1/4.
        self.assertAlmostEqual(primary['proposal_mean'], 0.75)
        self.assertAlmostEqual(primary['no_proposal_mean'], 0.25)
        self.assertAlmostEqual(primary['difference_pp'], 50.0)
        self.assertEqual((primary['no_proposal_clips_judged'], primary['no_proposal_clips']), (1, 2),
                         'an unjudged clip stays missing, never zero')
        self.assertLessEqual(primary['ci_low_pp'], 50.0)
        self.assertGreaterEqual(primary['ci_high_pp'], 50.0)
        self.assertEqual((primary['resamples'], primary['resamples_defined']), (200, 200))
        again = self.run_scoring(people, trial_key)
        self.assertEqual(again['contrasts'], result['contrasts'], 'a fixed seed gives the same interval')
        # Robustness: single proposal keeps c1 only; dropping v1 (ties go to the first name) leaves c2;
        # v2 is the only video with both kinds.
        self.assertAlmostEqual(by['single_proposal']['difference_pp'], 75.0)
        self.assertEqual(by['single_proposal']['proposal_clips'], 1)
        self.assertEqual(by['without_largest_video']['dropped_video'], 'b/v1')
        self.assertAlmostEqual(by['without_largest_video']['difference_pp'], 25.0)
        self.assertEqual(by['shared_videos']['videos'], 1)
        self.assertAlmostEqual(by['shared_videos']['difference_pp'], 25.0)
        shifts = {s['footage']: s for s in result['shifts']}
        self.assertAlmostEqual(shifts['b/v1']['shift_pp'], -25.0)
        self.assertIsNone(shifts['b/v2']['difference_pp_without'], 'without v2 no no-proposal clip is judged')
        self.assertAlmostEqual(shifts['b/v3']['shift_pp'], 0.0)
        coverage = {(c['list_id'], c['source']): c for c in result['coverage']}
        self.assertEqual(coverage[('list-01', 'pixel_cut')]['judgements_included'], 4)
        self.assertEqual(coverage[('list-02', 'foil')]['participants'], 2)
        self.assertIn('Primary: difference in yes rates', result['report'])
        self.assertIn('window-level association', result['report'])
        self.assertLess(result['report'].index('Primary'), result['report'].index('Secondary'))

    def test_interrupted_viewings_are_counted_and_still_scored(self):
        seen = dict(hidden_ms=0, hidden_count=0, hidden_clip_seconds=0, window_unfocused=False, playback_rates=[1],
                    playback_rate_changed=False, retry_count=0, earlier_errors=[], window_width_at_start=1280,
                    window_height_at_start=800, smallest_window_width=1280, smallest_window_height=800,
                    pixel_ratio_at_start=2, pixel_ratio_changed=False)
        examples = [dict(trial_id='example', played_fully=True), dict(trial_id='example', played_fully=False)]

        def person(name, c1, f1, change1={}, change2={}):
            return session(name, examples + [row('c1', c1, **{**seen, **change1}), row('f1', f1, **{**seen, **change2})])
        people = [person('a', 'boundary', 'no_boundary', dict(window_unfocused=True, smallest_window_width=900)),
                  person('b', 'no_boundary', 'boundary', dict(hidden_ms=900, hidden_count=1),
                         dict(playback_rates=[1, 2], playback_rate_changed=True)),
                  person('c', 'no_boundary', 'no_boundary', dict(retry_count=1, earlier_errors=['media_error_2']))]
        trial_key = key(c1='pixel_cut', f1='foil')
        result = self.run_scoring(people, trial_key)
        old = [session(n, [row('c1', c), row('f1', f)]) for n, c, f in
               [('a', 'boundary', 'no_boundary'), ('b', 'no_boundary', 'boundary'), ('c', 'no_boundary', 'no_boundary')]]
        before = self.run_scoring(old, trial_key)
        for name in ('contrasts', 'trials', 'sources', 'shifts', 'coverage'):
            self.assertEqual(result[name], before[name], f'{name}: the record never changes the primary analysis')
        self.assertAlmostEqual(result['contrasts'][0]['difference_pp'], 0)
        self.assertIn('3 of 6 included answers', result['report'])
        self.assertIn('page hidden 1, speed changed 1, retried after an error 1', result['report'])
        self.assertIn('lacked focus at some point in 1 viewings', result['report'])
        self.assertIn('smaller than at the start of the clip in 1 of 6 viewings, and the display scale (zoom) changed in 0', result['report'])
        self.assertIn('failed or did not play to its end | 3 of 3 recorded |', result['report'])
        self.assertEqual({p['examples_not_played_fully'] for p in result['participants']}, {1})
        self.assertIn('interruptions are unknown', before['report'])
        self.assertTrue(all(r['interruptions'] is None for r in before['rows']), 'old rows are unknown, not uninterrupted')

    def test_answers_without_a_viewing_record_are_counted_as_unknown(self):
        rows = [row('c1', 'boundary', retry_count=0, hidden_count=0), row('f1', 'no_boundary')]
        result = self.run_scoring([session('a', rows)], key(c1='pixel_cut', f1='foil'))
        self.assertIn('1 included answers have no viewing record', result['report'])
        self.assertNotIn('smaller than at the start', result['report'], 'a record without window sizes claims nothing about them')

    def test_shared_video_coverage_counts_only_videos_with_both_kinds_judged(self):
        # v1 and v2 each supply both kinds of clip, but v2's only no-proposal clip f2 is never judged,
        # so only v1 enters the shared-video estimate and its coverage counts. v1's own unjudged clips,
        # c4 and f3, stay in the clip totals as missing.
        people = [session(f'p{i}', [row('c1', 'boundary'), row('c3', 'no_boundary'),
                                    row('f1', 'no_boundary' if i else 'boundary'), row('c2', 'boundary')])
                  for i in range(2)]
        trial_key = key(c1=dict(source='pixel_cut', footage='b/v1'), c3=dict(source='pixel_cut', footage='b/v1'),
                        c4=dict(source='pixel_cut', footage='b/v1'),
                        f1=dict(source='foil', footage='b/v1'), f3=dict(source='foil', footage='b/v1'),
                        c2=dict(source='pixel_cut', footage='b/v2'), f2=dict(source='foil', footage='b/v2'))
        result = self.run_scoring(people, trial_key)
        shared = {c['analysis']: c for c in result['contrasts']}['shared_videos']
        self.assertEqual((shared['videos'], shared['videos_eligible']), (1, 2))
        self.assertEqual((shared['proposal_clips'], shared['proposal_clips_judged']), (3, 2))
        self.assertEqual((shared['no_proposal_clips'], shared['no_proposal_clips_judged']), (2, 1))
        self.assertEqual((shared['proposal_judgements'], shared['no_proposal_judgements']), (4, 2))
        # v1 alone: proposals 1/2 against 1/2, so the estimate itself is unchanged by v2.
        self.assertAlmostEqual(shared['difference_pp'], 0.0)
        line = next(x for x in result['report'].splitlines() if '(1 of 2 videos contributed)' in x)
        self.assertIn('| 2/3 and 1/2 |', line)

    def test_resampling_keeps_each_list_and_each_participant_together(self):
        design = scoring.Design({'c1': dict(source='pixel_cut'), 'f1': dict(source='foil')})
        people = {'a': ('list-01', {'c1': 1, 'f1': 0}), 'b': ('list-02', {'c1': 0, 'f1': 0})}
        draws = scoring.resample(design, people, resamples=50)['primary']
        # Each list keeps its one participant, so every draw is the observed 50 points.
        self.assertEqual(draws, [50.0] * 50)
        self.assertIsNone(design.contrast('single_proposal', {'c1': 1.0, 'f1': 0.0})[1],
                          'a key without proposal counts cannot support that check')

    def test_the_key_supplies_source_and_unknown_clips_are_excluded(self):
        result = self.run_scoring([session('a', [row('c1', 'boundary'), row('zz', 'boundary')])],
                                  key(c1=dict(source='pixel_cut', video='v01', cut_offset_s='1.8')))
        by_clip = {r['clip_id']: r for r in result['rows']}
        self.assertEqual((by_clip['c1']['source'], by_clip['c1']['video'], by_clip['c1']['included']),
                         ('pixel_cut', 'v01', True))
        self.assertEqual(by_clip['zz']['exclusion_reason'], 'not_in_key')
        self.assertEqual([t['trial_id'] for t in result['trials']], ['c1'])

    def test_judgements_from_another_build_are_never_joined_to_this_key(self):
        rows = [row('c1', 'boundary'), row('c2', 'boundary', build_id='B2'), row('c3', 'boundary', build_id=None)]
        result = self.run_scoring([session('a', rows)], key(c1='pixel_cut', c2='foil', c3='foil'))
        by_clip = {r['clip_id']: r for r in result['rows']}
        self.assertTrue(by_clip['c1']['included'])
        for clip in ('c2', 'c3'):
            self.assertEqual(by_clip[clip]['exclusion_reason'], 'wrong_build')
            self.assertIsNone(by_clip[clip]['source'])
        self.assertEqual({t['trial_id']: t['judgements'] for t in result['trials']}, {'c1': 1, 'c2': 0, 'c3': 0})
        mixed = key(c1='pixel_cut') + [dict(trial_id='c2', source='foil', build_id='B2')]
        with self.assertRaises(ValueError):
            self.run_scoring([session('a', rows)], mixed)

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

    def test_reloaded_sessions_are_counted_and_never_excluded(self):
        people = [session(name, [row('c1', 'boundary')], **loads) for name, loads in
                  [('once', dict(page_loads=1)), ('reloaded', dict(page_loads=3)), ('unknown', {})]]
        people.append(session('gone', [], finished=False, trialdata=[row('c1', 'boundary')], page_loads=2))
        result = self.run_scoring(people, key(c1='pixel_cut'))
        self.assertEqual(sorted((str(p['page_loads']), p['exclusion_reason']) for p in result['participants']),
                         [('1', ''), ('2', 'unfinished_session'), ('3', ''), ('None', '')])
        self.assertIn('more than one page load (a reload starts the study over) | 1 of 2 recorded |', result['report'])
        self.assertEqual(result['trials'][0]['judgements'], 3)

    def test_completion_bonus_goes_to_finished_sessions_at_the_operator_amount(self):
        def person(name, correct, **changes):
            checks = [row(f'a{n}', 'boundary' if n < correct else 'no_boundary', role='attention_check')
                      for n in range(4)]
            rows = [dict(r, PROLIFIC_PID=f'PID-{name}', completion_bonus_usd=50) for r in [row('c1', 'boundary')] + checks]
            return session(name, rows, **changes)
        people = [person('all', 4), person('none', 0),
                  person('unfinished', 4, finished=False, trialdata=[row('c1', 'boundary', PROLIFIC_PID='PID-unfinished')]),
                  person('idle', 4, trialdata=[row('c1', 'boundary', PROLIFIC_PID='PID-idle'),
                                               dict(trial_id='inactivity_end', ended_early=True)])]
        result = self.run_scoring(people, key(c1='pixel_cut'), bonus_usd=0.8)
        self.assertEqual(sorted(result['bonus_file'].splitlines()), ['PID-all,0.80', 'PID-none,0.80'],
                         'finishing is the only rule, and the amount recorded by the browser is ignored')
        self.assertEqual(sum(p['bonus_eligible'] for p in result['participants']), 2)
        self.assertIn('Completion bonus', result['report'])
        with self.assertRaises(SystemExit):
            self.run_scoring(people, key(c1='pixel_cut'), bonus_usd=0)

    def test_dbdeploy_export_gets_no_bonus_list_and_names_the_payment_commands(self):
        # dbdeploy writes the session pseudonym wherever a Prolific ID was recorded.
        def person(name, **changes):
            rows = [dict(r, PROLIFIC_PID=name, SESSION_ID=name) for r in [row('c1', 'boundary'), row('f1', 'no_boundary')]]
            return session(name, rows, list_index=0, **changes)
        people = [person('0123456789abcdef'), person('fedcba9876543210'),
                  person('00112233aabbccdd', finished=False, finished_at=None)]
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp) / 'export'
            export.mkdir()
            (export / 'manifest.json').write_text(json.dumps(dict(format=1)))
            for name, items in (('results', people[:2]), ('unfinished', people[2:])):
                (export / f'{name}.jsonl').write_text(''.join(json.dumps(p) + '\n' for p in items))
            key_path = Path(tmp) / 'key.csv'
            key_path.write_text('trial_id,source,build_id\nc1,pixel_cut,B1\nf1,foil,B1\n')
            out = Path(tmp) / 'out'
            with contextlib.redirect_stdout(io.StringIO()):
                scoring.main(['--export', str(export), '--key', str(key_path), '--out', str(out)])
            self.assertFalse((out / 'bonus.csv').exists(), 'no payment list of session pseudonyms')
            report = (out / 'report.md').read_text()
            self.assertIn('2 of 3 participants finished', report)
            self.assertIn('the operator pays the completion bonus with `dbdeploy bonus prepare` and then '
                          '`dbdeploy bonus pay`', report)
            self.assertIsNone(json.loads((out / 'provenance.json').read_text())['bonus_usd'])
            people_rows = list(csv.DictReader(open(out / 'participants.csv')))
            self.assertEqual(sorted(r['bonus_eligible'] for r in people_rows), ['False', 'True', 'True'])
            self.assertNotIn('0123456789abcdef', ''.join(f.read_text() for f in out.iterdir()))
        self.assertEqual(self.run_scoring(people[:2], key(c1='pixel_cut'), bonus_usd=0.8)['bonus_file'], None,
                         'the bonus amount does not bring the list back')


class PrivateOutputTest(unittest.TestCase):
    def test_builder_and_scorer_refuse_output_folders_inside_the_repository(self):
        inside = ROOT / 'event_boundary_pilot' / 'private-output-test'
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp) / 'export.json'
            export.write_text(json.dumps([session('a', [row('c1', 'boundary', PROLIFIC_PID='PID-a')])]))
            key_path = Path(tmp) / 'key.csv'
            key_path.write_text('trial_id,source,build_id\nc1,pixel_cut,B1\n')
            with self.assertRaisesRegex(SystemExit, 'inside the repository'):
                scoring.run(export, key_path, inside, 0.8)
            with self.assertRaisesRegex(SystemExit, 'inside the repository'):
                trials.build(Path(tmp) / 'inputs', inside, synthetic.SELECTION, media=False,
                             id_seed=synthetic.ID_SEED)
        self.assertFalse(inside.exists(), 'nothing is written inside the repository')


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
