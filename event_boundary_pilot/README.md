# Event boundary pilot

**The question.** When the pixel-based cut detector proposes a transition, do people judge that moment to be an event boundary, compared with moments where it proposes none?

`event_boundary_pilot` is a jsPsych 7 experiment for the Digital Brain Project's deployment server (dbdeploy) and the Experiment Factory site. Each participant watches 3-second clips. About half hold a proposed cut, and half come from stretches with no proposed cut (foils). After each clip, the participant answers **Event boundary** or **No event boundary**. Nobody marks frames.

The repository holds the code, the trial builder, the scoring script, tests and a small synthetic fixture. The real study is built into a private folder. Only its `study/` folder is uploaded to the study address: the clips, plus a manifest and lists that give each clip a neutral trial ID. The private `key.csv` says which trial IDs hold a cut, and the scoring script reads it. Nothing from the dataset is committed.

## What a participant does

1. **Consent.** The Stanford IRB protocol 79011 text, word for word, as in `video_rating_pilot`. Declining records nothing.
2. **Instructions.** Three short pages. The first gives the clip count, the time and the completion bonus. The second asks the standard event segmentation question (Newtson, 1973; Zacks, Tversky and Iyer, 2001): whether, in the clip, one natural and meaningful unit of activity ends and another begins. It says that, apart from the practice clips, there are no right or wrong answers, and to use one's own judgment. The third says, neutrally, that a change of camera view can happen within the same activity or at the start of a new one, and that a new activity can also begin without a change of view.
3. **Two example clips** with captions. Continue unlocks once the clip has played.
4. **How to answer.** Each clip plays once, automatically. After it ends, **F** or the left button means *Event boundary*, and **J** or the right button means *No event boundary*.
5. **Four practice clips**, each followed by feedback.
6. **The main list:** about 35 proposed cuts and as many foils (the `--candidates-per-list` target), plus 4 attention checks, in a fixed random order, with no feedback. A progress bar shows how far along the participant is, and there is a short break halfway. Data are saved after every clip.
7. **Finish**, which repeats the bonus promise and submits through the host.

**Completion bonus.** The instructions and the final page say "you will receive a bonus of $X for completing all clips", with X taken from `completion_bonus_usd` in `stimuli.js` (default $0.80, as in `video_rating_pilot`). Every participant who finishes is eligible. The experiment pays nothing itself. The scoring script writes the payment list at the amount the operator passes as `--bonus-usd`, and the operator pays it with Prolific's bulk bonus. Put the same amount in the Prolific study description.

**Timing.** The estimate is 10 minutes. In a local demo run of a 74-clip list, the whole session took 8.5 minutes.

The video is large: the widest 16:9 frame that fits the window, up to 1280 px. Each clip plays once; there is no replay.

### Time limits

They follow `video_rating_pilot`, and live in `eventBoundaryLimits` in `helpers.js`:

- Consent allows 5 minutes. Each instruction page, example, feedback page, break and intro screen allows 2 minutes, with a warning in the last 30 seconds.
- After a clip ends, the participant has 30 seconds to answer, with a countdown in the last 10.
- If the browser refuses autoplay, a Play button appears and must be pressed within 30 seconds.
- Loading and buffering never use up an allowance.
- A timed-out clip is recorded unanswered, and the study moves on. A third timed-out clip, or a timed-out screen, ends the session on a page asking the participant to return the submission. That ending calls `dataSync()` but never finishes the trial, so the session cannot be completed.
- Finish submits by itself after 60 seconds.

## Files

```
event_boundary_pilot/
  config.json                  run assets for the host; estimated time 10 minutes
  stimuli.js                   study address (study_base) and completion_bonus_usd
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
tests/test_event_boundary.py          builder, scoring and demo server tests on synthetic media and records
tests/event_boundary_synthetic.py     synthetic inputs; rebuilds the fixture
```

## The study address

The experiment loads `manifest.json` and `lists.json` from **one folder**, `study_base` in `stimuli.js`. Each clip path in the manifest resolves against the manifest's `base_url` (`./`, the same folder). The default `fixture/` is the synthetic study in this repository. Before launch, upload the build's `study/` folder, and only that folder, to a plain public HTTP(S) address, as for `video_rating_pilot`. Then set `study_base` to that address; nothing else changes. Addresses with credentials, query strings or fragments are rejected.

The served files say nothing about the answer or the dataset. A main trial is only `trial_id` (`t01`, `t02`, … in shuffled order) and `video_url` (`clips/t01.mp4`). Examples, practice clips and attention checks also carry their expected answer, and examples and practice clips their caption or feedback, because the page shows or scores them. The manifest's `build_id` is a fingerprint of the build's key; every recorded row carries it.

The host must serve H.264/AAC MP4 with byte-range support, and allow cross-origin GET from the deploy site (CORS) so clips can be prefetched. Without CORS, clips still play, but each one loads only when its trial starts.

## Building trials

