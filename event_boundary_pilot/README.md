# Event boundary pilot

`event_boundary_pilot` is a jsPsych 7 experiment for the Digital Brain Project's deployment server (dbdeploy) and the Experiment Factory site. People judge proposals rather than marking frames. An automatic cut detector proposes candidate boundaries in the project's movie clips. Each participant watches short windows of video, about half centred on a proposed cut and half on stretches with no proposed cut (foils). After each clip they answer **Event boundary** or **No event boundary**.

The repository holds the code, the trial builder, the scoring script, tests and a small synthetic fixture. The real clips, lists and manifest name dataset videos, so they are built into a private folder and served from a separate address. Nothing from the dataset is committed.

## What a participant does

1. **Consent.** The Stanford IRB protocol 79011 text, word for word, as in `video_rating_pilot`. Declining records nothing.
2. **Instructions.** Three short pages. The first gives the clip count and the time. The second defines an event boundary: one meaningful activity or situation ends and another begins. The third says that a camera cut is not automatically an event boundary and that a new activity can begin without a cut.
3. **Two example clips** with captions: a boundary without a cut, and a cut without a boundary. Continue unlocks once the clip has played.
4. **How to answer.** Each clip plays once, automatically. After it ends, **F** or the left button means *Event boundary*; **J** or the right button means *No event boundary*. Nobody marks the moment.
5. **Four practice clips** with feedback after each: two clear boundaries (one with a cut, one without) and two clear non-boundaries (one with a cut, one without).
6. **The main list:** 70 clips (35 candidates and 35 foils) plus 4 attention checks, in a fixed random order, with no feedback. A progress bar shows how far along the participant is, and there is a short break halfway. Data are saved after every clip.
7. **Finish**, which submits through the host.

**Timing.** In a local demo run of a full 74-clip list at 1366×768, answering about 1.2 s after each clip ended, a main clip took 4.4 s on average and the list took 5.4 minutes. The whole session took 8.5 minutes, including a 30-second read of the consent form and quick reading of the instructions. The estimate of 10 minutes leaves room for slower reading. All 78 clips played fully, with a median start delay of 26 ms and no stalls.

The video is large: the widest 16:9 frame that fits the window, up to 1280 px. There is one decision per trial. Replay is off; turning on `allow_replay` in `stimuli.js` adds a "Watch again" button.

### Time limits

They follow `video_rating_pilot`, and live in `eventBoundaryLimits` in `helpers.js`:

- Consent allows 5 minutes. Each instruction page, example, feedback page, break and intro screen allows 2 minutes, with a warning in the last 30 seconds.
- After a clip ends, the answer has 30 seconds, with a countdown in the last 10.
- If the browser refuses autoplay, a Play button appears and must be pressed within 30 seconds.
- Loading and buffering never use up an allowance.
- A timed-out clip is recorded unanswered and the study moves on. A third timed-out clip, or a timed-out screen, ends the session on a page asking the participant to return the submission. That ending calls `dataSync()` but never finishes the trial, so the session cannot be completed.
- Finish submits by itself after 60 seconds.

## Files

```
event_boundary_pilot/
  config.json                  run assets for the host; estimated time 10 minutes
  stimuli.js                   study address (study_base) and allow_replay
  study.js                     manifest and list validation, list assignment (also used by Node tests)
  helpers.js                   time limits, timer, frame size, clip prefetching
  plugin-boundary-judgement.js one trial: autoplay, two answers, timeouts, media errors
  consent.js                   IRB 79011 text, identical to video_rating_pilot/consent.js
  experiment.js                loading, consent, instructions, examples, practice, main list, inactivity endings
  style.css
  fixture/                     synthetic study (CC0 test-pattern clips) used by default and by the tests
scripts/event_boundary_trials.py      trial builder (Python 3.10+, ffmpeg)
scripts/serve_event_boundary_demo.py  private local demo server
analysis/event_boundary.py            scoring (python3 -m analysis.event_boundary)
tests/event_boundary_pilot.test.js    Node tests of the experiment code and fixture
tests/test_event_boundary.py          builder and scoring tests on synthetic media and records
tests/event_boundary_synthetic.py     synthetic inputs; rebuilds the fixture
```

## The study address