```sh
python3 scripts/event_boundary_trials.py /private/dbp-event-boundary/inputs /private/dbp-event-boundary/build \
  --selection /private/dbp-event-boundary/selection.json
```

The input folder holds `cuts/**/<block>.json`, one file per block listing each video's `cut_frames`, and `videos/**/<block>/<video>.mp4`. The output folder must be new or empty. It receives `study/` (what is uploaded), `key.csv` and `build-report.json`. Options, with their defaults: `--context 1.5` (half the clip length, at least 1.0 s), `--judges 5` (participants per trial), `--candidates-per-list 35`, `--seed event-boundary-v1`, `--size 1280x720`, `--crf 23`. The same inputs and seed give the same trials, lists and `build_id`.

**Cut times use each video's own frame rate.** Frame `n` is at `n / fps` seconds from the first frame.

**Proposed cuts.** Every entry in `cut_frames` is a trial. Its clip lasts `2 × context` seconds (3.0 s by default) and is centred on the cut. Near a video's start or end, the clip shifts to stay inside the video, so the cut is not dropped. The cut always stays at least 1.0 s from both ends of its clip, and `cut_offset_s` records where in the clip it falls. A cut is skipped, and counted by reason in `build-report.json`, when:

- `video_too_short`: the video is shorter than one clip.
- `cut_near_video_edge`: the cut is within 1.0 s of the video's start or end.
- `duplicate_footage`: the video is an excerpt of another video, and the cut repeats one already proposed there (see `same_footage` below).
- `reserved_footage`: the video, or one sharing its footage, supplies a practice, example or attention clip.

**Foils** are matched in number to the proposed cuts. A foil clip is centred at least `max(1.5 s, context)` from every pixel cut and from both video edges, so it never holds a cut. Cuts in an excerpt video count as cuts in its source. Foils come one per video while unused videos remain, alternating between videos with and without cuts, and the centre is drawn uniformly from the allowed time, snapped to a frame. Excerpt videos and reserved footage never supply foils. A foil means "no proposed cut", not "no boundary": the detector misses soft transitions.

**Clips** are exported from `clip_start` to `clip_end` with no marker, letterboxed to 1280×720. They are H.264 High with yuv420p at the source frame rate, AAC stereo audio (videos without audio get a silent track), and `+faststart`.

**The key.** `key.csv` gives, for each trial ID, `source` (`pixel_cut` or `foil`), `block`, `video`, `candidate_frame`, `candidate_time`, `context_seconds`, `clip_start`, `clip_end`, `cut_offset_s`, `fps`, `video_duration` and `build_id`.

**Lists.** Every proposed cut and every foil goes to `--judges` different lists, by dealing a shuffled order round-robin, so list sizes differ by at most one. The number of lists is `ceil(cuts × judges / candidates-per-list)`. Each list pairs its cuts with an equal number of foils, adds every attention check at evenly spaced positions, and is ordered at random from the seed. Clips from the same video are kept apart where possible. The host's `group_index` chooses the list as `group_index % lists`. Without one, a hash of the Prolific ID chooses; a preview chooses at random.

### The selection file

The selection file is private: it names dataset videos, and only it records the current selection and what each clip shows. Its shape:

```json
{
  "same_footage": [{"video": "<block>/<video>", "source": "<block>/<video>", "offset": 5.0}],
  "examples": [{"id": "...", "expected": "boundary", "caption": "...",
                "segments": [{"video": "<block>/<video>", "start": 3.0, "end": 6.0}]}],
  "practice": [{"id": "...", "expected": "no_boundary", "feedback": "...",
                "segments": [{"video": "<block>/<video>", "start": 0.0, "end": 3.0}]}],
  "attention_checks": [{"id": "...", "expected": "boundary",
                        "segments": [{"video": "...", "start": 2.0, "end": 3.5}, {"video": "...", "start": 2.0, "end": 3.5}]}]
}
```

`same_footage` declares that `video` shows `source` from `offset` seconds onward. A clip with two segments joins them; the unmistakable attention-check boundaries are two unrelated scenes, 1.5 s each. The hand-picked clips come from videos that supply no main trial. Practice has two clear boundaries and two clear non-boundaries, each pair with and without a change of view.

## Local demo

```sh
python3 scripts/serve_event_boundary_demo.py --build /private/dbp-event-boundary/build \
  --save-dir /private/demo-saves
```

Open the printed `http://127.0.0.1:8790/` in Chrome (`?group_index=3` picks list 4). The server listens on this machine only. It serves the experiment from this folder and the build's `study/` folder at `/study/`, with byte ranges. The page mirrors the host contract: `window.efVars`, `window.dataSync()` after each clip, and an upload when the session finishes. With `--save-dir`, each save is written as a session record that the scoring script reads; saves must carry the session name the server issued. jsPsych 7.3.1 loads from the jsDelivr CDN unless `--jspsych-dir` names a local copy, such as a deploy server's `static/jspsych7`.

## Deployment