The experiment loads `manifest.json` and `lists.json` from **one folder**, `study_base` in `stimuli.js`. Each clip path in the manifest resolves against the manifest's `base_url` (`./`, the same folder). The default `fixture/` is the synthetic study in this repository. Before launch, set `study_base` to the public HTTP(S) address of the uploaded build, for example `https://storage.googleapis.com/<bucket>/event-boundary-v1/`, and nothing else changes. Addresses with credentials, query strings or fragments are rejected.

Where the clips will be hosted for Prolific is still open. The host must serve H.264/AAC MP4 with byte-range support, and allow cross-origin GET from the deploy site (CORS) so clips can be prefetched. Without CORS, clips still play, but each one loads only when its trial starts.

## Building trials

```sh
python3 scripts/event_boundary_trials.py /private/dbp-event-boundary/inputs /private/dbp-event-boundary/build \
  --selection /private/dbp-event-boundary/selection.json \
  --extra-candidates /private/dbp-boundary-proposals/pilot_additions.jsonl
```

The input folder holds `cuts/**/<block>.json`, one file per block listing each video's `cut_frames`, and `videos/**/<block>/<video>.mp4`. The output folder must be new or empty. Options, with their defaults: `--context 1.5` (seconds each side), `--judges 5` (participants per trial), `--candidates-per-list 35`, `--seed event-boundary-v1`, `--size 1280x720`, `--crf 23`. The same inputs and seed give the same trials and lists.

**Cut times use each video's own frame rate.** The clips run at 23.976 to 60 fps. A cut frame `n` is at `n / fps` seconds from the first frame. A check against pixel differences found each proposed frame within one frame of the measured change. Reading every video as 60 fps would misplace most cuts.

**Candidates** are every entry in `cut_frames`. Each records block, video, frame and time, plus its neighbours: `time_since_previous_cut`, `time_to_next_cut`, `segment_before`, `segment_after` (to the previous or next cut, or the clip edge), `cut_index`, `video_cut_count` and `cuts_in_window` (proposed cuts inside the clip, itself included). A candidate is skipped, and counted by reason in `build-report.json`, when:

- `window_outside_clip`: the context does not fit inside the video.
- `duplicate_footage`: the video is an excerpt of another video and the cut repeats one already proposed there (see `same_footage` below).
- `reserved_footage`: the video, or one sharing its footage, supplies a practice, example or attention clip.

**Foils** are matched in number to the candidates. A foil is centred at least `max(1.5 s, context)` from every proposed time and from both clip edges, so a foil clip never contains a proposal. Proposed times are the pixel cuts, every extra proposal (below, whether or not it is included), and the proposals of any excerpt video mapped onto its source. Foils come one per video while unused videos remain, alternating between videos with and without cuts. The centre is drawn uniformly from the allowed time, snapped to a frame. Excerpt videos and reserved footage are never foils. A foil is "no proposed cut", not "no boundary": the detector misses soft transitions, so some foils will be judged boundaries.

**Clips** are exported from `t - context` to `t + context` with no marker, letterboxed to 1280×720 (other aspect ratios keep their shape). They are H.264 High with yuv420p at the source frame rate, AAC stereo audio (videos without audio get a silent track), and `+faststart`. Served names are neutral (`clips/t01.mp4`), and trial IDs are assigned in a shuffled order, so a name says nothing about candidate versus foil.

**Lists.** Every candidate and every foil goes to `--judges` different lists, by dealing a shuffled order round-robin, so list sizes differ by at most one. The number of lists is `ceil(candidates × judges / candidates-per-list)`. Each list pairs its candidates with an equal number of foils, adds every attention check at evenly spaced positions, and is ordered at random from the seed. Clips from the same video are kept apart where possible. The host's `group_index` chooses the list as `group_index % lists`. Without one, a hash of the Prolific ID chooses; a preview chooses at random.

### A second proposal file