The host loads the assets in `config.json`, calls `event_boundary_pilot_init()` and runs `event_boundary_pilot_experiment`, exactly as for `video_rating_pilot`. The first trial checks the window (at least 1000 × 520 with a mouse or trackpad), then loads and validates the manifest and lists, and retries on failure. A dbdeploy study file sets `experiment = "event_boundary_pilot"` and `lists` to the number of lists in the build. It omits `lists_file`, because the lists live at the study address. This experiment never redirects, never calls Prolific and never starts another jsPsych instance.

**Consent and recruitment.** The experiment shows the Stanford IRB protocol 79011 consent text. The required Prolific filters are: located in the United States, ages 18 to 50, fluent English, desktop only. Before any launch, the operator must confirm that protocol 79011 covers this task and that its approval is in date.

## Recorded data

Every row carries `exp_id`, `study_id`, `build_id`, `list_id`, `list_seed`, `assignment_mode`, `group_index`, `list_length`, `video_frame_width`, `video_frame_height`, `consent_given`, `consent_time`, `PROLIFIC_PID`, `STUDY_ID`, `SESSION_ID`, and the session summary `timed_out_clip_count`, `ended_early` and `early_end_reason`.

Each clip is a `boundary_judgement` row with:

- `clip_id` (the manifest trial ID), `exp_stage` (`practice` or `main`), `trial_role` (`practice`, `main` or `attention_check`), and `list_position` (1-based; null in practice).
- `response` (`boundary`, `no_boundary`, or null), `response_method` (`key` or `button`), and `rt` in ms from the end of the clip.
- `timed_out` and `timeout_step` (`response` or `start`), `played_fully`, `media_error`, `playback_start_delay_ms`, `stall_ms`, `clip_seconds` and `trial_duration_ms`.
- For practice clips and attention checks, `expected_response` and `correct` (null when unanswered).

The `end` row adds `practice_total`, `practice_correct_count`, `attention_total` and `attention_correct_count`. An inactivity ending writes an `inactivity_end` row, as in `video_rating_pilot`.

## Scoring

```sh
python3 -m analysis.event_boundary --export /private/export --key /private/build/key.csv \
  --bonus-usd 0.80 --out /private/results
```

The input can be a dbdeploy export folder, Experiment Factory result JSON, or the demo's save folder. `--key` is the build's private `key.csv`, like the label key of `video_rating_pilot`. `--bonus-usd` is the promised completion bonus. `--out` must be new or empty, and outside this repository; the scorer refuses a folder inside it, because `bonus.csv` holds Prolific IDs. The builder likewise refuses an output folder inside this repository.

One snapshot is chosen per participant: the earliest final save, else the latest progress save. Sessions that were freed, ended early, or (unless `--include-partial`) never finished are excluded. A main-trial row is excluded when its `build_id` differs from the key's (`wrong_build`), when its `clip_id` is not in the key (`not_in_key`), or when the clip timed out, failed to play, did not play fully or was not answered. A participant's repeat of a clip counts once. Practice and attention checks are reported per participant, never used to exclude anyone.

- `trials.csv`: per proposed cut and per foil, including trials nobody judged, the number of judgements, the proportion judging a boundary with a 95% Wilson interval, and the majority answer.
- `sources.csv`: for proposed cuts and for foils, the share of judged trials a majority judges to be boundaries, with a 95% Wilson interval. Ties count as not boundary.
- `participants.csv`: practice accuracy, attention checks, timed-out clips, completion and `bonus_eligible`.
- `bonus.csv`: the payment list, one `PROLIFIC_PID,amount` line for each participant whose session finished (not ended early or freed), at the `--bonus-usd` amount, ready for Prolific's bulk bonus.
- `judgements.csv`: the audit of every main-trial row, with its exclusion reason. Also `report.md` and `provenance.json` (input hashes, `build_id` and bonus amount).

## Tests

```sh
node --test
python3 -m unittest discover -s tests -p 'test_*.py'
python3 -m tests.event_boundary_synthetic event_boundary_pilot/fixture   # rebuild the fixture
```

The builder tests generate synthetic videos with known cuts at 25 and 30 fps, plus an excerpt video, a silent video and a video shorter than a clip. On real encodes, they check the cut time at the native frame rate, the skip reasons, the shifted clip of a cut near the end, foil distances, that the served files hold only trial IDs, clip addresses and the practice and attention answers, the key and its `build_id`, list balance, letterboxing, the silent audio track, faststart, and that the cut lands at `cut_offset_s`. They skip without ffmpeg.

## Fixture provenance

Every clip in `fixture/clips/` is generated by FFmpeg from flat colours, a moving white square and a sine tone, by `tests/event_boundary_synthetic.py`. The clips are dedicated to [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).

## References

- Newtson, D. (1973). Attribution and the unit of perception of ongoing behavior. *Journal of Personality and Social Psychology, 28*(1), 28–38.
- Zacks, J. M., Tversky, B., & Iyer, G. (2001). Perceiving, remembering, and communicating structure in events. *Journal of Experimental Psychology: General, 130*(1), 29–58.