`--extra-candidates PATH` reads proposals from other signals, one JSON object per line with `block`, `video`, `frame` (at the video's own rate), `time_s`, `signal` (`semantic` or `visual`), `id` and `score`. The builder checks that each frame matches its time within one frame. These times always keep foils away. With `--include-extra` they also become trials with `source` `semantic_peak` or `visual_peak`, carrying `proposal_id` and `proposal_score`, and they go through the same skip rules as the cuts. A proposal in an excerpt video is a duplicate when the same signal proposed the same moment in the source video. The cut properties of an extra trial describe the pixel cuts around it, so `nearest_cut_distance` says how far it sits from the nearest cut. Extra proposals count as candidates when the lists are balanced, so foils grow to match them.

The pilot build passes the file without `--include-extra`: its trials are the pixel cuts and foils only. Against the current private inputs, 83 of the 150 extra proposals fit a 1.5 s window outside reserved footage. Including them would need 125 foils and 18 lists of 74 clips.

### The selection file

The selection file is private: it names dataset videos. Its shape:

```json
{
  "same_footage": [{"video": "0002/005", "source": "0001/059", "offset": 5.0}],
  "examples": [{"id": "...", "expected": "boundary", "caption": "...",
                "segments": [{"video": "0011/000", "start": 3.0, "end": 6.0}]}],
  "practice": [{"id": "...", "expected": "no_boundary", "feedback": "...",
                "segments": [{"video": "0002/043", "start": 0.0, "end": 3.0}]}],
  "attention_checks": [{"id": "...", "expected": "boundary",
                        "segments": [{"video": "...", "start": 2.0, "end": 3.5}, {"video": "...", "start": 2.0, "end": 3.5}]}]
}
```

`same_footage` declares that `video` shows `source` from `offset` seconds onward. In the current inputs, 27 block-0002 videos are the second halves (from 5.0 s) of block-0001 videos 057 to 083, found by matching frames. A clip with two segments joins them, which is how the unmistakable attention-check boundaries are made: two unrelated scenes, 1.5 s each.

### Held-out clips in the current selection

These come from videos that supply no main trial (block/video, seconds):

| Use | Clip | Expected | What happens |
|---|---|---|---|
| Example 1 | 0011/000, 3.0–6.0 | boundary | A man at the fridge; a second man jumps into his arms. No cut. |
| Example 2 | 0002/045, 0.0–3.0 | no boundary | Cut from a woman digging to a close-up of the same digging. |
| Practice 1 | 0001/009, 0.0–3.0 | boundary | A bus on a city street, cut to a woman juggling a ball in a park. |
| Practice 2 | 0002/043, 0.0–3.0 | no boundary | Cut to a new angle of the same wood turning on a lathe. |
| Practice 3 | 0003/041, 1.25–4.25 | boundary | A woman walks across a field, then crouches and starts working. No cut. |
| Practice 4 | 0003/007, 3.0–6.0 | no boundary | A haircut continues throughout. |
| Attention 1 | 0003/037 2.0–3.5 + 0003/011 2.0–3.5 | boundary | A dog, then a fire truck. |
| Attention 2 | 0003/030 2.0–3.5 + 0011/016 3.0–4.5 | boundary | Two men talking, then hands kneading slime. |
| Attention 3 | 0003/027, 3.0–6.0 | no boundary | A still object. |
| Attention 4 | 0003/040, 3.0–6.0 | no boundary | A woman speaking at a desk. |

0002/043 and 0002/045 are excerpts of 0001/073 and 0001/074, so the cuts in those two source videos (at 6.2 s and 6.37 s) are held out of the main lists as well.

## Local demo

```sh
python3 scripts/serve_event_boundary_demo.py --build /private/dbp-event-boundary/build \
  --save-dir /private/demo-saves
```

Open the printed `http://127.0.0.1:8790/` in Chrome (`?group_index=3` picks list 4). The server listens on this machine only. It serves the experiment from this folder and the private build at `/study/`, with byte ranges. The page has no doctype and mirrors the host contract: `window.efVars`, `window.dataSync()` after each clip, and an upload when the session finishes. With `--save-dir`, each save is written as a session record that the scoring script reads. jsPsych 7.3.1 loads from the jsDelivr CDN unless `--jspsych-dir` names a local copy, such as a deploy server's `static/jspsych7`.

## Deployment

The host loads the assets in `config.json`, calls `event_boundary_pilot_init()` and runs `event_boundary_pilot_experiment`, exactly as for `video_rating_pilot`. The first trial checks the window (at least 1000 × 520 with a mouse or trackpad), then loads and validates the manifest and lists, and retries on failure. A dbdeploy study file sets `experiment = "event_boundary_pilot"` and `lists` to the number of lists in the build. It omits `lists_file`, because the lists live at the study address, not in this repository. This experiment never redirects, never calls Prolific and never starts another jsPsych instance.

## Recorded data

Every row carries `exp_id`, `study_id`, `list_id`, `list_seed`, `assignment_mode`, `group_index`, `list_length`, `allow_replay`, `video_frame_width`, `video_frame_height`, `consent_given`, `consent_time`, `PROLIFIC_PID`, `STUDY_ID`, `SESSION_ID`, and the session summary `timed_out_clip_count`, `ended_early` and `early_end_reason`.

Each clip is a `boundary_judgement` row with:

- `clip_id` (the manifest trial ID), `exp_stage` (`practice` or `main`), `trial_role` (`practice`, `main` or `attention_check`), and `list_position` (1-based; null in practice).
- For main trials, every trial field: `source` (`pixel_cut` or `foil`; `semantic_peak` or `visual_peak` in a build that includes extra proposals), `block`, `video`, `candidate_frame`, `candidate_time`, `context_seconds`, `clip_start`, `clip_end`, `fps`, `video_duration`, `video_has_cuts`, `video_cut_count`, `cut_index`, `time_since_previous_cut`, `time_to_next_cut`, `segment_before`, `segment_after`, `nearest_cut_distance`, `cuts_in_window`, `proposal_id`, `proposal_score` (both empty for pixel cuts and foils).
- `response` (`boundary`, `no_boundary`, or null), `response_method` (`key` or `button`), and `rt` in ms from the end of the clip.
- `timed_out` and `timeout_step` (`response` or `start`), `played_fully`, `media_error`, `replay_count`, `playback_start_delay_ms`, `stall_ms`, `clip_seconds` and `trial_duration_ms`.
- For practice clips and attention checks, `expected_response` and `correct` (null when unanswered).

The `end` row adds `practice_total`, `practice_correct_count`, `attention_total` and `attention_correct_count`. An inactivity ending writes an `inactivity_end` row, as in `video_rating_pilot`.

## Scoring

```sh
python3 -m analysis.event_boundary --export /private/export --manifest /private/build/manifest.json --out /private/results
```

The input can be a dbdeploy export folder, Experiment Factory result JSON, or the demo's save folder. `--out` must be new or empty, and outside this repository. One snapshot is chosen per participant: the earliest final save, else the latest progress save. Sessions that were freed, ended early, or (unless `--include-partial`) never finished are excluded. A clip counts only if it played fully, was answered in time, and had no media error. A participant's repeat of a clip counts once. Practice and attention checks are reported per participant, never used to exclude anyone automatically.

- `trials.csv`: per candidate and per foil, the number of judgements, the proportion judging a boundary with a 95% Wilson interval, the majority, and pairwise agreement. With `--manifest`, trials nobody judged are listed too.
- `sources.csv`: one row per source present (pixel cuts, any extra proposal sources, foils) and one for all trials. Gives the pooled proportion with an interval, the mean per-trial proportion, the share of trials with a boundary majority with an interval, mean pairwise agreement, and a Fleiss-type kappa for unequal rater counts.
- `properties.csv`: for each cut property, the Spearman correlation with the per-trial boundary proportion, and pooled proportions in thirds of the property's range. Counts such as `cuts_in_window` are binned by value. A `none` bin holds trials where the property is absent, such as a first cut with no previous cut.
- `participants.csv`: practice accuracy, attention checks, timeouts, media errors, clips not played fully, boundary rates for pixel-cut candidates and foils, a log-linear corrected d′ between those two, median response time and completion time.
- `judgements.csv`: the audit of every main-trial row, with its exclusion reason. Also `report.md` and `provenance.json` (input hashes).

Pooled intervals treat judgements as independent; repeated raters and clips are not modelled.

## Tests

```sh
node --test
python3 -m unittest discover -s tests -p 'test_*.py'
python3 -m tests.event_boundary_synthetic event_boundary_pilot/fixture   # rebuild the fixture
```

The builder tests generate synthetic videos with known cuts at 25 and 30 fps, plus an excerpt video and a silent video, and check every rule above on real encodes. They check the cut time at the native frame rate, skip reasons, foil distances (from cuts and from extra proposals), extra proposals left out by default and tagged when included, list balance, letterboxing, the silent audio track, faststart and that the cut lands at the clip centre. They skip without ffmpeg.

## Fixture provenance

Every clip in `fixture/clips/` is generated by FFmpeg from flat colours, a moving white square and a sine tone, by `tests/event_boundary_synthetic.py`. The clips are dedicated to [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).
